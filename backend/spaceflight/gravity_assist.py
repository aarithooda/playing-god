"""Gravity assists: the way to a destination past a third body that circles the same primary. Its pull turns the path, and because the body
moves, the spacecraft leaves with another speed about the primary than it came with. No propellant is used there: a ballistic flyby.

THE SURVEY (`RouteSurvey`, `analyse`) finds and prices such routes, next to the best direct one:
- two Lambert arcs between the bodies' N-body positions (windows.py), joined at the flyby body. A flyby without a burn leaves as fast, relative
  to that body, as it came: for a departure and a flyby date this fixes the arrival date (a root in one variable).
- The angle between the two excess velocities is the turn d, and a hyperbola that turns by d has its periapsis at mu / v^2 (1 / sin(d / 2) - 1).
  A route is one only if that is clear of the surface.
- What is left are two dates. Every minimum of the total delta-v on a grid over them is refined. Arcs near half a revolution, whose planes no real
  flight holds (`windows.fragility`), do not count.
Checked against the flybys of Mariner 10 and the Voyagers (tests/validation/test_historical_flybys.py). One flyby; arcs of less than one revolution; the
patched conics leave out what bodies pull on the way, which the design puts back.

THE DESIGN (`design`) flies a route with the gravity of every body, like interplanetary.py, by shooting on two levels:
- First the departure burn is found that passes the flyby body where the survey says. That is an ordinary transfer to that body.
- Then the aim point beside it is moved until the way on hits the destination. A flyby magnifies: a kilometre there is a thousand at the destination. As
  a shift of the aim point the correction is still a smooth, nearly linear problem; as a change of the burn it would be lost in the digits.
- The arrival time is left open. With the departure, too, on its date, the flyby would have to be at a time that solves an equation with a double root
  exactly at the cheapest routes. The aim point has three coordinates (two beside the body, one in time) and the destination asks for two: of all
  shifts that hit it the smallest is taken.
- What the flyby magnifies it also magnifies in flight: a millimetre at the departure can be a hundred kilometres at the destination. So the plan has a
  trim some way behind the flyby: a small burn that the engine works out there from the difference between plan and flight (lambert.steer).
The plan is a PREDICTION made on copies. The mission is judged on what the simulation does; how the flight stands can be checked, and corrected, before
and after the flyby.
"""
import math
import time
from dataclasses import dataclass, replace
from typing import Optional

from backend.spaceflight import orbits, windows
from backend.spaceflight.craft import Spacecraft
from backend.spaceflight.dynamics import particle_index
from backend.spaceflight.interplanetary import (LEAD_S, NoSolution, Shooter, Target, _arrive, _departure_burn, _leave, _solve3, _warnings, affordable,
                                                describe, models, parking_orbit, sampler, wait_in_orbit)
from backend.spaceflight.planner import _DESIGN, PlannerTimeout, PlanResult, TransferRequest, _copy, _Flyer, _unsupported, _Watch, relative_state
from backend.spaceflight.windows import MAX_FRAGILITY, WindowError

LOWEST = 0.05  # part of its radius that a flyby stays above the surface of a body, unless the request says otherwise
SAMPLES_PER_REVOLUTION = 80  # of each body: cubic Hermite interpolation is then good to ~2e-7 of the distance
GRID = 20.0  # steps of the date of the flyby per revolution of the faster body
FIRST_FLIGHTS, SECOND_FLIGHTS, DIRECT_FLIGHTS = 24, 44, 40
FIRST_RANGE = (0.3, 1.5, 2.0)  # of the Hohmann half-period: shortest, longest outwards, longest inwards
SECOND_RANGE = (0.15, 1.2, 2.0)  # a craft flung outwards arrives much sooner than Hohmann's
DIRECT_RANGE = (0.35, 1.3, 2.0)
SPAN_REVOLUTIONS, SPAN_SYNODIC, MOST_REVOLUTIONS = 6.0, 3.0, 12.0  # departures searched by default
WORTH_A_LOOK = 1.3  # routes that cost more than this times the direct one are not looked at any further
LONGEST_DETOUR = 4.0  # ... nor those that take more than this times as long
ROUGH = 0.7  # part of the least distance that an interpolated passage may have: the exact one, tried next, differs a little
ROUGHLY_FRAGILE = 1.5 * MAX_FRAGILITY  # the same for the planes of the arcs
MAX_BODIES = 8
MIN_TURNING_SPEED = 100.0  # m/s: a body that can never change a velocity by this is no help
ROUTES_PER_BODY = 3
MOST_TRIES, WORTH_A_STEP = 600, 0.01  # of the refinement; [m/s]
PATH_POINTS = 48
AIM_TOLERANCE_M = 100.0  # of the first level: the second one moves the aim point anyway
MISS_TOLERANCE_M = 200.0  # of the second level, at the destination ...
MISS_ACCEPTED_M = 1.0e4  # ... and what is still accepted when round-off, magnified by the flyby, stops the iterations before
MAX_ITERATIONS = 14
DEFAULT_TIME_BUDGET_S = 60.0


@dataclass(frozen=True)
class RouteRequest:
    origin_id: str
    destination_id: str
    parking_altitude_m: float
    periapsis_altitude_m: float
    capture: str = "circular"  # "circular" | "elliptical" | "none"
    apoapsis_altitude_m: Optional[float] = None
    via_id: Optional[str] = None  # None: every body that could help
    earliest_departure_s: Optional[float] = None
    departure_span_s: Optional[float] = None
    longest_flight_s: Optional[float] = None
    lowest_flyby_altitude_m: Optional[float] = None
    next_cycle: bool = False  # only departures until the origin and the body to fly past stand like now again (needs via_id)


def passage(came: tuple, left: tuple, mu: float) -> tuple[float, float]:
    """(turn [rad], periapsis radius) of the flyby that turns the excess velocity `came` into `left`."""
    turn = orbits.plane_angle(came, left)
    half = math.sin(0.5 * turn)
    return turn, math.inf if half == 0.0 else mu / (orbits.norm(came) * orbits.norm(left)) * (1.0 / half - 1.0)


@dataclass(frozen=True)
class Route:
    via_id: str
    departure_s: float
    flyby_s: float
    arrival_s: float
    first: windows.Arc
    second: windows.Arc
    turn_rad: float
    periapsis_m: float
    departure_dv: float
    insertion_dv: float

    @property
    def total(self) -> float:
        return self.departure_dv + self.insertion_dv

    @property
    def fragility(self) -> float:
        return max(self.first.fragility, self.second.fragility)


class RouteSurvey(windows.Ends):
    def __init__(self, sim, craft_ids, request: RouteRequest, *, names: Optional[dict] = None, clock=time.monotonic,
                 time_budget_s: float = DEFAULT_TIME_BUDGET_S, dates: Optional[tuple] = None):
        """`dates`: departure, flyby and arrival of one route that is known already: only what `route` needs is prepared."""
        super().__init__(sim, craft_ids, request, names or {}, clock, time_budget_s)
        self.g = sim.G
        self.via_ids = self._candidates(request.via_id)
        ends = (self.origin.id, self.destination.id)
        self.a = {i: self.semi_major_axis(i) for i in (*ends, *self.via_ids)}
        self.period = {i: orbits.orbital_period(self.mu, a) for i, a in self.a.items()}
        p1, p2 = self.period[self.origin.id], self.period[self.destination.id]
        if dates is not None:
            leave, flyby, arrive = dates
            via, self.first, self.last, self.longest, self.dearest, self.direct, self.searched = self.via_ids[0], leave, leave, math.inf, math.inf, None, []
            self.flights = {(self.origin.id, via): (0.0, math.inf), (via, self.destination.id): (0.5 * (arrive - flyby), 1.5 * (arrive - flyby))}
            self._tabulate(self.model, {self.origin.id: leave, via: flyby, self.destination.id: flyby + 1.5 * (arrive - flyby)})
            return
        self.first = max(request.earliest_departure_s if request.earliest_departure_s is not None else sim.t, sim.t)
        span = request.departure_span_s or min(max(SPAN_REVOLUTIONS * p1, SPAN_SYNODIC * _synodic(p1, p2)), MOST_REVOLUTIONS * p1)
        if request.next_cycle and self.via_ids:
            span = min(span, windows.SYNODIC_SPAN * _synodic(p1, self.period[self.via_ids[0]]))
        self.last = self.first + span
        # first the direct way: what it takes says how long a detour may be
        self.longest = request.longest_flight_s or math.inf
        shortest, longest = self._range(*ends, DIRECT_RANGE)
        self.flights = {ends: (shortest, max(min(longest, self.longest), 1.01 * shortest))}
        self._tabulate(self.model, {ends[0]: self.last, ends[1]: self.last + self.flights[ends][1]})
        self.direct = self._direct()
        self.dearest = math.inf
        if self.direct is not None:
            self.longest = min(self.longest, LONGEST_DETOUR * self.direct.flight_s)
            self.dearest = WORTH_A_LOOK * self.direct.total
        until = {ends[0]: self.last, ends[1]: self.direct.departure_s + self.direct.flight_s if self.direct is not None else self.last}
        self.searched = []
        for v in self.via_ids:
            first, second = self._range(ends[0], v, FIRST_RANGE), self._range(v, ends[1], SECOND_RANGE)
            if first[0] + second[0] > 0.9 * self.longest:
                continue
            first, second = (first[0], min(first[1], self.longest - second[0])), (second[0], min(second[1], self.longest - first[0]))
            self.searched.append(v)
            self.flights[(ends[0], v)], self.flights[(v, ends[1])] = first, second
            until[v] = self.last + first[1]
            until[ends[1]] = max(until[ends[1]], self.last + min(self.longest, first[1] + second[1]))
        self._tabulate(windows.simplified(sim, self.hierarchy, self.primary_id, craft_ids=set(craft_ids)), until)

    def _tabulate(self, model, until: dict) -> None:
        step = min(self.period[i] for i in until) / SAMPLES_PER_REVOLUTION
        samples = int(math.ceil((max(until.values()) - self.now) / step)) + 1
        every = {i: (max(1, int(self.period[i] / SAMPLES_PER_REVOLUTION / step)), t) for i, t in until.items()}
        self.ephemeris = windows.Ephemeris(model, self.primary_id, tuple(until), self.now + samples * step, samples, self.check, every)

    # ---- which bodies, which flight times ----
    def mu_of(self, body_id: str) -> float:
        return self.g * self.hierarchy.by_id(body_id).mass_kg

    def lowest(self, body_id: str) -> float:
        """The least distance from the centre of the flyby body."""
        radius, asked = self.hierarchy.by_id(body_id).radius_m, self.request.lowest_flyby_altitude_m
        return radius + (LOWEST * radius if asked is None else asked)

    def _candidates(self, via_id: Optional[str]) -> tuple:
        ends = (self.origin.id, self.destination.id)
        if via_id is not None:
            if self.hierarchy.by_id(via_id) is None:
                raise WindowError("the body to fly past does not exist")
            name, centre = self.names.get(via_id, via_id), self.names.get(self.primary_id, self.primary_id)
            if via_id in ends:
                raise WindowError(f"{name} is one end of the journey: the body to fly past must lie between them")
            if self.hierarchy.parent.get(via_id) != self.primary_id:
                raise WindowError(f"{name} does not circle {centre} as both ends of the journey do")
            return (via_id,)
        found = [b for b in self.hierarchy.bodies if self.hierarchy.parent.get(b.id) == self.primary_id and b.id not in ends
                 and math.sqrt(self.mu_of(b.id) / self.lowest(b.id)) > MIN_TURNING_SPEED]  # the most a flyby changes a velocity by
        closed = []
        for b in sorted(found, key=lambda b: -b.mass_kg)[:MAX_BODIES]:
            try:
                self.semi_major_axis(b.id)
                closed.append(b.id)
            except WindowError:  # on its way out of the system
                pass
        return tuple(closed)

    def _range(self, a: str, b: str, limits: tuple) -> tuple[float, float]:
        half = orbits.hohmann(self.mu, self.a[a], self.a[b]).transfer_time
        return limits[0] * half, (limits[1] if self.a[b] > self.a[a] else limits[2]) * half

    # ---- one route ----
    def arc(self, a: str, b: str, start_s: float, end_s: float) -> Optional[windows.Arc]:
        return windows.arc_between(self.ephemeris, a, b, start_s, end_s - start_s, self.mu) if end_s > start_s else None

    def route(self, via_id: str, departure_s: float, flyby_s: float, arrival_guess_s: float) -> Optional[Route]:
        """The route with these two dates that arrives near `arrival_guess_s`: the arrival is where both excess speeds at the flyby are equal.
        None when there is none, or none that can be flown."""
        first = self.arc(self.origin.id, via_id, departure_s, flyby_s)
        if first is None:
            return None
        speed = orbits.norm(first.into)
        least, most = (flyby_s + f for f in self.flights[(via_id, self.destination.id)])

        def excess(t: float) -> tuple:
            arc = self.arc(via_id, self.destination.id, flyby_s, t)
            return (None, None) if arc is None else (orbits.norm(arc.out) - speed, arc)

        t0 = min(max(arrival_guess_s, least), most)
        t1 = t0 + 0.002 * (t0 - flyby_s)
        (e0, _), (e1, second) = excess(t0), excess(t1)
        for _ in range(30):
            if e0 is None or e1 is None:
                return None
            if abs(e1) < 1.0e-4:
                break
            if e1 == e0:
                return None
            reach = 0.1 * (t1 - flyby_s)
            t2 = t1 - min(max(e1 * (t1 - t0) / (e1 - e0), -reach), reach)
            t0, e0, t1 = t1, e1, t2
            if not least <= t1 <= most:
                return None
            e1, second = excess(t1)
        else:
            return None
        turn, periapsis = passage(first.into, second.out, self.mu_of(via_id))
        found = Route(via_id, departure_s, flyby_s, t1, first, second, turn, periapsis,
                      windows.departure_delta_v(self.mu_origin, self.parking_radius, orbits.norm(first.out)),
                      windows.insertion_delta_v(self.mu_destination, self.periapsis, self.apoapsis, orbits.norm(second.into)))
        possible = self.lowest(via_id) <= periapsis <= 0.5 * self.hierarchy.soi[via_id] and found.fragility < MAX_FRAGILITY
        return found if possible else None

    # ---- the search ----
    def _direct(self) -> Optional[windows.Point]:
        """The best transfer without a flyby in the same period."""
        a, b = self.origin.id, self.destination.id
        shortest, longest = self.flights[(a, b)]
        step = min(self.period[a], self.period[b]) / GRID

        def point(t: float, f: float) -> Optional[windows.Point]:
            if not (self.first <= t <= self.last and shortest <= f <= longest):
                return None
            arc = windows.arc_between(self.ephemeris, a, b, t, f, self.mu)
            if arc is None or arc.fragility >= MAX_FRAGILITY:
                return None
            return windows.Point(t, f, arc.out, arc.into, arc.angle_rad, windows.departure_delta_v(self.mu_origin, self.parking_radius, orbits.norm(arc.out)),
                                 windows.insertion_delta_v(self.mu_destination, self.periapsis, self.apoapsis, orbits.norm(arc.into)), arc.tilt_rad)

        found = []
        for k in range(int((self.last - self.first) / step) + 1):
            self.check()
            for j in range(DIRECT_FLIGHTS):
                f = shortest + (longest - shortest) * j / (DIRECT_FLIGHTS - 1)
                p = point(self.first + step * k, f)
                if p is not None:
                    found.append((p.total, k, j, p))
        found.sort(key=lambda x: x[:3])
        best = None
        for _, _, _, p in found[:3]:
            p = _descend(lambda t, f: point(t, f), p, (p.departure_s, p.flight_s), (0.5 * step, 0.5 * (longest - shortest) / DIRECT_FLIGHTS))
            best = p if best is None or p.total < best.total else best
        return best

    def routes(self, via_id: str) -> list[Route]:
        """The best routes past `via_id`, cheapest first: distinct ones, none much dearer (`dearest`) or slower (`longest`) than the direct way."""
        if via_id not in self.searched:
            return []
        cap, longest = self.dearest, self.longest
        o, d = self.origin.id, self.destination.id
        (short1, long1), (short2, long2) = self.flights[(o, via_id)], self.flights[(via_id, d)]
        step = min(self.period[o], self.period[via_id]) / GRID
        wait1, wait2 = (long1 - short1) / (FIRST_FLIGHTS - 1), (long2 - short2) / (SECOND_FLIGHTS - 1)
        lowest, highest, mu_via = ROUGH * self.lowest(via_id), self.hierarchy.soi[via_id], self.mu_of(via_id)
        found = []
        for k in range(int((self.last + long1 - self.first - short1) / step) + 1):
            self.check()
            flyby = self.first + short1 + step * k
            starts = []
            for j in range(FIRST_FLIGHTS):
                leave = flyby - short1 - wait1 * j
                first = self.arc(o, via_id, leave, flyby) if self.first <= leave <= self.last else None
                if first is not None and first.fragility < ROUGHLY_FRAGILE:
                    dv = windows.departure_delta_v(self.mu_origin, self.parking_radius, orbits.norm(first.out))
                    if dv < cap:
                        starts.append((leave, first, dv))
            if not starts:
                continue
            ways = [(t, self.arc(via_id, d, flyby, t)) for t in (flyby + short2 + wait2 * j for j in range(SECOND_FLIGHTS))]
            for leave, first, dv in starts:
                speed = orbits.norm(first.into)
                for (ta, a), (tb, b) in zip(ways, ways[1:]):
                    if ta - leave > longest:
                        break
                    if a is None or b is None or (a.angle_rad - math.pi) * (b.angle_rad - math.pi) < 0.0 or min(a.fragility, b.fragility) > ROUGHLY_FRAGILE:
                        continue
                    ea, eb = orbits.norm(a.out) - speed, orbits.norm(b.out) - speed
                    if ea * eb > 0.0 or ea == eb:
                        continue
                    w = ea / (ea - eb)
                    into = (1.0 - w) * orbits.norm(a.into) + w * orbits.norm(b.into)
                    total = dv + windows.insertion_delta_v(self.mu_destination, self.periapsis, self.apoapsis, into)
                    out = orbits.add(orbits.scale(a.out, 1.0 - w), orbits.scale(b.out, w))
                    if total < cap and lowest <= passage(first.into, out, mu_via)[1] <= highest:
                        found.append((total, leave, flyby, ta + w * (tb - ta)))
        found.sort()

        def near(r, others) -> bool:
            return any(abs(r[0] - q[0]) < 3.0 * step and abs(r[1] - q[1]) < 3.0 * step and abs(r[2] - q[2]) < 3.0 * wait2 for q in others)

        seeds, dates = [], []
        for _, leave, flyby, arrive in found:
            if near((leave, flyby, arrive), dates):
                continue
            self.check()
            r = self.route(via_id, leave, flyby, arrive)
            if r is not None:
                seeds.append(r)
                dates.append((leave, flyby, arrive))
                if len(seeds) == 2 * ROUTES_PER_BODY:
                    break
        best: list[Route] = []
        for r in seeds:
            self.check()

            def there(t: float, f: float, arrive: float = r.arrival_s) -> Optional[Route]:
                return self.route(via_id, t, f, arrive) if self.first <= t <= self.last else None

            r = _descend(there, r, (r.departure_s, r.flyby_s), (0.5 * step, 0.5 * step))
            if r.total < cap and r.arrival_s - r.departure_s <= longest and not near((r.departure_s, r.flyby_s, r.arrival_s), [(q.departure_s, q.flyby_s, q.arrival_s) for q in best]):
                best.append(r)
        best.sort(key=lambda r: r.total)
        return best[:ROUTES_PER_BODY]

    # ---- the answer ----
    def describe_route(self, r: Route, direct: Optional[windows.Point] = None) -> dict:
        """One route in full (SI, degrees)."""
        _, u = self.ephemeris.state(r.via_id, r.flyby_s)
        body = self.hierarchy.by_id(r.via_id)
        before, after = orbits.add(u, r.first.into), orbits.add(u, r.second.out)
        return {
            "viaBodyId": r.via_id, "departureS": r.departure_s, "flybyS": r.flyby_s, "arrivalS": r.arrival_s, "flightTimeS": r.arrival_s - r.departure_s,
            **self.describe_departure(r.departure_s, r.first.out), "arrivalExcessSpeedMPerS": orbits.norm(r.second.into),
            "departureDeltaVMPerS": r.departure_dv, "insertionDeltaVMPerS": r.insertion_dv, "totalDeltaVMPerS": r.total,
            "savesMPerS": None if direct is None else direct.total - r.total,
            "flyby": {"altitudeM": r.periapsis_m - body.radius_m, "periapsisRadiusM": r.periapsis_m, "turnAngleDeg": math.degrees(r.turn_rad),
                      "excessSpeedMPerS": orbits.norm(r.first.into), "velocityChangeMPerS": orbits.norm(orbits.sub(r.second.out, r.first.into)),
                      "speedGainMPerS": orbits.norm(after) - orbits.norm(before)},
            "pathM": [self._path(self.origin.id, r.departure_s, r.first.out, r.flyby_s), self._path(r.via_id, r.flyby_s, r.second.out, r.arrival_s)]}

    def _path(self, body_id: str, start_s: float, v_inf: tuple, end_s: float) -> list:
        """The arc that leaves `body_id` with this excess velocity, as points relative to the primary."""
        r, u = self.ephemeris.state(body_id, start_s)
        v = orbits.add(u, v_inf)
        return [list(orbits.propagate_kepler(r, v, self.mu, (end_s - start_s) * k / PATH_POINTS)[0]) for k in range(PATH_POINTS + 1)]

    def direct_path(self, p: windows.Point) -> list:
        return self._path(self.origin.id, p.departure_s, p.v_inf_departure, p.departure_s + p.flight_s)

    def orbit_path(self, body_id: str) -> list:
        r, u = self.ephemeris.state(body_id, self.first)
        return [list(orbits.propagate_kepler(r, u, self.mu, self.period[body_id] * k / PATH_POINTS)[0]) for k in range(PATH_POINTS + 1)]


def _synodic(p1: float, p2: float) -> float:
    return math.inf if math.isclose(p1, p2, rel_tol=1e-9) else 1.0 / abs(1.0 / p1 - 1.0 / p2)


def _descend(at, best, x: tuple, steps: tuple):
    """Pattern search from `best` at `x` to the local minimum of `.total`. `at(a, b)`: the candidate there, or None. A step that helps makes the next
    one longer: the valleys are long and shallow. One that gains next to nothing does not count, and there is an end to it: along the edge of what is
    allowed (the least altitude, or arcs close to half a revolution) the search would creep forever."""
    (a, b), (da, db) = x, steps
    size, tries = 1.0, 0
    while size > 1.0e-4 and tries < MOST_TRIES:
        for sa, sb in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)):
            tries += 1
            p = at(a + sa * size * da, b + sb * size * db)
            if p is not None and p.total < best.total - WORTH_A_STEP:
                best, a, b = p, a + sa * size * da, b + sb * size * db
                size *= 2.0
                break
        else:
            size *= 0.5
    return best


def analyse(sim, craft_ids, request: RouteRequest, *, names: Optional[dict] = None, clock=time.monotonic,
            time_budget_s: float = DEFAULT_TIME_BUDGET_S) -> dict:
    """The direct way and the routes past other bodies, as plain data (`sim` is not changed)."""
    started = clock()
    survey = RouteSurvey(sim, craft_ids, request, names=names, clock=clock, time_budget_s=time_budget_s)
    direct = survey.direct
    routes = sorted((r for v in survey.searched for r in survey.routes(v)), key=lambda r: r.total)
    shown = {survey.origin.id, survey.destination.id, *(r.via_id for r in routes)}
    return {
        "originBodyId": request.origin_id, "destinationBodyId": request.destination_id, "primaryBodyId": survey.primary_id, "analysedAtS": survey.now,
        "firstDepartureS": survey.first, "lastDepartureS": survey.last, "longestFlightS": survey.longest if math.isfinite(survey.longest) else None, "capture": request.capture,
        "parkingRadiusM": survey.parking_radius, "periapsisRadiusM": survey.periapsis, "apoapsisRadiusM": survey.apoapsis,
        "direct": None if direct is None else {**survey.describe(direct), "pathM": [survey.direct_path(direct)]},
        "routes": [survey.describe_route(r, direct) for r in routes], "searchedBodyIds": list(survey.searched), "tooFarBodyIds": [v for v in survey.via_ids if v not in survey.searched],
        "orbitsM": {i: survey.orbit_path(i) for i in shown},
        "model": {"method": "two Lambert arcs about the primary between N-body positions of the bodies, joined by a flyby without a burn; patched conics at both ends",
                  "bodiesInModel": survey.bodies_in_model, "computeWallTimeS": clock() - started},
    }


# ---------- the design ----------
class Slingshot(Shooter):
    """The second level: the unknown is a shift [m] of the aim point beside the flyby body, the miss is measured across the approach to the
    destination, and the arrival time follows the flight."""

    def __init__(self, first: Shooter, x: tuple, jacobian: list, target: Target, v_inf: float):
        super().__init__(first.flyer, first.propellant, first.node_s, first.mode, first.reference_id, target, first.g, first.watch, first.check)
        self.v_inf = self.speed = v_inf
        self.first, self.x, self.jacobian = first, x, jacobian
        self.encode = lambda y: first.encode(self.unknown(y))

    def unknown(self, y: tuple) -> tuple:
        """The first level's unknown that moves the aim point by `y`."""
        return orbits.add(self.x, _solve3(self.jacobian, y))

    def miss(self, model, x: tuple, stage: str) -> tuple:
        whole = super().miss(model, x, stage)
        return orbits.sub(whole, orbits.scale(self.direction, orbits.dot(whole, self.direction)))

    def _on_time(self) -> None:
        self.target = replace(self.target, time_s=self.target.time_s + self.late)

    def settle(self, model, y: tuple, stage: str, tolerance: float, step: float, most: float, rows: Optional[list] = None) -> tuple:
        """(shift, response, miss [m]). Newton's iterations with the smallest shift that takes the miss away. `rows`: the response from a simpler
        model; it is then improved from flight to flight (Broyden) instead of being measured anew."""
        self.speed = self.v_inf
        for _ in range(4):
            miss = self.miss(model, y, stage)
            early = abs(self.late) * self.speed > 0.02 * self.target.soi_m
            self._on_time()
            if not early:
                break
        side = orbits.unit(orbits.cross(self.direction, (0.0, 0.0, 1.0) if abs(self.direction[2]) < 0.9 else (1.0, 0.0, 0.0)))
        axes = (side, orbits.cross(self.direction, side))  # fixed during a stage, or its flights would not be comparable

        def flat(m: tuple) -> tuple:
            return tuple(orbits.dot(m, a) for a in axes)

        given, least = rows is not None, 0.1 * step  # smaller steps drown in the round-off that the flyby magnifies
        f = flat(miss)
        for _ in range(MAX_ITERATIONS):
            if rows is None:
                columns = []
                for k in range(3):
                    z = flat(self.miss(model, tuple(c + (step if j == k else 0.0) for j, c in enumerate(y)), stage))
                    columns.append(((z[0] - f[0]) / step, (z[1] - f[1]) / step))
                rows = [tuple(c[i] for c in columns) for i in range(2)]
            if math.hypot(*f) <= tolerance:
                break
            d = _least(rows, f)
            length = orbits.norm(d)
            if length > most:
                d = orbits.scale(d, most / length)
            for _halving in range(8):
                z = orbits.add(y, d)
                try:
                    new = flat(self.miss(model, z, stage))
                except orbits.OrbitError:
                    new = (math.inf, math.inf)
                if math.hypot(*new) < math.hypot(*f):
                    break
                d = orbits.scale(d, 0.5)
            else:
                break  # nothing better in this direction: round-off, or no way through
            self._on_time()
            if given:
                size = orbits.dot(d, d)
                rows = [tuple(a + (n - o - orbits.dot(row, d)) * b / size for a, b in zip(row, d)) for row, n, o in zip(rows, new, f)]
            stuck = math.hypot(*new) < MISS_ACCEPTED_M and math.hypot(*new) > 0.3 * math.hypot(*f)
            if not given and not stuck:
                rows = None if math.hypot(*new) > tolerance else rows
            step = max(min(step, 0.1 * orbits.norm(d)), least)
            y, f = z, new
            if stuck:
                break  # that near, a step which gains so little has reached the round-off
        return y, rows, math.hypot(*f)


def _least(rows: list, f: tuple) -> tuple:
    """The shortest d with rows . d = -f (two equations, three unknowns)."""
    a, b, c = orbits.dot(rows[0], rows[0]), orbits.dot(rows[0], rows[1]), orbits.dot(rows[1], rows[1])
    det = a * c - b * b
    if not det > 1.0e-24 * a * c:
        raise NoSolution("the way beyond the flyby does not respond to where it passes")
    p, q = (c * f[0] - b * f[1]) / det, (a * f[1] - b * f[0]) / det
    return orbits.scale(orbits.add(orbits.scale(rows[0], p), orbits.scale(rows[1], q)), -1.0)


def through(first: Shooter, x: tuple, target: Target, v_inf: float, reduced, full, close: bool) -> tuple[tuple, Target, float]:
    """From a guess for the first level (`first.target`: the closest approach to the flyby body) to the whole way: (burn in VNB, the target with
    the time at which it is reached, what is left of the miss [m]). `close`: the guess already passes near the flyby body."""
    soi, passing = target.soi_m, first.target.periapsis_m
    if not close:
        x, _ = first.solve(reduced, x, "far", 0.02 * first.target.soi_m, 0.5, 2000.0)
    x, _ = first.solve(reduced, x, "inside", 2.0e4, 0.05, 500.0)
    x, jacobian = first.solve(reduced, x, "periapsis", AIM_TOLERANCE_M, 0.01, 100.0)
    shot = Slingshot(first, x, jacobian, target, v_inf)
    y, _, miss = shot.settle(reduced, (0.0, 0.0, 0.0), "far", 0.02 * soi, 1.0e-3 * passing, 0.3 * passing)
    if miss > 0.5 * soi:
        raise NoSolution(f"with the gravity of every body the way past the flyby misses the destination by {miss / 1e9:,.1f} million km: try other dates")
    y, rows, _ = shot.settle(reduced, y, "inside", 2.0e4, 1.0e-4 * passing, 0.1 * passing)
    y, rows, miss = shot.settle(reduced, y, "periapsis", MISS_TOLERANCE_M, 1.0e-5 * passing, 0.1 * passing)
    if reduced is not full:
        # what is carried over is the point beside the flyby body, not the burn: what the simpler model leaves out changes the way there, too
        x = shot.unknown(y)
        first.aside = first.miss(reduced, x, "periapsis")
        x, _ = first.polish(full, x, jacobian, "inside", 2.0e4)
        x, _ = first.polish(full, x, jacobian, "periapsis", AIM_TOLERANCE_M)
        first.aside = (0.0, 0.0, 0.0)
        shot.x, y = x, (0.0, 0.0, 0.0)
        y, _, _ = shot.settle(full, y, "inside", 2.0e4, 1.0e-4 * passing, 0.1 * passing, rows)
        y, _, miss = shot.settle(full, y, "periapsis", MISS_TOLERANCE_M, 1.0e-5 * passing, 0.1 * passing, rows)
    if miss > max(MISS_ACCEPTED_M, 1.0e-3 * target.periapsis_m):
        raise NoSolution(f"the shooting did not converge ({miss / 1e3:,.0f} km from the aim point)")
    first.flights += shot.flights
    return shot.encode(y), shot.target, miss


def design(sim, craft_id: str, craft: Spacecraft, craft_ids: set, request: TransferRequest, hierarchy, origin, pending_nodes: int,
           time_budget_s: float, clock, names: dict) -> PlanResult:
    """The transfer past `request.via_id`. Same contract as `interplanetary.design`, which calls it."""
    started = clock()

    def name(i) -> str:
        return names.get(i, i)

    orbit, refused = parking_orbit(sim, craft_id, craft, request, hierarchy, origin, pending_nodes, name)
    if refused is not None:
        return refused
    dest, via_id, primary_id = hierarchy.by_id(request.destination_id), request.via_id, hierarchy.parent[origin.id]
    g, t0, mu, parking, period = sim.G, sim.t, orbit.mu, orbit.elements, orbit.period
    watch = _DESIGN.watch = _Watch(clock, started, time_budget_s)

    def check() -> None:
        if watch.expired or clock() - started > time_budget_s:
            raise PlannerTimeout()

    # ---- 1. the route ----
    dates = None
    if request.flyby_s is not None:
        if request.departure_s < t0 - period:
            return _unsupported("the requested departure has passed; choose a later one")
        dates = (max(request.departure_s, t0 + LEAD_S), request.flyby_s, request.arrival_s)
        if not dates[0] < dates[1]:
            return _unsupported("the flyby must be after the departure")
    survey = RouteSurvey(sim, craft_ids, RouteRequest(
        origin.id, dest.id, parking.a - origin.radius_m, request.periapsis_altitude_m, request.capture, request.apoapsis_altitude_m, via_id=via_id,
        earliest_departure_s=max(t0 + LEAD_S, request.earliest_departure_s if request.earliest_departure_s is not None else -math.inf), next_cycle=True),
        names=names, clock=clock, time_budget_s=time_budget_s, dates=dates)
    if dates is not None:
        route = survey.route(via_id, *dates)
        if route is None:
            raise NoSolution(f"no way past {name(via_id)} fits these dates without a burn there: compare the routes again and choose one of them")
    else:
        route = next(iter(survey.routes(via_id)), None)
        if route is None:
            raise NoSolution(f"no way past {name(via_id)} worth flying leaves in the next cycle: compare the routes over a longer period")

    # ---- 2. to the last parking revolution before the departure ----
    parked = _copy(sim, watch)
    trajectory: list = []
    sample = sampler(trajectory, (craft_id, origin.id, dest.id, primary_id, via_id))
    start = max(route.departure_s - 0.5 * period, t0 + LEAD_S)
    wait_in_orbit(parked, t0, start, period, check, sample)
    r, v = relative_state(parked.particles[particle_index(parked, craft_id)], parked.particles[particle_index(parked, origin.id)])
    period = orbits.orbital_period(mu, orbits.state_to_elements(r, v, mu).a)
    _, burn = _departure_burn(r, v, mu, route.first.out, origin.radius_m, period)
    estimate = orbits.norm(burn)
    refused = affordable(craft, request, estimate, period)
    if refused is not None:
        return refused

    # ---- 3. shooting on two levels ----
    primary = hierarchy.by_id(primary_id)
    pole = orbits.cross(orbits.sub(dest.position, primary.position), orbits.sub(dest.velocity, primary.velocity))
    if request.direction == "retrograde":
        pole = orbits.scale(pole, -1.0)
    target = Target(dest.id, dest.radius_m + request.periapsis_altitude_m, route.arrival_s, pole, hierarchy.soi[dest.id])
    via = Target(via_id, route.periapsis_m, route.flyby_s, orbits.cross(route.first.into, route.second.out), hierarchy.soi[via_id])
    excess = orbits.norm(route.first.into)
    full, reduced, remarks = models(parked, primary_id, origin.id, dest.id, craft_ids, craft_id, route.arrival_s, watch, name, via=via, excess=excess,
                                    start_s=route.departure_s + 2.0 * period)
    flyer = _Flyer(craft_id, craft, request.separate)
    first = Shooter(flyer, craft.total_propellant_kg, start, request.burn_mode, origin.id, via, g, watch, check)
    first.v_inf = first.speed = excess
    v_inf = _leave(first, reduced, r, v, start, mu, route.first.out, origin.radius_m, period, 0.02 * via.soi_m)
    burn, target, miss = through(first, v_inf, target, orbits.norm(route.second.into), reduced, full, close=True)

    # ---- 4. the whole flight ----
    nodes = [{"role": "departure", "label": f"Departure burn to {name(via_id)}", "epochS": first.node_s, "mode": request.burn_mode, "referenceBodyId": origin.id,
              "progradeMPerS": burn[0], "normalMPerS": burn[1], "radialMPerS": burn[2]}]
    final = _arrive(full, flyer, craft, nodes, target, request, dest, name, origin.id, g, watch, check, sample, trajectory, via, primary_id)
    reasons = [*_warnings(final, all(final["feasible"])), *remarks]
    plan = describe(
        "assist", "two Lambert arcs joined by a flyby, refined by three-dimensional N-body shooting on a copy of this universe (REBOUND IAS15)",
        craft, request, final, target, origin, dest, primary_id, first, miss, orbit, period, g, t0, reasons,
        leaving_soi=hierarchy.soi[origin.id], bodies=full.N - 1, reduced=reduced is not full, seconds=clock() - started,
        mismatch=math.asin(min(1.0, abs(orbits.dot(orbits.unit(route.first.out), orbits.unit(orbits.cross(r, v)))))),
        patched={
            "note": "two-body estimate (two Lambert arcs about the primary, hyperbolas at both ends and at the flyby, impulsive burns)",
            "departureDeltaVMPerS": estimate, "transferTimeS": route.arrival_s - route.departure_s, "coplanarDepartureDeltaVMPerS": route.departure_dv,
            "insertionDeltaVMPerS": route.insertion_dv, "hohmannTransferTimeS": orbits.hohmann(survey.mu, survey.a[origin.id], survey.a[dest.id]).transfer_time})
    plan["flyby"] = final["flyby"]
    plan["route"] = {k: x for k, x in survey.describe_route(route).items() if k != "pathM"}
    return PlanResult("ok", tuple(reasons), plan, tuple(trajectory), tuple(final["nodes"]))
