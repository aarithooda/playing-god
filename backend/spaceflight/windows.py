"""Launch-window analysis: what a transfer between two bodies that orbit the same primary costs, for every departure date and flight time
of a grid ("porkchop" data), and the best opportunities in it.

Model (a survey, not a plan; the plan is flown with N-body gravity by interplanetary.py)
- Where the bodies are comes from the universe itself: a private copy is integrated over the period (REBOUND IAS15, all bodies) and
  sampled. Satellites of bodies other than the primary are merged into their planet's barycentre first: they decide nothing here and a
  month of Phobos costs more than a year of planets.
- Every grid point is one Lambert arc about the primary (two-body), without a complete revolution, in the sense of the origin's motion.
- The hyperbolic excess speeds at both ends turn into burns at the parking and capture periapsides (Oberth effect, patched conics). The
  parking orbit is assumed to contain the departure direction; `parkingPlane` says which plane that is.
Checked against JPL's published minimum launch energies to Mars (tests/validation/test_launch_windows.py).
"""
import math
import time
import warnings
from dataclasses import dataclass
from typing import NamedTuple, Optional

from backend.collisions import StepCollapseGuard, select_ias15
from backend.spaceflight import lambert, orbits
from backend.spaceflight.dynamics import Hierarchy, build_hierarchy, coast, gravitators, particle_index

DEFAULT_DEPARTURES = 72
DEFAULT_FLIGHTS = 48
MAX_GRID = 120
FLIGHT_RANGE = (0.35, 2.0)  # of the Hohmann half-period
SYNODIC_SPAN = 1.15  # departures searched by default, in synodic periods
MAX_SPAN_REVOLUTIONS = 6.0  # ... but never more than this many revolutions of the slower body (nearly equal periods)
SAMPLES_PER_REVOLUTION = 160  # of the faster body: cubic Hermite interpolation is then good to ~1e-8 of the distance
MAX_SAMPLES = 6000
MAX_OPPORTUNITIES = 4
MAX_FRAGILITY = 0.35  # see fragility(): opportunities are only looked for below this
DEFAULT_TIME_BUDGET_S = 20.0


class WindowError(ValueError):
    """The analysis cannot be made; the message says why."""


class WindowTimeout(Exception):
    pass


@dataclass(frozen=True)
class WindowRequest:
    origin_id: str
    destination_id: str
    parking_altitude_m: float
    periapsis_altitude_m: float
    capture: str = "circular"  # "circular" | "elliptical" | "none"
    apoapsis_altitude_m: Optional[float] = None
    earliest_departure_s: Optional[float] = None
    departure_span_s: Optional[float] = None
    min_flight_s: Optional[float] = None
    max_flight_s: Optional[float] = None
    departures: int = DEFAULT_DEPARTURES
    flights: int = DEFAULT_FLIGHTS


# ---------- the model of the system ----------
def common_primary(hierarchy: Hierarchy, origin_id: str, destination_id: str, name=lambda i: i) -> str:
    """The body both orbit; WindowError when they do not orbit the same one."""
    origin, destination = hierarchy.by_id(origin_id), hierarchy.by_id(destination_id)
    if origin is None or destination is None:
        raise WindowError("the origin or the destination body does not exist")
    if origin_id == destination_id:
        raise WindowError("the origin and the destination are the same body")
    a, b = hierarchy.parent.get(origin_id), hierarchy.parent.get(destination_id)
    if a is None or a != b:
        raise WindowError(f"a transfer window needs two bodies that orbit the same body: {name(origin_id)} orbits {name(a) if a else 'nothing'} and "
                          f"{name(destination_id)} orbits {name(b) if b else 'nothing'}")
    return a


def simplified(sim, hierarchy: Hierarchy, primary_id: str, *, keep=frozenset(), craft_ids=frozenset(), craft_id: Optional[str] = None):
    """A private copy in which the satellites of every body but the primary (and its own ancestors) are merged into that body: same total
    mass, barycentre and momentum. `keep`: satellites that stay. Spacecraft are dropped, except `craft_id`, which moves with the body it
    is near so that its orbit about it is unchanged."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        c = sim.copy()
    c.collision = "none"
    centres = {primary_id}
    a = hierarchy.parent.get(primary_id)
    while a is not None:
        centres.add(a)
        a = hierarchy.parent.get(a)
    home = None
    if craft_id is not None:
        q = c.particles[particle_index(c, craft_id)]
        ref = hierarchy.reference_for((q.x, q.y, q.z))
        home = None if ref is None else ref.id

    def depth(i: str) -> int:
        n, p = 0, hierarchy.parent.get(i)
        while p is not None:
            n, p = n + 1, hierarchy.parent.get(p)
        return n

    merged = [b.id for b in hierarchy.bodies if hierarchy.parent.get(b.id) is not None and hierarchy.parent[b.id] not in centres and b.id not in keep]
    drop = {i for i in craft_ids if i != craft_id}
    for body_id in sorted(merged, key=depth, reverse=True):  # moons of moons first
        if body_id == home:
            raise WindowError("the spacecraft orbits a body that is not part of this transfer")
        s, p = c.particles[particle_index(c, body_id)], c.particles[particle_index(c, hierarchy.parent[body_id])]
        total = p.m + s.m
        shift = [(s.m * (getattr(s, k) - getattr(p, k))) / total for k in ("x", "y", "z", "vx", "vy", "vz")]
        movers = [p] + ([c.particles[particle_index(c, craft_id)]] if home == hierarchy.parent[body_id] else [])
        for q in movers:
            for k, d in zip(("x", "y", "z", "vx", "vy", "vz"), shift):
                setattr(q, k, getattr(q, k) + d)
        p.m = total
        drop.add(body_id)
    for k in range(c.N - 1, -1, -1):
        if c.particles[k].name in drop:
            c.remove(k)
    select_ias15(c)
    return c


class Ephemeris:
    """States of a few bodies relative to the primary over [t0, t1]: samples of one integration, cubic Hermite between them.
    `every`: body id -> (keep only every how-manieth sample of it, until when it is needed), for bodies of very different speeds."""

    def __init__(self, sim, primary_id: str, ids: tuple, t1: float, samples: int, check=lambda: None, every: Optional[dict] = None):
        self.t0, self.t1 = sim.t, t1
        self.n = samples
        self.h = (t1 - self.t0) / samples
        guard = StepCollapseGuard()
        guard.arm(sim)
        sim.heartbeat = lambda ptr: guard.beat(ptr.contents)
        p = particle_index(sim, primary_id)
        index = [particle_index(sim, i) for i in ids]
        rows = {i: [] for i in ids}
        self.stride = {i: (every or {}).get(i, (1, t1))[0] for i in ids}
        last = {i: math.ceil(((every or {}).get(i, (1, t1))[1] - self.t0) / (self.h * self.stride[i]) - 1.0e-9) * self.stride[i] for i in ids}
        for k in range(samples + 1):
            if k % 16 == 0:
                check()
            if every is not None and not any(k % self.stride[i] == 0 and k <= last[i] for i in ids):
                continue
            coast(sim, self.t0 + self.h * k)
            q = sim.particles[p]
            for i, j in zip(ids, index):
                if every is not None and (k % self.stride[i] or k > last[i]):
                    continue
                b = sim.particles[j]
                rows[i].append(((b.x - q.x, b.y - q.y, b.z - q.z), (b.vx - q.vx, b.vy - q.vy, b.vz - q.vz)))
        self.rows = rows

    def state(self, body_id: str, t: float) -> tuple:
        rows, h = self.rows[body_id], self.h * self.stride[body_id]
        x = min(max((t - self.t0) / h, 0.0), float(len(rows) - 1))
        k = min(int(x), len(rows) - 2)
        s = x - k
        (r0, v0), (r1, v1) = rows[k], rows[k + 1]
        s2, s3 = s * s, s * s * s
        a, b, c, d = 2 * s3 - 3 * s2 + 1, (s3 - 2 * s2 + s) * h, -2 * s3 + 3 * s2, (s3 - s2) * h
        r = tuple(a * p + b * u + c * q + d * w for p, u, q, w in zip(r0, v0, r1, v1))
        a, b, c, d = (6 * s2 - 6 * s) / h, 3 * s2 - 4 * s + 1, (6 * s - 6 * s2) / h, 3 * s2 - 2 * s
        v = tuple(a * p + b * u + c * q + d * w for p, u, q, w in zip(r0, v0, r1, v1))
        return r, v


# ---------- burns at the two ends ----------
def departure_delta_v(mu: float, radius: float, v_inf: float) -> float:
    """From a circular orbit of `radius` onto the hyperbola with excess speed `v_inf`: one tangential burn."""
    return math.sqrt(v_inf * v_inf + 2.0 * mu / radius) - math.sqrt(mu / radius)


def insertion_delta_v(mu: float, periapsis: float, apoapsis: Optional[float], v_inf: float) -> float:
    """At the periapsis of the arrival hyperbola into the orbit with these apsides (no apoapsis: a flyby, no burn)."""
    if apoapsis is None:
        return 0.0
    return math.sqrt(v_inf * v_inf + 2.0 * mu / periapsis) - orbits.vis_viva_speed(mu, periapsis, 0.5 * (periapsis + apoapsis))


def parking_plane(asymptote: tuple, reference_normal: tuple) -> tuple[float, float]:
    """(inclination, node) of the orbit plane that contains the departure direction and is least inclined to the plane of
    `reference_normal` (the origin's own orbit): a tangential burn can only leave inside the parking orbit's plane."""
    s = orbits.unit(asymptote)
    n = orbits.sub(reference_normal, orbits.scale(s, orbits.dot(reference_normal, s)))
    if orbits.norm(n) < 1.0e-9 * orbits.norm(reference_normal):  # departure straight along the pole: every plane through it is equal
        n = orbits.cross(s, (1.0, 0.0, 0.0) if abs(s[0]) < 0.9 else (0.0, 1.0, 0.0))
    return orbits.plane_of(n)


# ---------- the survey ----------
@dataclass(frozen=True)
class Point:
    departure_s: float
    flight_s: float
    v_inf_departure: tuple  # vectors, relative to the origin / destination body
    v_inf_arrival: tuple
    angle_rad: float  # transfer angle
    departure_dv: float
    insertion_dv: float
    tilt_rad: float = 0.0  # inclination of the transfer orbit to the origin's orbit

    @property
    def fragility(self) -> float:
        return fragility(self.angle_rad, self.tilt_rad)

    @property
    def total(self) -> float:
        return self.departure_dv + self.insertion_dv


class Arc(NamedTuple):
    """One Lambert arc between two bodies: excess velocities at both ends (vectors, relative to the bodies) and its shape."""

    out: tuple
    into: tuple
    angle_rad: float
    tilt_rad: float  # inclination to the orbit of the body it leaves

    @property
    def fragility(self) -> float:
        return fragility(self.angle_rad, self.tilt_rad)


def arc_between(ephemeris: Ephemeris, a: str, b: str, departure_s: float, flight_s: float, mu: float) -> Optional[Arc]:
    """The arc that leaves body `a` at `departure_s` and meets body `b` after `flight_s`, in the sense of a's motion; None where none is defined."""
    r1, u1 = ephemeris.state(a, departure_s)
    r2, u2 = ephemeris.state(b, departure_s + flight_s)
    normal = orbits.cross(r1, u1)
    try:
        v1, v2 = lambert.solve(r1, r2, flight_s, mu, normal)
    except (lambert.LambertError, ArithmeticError, ValueError):
        return None
    angle = orbits.plane_angle(r1, r2)
    if orbits.dot(orbits.cross(r1, r2), normal) < 0.0:
        angle = orbits.TWO_PI - angle
    return Arc(orbits.sub(v1, u1), orbits.sub(v2, u2), angle, orbits.plane_angle(orbits.cross(r1, v1), normal))


def fragility(angle_rad: float, tilt_rad: float) -> float:
    """How many radians the plane of an arc turns per radian its transfer angle changes: tan(tilt) / |sin(angle)|. Near 180 degrees the
    burn hardly moves the arrival point across the plane, so the small displacements the other planets cause ask for a wholly
    different plane. Such a transfer looks cheap in a two-body table and cannot be flown as drawn; coplanar orbits do not suffer."""
    sine = abs(math.sin(angle_rad))
    return math.inf if sine == 0.0 else abs(math.tan(tilt_rad)) / sine


class Ends:
    """What every survey between two bodies of one primary shares: the bodies, the orbits at both ends and the model of the system.
    `request`: anything with the fields of WindowRequest that describe the two ends."""

    def __init__(self, sim, craft_ids, request, names: dict, clock, time_budget_s: float):
        self.request = request
        self._clock, self._started, self._budget = clock, clock(), time_budget_s
        hierarchy = build_hierarchy(gravitators(sim, set(craft_ids)))
        self.primary_id = common_primary(hierarchy, request.origin_id, request.destination_id, lambda i: names.get(i, i))
        self.hierarchy = hierarchy
        origin, destination = hierarchy.by_id(request.origin_id), hierarchy.by_id(request.destination_id)
        self.origin, self.destination = origin, destination
        self.model = model = simplified(sim, hierarchy, self.primary_id, craft_ids=set(craft_ids))
        self.bodies_in_model = model.N
        self.now = sim.t
        self.names = names
        primary = model.particles[particle_index(model, self.primary_id)]
        self.mu = sim.G * primary.m
        self.mu_origin, self.mu_destination = sim.G * origin.mass_kg, sim.G * destination.mass_kg
        self.parking_radius = origin.radius_m + request.parking_altitude_m
        self.periapsis = destination.radius_m + request.periapsis_altitude_m
        self.apoapsis = (None if request.capture == "none" else self.periapsis if request.capture == "circular"
                         else destination.radius_m + (request.apoapsis_altitude_m or request.periapsis_altitude_m))
        for body, radius, what in ((origin, self.parking_radius, "parking orbit"), (destination, self.apoapsis or self.periapsis, "arrival orbit")):
            if not radius < 0.5 * hierarchy.soi[body.id]:
                raise WindowError(f"the {what} does not fit well inside the sphere of influence of {names.get(body.id, body.id)} "
                                  f"({hierarchy.soi[body.id] / 1e3:.0f} km)")

    def semi_major_axis(self, body_id: str) -> float:
        """Of the body's present orbit about the primary; WindowError when it is not a closed one."""
        name = self.names.get(body_id, body_id)
        primary, q = (self.model.particles[particle_index(self.model, i)] for i in (self.primary_id, body_id))
        try:
            el = orbits.state_to_elements((q.x - primary.x, q.y - primary.y, q.z - primary.z),
                                          (q.vx - primary.vx, q.vy - primary.vy, q.vz - primary.vz), self.mu)
        except orbits.OrbitError as exc:
            raise WindowError(f"the orbit of {name} is degenerate: {exc}") from exc
        if not el.e < 1.0:
            raise WindowError(f"{name} is not on a closed orbit about {self.names.get(self.primary_id, self.primary_id)}")
        return el.a

    def check(self) -> None:
        if self._clock() - self._started > self._budget:
            raise WindowTimeout()

    def describe_departure(self, departure_s: float, v_inf: tuple) -> dict:
        """Which way the craft leaves the origin, and the parking orbit that allows it."""
        s = orbits.unit(v_inf)
        r1, u1 = self.ephemeris.state(self.origin.id, departure_s)
        i, raan = parking_plane(v_inf, orbits.cross(r1, u1))
        return {"c3M2PerS2": orbits.dot(v_inf, v_inf), "departureExcessSpeedMPerS": orbits.norm(v_inf),
                "departureAsymptote": {"longitudeDeg": math.degrees(math.atan2(s[1], s[0])) % 360.0,
                                       "latitudeDeg": math.degrees(math.asin(max(-1.0, min(1.0, s[2]))))},
                "parkingPlane": {"inclinationDeg": math.degrees(i), "raanDeg": math.degrees(raan) % 360.0}}

    def describe(self, p: Point) -> dict:
        """One transfer in full (SI, degrees)."""
        return {"departureS": p.departure_s, "arrivalS": p.departure_s + p.flight_s, "flightTimeS": p.flight_s,
                **self.describe_departure(p.departure_s, p.v_inf_departure), "arrivalExcessSpeedMPerS": orbits.norm(p.v_inf_arrival),
                "departureDeltaVMPerS": p.departure_dv, "insertionDeltaVMPerS": p.insertion_dv, "totalDeltaVMPerS": p.total,
                "transferAngleDeg": math.degrees(p.angle_rad), "arcType": "I" if p.angle_rad < math.pi else "II"}


class Survey(Ends):
    """The transfer problem between two bodies as a function of (departure time, flight time)."""

    def __init__(self, sim, craft_ids, request: WindowRequest, *, names: Optional[dict] = None, clock=time.monotonic,
                 time_budget_s: float = DEFAULT_TIME_BUDGET_S):
        super().__init__(sim, craft_ids, request, names or {}, clock, time_budget_s)
        origin, destination = self.origin, self.destination
        a1, a2 = self.semi_major_axis(origin.id), self.semi_major_axis(destination.id)
        p1, p2 = orbits.orbital_period(self.mu, a1), orbits.orbital_period(self.mu, a2)
        longest = MAX_SPAN_REVOLUTIONS * max(p1, p2)
        self.synodic_s = None if math.isclose(p1, p2, rel_tol=1e-9) else 1.0 / abs(1.0 / p1 - 1.0 / p2)
        self.hohmann = orbits.hohmann(self.mu, a1, a2)
        self.first = max(request.earliest_departure_s if request.earliest_departure_s is not None else sim.t, sim.t)
        span = request.departure_span_s or min(SYNODIC_SPAN * (self.synodic_s or math.inf), longest)
        self.last = self.first + span
        fastest = min(p1, p2)
        self.min_flight = request.min_flight_s or FLIGHT_RANGE[0] * self.hohmann.transfer_time
        if request.max_flight_s:
            self.max_flight = request.max_flight_s
        else:  # to a far planet twice the Hohmann time does not fit into one survey: end the default range where the samples end
            fits = (MAX_SAMPLES - 2) * fastest / SAMPLES_PER_REVOLUTION - (self.last - sim.t)
            longest_flight = FLIGHT_RANGE[1] * self.hohmann.transfer_time
            if fits > 1.1 * self.hohmann.transfer_time:
                longest_flight = min(longest_flight, fits)
            self.max_flight = max(longest_flight, 1.01 * self.min_flight)
        if not self.min_flight < self.max_flight:
            raise WindowError("the shortest flight time must be below the longest")
        samples = int(math.ceil((self.last + self.max_flight - sim.t) / fastest * SAMPLES_PER_REVOLUTION)) + 1
        if samples > MAX_SAMPLES:
            raise WindowError("the period is too long to analyse in one go: ask for shorter flight times or a shorter span of departures, or analyse "
                              "later, closer to the departure")
        try:
            self.ephemeris = Ephemeris(self.model, self.primary_id, (origin.id, destination.id), self.last + self.max_flight, max(samples, 32), self.check)
        except KeyError as exc:  # pragma: no cover - the bodies are never merged
            raise WindowError(f"unknown body {exc}") from exc

    def point(self, departure_s: float, flight_s: float) -> Optional[Point]:
        """The transfer that leaves at `departure_s` and takes `flight_s`; None where no arc is defined (180 degrees)."""
        arc = arc_between(self.ephemeris, self.origin.id, self.destination.id, departure_s, flight_s, self.mu)
        if arc is None:
            return None
        return Point(departure_s, flight_s, arc.out, arc.into, arc.angle_rad, departure_delta_v(self.mu_origin, self.parking_radius, orbits.norm(arc.out)),
                     insertion_delta_v(self.mu_destination, self.periapsis, self.apoapsis, orbits.norm(arc.into)), arc.tilt_rad)

    def refine(self, start: Point, steps: tuple, cost=lambda p: p.total if p.fragility < MAX_FRAGILITY else math.inf) -> Point:
        """Pattern search from a grid point to the local optimum (inside the analysed window)."""
        best, (dt, df) = start, steps
        for _ in range(200):
            improved = False
            for a, b in ((dt, 0.0), (-dt, 0.0), (0.0, df), (0.0, -df), (dt, df), (-dt, -df), (dt, -df), (-dt, df)):
                t, f = best.departure_s + a, best.flight_s + b
                if not (self.first <= t <= self.last and self.min_flight <= f <= self.max_flight):
                    continue
                p = self.point(t, f)
                if p is not None and cost(p) < cost(best):
                    best, improved = p, True
            if not improved:
                dt, df = 0.5 * dt, 0.5 * df
                if dt < 1.0e-5 * steps[0]:
                    break
        return best

    def parking_plane(self, p: Point) -> tuple[float, float]:
        r1, u1 = self.ephemeris.state(self.origin.id, p.departure_s)
        return parking_plane(p.v_inf_departure, orbits.cross(r1, u1))

    def grid(self) -> tuple[list, list, list]:
        """(departure times, flight times, rows[flight][departure] of Point or None)."""
        nd, nf = self.request.departures, self.request.flights
        departures = [self.first + (self.last - self.first) * k / (nd - 1) for k in range(nd)]
        flights = [self.min_flight + (self.max_flight - self.min_flight) * k / (nf - 1) for k in range(nf)]
        rows = []
        for f in flights:
            self.check()
            rows.append([self.point(t, f) for t in departures])
        return departures, flights, rows

    def opportunities(self, departures: list, flights: list, rows: list) -> list[Point]:
        """The local minima of the total delta-v among the transfers that can be held (`Point.fragility`), refined, cheapest first
        (distinct ones, at most MAX_OPPORTUNITIES)."""
        rows = [[p if p is not None and p.fragility < MAX_FRAGILITY else None for p in row] for row in rows]
        steps = (departures[1] - departures[0], flights[1] - flights[0])
        found = []
        for j, row in enumerate(rows):
            for k, p in enumerate(row):
                if p is None:
                    continue
                around = [rows[b][a] for b in range(max(j - 1, 0), min(j + 2, len(rows))) for a in range(max(k - 1, 0), min(k + 2, len(row)))]
                if all(q is None or q is p or q.total >= p.total for q in around):
                    found.append(p)
        found.sort(key=lambda p: p.total)
        best: list[Point] = []
        for p in found[:3 * MAX_OPPORTUNITIES]:
            self.check()
            r = self.refine(p, steps)
            if all(abs(r.departure_s - q.departure_s) > 1.5 * steps[0] or abs(r.flight_s - q.flight_s) > 1.5 * steps[1] for q in best):
                best.append(r)
        best.sort(key=lambda p: (round(p.total), p.departure_s))  # to the m/s: equal windows a synodic period apart, the next one first
        return best[:MAX_OPPORTUNITIES]


def analyse(sim, craft_ids, request: WindowRequest, *, names: Optional[dict] = None, clock=time.monotonic,
            time_budget_s: float = DEFAULT_TIME_BUDGET_S) -> dict:
    """The whole survey as plain data (`sim` is not changed)."""
    started = clock()
    survey = Survey(sim, craft_ids, request, names=names, clock=clock, time_budget_s=time_budget_s)
    departures, flights, rows = survey.grid()

    def table(value) -> list:
        return [[None if p is None else value(p) for p in row] for row in rows]

    planes = table(survey.parking_plane)

    def angles(k: int) -> list:  # 1e-4 degree is far below what a parking orbit holds
        return [[None if x is None else round(math.degrees(x[k]) % 360.0, 4) for x in row] for row in planes]

    return {
        "originBodyId": request.origin_id, "destinationBodyId": request.destination_id, "primaryBodyId": survey.primary_id,
        "analysedAtS": survey.now,
        "parkingRadiusM": survey.parking_radius, "periapsisRadiusM": survey.periapsis, "apoapsisRadiusM": survey.apoapsis, "capture": request.capture,
        "synodicPeriodS": survey.synodic_s, "hohmannFlightTimeS": survey.hohmann.transfer_time,
        "departuresS": departures, "flightTimesS": flights,
        "c3M2PerS2": table(lambda p: orbits.dot(p.v_inf_departure, p.v_inf_departure)),
        "arrivalExcessSpeedMPerS": table(lambda p: orbits.norm(p.v_inf_arrival)),
        "departureDeltaVMPerS": table(lambda p: p.departure_dv), "insertionDeltaVMPerS": table(lambda p: p.insertion_dv),
        "totalDeltaVMPerS": table(lambda p: p.total),
        "parkingInclinationDeg": angles(0), "parkingRaanDeg": angles(1),
        "opportunities": [survey.describe(p) for p in survey.opportunities(departures, flights, rows)],
        "model": {"method": "Lambert arcs about the primary between N-body positions of the bodies; patched conics at both ends",
                  "bodiesInModel": survey.bodies_in_model, "computeWallTimeS": clock() - started},
    }
