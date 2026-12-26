"""The way back from a satellite to the body it orbits: from the Moon to Earth, from Io to Jupiter (or from a planet down towards its star).

Method (what is computed, and with which model)
1. SURVEY (two-body): the spacecraft leaves the satellite with an excess velocity that, added to the satellite's own, puts it on an ellipse whose
   periapsis about the planet is the one asked for. For departures over one revolution of the satellite and several flight times, the burn out of
   the present parking orbit has a closed form (Battin). The satellite goes round while the plane of the parking orbit keeps its direction, so
   the way back lies in that plane twice per revolution, whatever its inclination: waiting saves the plane change. The earliest departure that
   costs next to nothing more than the cheapest one is taken.
2. N-BODY SHOOTING: as between planets (interplanetary.py), but the arrival is a fall on an ellipse, not a hyperbola. The three targets are the
   angular momentum about the planet (two components: periapsis distance and plane) and the time of the periapsis.
3. ARRIVAL: a burn at the periapsis into the requested orbit, or none. The final flight, the prediction and the plan are interplanetary.py's.
"""
import math
from typing import Optional

from backend.spaceflight import orbits, planner
from backend.spaceflight.craft import Spacecraft
from backend.spaceflight.dynamics import build_hierarchy, gravitators, particle_index, relative_state
from backend.spaceflight.interplanetary import (LEAD_S, Homing, NoSolution, Target, _arrive, _departure_burn, _leave, _reduced_model, _shoot, _warnings,
                                                affordable, describe, escape_burn, parking_orbit, wait_in_orbit)
from backend.spaceflight.planner import _DESIGN, PlannerTimeout, PlanResult, TransferRequest, _copy, _Flyer, _unsupported, _Watch

DEPARTURES = 96  # over one revolution of the satellite
FLIGHTS = (0.6, 0.7, 0.8, 0.88, 0.94, 0.98, 1.0, 1.03, 1.08)  # in units of the half ellipse between the two distances
LONGEST_FLIGHT = 1.15  # same unit
ORBIT_SAMPLES = 72  # points of the parking orbit at which the departure burn is evaluated in the survey
WAIT_WORTH = (5.0, 0.005)  # a departure this much [m/s, fraction] dearer than the cheapest is taken when it is earlier
MAX_PERIAPSIS_FRACTION = 0.5  # of the satellite's distance
FAR_TOLERANCE_M = 1.0e5


def way_down(r: tuple, pole: tuple, mu: float, periapsis: float, flight: float) -> Optional[tuple]:
    """The velocity at `r` of the path that turns about `pole` and passes its periapsis, at this distance from the centre, after `flight` seconds.
    A faster flight falls more steeply from the start; one longer than the half ellipse climbs first. None: no such path."""
    rn = orbits.norm(r)

    def state(radial: float) -> tuple:
        # energy and angular momentum are the same here and at the periapsis
        h2 = 2.0 * periapsis ** 2 * (mu * (1.0 / periapsis - 1.0 / rn) + 0.5 * radial ** 2) / (1.0 - (periapsis / rn) ** 2)
        return radial, math.sqrt(h2) / rn

    def time_down(radial: float) -> float:
        el = orbits.state_to_elements((rn, 0.0, 0.0), (*state(radial), 0.0), mu)
        if el.e < 1.0:
            return orbits.orbital_period(mu, el.a) - orbits.time_since_periapsis(el, mu)
        return -orbits.time_since_periapsis(el, mu) if radial < 0.0 else math.inf

    lo, hi = -rn / flight, math.sqrt(2.0 * mu / rn)  # gravity only speeds the fall up; from escape speed outwards nothing comes back
    if time_down(lo) > flight:
        return None
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if time_down(mid) < flight:
            lo = mid
        else:
            hi = mid
    radial, across = state(lo)
    up = orbits.scale(r, 1.0 / rn)
    return orbits.add(orbits.scale(up, radial), orbits.scale(orbits.unit(orbits.cross(pole, up)), across))


def pole_of(satellite, planet, direction: str) -> tuple:
    """The axis the arrival orbit turns about: that of the satellite's orbit, or its opposite."""
    pole = orbits.cross(orbits.sub(satellite.position, planet.position), orbits.sub(satellite.velocity, planet.velocity))
    return orbits.scale(pole, -1.0) if direction == "retrograde" else pole


def _survey(orbit, origin, dest, mu: float, mu_both: float, pole: tuple, periapsis: float, ra: Optional[float], first_s: float, t0: float, flights: tuple, check) -> tuple:
    """(departure, flight time, burn, arrival burn) of the earliest departure that costs next to nothing more than the cheapest."""
    r_s, v_s = orbits.sub(origin.position, dest.position), orbits.sub(origin.velocity, dest.velocity)
    month = orbits.orbital_period(mu_both, orbits.state_to_elements(r_s, v_s, mu_both).a)
    round_it = [orbits.propagate_kepler(orbit.r, orbit.v, orbit.mu, orbit.period * k / ORBIT_SAMPLES) for k in range(ORBIT_SAMPLES)]
    rows = []
    for k in range(DEPARTURES):
        check()
        t = first_s + month * k / DEPARTURES
        r, v = orbits.propagate_kepler(r_s, v_s, mu_both, t - t0)
        best = None
        for flight in flights:
            w = way_down(r, pole, mu, periapsis, flight)
            if w is None:
                continue
            excess = orbits.sub(w, v)
            burns = [orbits.norm(d) for d in (escape_burn(q, u, orbit.mu, excess, origin.radius_m) for q, u in round_it) if d is not None]
            if not burns:
                continue
            speed = math.sqrt(orbits.dot(w, w) + 2.0 * mu * (1.0 / periapsis - 1.0 / orbits.norm(r)))
            stop = 0.0 if ra is None else speed - orbits.vis_viva_speed(mu, periapsis, 0.5 * (periapsis + ra))
            if best is None or min(burns) + stop < best[2] + best[3]:
                best = (t, flight, min(burns), stop)
        if best is not None:
            rows.append(best)
    if not rows:
        raise NoSolution("no way back from this orbit was found: the flight time may be too short")
    cheapest = min(row[2] + row[3] for row in rows)
    return next(row for row in rows if row[2] + row[3] <= cheapest * (1.0 + WAIT_WORTH[1]) + WAIT_WORTH[0])


def design(sim, craft_id: str, craft: Spacecraft, craft_ids: set, request: TransferRequest, hierarchy, origin, pending_nodes: int, time_budget_s: float,
           clock, names: dict) -> PlanResult:
    """The transfer from an orbit about `origin` to its parent. Called by interplanetary.design, which turns NoSolution and time-outs into answers."""
    started = clock()

    def name(i) -> str:
        return names.get(i, i)

    if request.departure_s is not None or request.arrival_s is not None:
        return _unsupported(f"a launch window belongs to a transfer between two bodies that orbit the same one. From {name(origin.id)} back to "
                            f"{name(request.destination_id)} give a flight time or an earliest departure instead")
    orbit, refused = parking_orbit(sim, craft_id, craft, request, hierarchy, origin, pending_nodes, name)
    if refused is not None:
        return refused
    dest = hierarchy.by_id(request.destination_id)
    g, t0 = sim.G, sim.t
    mu = g * dest.mass_kg  # of the fall; the satellite itself is heavy enough to pull the planet along
    mu_both = g * (dest.mass_kg + origin.mass_kg)
    periapsis = dest.radius_m + request.periapsis_altitude_m
    distance = math.dist(origin.position, dest.position)
    if periapsis > MAX_PERIAPSIS_FRACTION * distance:
        return _unsupported(f"the requested periapsis must lie well inside the orbit of {name(origin.id)} "
                            f"(at most {(MAX_PERIAPSIS_FRACTION * distance - dest.radius_m) / 1e3:,.0f} km above {name(dest.id)})")
    ra = None
    if request.capture != "none":
        ra = periapsis if request.capture == "circular" else dest.radius_m + request.apoapsis_altitude_m
        if not ra < distance:
            return _unsupported(f"the requested apoapsis must lie inside the orbit of {name(origin.id)}")
    slowest = orbits.hohmann(mu, distance, periapsis).transfer_time
    if request.transfer_time_s is not None and request.transfer_time_s > LONGEST_FLIGHT * slowest:
        return _unsupported(f"the requested flight time is too long: falling from {name(origin.id)} takes at most {LONGEST_FLIGHT * slowest / 86400.0:.1f} days")
    watch = _DESIGN.watch = _Watch(clock, started, time_budget_s)

    def check() -> None:
        if watch.expired or clock() - started > time_budget_s:
            raise PlannerTimeout()

    # ---- 1. when to leave ----
    first = max(t0 + LEAD_S, request.earliest_departure_s if request.earliest_departure_s is not None else -math.inf)
    flights = (request.transfer_time_s,) if request.transfer_time_s is not None else tuple(f * slowest for f in FLIGHTS)
    pole = pole_of(origin, dest, request.direction)
    leave_s, flight, _, stop = _survey(orbit, origin, dest, mu, mu_both, pole, periapsis, ra, first, t0, flights, check)

    # ---- 2. to the last parking revolution, and the burn from the state it really has there ----
    parked = _copy(sim, watch)
    trajectory: list = []

    def sample(s) -> None:
        c, o, d = (s.particles[particle_index(s, i)] for i in (craft_id, origin.id, dest.id))
        trajectory.append((s.t, (c.x, c.y, c.z), (o.x, o.y, o.z), (d.x, d.y, d.z)))

    start = max(leave_s - 0.5 * orbit.period, t0 + LEAD_S)
    wait_in_orbit(parked, t0, start, orbit.period, check, sample)
    there = build_hierarchy(gravitators(parked, craft_ids))
    moon, planet = there.by_id(origin.id), there.by_id(dest.id)
    r_c, v_c = relative_state(parked.particles[particle_index(parked, craft_id)], parked.particles[particle_index(parked, origin.id)])
    period = orbits.orbital_period(orbit.mu, orbits.state_to_elements(r_c, v_c, orbit.mu).a)
    pole = pole_of(moon, planet, request.direction)
    r_s, v_s = orbits.propagate_kepler(orbits.sub(moon.position, planet.position), orbits.sub(moon.velocity, planet.velocity), mu_both, leave_s - start)
    w = way_down(r_s, pole, mu, periapsis, flight)
    if w is None:
        raise NoSolution("the flight time is too short")
    excess = orbits.sub(w, v_s)
    estimate = orbits.norm(_departure_burn(r_c, v_c, orbit.mu, excess, origin.radius_m, period)[1])
    refused = affordable(craft, request, estimate, period)
    if refused is not None:
        return refused

    # ---- 3. shooting ----
    target = Target(dest.id, periapsis, leave_s + flight, pole, there.soi[dest.id], bound=True)
    reduced = parked if parked.N <= planner.REDUCED_MODEL_ABOVE else _reduced_model(parked, there, dest.id, origin.id, craft_ids, craft_id, flight)
    if reduced is not parked:
        watch.attach(reduced)
        if reduced.N == parked.N:
            reduced = parked
    shooter = Homing(_Flyer(craft_id, craft, request.separate), craft.total_propellant_kg, start, request.burn_mode, origin.id, target, g, watch, check)
    excess = _leave(shooter, reduced, r_c, v_c, start, orbit.mu, excess, origin.radius_m, period, FAR_TOLERANCE_M)
    excess, miss = _shoot(shooter, reduced, parked, excess, close=True)
    if miss > max(1.0e4, 1.0e-3 * periapsis):
        raise NoSolution(f"the shooting did not converge ({miss / 1e3:.0f} km from the aim point)")
    burn = shooter.encode(excess)

    # ---- 4. arrival, and the final flight ----
    nodes = [{"role": "departure", "label": f"Departure burn to {name(dest.id)}", "epochS": shooter.node_s, "mode": request.burn_mode,
              "referenceBodyId": origin.id, "progradeMPerS": burn[0], "normalMPerS": burn[1], "radialMPerS": burn[2]}]
    final = _arrive(parked, shooter.flyer, craft, nodes, target, request, dest, name, origin.id, g, watch, check, sample, trajectory)
    reasons = _warnings(final, all(final["feasible"]))
    out_of_plane = abs(orbits.dot(orbits.unit(excess), orbits.unit(orbits.cross(r_c, v_c))))
    plan = describe(
        "return", "two-body survey of departures, refined by three-dimensional N-body shooting on a copy of this universe (REBOUND IAS15)",
        craft, request, final, target, origin, dest, dest.id, shooter, miss, orbit, period, g, t0, reasons,
        leaving_soi=there.soi[origin.id], bodies=parked.N - 1, reduced=reduced is not parked, seconds=clock() - started, mismatch=math.asin(min(1.0, out_of_plane)),
        patched={
            "note": "two-body estimate (hyperbola out of the parking orbit, ellipse down to the periapsis, impulsive burns)",
            "departureDeltaVMPerS": estimate, "transferTimeS": flight, "insertionDeltaVMPerS": stop if ra is not None else None,
            "hohmannTransferTimeS": slowest})
    return PlanResult("ok", tuple(reasons), plan, tuple(trajectory), tuple(final["nodes"]))
