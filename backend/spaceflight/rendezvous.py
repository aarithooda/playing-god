"""Rendezvous: two burns that bring a spacecraft to another one orbiting the same body and leave it there, at rest beside it.

The arrival point is a place on the TARGET'S OWN path: where the target was `distance / speed` seconds earlier (behind it) or will be as much later
(ahead of it), with the velocity it has there. Two spacecraft on one path keep their order, so the arrival is not a pass but a formation that holds
without further burns. The side is the one the spacecraft comes from: out of a lower orbit it is slower than the target when they meet and drifts
back towards it from ahead; out of a higher one it catches up from behind. On the other side it would first have to fly past.

    survey     when to leave and when to arrive: Lambert arcs, with as many complete revolutions as fit, between the N-body positions of both
               spacecraft. Leaving later (waiting for the phase) and flying longer (a phasing orbit) are both searched; the cheapest pair is refined.
    shooting   the first burn is corrected on a private copy of the universe until the flight, with every body's gravity and the engine's own burn
               code, meets the arrival point; the second burn matches the velocity. Finite burns are flown as finite burns, the second one inside
               the shooting, so that their length does not shift the arrival.
    check      the approach may not come close enough to touch, and the copy is flown on for a revolution to see that the formation holds.
               The mission is judged the same way: observed by the engine at the arrival, and again a revolution later.

Not modelled: attitude, relative navigation, plume effects, docking.
"""
import math
import time
from dataclasses import dataclass
from typing import NamedTuple, Optional

from backend.spaceflight import lambert, orbits, planner, windows
from backend.spaceflight.craft import Spacecraft
from backend.spaceflight.dynamics import build_hierarchy, burn_window, gravitators, particle_index, relative_state
from backend.spaceflight.interplanetary import Correction, NoSolution, _solve3, _totals
from backend.spaceflight.planner import _DESIGN, _Flyer, _Watch, PlannerTimeout, PlanResult, _copy, _integrate, _unsupported
from backend.spaceflight.propulsion import delta_v_capacity

LEAD_S = 60.0  # the first ignition is at least this far ahead
DEFAULT_REVOLUTIONS = 8.0  # of the target, when the request does not say how long it may take
MAX_REVOLUTIONS = 40.0
MAX_ECCENTRICITY = 0.9
SURVEY_SAMPLES = 80  # per revolution of the faster spacecraft
STEP = 1.0 / 20.0  # of a revolution: the survey's grid in departure and arrival
SHORT_FLIGHT = 1.15  # revolutions: up to here every departure is tried ("wait, then go"); longer flights leave in the first revolution ("phase on the way")
MIN_FLIGHT = 0.08
MIN_SINE = 0.02  # nearer to 0 or 180 degrees the plane of an arc turns with every metre; the cost there differs by less than one part in a thousand
CANDIDATES = 6
LOWEST = 1.0 / 3.0  # of the lower orbit's altitude: the way there stays above it (the simulation has no air, but a real flight would meet it)
SAFE_RADII = 5.0  # they stay this many times the two collision radii apart
KEEP_OUT = 0.5  # of the requested distance: no closer than this on the way in
BEHIND, AHEAD = "behind", "ahead"
TRAJECTORY_POINTS = 60  # per revolution
OBSERVE_AFTER_S = 1.0
MIN_CORRECTION_FLIGHT_S = 300.0


@dataclass(frozen=True)
class RendezvousRequest:
    target_id: str
    distance_m: float
    within_s: Optional[float] = None  # the arrival is at most this far ahead
    burn_mode: str = "impulsive"


class Candidate(NamedTuple):
    cost: float
    departure_s: float
    arrival_s: float
    revolutions: int
    first: float  # delta-v of the two burns
    second: float
    velocity: tuple  # after the first burn
    side: str  # of the target it comes from


class _Station:
    """The arrival point: the target's path, `lag` seconds late (for the survey; on which side of the target it is changes the cost very little)."""

    def __init__(self, ephemeris, target_id: str, distance: float):
        self.ephemeris, self.target_id, self.distance = ephemeris, target_id, distance

    def lag(self, t: float) -> float:
        return self.distance / orbits.norm(self.ephemeris.state(self.target_id, t)[1])

    def state(self, t: float) -> tuple:
        return self.ephemeris.state(self.target_id, t - self.lag(t))


def _lowest(r1: tuple, v1: tuple, r2: tuple, v2: tuple, mu: float, revolutions: int) -> tuple[float, float]:
    """(least distance from the centre on the arc, apoapsis of its orbit)."""
    n1 = orbits.norm(r1)
    h = orbits.norm(orbits.cross(r1, v1))
    a = 1.0 / (2.0 / n1 - orbits.dot(v1, v1) / mu)
    e = math.sqrt(max(0.0, 1.0 - h * h / (mu * a)))
    periapsis, apoapsis = a * (1.0 - e), a * (1.0 + e) if e < 1.0 else math.inf
    if revolutions == 0:
        nu1, nu2 = ((math.atan2(orbits.dot(r, v) * h / mu, h * h / mu - orbits.norm(r))) % orbits.TWO_PI for r, v in ((r1, v1), (r2, v2)))
        if nu2 >= nu1:  # it does not go through the periapsis on the way
            return min(n1, orbits.norm(r2)), apoapsis
    return periapsis, apoapsis


class _Survey:
    def __init__(self, ephemeris, station: _Station, chaser_id: str, mu: float, period: float, first: float, last: float, floor: float, ceiling: float, check):
        self.ephemeris, self.station, self.chaser_id, self.mu, self.period = ephemeris, station, chaser_id, mu, period
        self.first, self.last, self.floor, self.ceiling, self.check = first, last, floor, ceiling, check

    def best(self, t1: float, t2: float) -> Optional[Candidate]:
        """The cheapest arc that leaves at `t1` and arrives at `t2`."""
        return self.arc(self.ephemeris.state(self.chaser_id, t1), self.station.state(t2), t1, t2)

    def arc(self, start: tuple, end: tuple, t1: float, t2: float) -> Optional[Candidate]:
        (r1, u1), (r2, u2) = start, end
        normal, span = orbits.cross(r1, u1), orbits.cross(r1, r2)
        sine = orbits.norm(span) / (orbits.norm(r1) * orbits.norm(r2))
        if sine < MIN_SINE:
            return None
        angle = math.atan2(math.copysign(sine, orbits.dot(span, normal)), orbits.dot(r1, r2) / (orbits.norm(r1) * orbits.norm(r2))) % orbits.TWO_PI
        # An arc whose own period is near the present ones is the cheap one: only the two numbers of revolutions around that are tried.
        natural = max(0, math.floor((t2 - t1) / self.period - angle / orbits.TWO_PI))
        try:
            arcs = lambert.solve_all(r1, r2, t2 - t1, self.mu, normal, natural + 1, natural)
        except (lambert.LambertError, ArithmeticError, ValueError):
            return None
        best = None
        for v1, v2, n in arcs:
            one, two = orbits.norm(orbits.sub(v1, u1)), orbits.norm(orbits.sub(u2, v2))
            if best is not None and one + two >= best.cost:
                continue
            low, high = _lowest(r1, v1, r2, v2, self.mu, n)
            if low > self.floor and high < self.ceiling:
                best = Candidate(one + two, t1, t2, n, one, two, v1, AHEAD if orbits.dot(orbits.sub(v2, u2), u2) < 0.0 else BEHIND)
        return best

    def candidates(self) -> list:
        """Local optima of the total cost, cheapest first."""
        step, found = STEP * self.period, []
        departures = int((self.last - self.first) / step) + 1
        for i in range(departures):
            self.check()
            t1 = self.first + i * step
            flight = MIN_FLIGHT * self.period
            longest = self.last - t1 if i * STEP < 1.0 else min(self.last - t1, SHORT_FLIGHT * self.period)
            while flight <= longest:
                c = self.best(t1, t1 + flight)
                if c is not None:
                    found.append(c)
                flight += step
        found.sort(key=lambda c: c.cost)
        starts: list = []
        for c in found:
            if all(abs(c.departure_s - s.departure_s) > 3.0 * step or abs(c.arrival_s - s.arrival_s) > 3.0 * step for s in starts):
                starts.append(c)
                if len(starts) == CANDIDATES:
                    break
        optima: list = []
        for c in sorted((self.refine(c, step) for c in starts), key=lambda c: c.cost):
            if all(abs(c.departure_s - o.departure_s) > 0.1 * step or abs(c.arrival_s - o.arrival_s) > 0.1 * step for o in optima):
                optima.append(c)
        return optima

    def refine(self, best: Candidate, step: float) -> Candidate:
        """Pattern search on the two times."""
        d1 = d2 = 0.5 * step
        while d1 > 1.0e-5 * self.period:
            self.check()
            improved = False
            for a, b in ((d1, 0.0), (-d1, 0.0), (0.0, d2), (0.0, -d2), (d1, d2), (-d1, -d2), (d1, -d2), (-d1, d2)):
                t1, t2 = max(best.departure_s + a, self.first), min(best.arrival_s + b, self.last)
                if t2 - t1 < 0.5 * MIN_FLIGHT * self.period:
                    continue
                c = self.best(t1, t2)
                if c is not None and c.cost < best.cost:
                    best, improved = c, True
            if not improved:
                d1, d2 = 0.5 * d1, 0.5 * d2
        return best


# ---------- the flight ----------
class _Arrival(NamedTuple):
    miss: tuple  # position relative to the arrival point when the second burn is over
    sim: object
    propellant: float
    states: tuple  # before each burn, relative to the reference body
    windows: tuple
    delivered: tuple
    second: tuple  # components of the second burn
    used: tuple


class _Pilot:
    """Flies the two burns on copies of `model` and finds the first one."""

    def __init__(self, model, craft_id: str, craft: Spacecraft, request: RendezvousRequest, reference, side: str, watch, check):
        self.side = side
        self.model, self.craft_id, self.craft, self.request, self.reference = model, craft_id, craft, request, reference
        self.watch, self.check, self.flyer, self.flights = watch, check, _Flyer(craft_id, craft), 0
        self.mu = model.G * (reference.mass_kg + craft.mass_kg)
        self.first_mode = self.second_mode = request.burn_mode

    def relative(self, sim, body_id: Optional[str] = None) -> tuple:
        return relative_state(sim.particles[particle_index(sim, body_id or self.craft_id)], sim.particles[particle_index(sim, self.reference.id)])

    def aim_at(self, arrival_s: float) -> None:
        """Fly the target alone to the arrival: the point to meet, and its motion for the seconds a finite burn lasts beyond."""
        s = _copy(self.model, self.watch)
        _integrate(s, arrival_s)
        lag = self.request.distance_m / orbits.norm(self.relative(s, self.request.target_id)[1]) * (1.0 if self.side == BEHIND else -1.0)
        s = _copy(self.model, self.watch)
        _integrate(s, arrival_s - lag)
        self.arrival_s, self.aim = arrival_s, self.relative(s, self.request.target_id)
        self.mu_target = s.G * (self.reference.mass_kg + s.particles[particle_index(s, self.request.target_id)].m)

    def point(self, t: float) -> tuple:
        return self.aim if t == self.arrival_s else orbits.propagate_kepler(*self.aim, self.mu_target, t - self.arrival_s)

    def fly(self, node_s: float, burn: tuple) -> _Arrival:
        self.check()
        self.flights += 1
        s = _copy(self.model, self.watch)
        left, before, window, delivered = self.flyer.burn(s, self.craft.propellant_kg, node_s, self.first_mode, self.reference.id, burn)
        if self.second_mode == "impulsive":
            _integrate(s, self.arrival_s)
            r, v = self.relative(s)
            second = self.components(r, v, orbits.sub(self.aim[1], v))
            end = self.flyer.burn(s, left, self.arrival_s, "impulsive", self.reference.id, second)
        else:
            s, second, end = self.brake(s, left)
        done, pre, last, got = end
        t = s.t
        return _Arrival(orbits.sub(self.relative(s)[0], self.point(t)[0]), s, done, (before, pre), (window, last), (delivered, got), second,
                        (self.craft.propellant_kg - left, left - done))

    def brake(self, coasting, propellant: float) -> tuple:
        """The finite second burn that ends with the target's velocity (a fixed-point iteration: the burn turns only a little while it lasts)."""
        probe = _copy(coasting, self.watch)
        _integrate(probe, self.arrival_s)
        r, v = self.relative(probe)
        second = self.components(r, v, orbits.sub(self.aim[1], v))
        for _ in range(25):
            s = _copy(coasting, self.watch)
            window = burn_window(orbits.norm(second), self.arrival_s, True, self.craft.dry_mass_kg + propellant, propellant, self.craft.thrust_n, self.craft.isp_s)
            if window.start_s < coasting.t:
                raise NoSolution("the thrust is too low: the arrival burn would have to begin before the departure burn is over")
            end = self.flyer.burn(s, propellant, self.arrival_s, "finite", self.reference.id, second)
            r, v = self.relative(s)
            off = orbits.sub(self.point(s.t)[1], v)
            if orbits.norm(off) < 1.0e-6 or end[3] < orbits.norm(second) * (1.0 - 1.0e-9):
                break
            second = tuple(a + b for a, b in zip(second, self.components(r, v, off)))
        return s, second, end

    @staticmethod
    def components(r: tuple, v: tuple, dv: tuple) -> tuple:
        return tuple(orbits.dot(dv, axis) for axis in orbits.vnb_axes(r, v))

    def solve(self, node_s: float, burn: tuple, tolerance: float) -> tuple[tuple, _Arrival]:
        """Newton's method on the three components of the first burn; the Jacobian is updated with every flight (Broyden)."""
        flight = self.fly(node_s, burn)
        h = min(0.1, max(1.0e-4, 300.0 / (3.0 * (self.arrival_s - node_s))))
        jacobian = None
        for _ in range(12):
            size = orbits.norm(flight.miss)
            if size <= tolerance:
                break
            if jacobian is None:
                columns = [orbits.scale(orbits.sub(self.fly(node_s, tuple(c + (h if k == i else 0.0) for k, c in enumerate(burn))).miss, flight.miss), 1.0 / h)
                           for i in range(3)]
                jacobian = [tuple(c[i] for c in columns) for i in range(3)]
                fresh = True
            step = orbits.scale(_solve3(jacobian, flight.miss), -1.0)
            trial = tuple(a + b for a, b in zip(burn, step))
            after = self.fly(node_s, trial)
            if not orbits.norm(after.miss) < 0.7 * size:
                if fresh and not orbits.norm(after.miss) < size:
                    break
                if not fresh:
                    jacobian = None  # the updated one has worn out: measure it again here
                    if not orbits.norm(after.miss) < size:
                        continue
            if jacobian is not None:
                change, square = orbits.sub(after.miss, flight.miss), orbits.dot(step, step)
                predicted = tuple(orbits.dot(row, step) for row in jacobian)
                jacobian = [tuple(x + (c - p) * s / square for x, s in zip(row, step)) for row, c, p in zip(jacobian, change, predicted)]
                fresh = False
            burn, flight = trial, after
        return burn, flight

    def final(self, node_s: float, burn: tuple, second: tuple, sample) -> dict:
        """The plan flown once more, sampled: the path, how close the two come before the arrival, and how the formation holds afterwards."""
        s, period = _copy(self.model, self.watch), self.period
        nearest = math.inf

        def coast(until: float) -> None:
            nonlocal nearest
            start, pieces = s.t, max(2, math.ceil((until - s.t) / period * TRAJECTORY_POINTS))
            a = self.gap(s)
            for k in range(1, pieces + 1):
                self.check()
                t0 = s.t
                _integrate(s, start + (until - start) * k / pieces)
                sample(s)
                b = self.gap(s)
                nearest = min(nearest, _closest(a, b, s.t - t0))
                a = b

        left, _, window, _ = self.flyer.burn(s, self.craft.propellant_kg, node_s, self.first_mode, self.reference.id, burn)
        sample(s)
        out = self.relative(s)
        half = 0.0
        if self.second_mode == "finite":
            w = burn_window(orbits.norm(second), self.arrival_s, True, self.craft.dry_mass_kg + left, left, self.craft.thrust_n, self.craft.isp_s)
            half = self.arrival_s - w.start_s
        coast(self.arrival_s - half)
        lowest = _lowest(*out, *self.relative(s), self.mu, int(self.arrival_s - node_s > period))[0]
        left, _, last, _ = self.flyer.burn(s, left, self.arrival_s, self.second_mode, self.reference.id, second)
        _integrate(s, last[1] + OBSERVE_AFTER_S)
        sample(s)
        observed = self.gap(s)
        held, seen_at = [orbits.norm(observed[0])], s.t
        orbit = orbits.state_to_elements(*self.relative(s), self.mu)
        for k in range(1, TRAJECTORY_POINTS + 1):
            self.check()
            _integrate(s, seen_at + period * k / TRAJECTORY_POINTS)
            sample(s)
            held.append(orbits.norm(self.gap(s)[0]))
        nearest = min(nearest, held[0])
        safe = _safe_distance(s, self.craft_id, self.request.target_id)
        if nearest < max(KEEP_OUT * self.request.distance_m, safe) or min(held) < safe:
            raise NoSolution(f"the approach comes within {min(nearest, *held):.0f} m of the target: ask for a larger distance or more time")
        return {"observed": observed, "observedAtS": seen_at, "later": self.gap(s), "endS": s.t, "closest": nearest, "held": (min(held), max(held)),
                "orbit": orbit, "lowest": lowest}

    def gap(self, sim) -> tuple:
        """The spacecraft relative to its target."""
        return relative_state(sim.particles[particle_index(sim, self.craft_id)], sim.particles[particle_index(sim, self.request.target_id)])


def _closest(a: tuple, b: tuple, dt: float) -> float:
    """Least distance between two samples of a relative motion (a cubic between them, looked at in eight places)."""
    (r0, v0), (r1, v1), least = a, b, math.inf
    for k in range(9):
        s = k / 8.0
        s2, s3 = s * s, s * s * s
        w = 2 * s3 - 3 * s2 + 1, (s3 - 2 * s2 + s) * dt, -2 * s3 + 3 * s2, (s3 - s2) * dt
        least = min(least, math.sqrt(sum((w[0] * p + w[1] * u + w[2] * q + w[3] * x) ** 2 for p, u, q, x in zip(r0, v0, r1, v1))))
    return least


# ---------- the plan ----------
def _nodes(pilot: _Pilot, node_s: float, burn: tuple, flight: _Arrival, final: dict, role: str, name) -> tuple:
    target, reference = pilot.request.target_id, pilot.reference.id

    def node(what: str, label: str, epoch: float, mode: str, about: str, components: tuple, state: tuple) -> dict:
        return {"role": what, "label": label[:64], "epochS": epoch, "mode": mode, "referenceBodyId": about, "progradeMPerS": components[0],
                "normalMPerS": components[1], "radialMPerS": components[2], "predictedState": state}

    first = "Course correction" if role == "correction" else f"Departure burn to {name(target)}"
    return (node(role, first, node_s, pilot.first_mode, reference, burn, flight.states[0]),
            node("arrival", f"Arrival burn at {name(target)}", pilot.arrival_s, pilot.second_mode, reference, flight.second, flight.states[1]),
            node("observation", f"Beside {name(target)}", final["observedAtS"], "impulsive", target, (0.0, 0.0, 0.0), final["observed"]),
            node("observation", f"Beside {name(target)}, one revolution later", final["endS"], "impulsive", target, (0.0, 0.0, 0.0), final["later"]))


def _arrival_parts(pilot: _Pilot, node_s: float, flight: _Arrival, final: dict, departure_s: float) -> dict:
    """The parts of a plan that a correction changes, too."""
    radius, el = pilot.reference.radius_m, final["orbit"]
    return {
        "arrival": {"epochS": pilot.arrival_s, "transferTimeS": pilot.arrival_s - departure_s},
        "insertion": {"epochS": pilot.arrival_s, "deltaVMPerS": orbits.norm(flight.second), "mode": pilot.second_mode, "referenceBodyId": pilot.reference.id,
                      "ignitionS": flight.windows[1][0], "cutoffS": flight.windows[1][1], "propellantKg": flight.used[1]},
        "rendezvous": {"distanceM": orbits.norm(final["observed"][0]), "side": pilot.side, "lowestAltitudeM": final["lowest"] - radius,
                       "closingSpeedMPerS": -orbits.dot(*final["observed"]) / orbits.norm(final["observed"][0]),
                       "closestApproachM": final["closest"], "holdMinM": final["held"][0], "holdMaxM": final["held"][1]},
        "predictedOrbit": {"bound": el.e < 1.0, "semiMajorAxisM": el.a, "eccentricity": el.e, "periapsisRadiusM": el.periapsis, "apoapsisRadiusM": el.apoapsis,
                           "periodS": orbits.orbital_period(pilot.mu, el.a), "minAltitudeM": el.periapsis - radius, "maxAltitudeM": el.apoapsis - radius},
        "trajectoryEndS": final["endS"]}


def _sampler(trajectory: list, ids: tuple):
    def sample(s) -> None:
        trajectory.append((s.t, *((b.x, b.y, b.z) for b in (s.particles[particle_index(s, i)] for i in ids))))
    return sample


def _safe_distance(sim, craft_id: str, target_id: str) -> float:
    return SAFE_RADII * (sim.particles[particle_index(sim, craft_id)].r + sim.particles[particle_index(sim, target_id)].r)


def design(sim, craft_id: str, craft: Spacecraft, craft_ids: set, request: RendezvousRequest, *, pending_nodes: int = 0, target_pending: int = 0,
           time_budget_s: float = planner.DEFAULT_TIME_BUDGET_S, clock=time.monotonic, names: Optional[dict] = None) -> PlanResult:
    """The cheapest two-burn rendezvous that arrives in time. Same contract as `planner.design_transfer`; `sim` is a private copy that holds the target."""
    names = names or {}

    def name(i: str) -> str:
        return names.get(i, i)

    try:
        return _design(sim, craft_id, craft, craft_ids, request, pending_nodes, target_pending, time_budget_s, clock, name)
    except (PlannerTimeout, windows.WindowTimeout):
        return PlanResult("no_solution", (f"planning exceeded its {time_budget_s:g} s time budget: allow less time for the rendezvous",))
    except (NoSolution, orbits.OrbitError) as exc:
        return PlanResult("no_solution", (str(exc),))
    finally:
        _DESIGN.watch = None


def _design(sim, craft_id: str, craft: Spacecraft, craft_ids: set, request: RendezvousRequest, pending_nodes: int, target_pending: int, time_budget_s: float,
            clock, name) -> PlanResult:
    started, target_id = clock(), request.target_id
    if pending_nodes:
        return _unsupported("the spacecraft has pending manoeuvre nodes: remove them (or let them execute) before designing a rendezvous")
    if target_pending:
        return _unsupported(f"{name(target_id)} has burns ahead of it, so where it will be is not known yet: let them happen (or remove them) first")
    if not craft.has_engine or craft.propellant_kg <= 0.0:
        return _unsupported("the spacecraft has no usable propulsion (specific impulse and propellant are needed)")
    if request.burn_mode == "finite" and not craft.thrust_n > 0.0:
        return _unsupported("finite burns need a thrust above zero")
    hierarchy = build_hierarchy(gravitators(sim, craft_ids))
    p, q = (sim.particles[particle_index(sim, i)] for i in (craft_id, target_id))
    reference, other = (hierarchy.reference_for((x.x, x.y, x.z)) for x in (p, q))
    if reference is None or other is None:
        return _unsupported("both spacecraft must orbit a body")
    if other.id != reference.id:
        return _unsupported(f"{name(craft_id)} orbits {name(reference.id)}, but {name(target_id)} orbits {name(other.id)}: bring them to the same body first")
    centre = sim.particles[particle_index(sim, reference.id)]
    ceiling = 0.5 * hierarchy.soi[reference.id]
    elements = []
    for i, x in ((craft_id, p), (target_id, q)):
        el = orbits.state_to_elements(*relative_state(x, centre), sim.G * (reference.mass_kg + x.m))
        if not (el.e < MAX_ECCENTRICITY and el.periapsis > reference.radius_m + x.r and el.apoapsis < ceiling):
            return _unsupported(f"{name(i)} must be on a closed orbit about {name(reference.id)} that clears its surface and stays well inside its sphere of influence")
        elements.append(el)
    safe = _safe_distance(sim, craft_id, target_id)
    if request.distance_m < safe:
        return _unsupported(f"{request.distance_m:.0f} m is too close for spacecraft of this size: ask for at least {math.ceil(safe)} m")
    mu, t0 = sim.G * (reference.mass_kg + p.m), sim.t
    own, period = (orbits.orbital_period(sim.G * (reference.mass_kg + x.m), el.a) for x, el in zip((p, q), elements))
    within = request.within_s if request.within_s is not None else DEFAULT_REVOLUTIONS * period
    if within > MAX_REVOLUTIONS * min(own, period):
        return _unsupported(f"that is more than {MAX_REVOLUTIONS:g} revolutions: allow at most {MAX_REVOLUTIONS * min(own, period) / 3600.0:.1f} hours")
    watch = _DESIGN.watch = _Watch(clock, started, time_budget_s)

    def check() -> None:
        if watch.expired or clock() - started > time_budget_s:
            raise PlannerTimeout()

    # ---- 1. the survey ----
    burn_room = 0.0
    if request.burn_mode == "finite":  # half the longest possible burn before the node
        burn_room = 0.0 if craft.thrust_n <= 0.0 else 0.5 * min(0.1 * period, burn_window(delta_v_capacity(craft.dry_mass_kg, craft.propellant_kg, craft.isp_s), 0.0, False,
                                                                                         craft.mass_kg, craft.propellant_kg, craft.thrust_n, craft.isp_s).end_s)
    first, last = t0 + LEAD_S + burn_room, t0 + within
    lowest = LOWEST * (min(el.periapsis for el in elements) - reference.radius_m)
    late = NoSolution(f"there is too little time: no arc reaches it without going below {lowest / 1e3:.0f} km over {name(reference.id)}. "
                      f"Allow more time (one revolution takes {period / 60.0:.0f} min)")
    if last - first < MIN_FLIGHT * period:
        raise late
    samples = math.ceil(within / min(own, period) * SURVEY_SAMPLES)
    ephemeris = windows.Ephemeris(_copy(sim, watch), reference.id, (craft_id, target_id), last, max(samples, 32), check)
    survey = _Survey(ephemeris, _Station(ephemeris, target_id, request.distance_m), craft_id, mu, 0.5 * (own + period), first, last,
                     reference.radius_m + max(lowest, p.r), ceiling, check)
    found = survey.candidates()
    if not found:
        raise late
    capacity = delta_v_capacity(craft.dry_mass_kg, craft.propellant_kg, craft.isp_s)
    if found[0].cost > capacity:
        raise NoSolution(f"the cheapest rendezvous within {within / 3600.0:.1f} hours needs {found[0].cost:.0f} m/s and the spacecraft can deliver {capacity:.0f} m/s: "
                         "allow more time, or carry more propellant")

    # ---- 2. shooting: the cheapest candidate that can be flown safely ----
    trouble = best = None
    for c, side in ((c, side) for c in found for side in ((c.side, BEHIND if c.side == AHEAD else AHEAD))):
        if c.cost > capacity:
            break
        parked = _copy(sim, watch)
        _integrate(parked, max(t0, c.departure_s - burn_room - 1.0))
        pilot = _Pilot(parked, craft_id, craft, request, reference, side, watch, check)
        pilot.period = period
        pilot.aim_at(c.arrival_s)
        at_node = _copy(parked, watch)
        _integrate(at_node, c.departure_s)
        r, v = pilot.relative(at_node)
        arc = survey.arc((r, v), pilot.aim, c.departure_s, c.arrival_s) or c
        try:
            burn, flight = pilot.solve(c.departure_s, pilot.components(r, v, orbits.sub(arc.velocity, v)), _tolerance(sim, reference))
            if orbits.norm(flight.miss) > 0.02 * request.distance_m:
                raise NoSolution(f"the shooting did not converge ({orbits.norm(flight.miss):.0f} m from the arrival point)")
            trajectory: list = []
            sample = _sampler(trajectory, (craft_id, reference.id, target_id))
            _approach(sim, watch, c.departure_s, period, sample)
            final = pilot.final(c.departure_s, burn, flight.second, sample)
        except NoSolution as exc:
            trouble = trouble or exc
            continue
        best = c
        break
    if best is None:
        raise trouble or late

    # ---- 3. the answer ----
    dv, two = orbits.norm(burn), orbits.norm(flight.second)
    feasible = all(got >= wanted * (1.0 - 1.0e-9) for got, wanted in zip(flight.delivered, (dv, two)))
    reasons = () if feasible else ("the propellant on board does not cover the planned burns: the plan can be flown, but the burns will fall short",)
    h1, h2 = (orbits.cross(*relative_state(x, centre)) for x in (p, q))
    parts = _arrival_parts(pilot, best.departure_s, flight, final, best.departure_s)
    plan = {
        "kind": "rendezvous",
        "model": {"method": "Lambert survey of both times refined by three-dimensional N-body shooting on a copy of this universe (REBOUND IAS15)",
                  "bodiesInFinalFlight": sim.N - 1, "reducedModelForBracketing": False, "burnModel": request.burn_mode, "trialFlights": pilot.flights,
                  "rootIterations": pilot.flights // 4, "aimPointMissM": orbits.norm(flight.miss), "planningWallTimeS": clock() - started},
        "originBodyId": reference.id, "destinationBodyId": target_id, "designedAtS": t0,
        "parkingOrbit": {"radiusM": elements[0].a, "eccentricity": elements[0].e, "periodS": own, "speedMPerS": orbits.circular_speed(mu, elements[0].a),
                         "planeMismatchDeg": math.degrees(orbits.plane_angle(h1, h2))},
        "patchedConic": {"note": "two-body estimate (one Lambert arc about the reference body, impulsive burns)", "departureDeltaVMPerS": best.first,
                         "insertionDeltaVMPerS": best.second, "transferTimeS": best.arrival_s - best.departure_s,
                         "hohmannTransferTimeS": 0.5 * orbits.orbital_period(mu, 0.5 * (elements[0].a + elements[1].a))},
        "departure": {"epochS": best.departure_s, "ignitionS": flight.windows[0][0], "cutoffS": flight.windows[0][1], "deltaVMPerS": dv,
                      "deliveredDeltaVMPerS": flight.delivered[0], "mode": request.burn_mode, "referenceBodyId": reference.id, "propellantKg": flight.used[0]},
        **parts,
        "totals": _totals(craft, dv + two, flight.propellant, feasible), "warnings": reasons}
    plan["rendezvous"] = {**parts["rendezvous"], "revolutions": best.revolutions, "waitS": best.departure_s - t0, "latestArrivalS": last}
    return PlanResult("ok", reasons, plan, tuple(trajectory), _nodes(pilot, best.departure_s, burn, flight, final, "departure", name))


def _tolerance(sim, reference) -> float:
    """How closely the arrival point is met. An offset x along the radius grows into a drift of 6 pi x (19 x) every revolution, so this is a centimetre;
    but far from the origin of the universe a position is not known better than its last few binary digits."""
    p = sim.particles[particle_index(sim, reference.id)]
    return max(0.01, 2.0e-14 * orbits.norm((p.x, p.y, p.z)))


def _approach(sim, watch, departure_s: float, period: float, sample) -> None:
    """The last revolution before the departure, sampled (earlier ones repeat it)."""
    s = _copy(sim, watch)
    start = max(sim.t, departure_s - period)
    _integrate(s, start)
    sample(s)
    pieces = max(1, math.ceil((departure_s - 1.0 - start) / period * TRAJECTORY_POINTS))
    for k in range(1, pieces + 1):
        _integrate(s, start + max(0.0, departure_s - 1.0 - start) * k / pieces)
        sample(s)


def correct(sim, craft_id: str, craft: Spacecraft, craft_ids: set, plan: dict, objective: dict, *, lead_s: float = LEAD_S,
            time_budget_s: float = planner.DEFAULT_TIME_BUDGET_S, clock=time.monotonic, names: Optional[dict] = None) -> Correction:
    """The burn, shortly after the present, that still meets the target at the planned time: the same shooting from the ACTUAL state, towards where the
    target is REALLY going. Raises NoSolution / PlannerTimeout."""
    started, target_id, names = clock(), plan["destinationBodyId"], names or {}
    if target_id not in craft_ids:
        raise NoSolution("the target spacecraft no longer exists")
    if not craft.has_engine or craft.propellant_kg <= 0.0:
        raise NoSolution("there is no propellant left for a correction")
    hierarchy = build_hierarchy(gravitators(sim, craft_ids))
    reference = hierarchy.by_id(plan["originBodyId"])
    if reference is None:
        raise NoSolution("the body they orbit no longer exists")
    arrival, node = plan["arrival"]["epochS"], sim.t + lead_s
    if sim.t >= arrival:
        raise NoSolution("the arrival is already behind it")
    if arrival - node < MIN_CORRECTION_FLIGHT_S:
        raise NoSolution("the arrival is too close for a correction")
    watch = _DESIGN.watch = _Watch(clock, started, time_budget_s)

    def check() -> None:
        if watch.expired or clock() - started > time_budget_s:
            raise PlannerTimeout()

    try:
        request = RendezvousRequest(target_id, objective["distanceM"], burn_mode=plan["insertion"]["mode"])
        pilot = _Pilot(_copy(sim, watch), craft_id, craft, request, reference, plan["rendezvous"]["side"], watch, check)
        q = sim.particles[particle_index(sim, target_id)]
        el = orbits.state_to_elements(*relative_state(q, sim.particles[particle_index(sim, reference.id)]), sim.G * (reference.mass_kg + q.m))
        pilot.period, pilot.first_mode = orbits.orbital_period(sim.G * (reference.mass_kg + q.m), el.a), "impulsive"
        pilot.aim_at(arrival)
        coasting = _copy(sim, watch)
        _integrate(coasting, node)
        r, v = pilot.relative(coasting)
        _integrate(coasting, arrival)
        miss = orbits.norm(orbits.sub(pilot.relative(coasting)[0], pilot.aim[0]))
        guess = (0.0, 0.0, 0.0)
        if miss > 10.0 * request.distance_m:  # far off: start from the two-body answer
            arc = _Survey(None, None, craft_id, pilot.mu, pilot.period, node, arrival, reference.radius_m, math.inf, check).arc((r, v), pilot.aim, node, arrival)
            if arc is not None:
                guess = pilot.components(r, v, orbits.sub(arc.velocity, v))
        burn, flight = pilot.solve(node, guess, _tolerance(sim, reference))
        if orbits.norm(flight.miss) > 0.02 * request.distance_m:
            raise NoSolution(f"the correction did not converge ({orbits.norm(flight.miss):.0f} m from the arrival point)")
        trajectory: list = []
        final = pilot.final(node, burn, flight.second, _sampler(trajectory, (craft_id, reference.id, target_id)))
        parts = _arrival_parts(pilot, node, flight, final, plan["departure"]["epochS"])
        dv = orbits.norm(burn)
        after = {**parts, "rendezvous": {**plan["rendezvous"], **parts["rendezvous"]},
                 "corrections": [*plan.get("corrections", []), {"epochS": node, "deltaVMPerS": dv, "missDistanceM": miss, "propellantKg": flight.used[0]}]}
        return Correction(dv, miss, node, flight.used[0], _nodes(pilot, node, burn, flight, final, "correction", lambda i: names.get(i, i)), after,
                          tuple(trajectory), needed=miss > 0.1 * objective["toleranceM"])
    finally:
        _DESIGN.watch = None
