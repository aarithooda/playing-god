"""Transfer design: from a parking orbit about a body to one of that body's satellites (Earth -> Moon is the reference case).

Method (what is computed, and with which model)
1. PATCHED-CONIC ESTIMATE (two-body, analytic): a tangential burn at the parking radius r0 onto an ellipse about the origin body whose
   apoapsis is the destination's distance (a Hohmann half-ellipse), or, if a transfer time is requested, onto the faster ellipse that
   reaches that distance in that time. This gives the departure delta-v and a transfer time; the departure PHASE follows from "the
   craft must leave from the point opposite to where the destination will be at arrival". The estimate is reported as such.
   Its assumptions (destination massless during the coast, instantaneous burns, coplanar circular orbits) do not hold exactly,
   so it is only the starting point.
2. N-BODY SHOOTING: the candidate departure is flown on a private COPY of the universe's own REBOUND simulation (same bodies, same
   G, same IAS15 integrator, the same burn code as the live engine, collisions off), and the departure time is adjusted until the
   closest approach to the destination has the requested periapsis radius on the requested side (one-dimensional root finding on
   the signed periapsis radius: a scan to bracket, then Illinois regula falsi). The destination is a real gravitating body
   throughout: there is no sphere-of-influence switch in the propagation.
3. INSERTION: at the predicted periapsis a retrograde burn sized by vis-viva for the requested capture orbit, then the whole plan is
   flown once more on the copy to predict the resulting orbit and to sample the planned trajectory.

The plan is a PREDICTION. The live simulation is never touched here; whether the mission succeeds is decided later from the
actual state (missions.py). Supported: origin body = the body the craft orbits, destination = a satellite of that body, near-circular
parking orbit well inside the destination's orbit. Everything else is reported as unsupported with the reason, never approximated
silently. Large universes: bracketing uses a reduced copy (craft, origin, destination and the origin's ancestors); the final
root-finding iterations and the final flight use the full copy.
"""
import copy
import math
import threading
import time
import warnings
from dataclasses import dataclass
from typing import Optional

from backend.collisions import StepCollapseGuard, select_ias15
from backend.spaceflight import orbits
from backend.spaceflight.craft import Spacecraft
from backend.spaceflight.dynamics import (ActiveBurn, ThrustForce, build_hierarchy, coast, gravitators, particle_index,
                                          relative_state, surroundings_here)
from backend.spaceflight.drive import Drive
from backend.spaceflight.propulsion import exhaust_velocity

MAX_PARKING_ECCENTRICITY = 0.02
MAX_PARKING_RADIUS_FRACTION = 0.5  # parking radius / distance to the destination
REDUCED_MODEL_ABOVE = 6  # particles; larger universes are bracketed on a reduced copy
SCAN_HALF_WIDTH_RAD = math.radians(40.0)
SCAN_STEP_RAD = math.radians(2.0)
SCAN_EXTRA_FLIGHTS = 4  # trial flights spent looking for a smoother bracket after a first one was found
PERIAPSIS_TOL_M = 1.0
MAX_ROOT_ITERATIONS = 60
DEFAULT_TIME_BUDGET_S = 25.0
MAX_DEPARTURE_WAIT_REVOLUTIONS = 2.0  # of the destination about the origin: how far ahead a departure may be asked for
TRAJECTORY_POINTS_COAST = 240
TRAJECTORY_POINTS_PER_REV = 48
TRAJECTORY_TURN = 0.1  # of its distance from a body: the most a coasting spacecraft moves between two samples of the planned path
VERIFY_REVOLUTIONS = 2.0


class PlannerTimeout(Exception):
    pass


@dataclass(frozen=True)
class TransferRequest:
    destination_id: str
    periapsis_altitude_m: float
    capture: str = "circular"  # "circular" | "elliptical" | "none" (flyby)
    apoapsis_altitude_m: Optional[float] = None  # elliptical capture
    direction: str = "prograde"  # sense of the orbit about the destination relative to the destination's own orbital motion
    transfer_time_s: Optional[float] = None
    burn_mode: str = "impulsive"  # "impulsive" | "finite"
    earliest_departure_s: Optional[float] = None
    departure_s: Optional[float] = None  # a chosen launch window (interplanetary.py): leave as close to this time as the parking orbit allows
    arrival_s: Optional[float] = None  # ... and be at the periapsis at this time
    via_id: Optional[str] = None  # fly past this body on the way (gravity_assist.py)
    flyby_s: Optional[float] = None  # ... at this time
    separate: bool = False  # drop the stage that began the departure burn when that burn is over


@dataclass(frozen=True)
class PlanResult:
    status: str  # "ok" | "unsupported" | "no_solution"
    reasons: tuple
    plan: Optional[dict] = None
    trajectory: tuple = ()
    nodes: tuple = ()  # dicts describing the manoeuvre nodes to schedule


@dataclass
class _Flight:
    """What one trial flight found at the destination."""

    periapsis_radius: float
    periapsis_time: float
    signed: float  # +radius for a prograde pass, -radius for a retrograde one
    speed: float  # relative to the destination at periapsis
    state: tuple  # (r, v) relative to the destination at periapsis
    reached: bool  # a genuine periapsis was located (False: only the coarse minimum distance of a miss)
    departure_state: tuple  # (r, v) relative to the origin just before the departure burn
    mass_after_departure: float
    propellant_after_departure: float
    departure_window: tuple  # (ignition, cutoff)
    departure_delivered: float


class _Watch:
    """What every copy the planner flies is watched for, from REBOUND's heartbeat (once per internal step): a collapsed PRS23 step
    is handed to GLOBAL exactly as in the live engine (backend/collisions.py), and an integration that outlives the planning budget
    is stopped (`expired`; `_integrate` then raises PlannerTimeout). Without it one stalled copy would hold a worker forever."""

    def __init__(self, clock, started: float, budget_s: float):
        self.clock, self.started, self.budget_s = clock, started, budget_s
        self.expired = False

    def attach(self, sim) -> None:
        guard = StepCollapseGuard()
        guard.arm(sim)

        def beat(sim_ptr) -> None:
            try:
                guard.beat(sim_ptr.contents)
                if self.clock() - self.started > self.budget_s:
                    self.expired = True
                    sim_ptr.contents.stop()
            except Exception:  # noqa: BLE001 - a ctypes callback must not raise; stop instead of flying blind
                self.expired = True
                sim_ptr.contents.stop()

        sim.heartbeat = beat


_DESIGN = threading.local()  # .watch: the watch of the design running in this thread (one design, many copies)


def _integrate(sim, t: float, burning: bool = False) -> None:
    """`sim.integrate(t)` on a planner copy; an integration the watch stopped is a timeout, never a silently shorter flight. `burning`: a force is
    bound to it already."""
    if burning:
        sim.integrate(t)
    else:
        coast(sim, t)
    watch = getattr(_DESIGN, "watch", None)
    if watch is not None and watch.expired:
        raise PlannerTimeout()


def _copy(sim, watch: Optional[_Watch] = None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        c = sim.copy()
    c.collision = "none"  # the planner decides about an impact from the periapsis radius; nothing may bounce or merge here
    if watch is not None:
        watch.attach(c)
    return c


def _reduced(sim, keep: set, watch: Optional[_Watch] = None):
    c = _copy(sim, watch)
    for k in range(c.N - 1, -1, -1):
        if c.particles[k].name not in keep:
            c.remove(k)
    select_ias15(c)
    return c


class _Flyer:
    """Flies burns on a simulation copy with exactly the engine's burn arithmetic."""

    def __init__(self, craft_id: str, craft: Spacecraft, separate: bool = False):
        self.craft_id = craft_id
        self.drive = Drive.of(craft)
        self.full = craft.total_propellant_kg
        self.separate = separate  # after the first burn: drop the stage that began it, if it is still there

    def left(self, before: float, used: float) -> float:
        """The propellant left in the whole vehicle after a burn that began with `before`."""
        return self.drive.after_burn(before, used, self.separate and before == self.full)

    def burn(self, sim, propellant: float, node_s: float, mode: str, reference_id: str, components) -> tuple:
        """Fly a burn at `node_s`. `components`: (prograde, normal, radial-out) m/s in the VNB frame about `reference_id`, or a number
        for a purely prograde burn (negative: retrograde). Returns (propellant left, pre-burn relative state, (ignition, cutoff),
        delivered delta-v)."""
        i = particle_index(sim, self.craft_id)
        components = components if isinstance(components, tuple) else (components, 0.0, 0.0)
        dv = orbits.norm(components)
        if mode == "impulsive":
            _integrate(sim, node_s)
            p, q = sim.particles[i], sim.particles[particle_index(sim, reference_id)]
            r, v = relative_state(p, q)
            res = self.drive.impulse(orbits.vnb_to_inertial(r, v, *components), propellant)
            p.vx += res.delta_v[0]
            p.vy += res.delta_v[1]
            p.vz += res.delta_v[2]
            left = self.left(propellant, res.propellant_used_kg)
            p.m = self.drive.mass(left)
            select_ias15(sim)
            return left, (r, v), (node_s, node_s), res.delivered
        window = self.drive.window(dv, node_s, True, propellant)
        _integrate(sim, window.start_s)
        p, q = sim.particles[i], sim.particles[particle_index(sim, reference_id)]
        pre = relative_state(p, q)
        left = self.left(propellant, window.propellant_kg)
        for k, leg in enumerate(window.legs):
            force = ThrustForce(surroundings_here())
            select_ias15(sim)
            force.bind(sim, [ActiveBurn(self.craft_id, reference_id, orbits.unit(components), leg.thrust_n, leg.thrust_n / exhaust_velocity(leg.isp_s),
                                        leg.mass_kg, leg.start_s)])
            _integrate(sim, leg.end_s, burning=True)
            force.release(sim)
            if force.errors:
                raise RuntimeError("thrust force failed in the planner:\n" + force.errors[-1])
            sim.particles[i].m = self.drive.mass(left) if leg is window.legs[-1] else window.legs[k + 1].mass_kg
            select_ias15(sim)
        return left, pre, (window.start_s, window.end_s), window.delivered


CAPTURE_TOL_M = 1.0
CAPTURE_STEPS = (6.0, 4.0, 2.8, 2.0, 1.6, 1.3, 1.12, 1.0)  # thrust of the engines through which a long insertion burn is approached


def capture_burn(s, flyer: _Flyer, propellant: float, epoch_s: float, dv: float, periapsis: float, apoapsis: float, body_id: str,
                 watch: Optional[_Watch], check) -> Optional[tuple]:
    """(node time, (prograde, normal, radial-out)) of the finite burn that ends in the orbit with these apsides, found by flying it from `s`, a
    copy some time before the ignition. An impulse at the periapsis needs only its size (`dv`, at `epoch_s`). A burn that takes part of a
    revolution also turns the orbit and leaves it eccentric: three conditions (the size of the orbit and the two components of its
    eccentricity) for three unknowns (delta-v along the track, delta-v along the radius, time). A long burn is approached through shorter ones,
    of a stronger engine. None: this thrust cannot do it."""
    def relative(sim) -> tuple:
        p, q = sim.particles[particle_index(sim, flyer.craft_id)], sim.particles[particle_index(sim, body_id)]
        return (*relative_state(p, q), sim.G * (p.m + q.m))

    def eccentricity(r: tuple, v: tuple, mu: float) -> tuple:
        return orbits.sub(orbits.scale(orbits.cross(v, orbits.cross(r, v)), 1.0 / mu), orbits.unit(r))

    r, v, mu = relative(s)
    towards = orbits.unit(eccentricity(r, v, mu))  # the periapsis of the approach: that of the orbit too
    beside = orbits.cross(orbits.unit(orbits.cross(r, v)), towards)
    a, e = 0.5 * (periapsis + apoapsis), (apoapsis - periapsis) / (apoapsis + periapsis)

    def miss(x: tuple, engine: _Flyer) -> tuple:
        check()
        c = _copy(s, watch)
        engine.burn(c, propellant, epoch_s + x[2], "finite", body_id, (x[0], 0.0, x[1]))
        r, v, mu = relative(c)
        ecc = eccentricity(r, v, mu)
        energy = 2.0 / orbits.norm(r) - orbits.dot(v, v) / mu
        return (energy * a - 1.0) * a, (orbits.dot(ecc, towards) - e) * a, orbits.dot(ecc, beside) * a

    def solve(x: tuple, engine: _Flyer) -> Optional[tuple]:
        step = 0.1  # m/s, m/s, s
        f = miss(x, engine)
        for _ in range(20):
            if orbits.norm(f) < CAPTURE_TOL_M:
                return x
            columns = [orbits.scale(orbits.sub(miss(tuple(c + (step if i == k else 0.0) for i, c in enumerate(x)), engine), f), 1.0 / step) for k in range(3)]
            det = orbits.dot(columns[0], orbits.cross(columns[1], columns[2]))
            if abs(det) < 1.0e-12:
                return None
            d = tuple(-orbits.dot(f, orbits.cross(columns[(k + 1) % 3], columns[(k + 2) % 3])) / det for k in range(3))
            for _halving in range(10):
                y = orbits.add(x, d)
                size = math.hypot(y[0], y[1])
                window = engine.drive.window(size, epoch_s + y[2], True, propellant)
                if window.start_s > s.t and window.delivered >= size * (1.0 - 1.0e-9):
                    g = miss(y, engine)
                    if orbits.norm(g) < orbits.norm(f):
                        break
                d = orbits.scale(d, 0.5)
            else:
                return None
            x, f = y, g
        return None

    x = solve((-dv, 0.0, 0.0), flyer)
    if x is None:
        x = (-dv, 0.0, 0.0)
        for stronger in CAPTURE_STEPS:
            engine = copy.copy(flyer)
            engine.drive = flyer.drive.stronger(stronger)
            x = solve(x, engine)
            if x is None:
                return None
    # Not through the ground on the way: the same burn, cut off early at a number of points.
    size, radius = math.hypot(x[0], x[1]), s.particles[particle_index(s, body_id)].r
    start = flyer.drive.window(size, epoch_s + x[2], True, propellant).start_s
    for k in range(1, 13):
        part = k / 13.0
        length = flyer.drive.window(part * size, 0.0, False, propellant).end_s
        check()
        c = _copy(s, watch)
        flyer.burn(c, propellant, start + 0.5 * length, "finite", body_id, (part * x[0], 0.0, part * x[1]))
        if orbits.norm(relative(c)[0]) < radius + 0.5 * (periapsis - radius):
            return None
    return epoch_s + x[2], (x[0], 0.0, x[1])


CAPTURE_LEAD = 0.6  # how much earlier than a burn centred on the periapsis the tuning may start it, in units of its length


COSTLY = 0.05  # share of the delta-v lost to a long insertion burn from which a plan says so


def insertion_remarks(orbit: Optional[dict], periapsis: float, apoapsis: float, radius: float, window: tuple, dv: float, impulse: float) -> tuple:
    """What to say about the burn into orbit when it does not end in the orbit asked for, or costs much more than an instant one."""
    if orbit is None or not orbit["bound"]:
        return ()
    if max(abs(orbit["periapsisRadiusM"] - periapsis), abs(orbit["apoapsisRadiusM"] - apoapsis)) < 1.0e3 + 1.0e-3 * apoapsis:
        if dv < (1.0 + COSTLY) * impulse:
            return ()
        return (f"the burn into orbit lasts {window[1] - window[0]:.0f} s and costs {dv - impulse:.0f} m/s more than an instant one: "
                "more thrust, or a higher apoapsis first, would cost less",)
    low, high = (orbit["periapsisRadiusM"] - radius) / 1.0e3, (orbit["apoapsisRadiusM"] - radius) / 1.0e3
    where = f"below the surface ({low:,.0f} km)" if low < 0.0 else f"at {low:,.0f} km"
    return (f"the burn into orbit lasts {window[1] - window[0]:.0f} s, too long to end in the orbit asked for: its lowest point would be {where} and its highest at "
            f"{high:,.0f} km. Use more thrust or an impulsive insertion",)


def _unsupported(*reasons: str) -> PlanResult:
    return PlanResult("unsupported", tuple(reasons))


def _transfer_semi_major_axis(mu: float, r0: float, d: float, tof: float) -> Optional[float]:
    """Semi-major axis of the ellipse with periapsis r0 that reaches radius d after `tof` (None when no ellipse does: too short)."""
    def time_to(a: float) -> float:
        e = 1.0 - r0 / a
        cos_nu = (a * (1.0 - e * e) / d - 1.0) / e
        nu = math.acos(max(-1.0, min(1.0, cos_nu)))
        return orbits.time_since_periapsis(orbits.Elements(a, e, 0.0, 0.0, 0.0, nu), mu)

    lo = 0.5 * (r0 + d)  # the Hohmann ellipse: the slowest
    if tof >= time_to(lo):
        return lo
    hi = lo
    for _ in range(80):
        hi *= 2.0
        if time_to(hi) < tof:
            break
    else:
        return None
    if 1.0 - r0 / hi > 0.999:  # an essentially parabolic departure: outside what this planner offers
        return None
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if time_to(mid) > tof:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1.0e-12 * hi:
            break
    return 0.5 * (lo + hi)


def design_transfer(sim, craft_id: str, craft: Spacecraft, craft_ids: set, request: TransferRequest, *, pending_nodes: int = 0,
                    time_budget_s: float = DEFAULT_TIME_BUDGET_S, clock=time.monotonic, names: Optional[dict] = None) -> PlanResult:
    """Design the transfer on copies of `sim` (which is not modified). `craft_ids`: every spacecraft of the universe (they are not
    gravitating reference bodies). `names`: body id -> display name, for the texts a person reads (ids are used when absent).
    Bounded in wall-clock time: every loop that flies a copy checks the budget, and no single flight is longer than the bounded
    search window, so the design ends within the budget plus one flight."""
    try:
        return _design_transfer(sim, craft_id, craft, craft_ids, request, pending_nodes, time_budget_s, clock, names)
    except PlannerTimeout:
        return PlanResult("no_solution", (f"planning exceeded its {time_budget_s:g} s time budget before a transfer was found",))
    finally:
        _DESIGN.watch = None


def _design_transfer(sim, craft_id: str, craft: Spacecraft, craft_ids: set, request: TransferRequest, pending_nodes: int,
                     time_budget_s: float, clock, names: Optional[dict]) -> PlanResult:
    started = clock()
    names = names or {}

    def name(body_id) -> str:
        return names.get(body_id, body_id) if body_id is not None else "nothing"

    g = sim.G
    t0 = sim.t
    hierarchy = build_hierarchy(gravitators(sim, craft_ids))
    try:
        ci = particle_index(sim, craft_id)
    except KeyError:
        return _unsupported("the spacecraft no longer exists")
    cp = sim.particles[ci]
    origin = hierarchy.reference_for((cp.x, cp.y, cp.z))
    dest = hierarchy.by_id(request.destination_id)
    if dest is None:
        return _unsupported("the destination body no longer exists")
    if origin is None:
        return _unsupported("the spacecraft is not near any body")
    if dest.id == origin.id:
        return _unsupported(f"the spacecraft already orbits {name(dest.id)}: use manoeuvre nodes to change its orbit there")
    if hierarchy.parent.get(dest.id) != origin.id:
        parent = hierarchy.parent.get(dest.id)
        return _unsupported(
            "transfers are designed from a parking orbit about a body to one of its satellites, or to a body that orbits the same body as it does "
            f"(the spacecraft orbits {name(origin.id)}, which orbits {name(hierarchy.parent.get(origin.id))}; the destination {name(dest.id)} orbits "
            f"{name(parent)}). Fly there in stages")
    if pending_nodes:
        return _unsupported("the spacecraft has pending manoeuvre nodes: remove them (or let them execute) before designing a transfer")
    if not craft.has_engine or craft.total_propellant_kg <= 0.0:
        return _unsupported("the spacecraft has no usable propulsion (specific impulse and propellant are needed)")
    if request.burn_mode == "finite" and not craft.active_thrust_n > 0.0:
        return _unsupported("finite burns need a thrust above zero")
    mu = g * (origin.mass_kg + cp.m)
    mu_dest = g * (dest.mass_kg + cp.m)
    r_c, v_c = orbits.sub((cp.x, cp.y, cp.z), origin.position), orbits.sub((cp.vx, cp.vy, cp.vz), origin.velocity)
    try:
        parking = orbits.state_to_elements(r_c, v_c, mu)
    except orbits.OrbitError as exc:
        return _unsupported(f"the spacecraft's orbit about {name(origin.id)} is degenerate: {exc}")
    if not parking.e < MAX_PARKING_ECCENTRICITY:
        return _unsupported(f"a near-circular parking orbit is needed (eccentricity {parking.e:.4f} >= {MAX_PARKING_ECCENTRICITY}); "
                            "circularise first")
    r0 = orbits.norm(r_c)
    r_d, v_d = orbits.sub(dest.position, origin.position), orbits.sub(dest.velocity, origin.velocity)
    distance = orbits.norm(r_d)
    if r0 > MAX_PARKING_RADIUS_FRACTION * distance:
        return _unsupported("the parking orbit must lie well inside the destination's orbit "
                            f"(radius {r0:.4g} m > {MAX_PARKING_RADIUS_FRACTION} x {distance:.4g} m)")
    rp_target = dest.radius_m + request.periapsis_altitude_m
    soi = hierarchy.soi[dest.id]
    if not rp_target < 0.5 * soi:
        return _unsupported(f"the requested periapsis ({rp_target:.4g} m) is not well inside the destination's sphere of influence ({soi:.4g} m)")
    if request.capture == "elliptical":
        if request.apoapsis_altitude_m is None or request.apoapsis_altitude_m < request.periapsis_altitude_m:
            return _unsupported("an elliptical capture needs an apoapsis altitude at or above the periapsis altitude")
        ra_target = dest.radius_m + request.apoapsis_altitude_m
        if not ra_target < soi:
            return _unsupported("the requested apoapsis lies outside the destination's sphere of influence")
    else:
        ra_target = rp_target
    h_park, h_dest = orbits.cross(r_c, v_c), orbits.cross(r_d, v_d)
    plane_mismatch = orbits.plane_angle(h_park, h_dest)
    if plane_mismatch > 0.5 * math.pi:
        return _unsupported("the parking orbit is retrograde with respect to the destination's orbit; a prograde parking orbit is needed")

    flyer = _Flyer(craft_id, craft, request.separate)
    v_circ = orbits.circular_speed(mu, r0)
    period_park = orbits.orbital_period(mu, parking.a)
    n_park = orbits.TWO_PI / period_park
    hohmann = orbits.hohmann(mu, r0, distance)
    if request.transfer_time_s is not None and request.transfer_time_s > hohmann.transfer_time * 1.0001:
        return _unsupported(f"the requested transfer time is longer than the minimum-energy transfer ({hohmann.transfer_time:.0f} s); "
                            "leave it empty for the minimum-energy transfer")

    watch = _DESIGN.watch = _Watch(clock, started, time_budget_s)

    def check_budget() -> None:
        if watch.expired or clock() - started > time_budget_s:
            raise PlannerTimeout()

    n_dest = orbits.norm(h_dest) / (distance * distance)  # present angular rate of the destination about the origin
    wait_limit = MAX_DEPARTURE_WAIT_REVOLUTIONS * orbits.TWO_PI / n_dest
    if request.earliest_departure_s is not None and request.earliest_departure_s - t0 > wait_limit:
        return _unsupported(f"the earliest departure is {request.earliest_departure_s - t0:.4g} s from now; departures are searched at most "
                            f"{MAX_DEPARTURE_WAIT_REVOLUTIONS:g} revolutions of {name(dest.id)} ahead ({wait_limit:.4g} s). Advance the simulation "
                            "closer to the departure and design the transfer then")

    arrival_nu = {"value": math.pi}  # true anomaly on the transfer orbit at which the destination's distance is reached

    def aim(arrival_distance: float) -> tuple:
        """Patched-conic departure for a destination at `arrival_distance`: (delta-v, time to reach that distance, apoapsis radius).

        Minimum energy: the apoapsis is put 2 b beyond the destination's distance, b being the impact parameter of the requested
        periapsis for the estimated approach speed. With the apoapsis exactly AT the destination's distance the craft is nearly at rest
        there and the destination sweeps past it on one fixed side, so only one pass direction (and, for an eccentric destination orbit,
        possibly none) would be reachable by timing alone; 2 b of margin (a few m/s) makes both directions reachable."""
        if request.transfer_time_s is None:
            a_h = 0.5 * (r0 + arrival_distance)
            v_inf = max(abs(orbits.norm(v_d) - orbits.vis_viva_speed(mu, arrival_distance, a_h)), 1.0)
            b = rp_target * math.sqrt(1.0 + 2.0 * mu_dest / (rp_target * v_inf * v_inf))
            apo = arrival_distance + 2.0 * b
            a = 0.5 * (r0 + apo)
        else:
            a = _transfer_semi_major_axis(mu, r0, arrival_distance, request.transfer_time_s)
            if a is None:
                raise ValueError("transfer time too short")
            apo = 2.0 * a - r0
        e = 1.0 - r0 / a
        nu = math.acos(max(-1.0, min(1.0, (a * (1.0 - e * e) / arrival_distance - 1.0) / e)))
        if request.transfer_time_s is not None:
            arrival_nu["value"] = nu  # a fast transfer arrives well before its apoapsis
        reach = orbits.time_since_periapsis(orbits.Elements(a, e, 0.0, 0.0, 0.0, nu), mu)
        return orbits.vis_viva_speed(mu, r0, a) - v_circ, reach, apo

    try:
        dv_dep, tof, apoapsis = aim(distance)
    except ValueError:
        return _unsupported("the requested transfer time is shorter than any elliptical transfer from this parking orbit allows")

    keep = {craft_id, origin.id, dest.id}
    ancestor = hierarchy.parent.get(origin.id)
    while ancestor is not None:
        keep.add(ancestor)
        ancestor = hierarchy.parent.get(ancestor)
    full = _copy(sim, watch)
    screen = _reduced(sim, keep, watch) if sim.N > REDUCED_MODEL_ABOVE else full
    reduced_model = screen is not full

    # A finite departure burn loses to gravity and turns the apse line: find the delta-v that still reaches the aimed apoapsis and
    # the angle by which the periapsis of the resulting orbit trails the node (both from flying the burn alone on the copy).
    apse_shift = 0.0
    lead = 120.0
    if request.burn_mode == "finite":
        duration = flyer.drive.window(dv_dep, 0.0, False, flyer.full).end_s
        if duration > 0.25 * period_park:
            return _unsupported(f"the thrust is too low for a single departure burn: it would last {duration:.0f} s, more than a quarter of the "
                                f"{period_park:.0f} s parking orbit (large gravity losses). Use more thrust or impulsive burns")
        node = t0 + lead + duration

        def after_burn(dv: float) -> tuple:
            check_budget()
            c = _copy(screen, watch)
            flyer.burn(c, craft.total_propellant_kg, node, "finite", origin.id, dv)
            r, v = relative_state(c.particles[particle_index(c, craft_id)], c.particles[particle_index(c, origin.id)])
            el = orbits.state_to_elements(r, v, g * (origin.mass_kg + c.particles[particle_index(c, craft_id)].m))
            return el, r, c.t

        def calibrate(apo: float) -> tuple:
            lo, hi = dv_dep, dv_dep
            for _ in range(40):
                el, _, _ = after_burn(hi)
                if not el.e < 1.0 or el.apoapsis >= apo:
                    break
                hi *= 1.02
            else:
                raise ValueError("apoapsis not reachable")
            for _ in range(60):
                mid = 0.5 * (lo + hi)
                el, _, _ = after_burn(mid)
                if el.e < 1.0 and el.apoapsis < apo:
                    lo = mid
                else:
                    hi = mid
                if hi - lo < 1.0e-6:
                    break
            el, r, t_end = after_burn(hi)
            # angle of the node point (where an impulse would have been) to the periapsis of the orbit actually reached
            node_angle = n_park * (node - t0)
            x_hat_, w_hat_ = orbits.unit(r_c), orbits.unit(h_park)
            y_hat_ = orbits.cross(w_hat_, x_hat_)
            now_angle = math.atan2(orbits.dot(r, y_hat_), orbits.dot(r, x_hat_))
            shift = (now_angle - el.nu) - node_angle
            return hi, math.atan2(math.sin(shift), math.cos(shift))

    t_min = max(t0 + lead + (0.5 * duration if request.burn_mode == "finite" else 0.0),
                request.earliest_departure_s if request.earliest_departure_s is not None else -math.inf)

    # Where the destination will be: one flight of a copy, sampled (positions relative to the origin).
    w_hat = orbits.unit(h_park)
    x_hat = orbits.unit(r_c)
    y_hat = orbits.cross(w_hat, x_hat)

    def angle_in_parking_plane(vec) -> float:
        return math.atan2(orbits.dot(vec, y_hat), orbits.dot(vec, x_hat))

    span = (t_min - t0) + 2.25 * period_park + 1.15 * orbits.hohmann(mu, r0, 1.1 * distance).transfer_time
    samples = 400
    eph_sim = _copy(screen, watch)
    oi, di = particle_index(eph_sim, origin.id), particle_index(eph_sim, dest.id)
    eph = []
    for k in range(samples + 1):
        check_budget()
        _integrate(eph_sim, t0 + span * k / samples)
        eph.append(orbits.sub((eph_sim.particles[di].x, eph_sim.particles[di].y, eph_sim.particles[di].z),
                              (eph_sim.particles[oi].x, eph_sim.particles[oi].y, eph_sim.particles[oi].z)))

    def dest_direction(t: float):
        x = min(max((t - t0) / span, 0.0), 1.0) * samples
        k = min(int(x), samples - 1)
        f = x - k
        return orbits.add(orbits.scale(eph[k], 1.0 - f), orbits.scale(eph[k + 1], f))

    def phase_error(t_d: float) -> float:
        """Angle from the transfer orbit's arrival direction to the destination at arrival (zero when they line up), in (-pi, pi].
        The arrival direction is the apoapsis for the minimum-energy transfer and the true anomaly reached after the requested
        flight time for a faster one."""
        craft_angle = n_park * (t_d - t0)  # the craft is at angle 0 at t0 and moves towards +y
        d = angle_in_parking_plane(dest_direction(t_d + tof)) - (craft_angle + apse_shift + arrival_nu["value"])
        return math.atan2(math.sin(d), math.cos(d))

    # the phase error decreases at (n_park - n_dest) rad/s: step to its first zero after t_min; the destination's distance at
    # arrival (eccentric orbit) and the estimate are iterated together
    rate = max(n_park - n_dest, 1.0e-12)
    t_guess = t_min
    try:
        for _ in range(3):
            if request.burn_mode == "finite":
                dv_dep, apse_shift = calibrate(apoapsis)
            t_guess = t_min + (phase_error(t_min) % orbits.TWO_PI) / rate
            for _ in range(4):
                t_guess += phase_error(t_guess) / rate
            dv_dep_impulsive, tof, apoapsis = aim(orbits.norm(dest_direction(t_guess + tof)))
            if request.burn_mode != "finite":
                dv_dep = dv_dep_impulsive
        if request.burn_mode == "finite":
            dv_dep, apse_shift = calibrate(apoapsis)
    except (ValueError, orbits.OrbitError):
        return _unsupported("no elliptical transfer from this parking orbit reaches the destination with the requested settings")
    a_transfer = 0.5 * (r0 + apoapsis)

    evaluations = {"screen": 0, "full": 0}

    def fly(model, t_d: float, dv: float, tof_hint: float) -> _Flight:
        check_budget()
        evaluations["full" if model is full else "screen"] += 1
        s = _copy(model, watch)
        propellant, dep_state, window, delivered = flyer.burn(s, craft.total_propellant_kg, t_d, request.burn_mode, origin.id, dv)
        ci_, di_ = particle_index(s, craft_id), particle_index(s, dest.id)

        def rel() -> tuple:
            return relative_state(s.particles[ci_], s.particles[di_])

        def result(r, v, reached: bool) -> _Flight:
            rn = orbits.norm(r)
            sense = 1.0 if orbits.dot(orbits.cross(r, v), h_dest) >= 0.0 else -1.0
            return _Flight(rn, s.t, sense * rn, orbits.norm(v), (r, v), reached, dep_state, flyer.drive.mass(propellant), propellant, window, delivered)

        # coast: coarse steps until the range to the destination stops decreasing near it, then solve for the periapsis
        end = window[1] + 1.6 * tof_hint
        coarse = tof_hint / 80.0
        best = (math.inf, None)
        prev_range = orbits.norm(rel()[0])
        t = s.t
        while t < end:
            near = prev_range < 4.0 * soi
            t = min(end, t + (coarse / 12.0 if near else coarse))
            _integrate(s, t)
            r, v = rel()
            rng = orbits.norm(r)
            if rng < best[0]:
                best = (rng, (r, v, s.t))
            if near and orbits.dot(r, v) > 0.0 and rng < 4.0 * soi:
                # past the closest approach: iterate on the osculating periapsis time about the destination
                for _ in range(8):
                    try:
                        el = orbits.state_to_elements(r, v, mu_dest)
                    except orbits.OrbitError:
                        break
                    tau = orbits.time_since_periapsis(el, mu_dest)
                    if el.e < 1.0:  # a temporarily bound pass: take the nearer periapsis
                        period = orbits.orbital_period(mu_dest, el.a)
                        tau = tau if tau <= 0.5 * period else tau - period
                    if abs(tau) < 1.0e-6:
                        break
                    _integrate(s, s.t - tau)
                    r, v = rel()
                return result(r, v, True)
            prev_range = rng
        r, v, t_best = best[1]
        _integrate(s, t_best)
        return result(*rel(), False)

    want = 1.0 if request.direction != "retrograde" else -1.0
    target_signed = want * rp_target

    def solve(dv: float, tof_hint: float, centre: float) -> tuple:
        """Departure time whose signed periapsis radius equals the target: (t_d, flight, iterations) or (None, closest flight, n)."""
        dt_scan = SCAN_STEP_RAD / n_park
        steps = int(round(SCAN_HALF_WIDTH_RAD / SCAN_STEP_RAD))
        flights: dict = {}
        target_bracket = [None, None]  # [both ends on the wanted side, the pass sweeps through the body between the ends]

        def look(k: int) -> None:
            if k not in flights or k + 1 not in flights:
                return
            (ta, fa), (tb, fb) = flights[k], flights[k + 1]
            if not (fa.reached and fb.reached):
                return
            ga, gb = fa.signed - target_signed, fb.signed - target_signed
            if ga * gb > 0.0:
                return
            if fa.signed * want > 0.0 and fb.signed * want > 0.0:
                target_bracket[0] = target_bracket[0] or (ta, ga, tb, gb)  # the function is smooth here: preferred
            elif fa.signed * fb.signed < 0.0:
                target_bracket[1] = target_bracket[1] or (ta, ga, tb, gb)

        # outwards from the estimate, so a good estimate needs only a handful of trial flights
        extra = SCAN_EXTRA_FLIGHTS
        for k in sorted(range(-steps, steps + 1), key=lambda j: (abs(j), j)):
            t_d = centre + k * dt_scan
            if t_d < t_min:
                continue
            flights[k] = (t_d, fly(screen, t_d, dv, tof_hint))
            look(k - 1)
            look(k)
            if target_bracket[0] is not None:
                break
            if target_bracket[1] is not None:
                # the root is inside this bracket too (the pass sweeps through the body between its ends); a fast approach
                # focuses so little that no sample lands in the narrow band a smooth bracket needs. Look a little further for
                # one, then use this one instead of flying the whole window.
                extra -= 1
                if extra < 0:
                    break
        bracket = target_bracket[0] or target_bracket[1]
        closest = min((f for _, f in flights.values()), key=lambda f: f.periapsis_radius, default=None)
        if bracket is None:
            return None, closest, 0
        ta, ga, tb, gb = bracket
        model = screen
        flight, iterations, t_d = None, 0, ta
        side = 0
        while iterations < MAX_ROOT_ITERATIONS:
            iterations += 1
            t_d = (ta * gb - tb * ga) / (gb - ga) if gb != ga else 0.5 * (ta + tb)
            if not min(ta, tb) < t_d < max(ta, tb):
                t_d = 0.5 * (ta + tb)
            flight = fly(model, t_d, dv, tof_hint)
            gm = flight.signed - target_signed
            if abs(gm) <= PERIAPSIS_TOL_M:
                if model is full:
                    break
                # converged on the reduced model: repeat the last iterations on the full universe (a small correction)
                model = full
                width = max(abs(tb - ta), 16.0 * dt_scan * 1.0e-3)
                fa_, fb_ = fly(full, t_d - 0.5 * width, dv, tof_hint), fly(full, t_d + 0.5 * width, dv, tof_hint)
                ta, ga, tb, gb = t_d - 0.5 * width, fa_.signed - target_signed, t_d + 0.5 * width, fb_.signed - target_signed
                grow = 0
                while ga * gb > 0.0 and grow < 12:  # widen until the full model's root is inside
                    width *= 2.0
                    grow += 1
                    fa_, fb_ = fly(full, t_d - 0.5 * width, dv, tof_hint), fly(full, t_d + 0.5 * width, dv, tof_hint)
                    ta, ga, tb, gb = t_d - 0.5 * width, fa_.signed - target_signed, t_d + 0.5 * width, fb_.signed - target_signed
                if ga * gb > 0.0:
                    return None, flight, iterations
                side = 0
                continue
            if gm * ga > 0.0:
                ta, ga = t_d, gm
                if side == -1:
                    gb *= 0.5  # Illinois: avoid a stuck end point
                side = -1
            else:
                tb, gb = t_d, gm
                if side == 1:
                    ga *= 0.5
                side = 1
            if abs(tb - ta) <= 4.0 * math.ulp(max(abs(ta), abs(tb), 1.0)):
                break
        if flight is None or abs(flight.signed - target_signed) > max(PERIAPSIS_TOL_M, 1.0e-6 * rp_target) or flight.signed * want <= 0.0:
            return None, flight or closest, iterations
        return t_d, flight, iterations

    try:
        t_dep, flight, iterations = solve(dv_dep, tof, t_guess)
    except PlannerTimeout:
        return PlanResult("no_solution", (f"planning exceeded its {time_budget_s:g} s time budget before converging "
                                          f"({evaluations['screen'] + evaluations['full']} trial flights)",))
    if t_dep is None:
        miss = "no trial flight came near the destination" if flight is None else (
            f"the closest pass found has a periapsis radius of {flight.periapsis_radius / 1e3:.0f} km "
            f"(target {rp_target / 1e3:.0f} km, body radius {dest.radius_m / 1e3:.0f} km)")
        why = (f" The parking orbit's plane is tilted {math.degrees(plane_mismatch):.2f} deg to the destination's orbit, and a "
               "tangential departure cannot leave that plane: align the planes (create the orbit with 'match the plane of' the "
               "destination) or wait for the destination to cross the parking-orbit plane.") if plane_mismatch > math.radians(0.05) else ""
        return PlanResult("no_solution", (f"no departure time in the search window reaches the requested periapsis: {miss}.{why}",))

    # ---- insertion and the final flight on the full universe ----
    r_p, v_p = flight.state
    nodes = [{"role": "departure", "label": f"Departure burn to {name(dest.id)}", "epochS": t_dep, "mode": request.burn_mode, "referenceBodyId": origin.id,
              "progradeMPerS": dv_dep, "predictedState": flight.departure_state}]
    insertion = None
    if request.capture != "none":
        a_capture = 0.5 * (rp_target + ra_target)
        v_capture = orbits.vis_viva_speed(mu_dest, flight.periapsis_radius, a_capture)
        dv_ins = flight.speed - v_capture
        epoch, turn = flight.periapsis_time, (-dv_ins, 0.0, 0.0)
        if request.burn_mode == "finite":
            try:
                epoch, turn = _finite_capture(full, flyer, craft, origin.id, dest.id, t_dep, dv_dep, epoch, dv_ins, rp_target, ra_target, watch,
                                              check_budget) or (epoch, turn)
            except PlannerTimeout:
                return PlanResult("no_solution", (f"planning exceeded its {time_budget_s:g} s time budget during the insertion burn",))
        insertion = {"role": "insertion", "label": f"Orbit insertion at {name(dest.id)}", "epochS": epoch, "mode": request.burn_mode,
                     "referenceBodyId": dest.id, "progradeMPerS": turn[0], "normalMPerS": turn[1], "radialMPerS": turn[2], "predictedState": (r_p, v_p)}
        nodes.append(insertion)
    else:
        nodes.append({"role": "observation", "label": f"Closest approach to {name(dest.id)}", "epochS": flight.periapsis_time, "mode": "impulsive",
                      "referenceBodyId": dest.id, "progradeMPerS": 0.0, "predictedState": (r_p, v_p)})

    try:
        final = _final_flight(full, flyer, craft, craft_id, origin.id, dest.id, nodes, t0, tof, mu_dest, check_budget, watch)
    except PlannerTimeout:
        return PlanResult("no_solution", (f"planning exceeded its {time_budget_s:g} s time budget during the final flight",))

    dv_insertion = orbits.norm((insertion["progradeMPerS"], insertion["normalMPerS"], insertion["radialMPerS"])) if insertion else 0.0
    total_dv = dv_dep + dv_insertion
    propellant_needed = craft.total_propellant_kg - final["propellantLeftKg"]
    feasible = all(final["feasible"])
    reasons = []
    if not feasible:
        reasons.append("the propellant on board does not cover the planned burns: the plan can be flown, but the burns will fall short")
    if final["orbit"] is not None and not final["orbit"]["bound"]:
        reasons.append("the predicted orbit after insertion is not bound to the destination (finite-burn losses); "
                       "use more thrust or an impulsive insertion")
    if insertion is not None:
        reasons.extend(insertion_remarks(final["orbit"], rp_target, ra_target, dest.radius_m, final["windows"][-1], dv_insertion, dv_ins))
    inclination_at_dest = math.degrees(orbits.plane_angle(orbits.cross(r_p, v_p), h_dest))
    plan = {
        "model": {
            "method": "patched-conic estimate refined by N-body shooting on a copy of this universe (REBOUND IAS15)",
            "bodiesInFinalFlight": full.N - 1,
            "reducedModelForBracketing": reduced_model,
            "burnModel": request.burn_mode,
            "trialFlights": evaluations["screen"] + evaluations["full"],
            "rootIterations": iterations,
            "periapsisResidualM": abs(flight.periapsis_radius - rp_target),
            "planningWallTimeS": clock() - started,
        },
        "originBodyId": origin.id,
        "destinationBodyId": dest.id,
        "designedAtS": t0,
        "parkingOrbit": {"radiusM": r0, "eccentricity": parking.e, "periodS": period_park, "speedMPerS": v_circ,
                         "planeMismatchDeg": math.degrees(plane_mismatch)},
        "patchedConic": {
            "note": "two-body estimate (destination massless during the coast, impulsive tangential burns, coplanar circular orbits)",
            "departureDeltaVMPerS": dv_dep_impulsive,
            "transferTimeS": tof,
            "transferApoapsisRadiusM": apoapsis,
            "hohmannDepartureDeltaVMPerS": hohmann.dv1,
            "hohmannTransferTimeS": hohmann.transfer_time,
            "arrivalSpeedAtApoapsisMPerS": orbits.vis_viva_speed(mu, min(distance, 2.0 * a_transfer - r0), a_transfer),
            "destinationOrbitalSpeedMPerS": orbits.norm(v_d),
        },
        "departure": {"epochS": t_dep, "ignitionS": flight.departure_window[0], "cutoffS": flight.departure_window[1],
                      "deltaVMPerS": dv_dep, "deliveredDeltaVMPerS": flight.departure_delivered, "mode": request.burn_mode,
                      "referenceBodyId": origin.id, "propellantKg": craft.total_propellant_kg - flight.propellant_after_departure},
        "arrival": {"epochS": flight.periapsis_time, "transferTimeS": flight.periapsis_time - t_dep,
                    "periapsisRadiusM": flight.periapsis_radius, "periapsisAltitudeM": flight.periapsis_radius - dest.radius_m,
                    "periapsisSpeedMPerS": flight.speed, "direction": "prograde" if flight.signed > 0.0 else "retrograde",
                    "inclinationToDestinationOrbitDeg": inclination_at_dest,
                    "hyperbolicExcessSpeedMPerS": math.sqrt(max(flight.speed ** 2 - 2.0 * mu_dest / flight.periapsis_radius, 0.0)),
                    "sphereOfInfluenceM": soi},
        "insertion": None if insertion is None else {
            "epochS": insertion["epochS"], "deltaVMPerS": dv_insertion, "mode": request.burn_mode,
            "referenceBodyId": dest.id, "ignitionS": final["windows"][-1][0], "cutoffS": final["windows"][-1][1],
            "propellantKg": final["propellantUsedKg"][-1]},
        "targetOrbit": None if insertion is None else {"periapsisRadiusM": rp_target, "apoapsisRadiusM": ra_target,
                                                        "periapsisAltitudeM": request.periapsis_altitude_m,
                                                        "apoapsisAltitudeM": ra_target - dest.radius_m},
        "predictedOrbit": final["orbit"],
        "totals": {"deltaVMPerS": total_dv, "propellantRequiredKg": propellant_needed, "propellantAvailableKg": craft.total_propellant_kg,
                   "deltaVAvailableMPerS": flyer.drive.capacity(flyer.full),
                   "feasible": feasible},
        "trajectoryEndS": final["endS"],
        "warnings": reasons,
    }
    scheduled = tuple({**n, "predictedState": s} for n, s in zip(nodes, final["preStates"]))
    return PlanResult("ok", tuple(reasons), plan, tuple(final["trajectory"]), scheduled)


def account_for_stages(plan: dict, nodes, craft: Spacecraft, separate: bool, totals: bool = True) -> dict:
    """The plan of a vehicle in stages, with the propellant each burn really uses (a stage that is separated takes along what is left in it) and
    the stages that go in or after it. `separate`: the departure burn ends with a separation."""
    plan, drive, left, used, available = dict(plan), Drive.of(craft), craft.total_propellant_kg, 0.0, None
    for n in nodes:
        dv = orbits.norm((n["progradeMPerS"], n.get("normalMPerS", 0.0), n.get("radialMPerS", 0.0)))
        if dv == 0.0:
            continue
        burned = drive.window(dv, 0.0, False, left).propellant_kg if n["mode"] == "finite" else drive.impulse((dv, 0.0, 0.0), left).propellant_used_kg
        after = drive.after_burn(left, burned, separate and n["role"] == "departure")
        dropped = [{"name": name, "propellantLeftKg": 0.0} for name in drive.dropped(left, after)]
        if after < left - burned:
            dropped[-1]["propellantLeftKg"] = left - burned - after
        part = {"departure": "departure", "correction": None}.get(n["role"], "insertion")
        if part is not None:
            plan[part] = {**plan[part], "propellantKg": burned, "stagesDropped": dropped}
        available = min(dv, drive.capacity(left)) + drive.capacity(after) if available is None else available
        left, used = after, used + burned
    if totals:
        plan["totals"] = {**plan["totals"], "propellantRequiredKg": used, "deltaVAvailableMPerS": available}
    return plan


def _finite_capture(full, flyer: _Flyer, craft: Spacecraft, origin_id: str, dest_id: str, t_dep: float, dv_dep: float, t_p: float, dv: float,
                    periapsis: float, apoapsis: float, watch: Optional[_Watch], check) -> Optional[tuple]:
    """Fly the departure (a finite burn) and the coast on a copy, and tune the insertion there."""
    s = _copy(full, watch)
    propellant = flyer.burn(s, craft.total_propellant_kg, t_dep, "finite", origin_id, dv_dep)[0]
    longest = flyer.drive.window(1.3 * dv, t_p, True, propellant)
    before = longest.start_s - CAPTURE_LEAD * (longest.end_s - longest.start_s) - 10.0
    if before <= s.t:
        return None
    _integrate(s, before)
    return capture_burn(s, flyer, propellant, t_p, dv, periapsis, apoapsis, dest_id, watch, check)


def _final_flight(full, flyer: _Flyer, craft: Spacecraft, craft_id: str, origin_id: str, dest_id: str, nodes: list, t0: float, tof: float,
                  mu_dest: float, check_budget, watch: Optional[_Watch] = None) -> dict:
    """Fly the whole plan once on the full copy: the state just before every node, the predicted orbit after the last burn and the
    sampled planned trajectory (t, craft, origin, destination positions; inertial frame of the universe)."""
    s = _copy(full, watch)
    ci, oi, di = particle_index(s, craft_id), particle_index(s, origin_id), particle_index(s, dest_id)
    trajectory = []

    def sample() -> None:
        c, o, d = s.particles[ci], s.particles[oi], s.particles[di]
        trajectory.append((s.t, (c.x, c.y, c.z), (o.x, o.y, o.z), (d.x, d.y, d.z)))

    def coast(until: float, points: int) -> None:
        start = s.t
        for k in range(1, points + 1):
            check_budget()
            _integrate(s, start + (until - start) * k / points)
            sample()

    def transfer(until: float, points: int) -> None:
        """A coast between two bodies: evenly, and closer together where the path bends, near either of them."""
        even = (until - s.t) / points
        while s.t < until:
            check_budget()
            turning = min(orbits.norm(r) / max(orbits.norm(v), 1.0e-6) for r, v in (relative_state(s.particles[ci], s.particles[k]) for k in (oi, di)))
            step = min(even, TRAJECTORY_TURN * turning)
            _integrate(s, until if s.t + 1.5 * step >= until else s.t + step)
            sample()

    propellant = craft.total_propellant_kg
    pre_states, windows, used, feasible = [], [], [], []
    sample()
    for node in nodes:
        ref = node["referenceBodyId"]
        turn = (node["progradeMPerS"], node.get("normalMPerS", 0.0), node.get("radialMPerS", 0.0))
        dv = orbits.norm(turn)
        if dv == 0.0:  # observation
            lead_points = TRAJECTORY_POINTS_COAST
            transfer(node["epochS"], lead_points)
            pre_states.append(relative_state(s.particles[ci], s.particles[particle_index(s, ref)]))
            windows.append((node["epochS"], node["epochS"]))
            used.append(0.0)
            feasible.append(True)
            continue
        window = (flyer.drive.window(dv, node["epochS"], True, propellant) if node["mode"] == "finite"
                  else None)
        ignition = node["epochS"] if window is None else window.start_s
        if ignition > s.t:
            # the wait in the parking orbit is sampled per revolution
            span = ignition - s.t
            r, v = relative_state(s.particles[ci], s.particles[oi])
            try:
                period = orbits.orbital_period(s.G * s.particles[oi].m, orbits.state_to_elements(r, v, s.G * s.particles[oi].m).a)
            except orbits.OrbitError:
                period = span
            points = TRAJECTORY_POINTS_COAST if span > 3.0 * period else max(8, int(TRAJECTORY_POINTS_PER_REV * span / period))
            (coast if node["role"] == "departure" else transfer)(ignition, min(points, 600))
        before = propellant
        propellant, pre, win, delivered = flyer.burn(s, propellant, node["epochS"], node["mode"], ref, turn)
        pre_states.append(pre)
        windows.append(win)
        used.append(before - propellant)
        feasible.append(delivered >= dv * (1.0 - 1.0e-9))
        sample()
    orbit = None
    last = nodes[-1]
    if last["role"] == "insertion":
        r, v = relative_state(s.particles[ci], s.particles[di])
        try:
            el = orbits.state_to_elements(r, v, mu_dest)
            bound = el.e < 1.0
            period = orbits.orbital_period(mu_dest, el.a) if bound else None
        except orbits.OrbitError:
            el, bound, period = None, False, None
        r_min = r_max = orbits.norm(r)
        if bound and period is not None:
            start = s.t
            points = int(TRAJECTORY_POINTS_PER_REV * VERIFY_REVOLUTIONS)
            for k in range(1, points + 1):
                check_budget()
                _integrate(s, start + VERIFY_REVOLUTIONS * period * k / points)
                sample()
                rng = orbits.norm(relative_state(s.particles[ci], s.particles[di])[0])
                r_min, r_max = min(r_min, rng), max(r_max, rng)
        radius = s.particles[di].r
        orbit = {"bound": bound, "semiMajorAxisM": None if el is None else el.a, "eccentricity": None if el is None else el.e,
                 "periapsisRadiusM": None if el is None else el.periapsis, "apoapsisRadiusM": None if (el is None or not bound) else el.apoapsis,
                 "periodS": period, "minRadiusM": r_min, "maxRadiusM": r_max, "minAltitudeM": r_min - radius, "maxAltitudeM": r_max - radius,
                 "verifiedRevolutions": VERIFY_REVOLUTIONS if bound else 0.0,
                 "note": "osculating elements about the destination right after the insertion burn; min/max radius over the following "
                         "revolutions flown on the N-body copy"}
    else:
        transfer(s.t + 0.15 * tof, 40)
    return {"trajectory": trajectory, "preStates": pre_states, "windows": windows, "propellantUsedKg": used, "feasible": feasible,
            "propellantLeftKg": propellant, "orbit": orbit, "endS": s.t}
