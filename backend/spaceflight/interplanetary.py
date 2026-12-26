"""Transfer design between two bodies that orbit the same primary: Earth to Mars, or one Galilean moon to another.

Method (what is computed, and with which model)
1. WINDOW (windows.py): Lambert arcs between the bodies' N-body positions give the departure and arrival times, unless the request pins
   them. The arc's excess velocity at the origin is the departure target.
2. DEPARTURE: the universe is copied and flown to the last parking revolution before the departure. For every point of that revolution
   the velocity that leads onto the hyperbola with the required excess VECTOR is a closed form (Battin), so the cheapest burn, with its
   out-of-plane part when the parking orbit does not contain the departure direction, is found by a one-dimensional search.
3. N-BODY SHOOTING: the three components of the burn (at a fixed time) are corrected by Newton iterations until the flight, integrated with every
   body's gravity on a private copy, arrives at the requested point of the destination's B-plane at the planned time: three unknowns,
   three targets. Far away the miss is measured on the straight-line approach; inside the sphere of influence on the osculating
   hyperbola; finally at the periapsis itself. The Jacobian comes from flights of a copy without other planets' moons; the last iterations
   and the final flight use the whole universe.
4. ARRIVAL: at the predicted periapsis a retrograde burn into the requested orbit (or none for a flyby); the plan is flown to the end once
   more to predict the resulting orbit and to sample the trajectory.

The plan is a PREDICTION made on copies; the live simulation is never touched and the mission is judged on the actual state (missions.py).
The same shooting designs a mid-course correction from wherever the craft is. The way past a third body is designed in gravity_assist.py.
"""
import math
import time
from dataclasses import dataclass
from typing import Callable, Optional

from backend.collisions import add_named_particle, select_ias15
from backend.spaceflight import orbits, planner, windows
from backend.spaceflight.craft import Guide, Spacecraft
from backend.spaceflight.dynamics import build_hierarchy, gravitators, particle_index, relative_state
from backend.spaceflight.planner import PlannerTimeout, PlanResult, TransferRequest, _copy, _DESIGN, _Flyer, _integrate, _unsupported, _Watch
from backend.spaceflight.drive import Drive

MAX_PARKING_ECCENTRICITY = 0.9
DEPARTURE_SAMPLES = 240  # points of the last parking revolution at which the departure burn is evaluated
LEAD_S = 120.0  # the first burn is never earlier than this after the present
MISS_TOL_M = 5.0  # B-plane distance and (arrival-time error x approach speed) of a converged plan
MAX_NEWTON = 14
MAX_FULL_ITERATIONS = 10
SLOW_SATELLITE_FRACTION = 1.0 / 40.0  # satellites of the origin with a longer period than this part of the flight stay in the reduced model
APPROACH_SOI = 1.5  # distance (in spheres of influence) from which the first stage flies on past a destination without gravity
INSIDE_SOI = 0.25
CRUISE_POINTS = 220
END_POINTS = 60  # samples of the climb out of the origin's well and of the approach, denser towards the planet
WAIT_CHUNKS = 60  # the wait before it is flown in this many pieces, so that a design can be stopped during it
REVOLUTION_POINTS = 48
VERIFY_REVOLUTIONS = 2.0
MOST_MOON_REVOLUTIONS = 1000.0  # a moon that circles more often than this during a flight is not followed (each thousand takes some seconds a flight)
MOST_LIGHT_MOON_REVOLUTIONS = 30.0
MOST_EARLY_REVOLUTIONS = 60.0  # of a moon of the body it left, while a flyby is still far ahead
NEAR_SOI = 1.2  # within this many spheres of influence of the body flown past its moons are followed
FELT_M, WORTH_A_REMARK_M = 10.0, 1.0e3  # how far a moon moves its planet: Phobos 0.2 m, the Moon 4,700 km
TRIM_STEP_M_PER_S = 1.0e-3
TRIM_SOI = 3.0  # how far from the body flown past (in its spheres of influence) the course is trimmed
MIN_CORRECTION_LEAD_S = 60.0


class NoSolution(Exception):
    """The design failed for a reason worth telling."""


# ---------- closed forms ----------
def escape_velocity(r: tuple, v_inf: tuple, mu: float) -> tuple:
    """The velocity at position `r` of the hyperbola about the centre whose outgoing excess velocity is the vector `v_inf`
    (Battin, An Introduction to the Mathematics and Methods of Astrodynamics, sec. 6.9)."""
    speed = orbits.norm(v_inf)
    rn = orbits.norm(r)
    s, u = orbits.scale(v_inf, 1.0 / speed), orbits.scale(r, 1.0 / rn)
    k = 1.0 + orbits.dot(u, s)
    if k < 1.0e-9:
        raise orbits.OrbitError("the departure direction points straight through the centre")
    d = math.sqrt(1.0 + 4.0 * mu / (rn * speed * speed * k))
    return orbits.add(orbits.scale(s, 0.5 * speed * (d + 1.0)), orbits.scale(u, 0.5 * speed * (d - 1.0)))


def approach(r: tuple, v: tuple, mu: float) -> tuple:
    """(incoming asymptote direction, B vector, excess speed, time to periapsis) of a hyperbolic state."""
    el = orbits.state_to_elements(r, v, mu)
    if not el.e > 1.0:
        raise orbits.OrbitError("not a hyperbolic approach")
    h = orbits.cross(r, v)
    v_inf = math.sqrt(-mu / el.a)
    p, q, w = orbits.perifocal_axes(el.i, el.raan, el.argp)
    s = orbits.add(orbits.scale(p, 1.0 / el.e), orbits.scale(q, math.sqrt(1.0 - 1.0 / (el.e * el.e))))
    b = orbits.scale(orbits.cross(s, w), orbits.norm(h) / v_inf)
    return s, b, v_inf, -orbits.time_since_periapsis(el, mu)


def time_to_periapsis(r: tuple, v: tuple, mu: float, bound: bool) -> float:
    """Time to the periapsis (negative: since). `bound`: the way there may be an ellipse, whose nearest periapsis counts."""
    if not bound:
        return approach(r, v, mu)[3]
    el = orbits.state_to_elements(r, v, mu)
    since = orbits.time_since_periapsis(el, mu)
    if el.e < 1.0:
        period = orbits.orbital_period(mu, el.a)
        return period - since if since > 0.5 * period else -since
    return -since


def aim_point(s: tuple, v_inf: float, mu: float, periapsis: float, pole: tuple) -> tuple:
    """The B vector of the approach along `s` with this periapsis radius whose orbit normal is as close to `pole` as the approach allows."""
    n = orbits.sub(pole, orbits.scale(s, orbits.dot(pole, s)))
    if orbits.norm(n) < 1.0e-6 * orbits.norm(pole):
        n = orbits.cross(s, (1.0, 0.0, 0.0) if abs(s[0]) < 0.9 else (0.0, 1.0, 0.0))
    b = periapsis * math.sqrt(1.0 + 2.0 * mu / (periapsis * v_inf * v_inf))
    return orbits.scale(orbits.cross(s, orbits.unit(n)), b)


def _solve3(m: list, b: tuple) -> tuple:
    """Solve a 3x3 system (rows `m`) by elimination with pivoting."""
    a = [[*row, x] for row, x in zip(m, b)]
    for i in range(3):
        k = max(range(i, 3), key=lambda j: abs(a[j][i]))
        a[i], a[k] = a[k], a[i]
        if abs(a[i][i]) < 1.0e-300:
            raise NoSolution("the flight does not respond to the burn")
        for j in range(3):
            if j != i:
                f = a[j][i] / a[i][i]
                a[j] = [x - f * y for x, y in zip(a[j], a[i])]
    return tuple(a[i][3] / a[i][i] for i in range(3))


# ---------- shooting ----------
@dataclass(frozen=True)
class Target:
    """Where the flight must arrive: a periapsis about `body_id` with this radius at this time, turning about `pole`."""

    body_id: str
    periapsis_m: float
    time_s: float
    pole: tuple
    soi_m: float
    bound: bool = False  # the way there is an ellipse about `body_id` (homeward.py), not a hyperbola


class Shooter:
    """Newton iterations on the three VNB components of one burn at a fixed time, flown on copies of a model of the universe."""

    def __init__(self, flyer: _Flyer, propellant: float, node_s: float, mode: str, reference_id: str, target: Target, g: float,
                 watch: _Watch, check: Callable[[], None]):
        self.flyer, self.propellant, self.node_s, self.mode, self.reference_id = flyer, propellant, node_s, mode, reference_id
        self.target, self.g, self.watch, self.check = target, g, watch, check
        self.flights = 0
        self.v_inf = None  # approach speed, from the last flight
        self.direction = self.late = None  # of the approach, and how much later than planned it arrives [s]; from the last flight
        self.speed = None  # the approach speed that fixes when a stage measures: constant during a stage, or its flights would not be comparable
        self.encode = lambda x: x  # unknowns -> VNB components of the burn
        self.aside = (0.0, 0.0, 0.0)  # a shift of the aim point [m], in the coordinates of `miss`

    def fly(self, model, x: tuple, until: float):
        self.check()
        self.flights += 1
        s = _begin(model, self.watch)
        self.flyer.burn(s, self.propellant, self.node_s, self.mode, self.reference_id, self.encode(x))
        return _onward(model, s, until)

    def relative(self, s) -> tuple:
        c, d = s.particles[particle_index(s, self.flyer.craft_id)], s.particles[particle_index(s, self.target.body_id)]
        r, v = relative_state(c, d)
        return r, v, self.g * (d.m + c.m)

    def miss(self, model, x: tuple, stage: str) -> tuple:
        """The vector the iterations drive to zero [m]: offset in the B-plane plus (arrival-time error) x (approach velocity)."""
        t = self.target
        speed = self.speed
        if stage == "far":
            return self._far_miss(model, x)
        if stage == "inside":
            before = INSIDE_SOI * t.soi_m / speed
        else:
            before = 0.0
        s = self.fly(model, x, max(t.time_s - before, self._after_burn(self.encode(x))))
        r, v, mu = self.relative(s)
        direction, b, v_inf, to_periapsis = approach(r, v, mu)
        self.v_inf = v_inf
        self.direction, self.late = direction, (late := s.t + to_periapsis - t.time_s)
        return orbits.sub(orbits.add(orbits.sub(b, aim_point(direction, v_inf, mu, t.periapsis_m, t.pole)), orbits.scale(direction, late * v_inf)), self.aside)

    def _far_miss(self, model, x: tuple) -> tuple:
        """The miss at the arrival time past a destination that does not attract: the smooth problem two-body theory solves (Lambert's).
        With its pull the miss would jump about while the craft still passes at a few spheres of influence, worst among moons."""
        t = self.target
        s = self.fly(model, x, max(t.time_s - APPROACH_SOI * t.soi_m / self.speed, self._after_burn(self.encode(x))))
        mu = self.relative(s)[2]
        s.particles[particle_index(s, t.body_id)].m = 0.0  # it keeps its own path: that does not depend on its mass
        select_ias15(s)
        _integrate(s, t.time_s)
        r, v, _ = self.relative(s)
        self.v_inf, self.direction = orbits.norm(v), orbits.unit(v)
        self.late = -orbits.dot(r, self.direction) / self.v_inf
        return orbits.sub(r, aim_point(self.direction, self.v_inf, mu, t.periapsis_m, t.pole))

    def _after_burn(self, x: tuple) -> float:
        if self.mode != "finite":
            return self.node_s
        f = self.flyer
        return f.drive.window(orbits.norm(x), self.node_s, True, self.propellant).end_s

    def jacobian(self, model, x: tuple, base: tuple, stage: str, step: float) -> list:
        columns = []
        for k in range(3):
            y = tuple(c + (step if j == k else 0.0) for j, c in enumerate(x))
            columns.append(orbits.scale(orbits.sub(self.miss(model, y, stage), base), 1.0 / step))
        return [[columns[k][i] for k in range(3)] for i in range(3)]

    def solve(self, model, x: tuple, stage: str, tolerance: float, step: float, max_change: float) -> tuple:
        """(burn, Jacobian). Damped Newton: a step that makes the miss larger is halved."""
        self.speed = self.v_inf
        miss = self.miss(model, x, stage)
        size = orbits.norm(miss)
        jac = None
        for _ in range(MAX_NEWTON):
            if size <= tolerance and jac is not None:
                return x, jac
            jac = self.jacobian(model, x, miss, stage, step)
            if size <= tolerance:
                return x, jac
            d = _solve3(jac, orbits.scale(miss, -1.0))
            length = orbits.norm(d)
            if length > max_change:
                d = orbits.scale(d, max_change / length)
            for _halving in range(8):
                y = orbits.add(x, d)
                try:
                    new = self.miss(model, y, stage)
                except orbits.OrbitError:  # no longer an approach at all: too far
                    d = orbits.scale(d, 0.5)
                    continue
                if orbits.norm(new) < size:
                    break
                d = orbits.scale(d, 0.5)
            else:
                if size <= 100.0 * tolerance:
                    return x, jac
                raise NoSolution(f"the shooting stopped improving {size / 1e3:.0f} km from the aim point")
            x, miss, size = y, new, orbits.norm(new)
            step = max(min(step, 0.1 * orbits.norm(d)), 1.0e-6)
        if size <= 100.0 * tolerance:
            return x, jac
        raise NoSolution(f"the shooting did not converge ({size / 1e3:.0f} km from the aim point)")

    def polish(self, model, x: tuple, jac: list, stage: str, tolerance: float) -> tuple[tuple, float]:
        """Iterations on `model` with a Jacobian from a simpler one: (burn, remaining miss)."""
        best = (math.inf, x)
        self.speed = self.v_inf
        for _ in range(MAX_FULL_ITERATIONS):
            miss = self.miss(model, x, stage)
            size = orbits.norm(miss)
            if size < best[0]:
                best = (size, x)
            if size <= tolerance or size > 4.0 * best[0]:
                break
            x = orbits.sub(x, _solve3(jac, miss))
        return best[1], best[0]


class Homing(Shooter):
    """The shooter for a fall towards `target.body_id` on an ellipse. "far": measured half-way, where the satellite no longer matters much; every
    other stage at the planned time of the periapsis."""

    def miss(self, model, x: tuple, stage: str) -> tuple:
        """The vector the iterations drive to zero [m]: periapsis distance and plane, from the angular momentum, plus (lateness) x (speed there)."""
        t = self.target
        after = self._after_burn(self.encode(x))
        s = self.fly(model, x, max(after, after + 0.5 * (t.time_s - after) if stage == "far" else t.time_s))
        r, v, mu = self.relative(s)
        el = orbits.state_to_elements(r, v, mu)
        up = orbits.unit(r)
        n = orbits.unit(orbits.sub(t.pole, orbits.scale(up, orbits.dot(t.pole, up))))  # as close to the pole as a path through `r` can turn
        h = math.sqrt(mu * t.periapsis_m * (1.0 + el.e))
        late = s.t + time_to_periapsis(r, v, mu, True) - t.time_s
        return orbits.add(orbits.scale(orbits.sub(orbits.cross(r, v), orbits.scale(n, h)), 2.0 * t.periapsis_m / h),
                          orbits.scale(up, late * h / t.periapsis_m))


# ---------- design ----------
def supports(hierarchy, origin_id: Optional[str], destination_id: str) -> bool:
    """Whether the two bodies orbit the same primary (the case this module designs)."""
    a = hierarchy.parent.get(origin_id)
    return a is not None and origin_id != destination_id and hierarchy.parent.get(destination_id) == a


def design(sim, craft_id: str, craft: Spacecraft, craft_ids: set, request: TransferRequest, *, pending_nodes: int = 0,
           time_budget_s: float = planner.DEFAULT_TIME_BUDGET_S, clock=time.monotonic, names: Optional[dict] = None) -> PlanResult:
    """The transfer planner for every supported kind of mission: to a satellite of the body the craft orbits (planner.py), to a body with
    the same primary (here), or back from a satellite to the body it orbits (homeward.py). Same contract as `planner.design_transfer`."""
    hierarchy = build_hierarchy(gravitators(sim, craft_ids))
    try:
        p = sim.particles[particle_index(sim, craft_id)]
    except KeyError:
        return _unsupported("the spacecraft no longer exists")
    origin = hierarchy.reference_for((p.x, p.y, p.z))
    home = origin is not None and hierarchy.parent.get(origin.id) == request.destination_id
    if request.via_id is not None and (origin is None or not supports(hierarchy, origin.id, request.destination_id)):
        return _unsupported("flying past another body belongs to a transfer between two bodies that orbit the same one")
    if origin is None or not (home or supports(hierarchy, origin.id, request.destination_id)):
        if request.departure_s is not None or request.arrival_s is not None:
            return _unsupported("a launch window belongs to a transfer between two bodies that orbit the same one; give a flight time or an earliest departure instead")
        return planner.design_transfer(sim, craft_id, craft, craft_ids, request, pending_nodes=pending_nodes, time_budget_s=time_budget_s,
                                       clock=clock, names=names)
    try:
        from backend.spaceflight import gravity_assist, homeward  # they are built on this module

        solve = homeward.design if home else gravity_assist.design if request.via_id is not None else _design
        return solve(sim, craft_id, craft, craft_ids, request, hierarchy, origin, pending_nodes, time_budget_s, clock, names or {})
    except (PlannerTimeout, windows.WindowTimeout):
        return PlanResult("no_solution", (f"planning exceeded its {time_budget_s:g} s time budget. Waiting in a low parking orbit for a distant "
                                          "launch window is what takes long: advance the simulation closer to the departure and design again",))
    except NoSolution as exc:
        return PlanResult("no_solution", (str(exc),))
    except windows.WindowError as exc:
        return _unsupported(str(exc))
    finally:
        _DESIGN.watch = None


def escape_burn(q: tuple, u: tuple, mu: float, v_inf: tuple, radius: float) -> Optional[tuple]:
    """The change of the velocity `u` at `q` that gives the excess velocity `v_inf`; None when the way out would first go through the body."""
    try:
        w = escape_velocity(q, v_inf, mu)
    except orbits.OrbitError:
        return None
    if orbits.dot(q, w) < 0.0 and orbits.state_to_elements(q, w, mu).periapsis <= radius:
        return None
    return orbits.sub(w, u)


def _departure_burn(r: tuple, v: tuple, mu: float, v_inf: tuple, radius: float, period: float) -> tuple:
    """(wait, burn in VNB) of the cheapest single burn within one parking revolution that gives the excess velocity `v_inf`."""
    def cost(wait: float) -> tuple:
        q, u = orbits.propagate_kepler(r, v, mu, wait)
        d = escape_burn(q, u, mu, v_inf, radius)
        if d is None:
            return math.inf, None
        axes = orbits.vnb_axes(q, u)
        return orbits.norm(d), tuple(orbits.dot(d, a) for a in axes)

    best = min(((cost(period * k / DEPARTURE_SAMPLES)[0], period * k / DEPARTURE_SAMPLES) for k in range(DEPARTURE_SAMPLES)), key=lambda c: c[0])
    if not math.isfinite(best[0]):
        raise NoSolution("no point of the parking orbit leads onto the departure hyperbola")
    lo, hi = best[1] - period / DEPARTURE_SAMPLES, best[1] + period / DEPARTURE_SAMPLES
    for _ in range(60):
        a, b = lo + 0.382 * (hi - lo), lo + 0.618 * (hi - lo)
        if cost(a)[0] < cost(b)[0]:
            hi = b
        else:
            lo = a
    wait = 0.5 * (lo + hi)
    if wait < 0.0:
        wait += period
    return wait, cost(wait)[1]


def _reduced_model(sim, hierarchy, primary_id: str, origin_id: str, craft_ids: set, craft_id: str, flight_s: float):
    """The universe without what hardly matters on the way but costs time: other bodies' moons, and fast moons of the origin."""
    keep = set()
    by_id = {b.id: b for b in hierarchy.bodies}
    for b in hierarchy.bodies:
        if hierarchy.parent.get(b.id) == origin_id:
            d = math.dist(b.position, by_id[origin_id].position)
            if orbits.orbital_period(sim.G * (by_id[origin_id].mass_kg + b.mass_kg), d) > SLOW_SATELLITE_FRACTION * flight_s:
                keep.add(b.id)
    return windows.simplified(sim, hierarchy, primary_id, keep=keep, craft_ids=craft_ids, craft_id=craft_id)


@dataclass(frozen=True)
class Staged:
    """A flight past a third body in three pictures of the same universe, because following every moon for years is what takes long. It begins in
    `start`, where moons that do not matter yet are mass in their planets. Near the body flown past it goes on among all of them: `complete`, which was
    flown there once (it does not feel the spacecraft). Behind it, from `leave_s` on, only the moons in `keep` are followed, the destination's."""

    start: object
    complete: object  # at the time it takes over; None: `start` is complete itself
    leave_s: float
    primary_id: str
    keep: frozenset
    craft_id: str
    watch: _Watch

    @property
    def N(self) -> int:
        return self.start.N if self.complete is None else self.complete.N + 1

    def exchange(self, s, until: float):
        if self.complete is not None and s.t < self.complete.t <= until:
            _integrate(s, self.complete.t)
            c = s.particles[particle_index(s, self.craft_id)]
            s = _copy(self.complete, self.watch)
            add_named_particle(s, self.craft_id, m=c.m, r=c.r, x=c.x, y=c.y, z=c.z, vx=c.vx, vy=c.vy, vz=c.vz)
            select_ias15(s)
        if s.t < self.leave_s <= until:
            _integrate(s, self.leave_s)
            try:
                s = windows.simplified(s, build_hierarchy(gravitators(s, {self.craft_id})), self.primary_id, keep=self.keep, craft_id=self.craft_id)
            except windows.WindowError as exc:  # it orbits one of the moons that are about to go: no way past
                raise orbits.OrbitError(str(exc)) from exc
            self.watch.attach(s)
        return s


def _begin(model, watch: _Watch):
    """A copy to fly, of a universe or of the first picture of a staged one."""
    return _copy(model.start if isinstance(model, Staged) else model, watch)


def _onward(model, s, until: float):
    """Integrate `s`, which was begun from `model`, to `until`. Returns the simulation it ends in: with a staged model perhaps another one."""
    if isinstance(model, Staged):
        s = model.exchange(s, until)
    _integrate(s, until)
    return s


def models(sim, primary_id: str, near_id: str, dest_id: str, craft_ids: set, craft_id: str, until_s: float, watch: _Watch, name, *,
           via: Optional[Target] = None, excess: float = 0.0, start_s: float = 0.0, left_id: Optional[str] = None) -> tuple:
    """(model of the last iterations and of the flight that becomes the plan, simpler one for the first iterations, remarks) for a flight that ends at
    `until_s`; `via`: on the way past this body, with the `excess` speed, begun at `start_s`, or before that from `left_id`. The first model is the whole universe but
    for moons that circle too often during the flight to be followed, and those that do not move their planet and still set the pace (Phobos): they
    are merged into their planets. The moons of `near_id`, which the spacecraft is at, stay all the same if they move it: without the Moon, Earth
    is 1.2 % heavier and a parking orbit runs ahead."""
    if sim.N <= planner.REDUCED_MODEL_ABOVE:
        return sim, sim, []
    join_s, leave_s = sim.t, until_s
    if via is not None:
        near = NEAR_SOI * via.soi_m / excess
        leave_s = via.time_s + min(near, 0.25 * (until_s - via.time_s))
        if via.time_s - near > max(start_s, sim.t) + 86400.0:
            join_s = via.time_s - near
    visited = {near_id, dest_id} | ({via.body_id} if via is not None else set())
    hierarchy = build_hierarchy(gravitators(sim, craft_ids))
    by_id, moons, followed, early, gone = {b.id: b for b in hierarchy.bodies}, 0, set(), set(), {}
    for b in hierarchy.bodies:
        centre = by_id.get(hierarchy.parent.get(b.id))
        if centre is None or centre.id == primary_id:
            continue
        moons += 1
        distance, total = math.dist(b.position, centre.position), centre.mass_kg + b.mass_kg
        moves = distance * b.mass_kg / total  # the planet, off the centre of mass of both
        period = orbits.orbital_period(sim.G * total, distance)
        here = centre.id == near_id and moves > FELT_M
        if here or (centre.id == left_id and join_s - sim.t < MOST_EARLY_REVOLUTIONS * period):
            early.add(b.id)
        most = MOST_MOON_REVOLUTIONS if moves > FELT_M else MOST_LIGHT_MOON_REVOLUTIONS
        if (until_s if centre.id == dest_id else leave_s) - sim.t < most * period or (here and join_s == sim.t):
            followed.add(b.id)
        elif centre.id in visited and moves > WORTH_A_REMARK_M:
            gone.setdefault(centre.id, []).append(b.id)
    remarks = [f"this flight is too long to follow {_and([name(i) for i in ids])} round {name(planet)}: the plan has the mass there in {name(planet)}. Check the course on the way"
               for planet, ids in gone.items()]

    def picture(keep: set, with_craft: bool = True):
        s = windows.simplified(sim, hierarchy, primary_id, keep=keep, craft_ids=craft_ids, craft_id=craft_id if with_craft else None)
        watch.attach(s)
        return s

    if via is None:
        full = sim if len(followed) == moons else picture(followed)
        reduced = _reduced_model(sim, hierarchy, primary_id, near_id, craft_ids, craft_id, until_s - sim.t)
        watch.attach(reduced)
        return full, full if reduced.N == full.N else reduced, remarks
    keep = frozenset(i for i in followed if hierarchy.parent[i] == dest_id)
    if join_s == sim.t:
        start, complete = picture(followed), None
    else:
        start, complete = picture(early), picture(followed, with_craft=False)
        _integrate(complete, join_s)
    return Staged(start, complete, leave_s, primary_id, keep, craft_id, watch), start, remarks


def _and(words: list) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _leave(shooter: Shooter, model, r: tuple, v: tuple, start_s: float, mu: float, v_inf: tuple, radius: float, period: float,
           tolerance: float) -> tuple:
    """Set up a departure from the parking orbit (r, v) at `start_s`: the node time and the excess-velocity vector that passes the
    destination within `tolerance` (a fraction of its sphere of influence). From here on the shooter's unknown is that vector: the arrival point answers
    to it almost linearly, while the components of a burn at one point of a tilted parking orbit all do nearly the same thing. When the
    corrected vector is known, the cheapest point of the orbit to leave from is looked for again."""
    wait, burn = _departure_burn(r, v, mu, v_inf, radius, period)
    for _ in range(2):
        shooter.node_s = start_s + wait
        if wait < shooter._after_burn(burn) - shooter.node_s + 1.0:  # a centred burn would begin before the copy's present: one revolution later
            shooter.node_s += period
        q, u = orbits.propagate_kepler(r, v, mu, shooter.node_s - start_s)
        axes = orbits.vnb_axes(q, u)

        def encode(y: tuple, q=q, u=u, axes=axes) -> tuple:
            d = orbits.sub(escape_velocity(q, y, mu), u)
            return tuple(orbits.dot(d, a) for a in axes)

        shooter.encode = encode
        v_inf, _ = shooter.solve(model, v_inf, "far", tolerance, 0.5, 1500.0)
        burn = encode(v_inf)
        wait, better = _departure_burn(r, v, mu, v_inf, radius, period)
        if orbits.norm(better) > orbits.norm(burn) - 0.5:  # the point of departure was already the best one (to 0.5 m/s)
            break
    return v_inf


def _shoot(shooter: Shooter, reduced, full, x: tuple, close: bool) -> tuple[tuple, float]:
    """The unknowns that hit the target in the full universe, and what is left of the miss [m]."""
    soi = shooter.target.soi_m
    if not close:
        x, _ = shooter.solve(reduced, x, "far", 0.02 * soi, 0.5, 2000.0)
    x, _ = shooter.solve(reduced, x, "inside", 2.0e4, 0.05, 500.0)
    x, jac = shooter.solve(reduced, x, "periapsis", MISS_TOL_M, 0.01, 100.0)
    if reduced is full:
        return x, orbits.norm(shooter.miss(full, x, "periapsis"))
    x, miss = shooter.polish(full, x, jac, "inside", 1.0e3)
    return shooter.polish(full, x, jac, "periapsis", MISS_TOL_M)


@dataclass(frozen=True)
class Parking:
    """The bound orbit about `origin` from which a transfer starts, at the present."""

    r: tuple
    v: tuple
    mu: float
    elements: orbits.Elements
    period: float


def parking_orbit(sim, craft_id: str, craft: Spacecraft, request: TransferRequest, hierarchy, origin, pending_nodes: int, name) -> tuple:
    """(Parking, None), or (None, the answer that says why no transfer can start here)."""
    def no(why: str) -> tuple:
        return None, _unsupported(why)

    if pending_nodes:
        return no("the spacecraft has pending manoeuvre nodes: remove them (or let them execute) before designing a transfer")
    if not craft.has_engine or craft.total_propellant_kg <= 0.0:
        return no("the spacecraft has no usable propulsion (specific impulse and propellant are needed)")
    if request.burn_mode == "finite" and not craft.active_thrust_n > 0.0:
        return no("finite burns need a thrust above zero")
    p = sim.particles[particle_index(sim, craft_id)]
    mu = sim.G * (origin.mass_kg + p.m)
    r, v = orbits.sub((p.x, p.y, p.z), origin.position), orbits.sub((p.vx, p.vy, p.vz), origin.velocity)
    try:
        el = orbits.state_to_elements(r, v, mu)
    except orbits.OrbitError as exc:
        return no(f"the spacecraft's orbit about {name(origin.id)} is degenerate: {exc}")
    if not el.e < MAX_PARKING_ECCENTRICITY:
        return no(f"a bound parking orbit about {name(origin.id)} is needed (eccentricity {el.e:.3f} >= {MAX_PARKING_ECCENTRICITY})")
    if not el.periapsis > origin.radius_m:
        return no(f"the present orbit meets the surface of {name(origin.id)}: raise its periapsis first")
    if not el.apoapsis < 0.5 * hierarchy.soi[origin.id]:
        return no(f"the parking orbit reaches too far out of the sphere of influence of {name(origin.id)}")
    return Parking(r, v, mu, el, orbits.orbital_period(mu, el.a)), None


def wait_in_orbit(parked, t0: float, start: float, period: float, check, sample) -> None:
    """Fly the copy to `start`. The planned path begins one revolution before that: until then the craft goes round its present orbit, perhaps
    hundreds of times."""
    begin = max(t0, start - period)
    for k in range(1, WAIT_CHUNKS + 1):
        check()
        _integrate(parked, t0 + (begin - t0) * k / WAIT_CHUNKS)
    sample(parked)
    for k in range(1, REVOLUTION_POINTS + 1):
        _integrate(parked, begin + (start - begin) * k / REVOLUTION_POINTS)
        sample(parked)


def affordable(craft: Spacecraft, request: TransferRequest, dv: float, period: float) -> Optional[PlanResult]:
    """Whether the spacecraft can make the departure burn at all: raises NoSolution, or returns the answer that says why not."""
    capacity = Drive.of(craft).capacity(craft.total_propellant_kg)
    if dv > capacity:
        raise NoSolution(f"the departure alone needs {dv / 1e3:.2f} km/s and the spacecraft can deliver {capacity / 1e3:.2f} km/s: "
                         "use more propellant, a better engine or a cheaper window")
    if request.burn_mode == "finite":
        duration = Drive.of(craft).window(dv, 0.0, False, craft.total_propellant_kg).end_s
        if duration > 0.25 * period:
            return _unsupported(f"the thrust is too low for a single departure burn: it would last {duration:.0f} s, more than a quarter of the "
                                f"{period:.0f} s parking orbit (large gravity losses). Use more thrust or impulsive burns")
    return None


def _design(sim, craft_id: str, craft: Spacecraft, craft_ids: set, request: TransferRequest, hierarchy, origin, pending_nodes: int,
            time_budget_s: float, clock, names: dict) -> PlanResult:
    started = clock()

    def name(i) -> str:
        return names.get(i, i)

    orbit, refused = parking_orbit(sim, craft_id, craft, request, hierarchy, origin, pending_nodes, name)
    if refused is not None:
        return refused
    dest = hierarchy.by_id(request.destination_id)
    primary_id = hierarchy.parent[origin.id]
    g, t0, mu, parking, period = sim.G, sim.t, orbit.mu, orbit.elements, orbit.period
    watch = _DESIGN.watch = _Watch(clock, started, time_budget_s)

    def check() -> None:
        if watch.expired or clock() - started > time_budget_s:
            raise PlannerTimeout()

    # ---- 1. the window ----
    earliest = max(t0 + LEAD_S, request.earliest_departure_s if request.earliest_departure_s is not None else -math.inf)
    pinned = request.departure_s is not None
    leave_s = request.departure_s
    if pinned and leave_s < t0 + LEAD_S:  # a window that opens now is flown on the first parking revolution
        if leave_s < t0 - period:
            return _unsupported("the requested departure has passed; choose a later one")
        leave_s = t0 + LEAD_S
    if request.arrival_s is not None and not pinned:
        return _unsupported("an arrival time needs a departure time")
    flight = None
    if pinned and request.arrival_s is not None:
        flight = request.arrival_s - leave_s
        if not flight > 0.0:
            return _unsupported("the arrival must be after the departure")
    elif request.transfer_time_s is not None:
        flight = request.transfer_time_s
    survey = windows.Survey(sim, craft_ids, windows.WindowRequest(
        origin.id, dest.id, parking.a - origin.radius_m, request.periapsis_altitude_m, request.capture, request.apoapsis_altitude_m,
        earliest_departure_s=leave_s if pinned else earliest, departure_span_s=2.0 * period if pinned else None,
        min_flight_s=None if flight is None else 0.999 * flight, max_flight_s=None if flight is None else 1.001 * flight),
        names=names, clock=clock, time_budget_s=time_budget_s)
    if pinned and flight is not None:
        point = survey.point(leave_s, flight)
        if point is None:
            raise NoSolution("the transfer angle is 180 degrees, where the plane of the transfer is undefined: move the departure or arrival by a day")
    else:
        departures, flights, rows = survey.grid()
        found = survey.opportunities(departures, flights, rows)
        if not found:
            raise NoSolution("no transfer was found in the period searched")
        point = found[0]
    window = survey.describe(point)
    arrival = point.departure_s + point.flight_s
    v_inf_arrival = orbits.norm(point.v_inf_arrival)

    # ---- 2. to the last parking revolution before the departure ----
    parked = _copy(sim, watch)
    trajectory: list = []
    sample = sampler(trajectory, (craft_id, origin.id, dest.id, primary_id))
    start = max(point.departure_s - 0.5 * period, t0 + LEAD_S)
    wait_in_orbit(parked, t0, start, period, check, sample)
    r_c, v_c = relative_state(parked.particles[particle_index(parked, craft_id)], parked.particles[particle_index(parked, origin.id)])
    period = orbits.orbital_period(mu, orbits.state_to_elements(r_c, v_c, mu).a)
    _, burn = _departure_burn(r_c, v_c, mu, point.v_inf_departure, origin.radius_m, period)
    impulsive_estimate = orbits.norm(burn)
    refused = affordable(craft, request, impulsive_estimate, period)
    if refused is not None:
        return refused
    flyer = _Flyer(craft_id, craft, request.separate)

    # ---- 3. shooting ----
    pole = orbits.cross(orbits.sub(dest.position, hierarchy.by_id(primary_id).position), orbits.sub(dest.velocity, hierarchy.by_id(primary_id).velocity))
    if request.direction == "retrograde":
        pole = orbits.scale(pole, -1.0)
    periapsis = dest.radius_m + request.periapsis_altitude_m
    target = Target(dest.id, periapsis, arrival, pole, hierarchy.soi[dest.id])
    full, reduced, remarks = models(parked, primary_id, origin.id, dest.id, craft_ids, craft_id, parked.t + point.flight_s, watch, name)
    shooter = Shooter(flyer, craft.total_propellant_kg, start, request.burn_mode, origin.id, target, g, watch, check)
    shooter.v_inf = shooter.speed = v_inf_arrival
    try:
        v_inf = _leave(shooter, reduced, r_c, v_c, start, mu, point.v_inf_departure, origin.radius_m, period, 0.02 * target.soi_m)
        v_inf, miss = _shoot(shooter, reduced, full, v_inf, close=True)
        node, burn = shooter.node_s, shooter.encode(v_inf)
    except NoSolution as exc:
        if point.fragility < windows.MAX_FRAGILITY:
            raise
        raise NoSolution(f"the transfer angle of this window ({math.degrees(point.angle_rad):.1f} deg) is so close to 180 degrees that the burn cannot "
                         "hold the arrival point: move the departure or the arrival by a week or two") from exc
    if miss > max(1.0e4, 1.0e-3 * periapsis):
        raise NoSolution(f"the shooting did not converge ({miss / 1e3:.0f} km from the aim point)")

    # ---- 4. arrival, and the final flight ----
    nodes = [{"role": "departure", "label": f"Departure burn to {name(dest.id)}", "epochS": node, "mode": request.burn_mode, "referenceBodyId": origin.id,
              "progradeMPerS": burn[0], "normalMPerS": burn[1], "radialMPerS": burn[2]}]
    final = _arrive(full, flyer, craft, nodes, target, request, dest, name, origin.id, g, watch, check, sample, trajectory)
    nodes = final["nodes"]
    reasons = [*_warnings(final, all(final["feasible"])), *remarks]
    dv_total = orbits.norm(burn) + sum(_size(n) for n in nodes if n["role"] == "insertion")
    if point.fragility > windows.MAX_FRAGILITY:
        reasons.append(f"the transfer angle of this window ({math.degrees(point.angle_rad):.1f} deg) is close to 180 degrees, where its plane turns with every "
                       f"small change: the two burns cost {dv_total:.0f} m/s, not the {point.total:.0f} m/s of the survey. Move the "
                       "departure or the arrival by a week or two")
    plan = describe(
        "interplanetary", "Lambert launch window refined by three-dimensional N-body shooting on a copy of this universe (REBOUND IAS15)",
        craft, request, final, target, origin, dest, primary_id, shooter, miss, orbit, period, g, t0, reasons,
        leaving_soi=hierarchy.soi[origin.id], bodies=full.N - 1, reduced=reduced is not full, seconds=clock() - started,
        mismatch=math.asin(min(1.0, abs(orbits.dot(orbits.unit(point.v_inf_departure), orbits.unit(orbits.cross(r_c, v_c)))))),
        patched={
            "note": "two-body estimate (Lambert arc about the primary, hyperbolas at both ends, impulsive burns)",
            "departureDeltaVMPerS": impulsive_estimate, "transferTimeS": point.flight_s, "coplanarDepartureDeltaVMPerS": point.departure_dv,
            "insertionDeltaVMPerS": point.insertion_dv, "hohmannTransferTimeS": survey.hohmann.transfer_time})
    plan["window"] = window
    return PlanResult("ok", tuple(reasons), plan, tuple(trajectory), tuple(nodes))


def sampler(trajectory: list, ids: tuple):
    """What the planned path is drawn from: called with a simulation, it adds the row (t, position of each of these) to `trajectory`."""
    def sample(s) -> None:
        trajectory.append((s.t, *((b.x, b.y, b.z) for b in (s.particles[particle_index(s, i)] for i in ids))))
    return sample


def describe(kind: str, method: str, craft: Spacecraft, request: TransferRequest, final: dict, target: Target, origin, dest, primary_id, shooter: Shooter,
             miss: float, orbit: Parking, period: float, g: float, t0: float, reasons, *, leaving_soi: float, bodies: int, reduced: bool, seconds: float, mismatch: float,
             patched: dict) -> dict:
    """The plan as it is stored and shown, from the final flight."""
    first = final["nodes"][0]
    insertion = next((n for n in final["nodes"] if n["role"] == "insertion"), None)
    node, parking = first["epochS"], orbit.elements
    dv_departure, dv_insertion = _size(first), 0.0 if insertion is None else _size(insertion)
    r_p, v_p = final["periapsisState"]
    mu_dest = g * (dest.mass_kg + final["massAtArrivalKg"])
    speed = orbits.norm(v_p)
    rp = orbits.state_to_elements(r_p, v_p, mu_dest).periapsis
    return {
        "kind": kind,
        "model": {
            "method": method, "bodiesInFinalFlight": bodies, "reducedModelForBracketing": reduced, "burnModel": request.burn_mode,
            "trialFlights": shooter.flights, "rootIterations": shooter.flights // 4, "periapsisResidualM": abs(rp - target.periapsis_m), "aimPointMissM": miss,
            "planningWallTimeS": seconds},
        "originBodyId": origin.id, "destinationBodyId": dest.id, "primaryBodyId": primary_id, "designedAtS": t0,
        "parkingOrbit": {"radiusM": parking.a, "eccentricity": parking.e, "periodS": period, "speedMPerS": orbits.circular_speed(orbit.mu, parking.a),
                         "planeMismatchDeg": math.degrees(mismatch)},
        "patchedConic": patched,
        "departure": {"epochS": node, "ignitionS": final["windows"][0][0], "cutoffS": final["windows"][0][1], "deltaVMPerS": dv_departure,
                      "deliveredDeltaVMPerS": final["delivered"][0], "mode": request.burn_mode, "referenceBodyId": origin.id,
                      "propellantKg": final["propellantUsedKg"][0], "c3M2PerS2": final["c3"], "sphereOfInfluenceM": leaving_soi},
        "arrival": {"epochS": final["periapsisTimeS"], "transferTimeS": final["periapsisTimeS"] - node, "periapsisRadiusM": rp,
                    "periapsisAltitudeM": rp - dest.radius_m, "periapsisSpeedMPerS": speed, "direction": request.direction,
                    "inclinationToDestinationOrbitDeg": math.degrees(orbits.plane_angle(orbits.cross(r_p, v_p), target.pole if request.direction != "retrograde"
                                                                                        else orbits.scale(target.pole, -1.0))),
                    "hyperbolicExcessSpeedMPerS": math.sqrt(max(speed ** 2 - 2.0 * mu_dest / orbits.norm(r_p), 0.0)),
                    "sphereOfInfluenceM": target.soi_m if math.isfinite(target.soi_m) else None},
        "insertion": None if insertion is None else {
            "epochS": insertion["epochS"], "deltaVMPerS": dv_insertion, "mode": request.burn_mode, "referenceBodyId": dest.id,
            "ignitionS": final["windows"][-1][0], "cutoffS": final["windows"][-1][1], "propellantKg": final["propellantUsedKg"][-1]},
        "targetOrbit": None if insertion is None else {"periapsisRadiusM": target.periapsis_m, "apoapsisRadiusM": final["apoapsisTargetM"],
                                                       "periapsisAltitudeM": request.periapsis_altitude_m,
                                                       "apoapsisAltitudeM": final["apoapsisTargetM"] - dest.radius_m},
        "predictedOrbit": final["orbit"],
        "totals": _totals(craft, dv_departure + dv_insertion, final["propellantLeftKg"], all(final["feasible"])),
        "trajectoryEndS": final["endS"], "warnings": reasons,
    }


def _size(node: dict) -> float:
    return orbits.norm((node["progradeMPerS"], node["normalMPerS"], node["radialMPerS"]))


def _totals(craft: Spacecraft, dv: float, propellant_left: float, feasible: bool) -> dict:
    return {"deltaVMPerS": dv, "propellantRequiredKg": craft.total_propellant_kg - propellant_left, "propellantAvailableKg": craft.total_propellant_kg,
            "deltaVAvailableMPerS": Drive.of(craft).capacity(craft.total_propellant_kg), "feasible": feasible}


def _warnings(final: dict, feasible: bool) -> list:
    reasons = []
    if not feasible:
        reasons.append("the propellant on board does not cover the planned burns: the plan can be flown, but the burns will fall short")
    if final["orbit"] is not None and not final["orbit"]["bound"]:
        reasons.append("the predicted orbit after insertion is not bound to the destination (finite-burn losses); "
                       "use more thrust or an impulsive insertion")
    return [*reasons, *final.get("remarks", ())]


def _spaced(start: float, end: float, n: int, dense_at_start: bool) -> list:
    """`n` times in (start, end], quadratically denser towards one end."""
    span = end - start
    if dense_at_start:
        return [start + span * (k / n) ** 3 for k in range(1, n + 1)]
    return [end - span * (1.0 - k / n) ** 3 for k in range(1, n + 1)]


def _arrive(model, flyer: _Flyer, craft: Spacecraft, nodes: list, target: Target, request: TransferRequest, dest, name, origin_id: str, g: float,
            watch: _Watch, check, sample, trajectory: list, via: Optional[Target] = None,
            primary_id: Optional[str] = None) -> dict:
    """Fly `nodes` (one burn already designed) and the arrival on a copy of `model`; add the insertion (or observation) node; predict the
    orbit. The state just before every burn is recorded in its node, to be compared with the simulation later. `via`: the closest approach to
    another body on the way, which gets a node of its own, and `primary_id`: the body all of them circle."""
    s = _begin(model, watch)
    ci, di = particle_index(s, flyer.craft_id), particle_index(s, dest.id)

    def coast(times: list) -> None:
        nonlocal s, ci, di
        for t in times:
            if t > s.t:
                check()
                s = _onward(model, s, t)
                ci, di = particle_index(s, flyer.craft_id), particle_index(s, dest.id)
                sample(s)

    def pause(role: str, label: str, about: str) -> tuple:
        """A node without a planned burn, here and now: the state it should find. Returns that state."""
        state = relative_state(s.particles[ci], s.particles[particle_index(s, about)])
        out["nodes"].append({"role": role, "label": label, "epochS": s.t, "mode": "impulsive", "referenceBodyId": about,
                             "progradeMPerS": 0.0, "normalMPerS": 0.0, "radialMPerS": 0.0, "predictedState": state})
        out["windows"].append((s.t, s.t))
        out["delivered"].append(0.0)
        out["propellantUsedKg"].append(0.0)
        out["feasible"].append(True)
        return state

    first = nodes[0]
    burn = (first["progradeMPerS"], first["normalMPerS"], first["radialMPerS"])
    propellant = craft.total_propellant_kg
    ignition = first["epochS"]
    if first["mode"] == "finite":
        ignition = flyer.drive.window(orbits.norm(burn), first["epochS"], True, propellant).start_s
    coast([s.t + (ignition - s.t) * k / REVOLUTION_POINTS for k in range(1, REVOLUTION_POINTS)])
    before = propellant
    propellant, pre, window, delivered = flyer.burn(s, propellant, first["epochS"], first["mode"], first["referenceBodyId"], burn)
    sample(s)
    out = {"windows": [window], "delivered": [delivered], "propellantUsedKg": [before - propellant],
           "feasible": [delivered >= orbits.norm(burn) * (1.0 - 1.0e-9)], "nodes": [{**first, "predictedState": pre}]}
    c, o = s.particles[ci], s.particles[particle_index(s, first["referenceBodyId"])]
    r, v = relative_state(c, o)
    out["c3"] = orbits.dot(v, v) - 2.0 * g * (o.m + c.m) / orbits.norm(r)
    speed = max(orbits.norm(v), 1.0)

    def travel(stop: Target, distance: float, speed: float) -> float:
        """Climb out (from `distance` at `speed`), cruise, approach: to a second before the time of `stop`. Returns how long the approach is."""
        left = stop.time_s - s.t
        climb = min(0.2 * left, 4.0 * distance * 400.0 / speed)
        near = min(0.2 * left, 3.0 * stop.soi_m / max(1.0, orbits.norm(relative_state(s.particles[ci], s.particles[particle_index(s, stop.body_id)])[1]) * 0.1 + 2000.0))
        begin = s.t
        coast(_spaced(begin, begin + climb, END_POINTS, True))
        coast([begin + climb + (left - climb - near) * k / CRUISE_POINTS for k in range(1, CRUISE_POINTS + 1)])
        coast(_spaced(stop.time_s - near, stop.time_s - 1.0, END_POINTS, False))
        return near

    def closest(stop: Target, mu: float) -> tuple:
        """Fly to the periapsis itself, iterating on its osculating time: the state there."""
        b = particle_index(s, stop.body_id)
        for _ in range(8):
            try:
                to_periapsis = time_to_periapsis(*relative_state(s.particles[ci], s.particles[b]), mu, stop.bound)
            except orbits.OrbitError as exc:
                raise NoSolution(f"the flight does not arrive on a hyperbolic approach: {exc}") from exc
            if abs(to_periapsis) < 1.0e-6:
                break
            _integrate(s, s.t + to_periapsis)
        return relative_state(s.particles[ci], s.particles[b])

    distance, behind = orbits.norm(r), None
    if via is not None:
        travel(via, distance, speed)
        mu_via = g * (s.particles[particle_index(s, via.body_id)].m + s.particles[ci].m)
        r, v = closest(via, mu_via)
        el = orbits.state_to_elements(r, v, mu_via)
        radius = s.particles[particle_index(s, via.body_id)].r
        if not el.periapsis > radius:
            raise NoSolution(f"the way there would lead through {name(via.body_id)}")
        sample(s)
        pause("assist", f"Flyby of {name(via.body_id)}", via.body_id)
        excess, turn = math.sqrt(-mu_via / el.a), 2.0 * math.asin(1.0 / el.e)
        out["flyby"] = {"bodyId": via.body_id, "epochS": s.t, "periapsisRadiusM": el.periapsis, "altitudeM": el.periapsis - radius, "speedMPerS": orbits.norm(v),
                        "excessSpeedMPerS": excess, "turnAngleDeg": math.degrees(turn), "velocityChangeMPerS": 2.0 * excess * math.sin(0.5 * turn),
                        "sphereOfInfluenceM": via.soi_m, "orbitNormal": list(orbits.unit(orbits.cross(r, v)))}
        # On to where the course is trimmed: a flyby magnifies the smallest difference between plan and flight a thousand times and more (positions
        # at 1 AU end at 30 micrometres; a day in a low orbit makes millimetres of it, the flyby a hundred kilometres at the destination). The trim waits until the body's
        # pull no longer matters.
        left = target.time_s - s.t
        coast(_spaced(s.t, s.t + min(max(TRIM_SOI * via.soi_m / excess, 0.05 * left), 0.3 * left), END_POINTS, True))
        pause("trim", f"Trim after {name(via.body_id)}", primary_id)
        trim = _planned_trim(s, flyer, propellant, target, primary_id, g, watch, check)
        c = s.particles[ci]
        c.vx, c.vy, c.vz = c.vx + trim[0], c.vy + trim[1], c.vz + trim[2]
        select_ias15(s)
        behind = _copy(s, watch)
        distance, speed = map(orbits.norm, relative_state(s.particles[ci], s.particles[particle_index(s, via.body_id)]))
    near = travel(target, distance, speed)

    # the periapsis itself
    mu_dest = g * (s.particles[di].m + s.particles[ci].m)
    r, v = closest(target, mu_dest)
    t_p = s.t
    if via is not None:
        there = relative_state(s.particles[ci], s.particles[particle_index(s, primary_id)])[0]
        out["nodes"][-1]["guide"] = Guide(there, t_p, trim)
    out["periapsisState"], out["periapsisTimeS"], out["massAtArrivalKg"] = (r, v), t_p, s.particles[ci].m
    out["apoapsisTargetM"] = None
    if request.capture == "none":
        pause("observation", f"Closest approach to {name(dest.id)}", dest.id)
        coast([t_p + near * (k / 40) ** 2 for k in range(1, 41)])
        out["orbit"] = None
        out["propellantLeftKg"], out["endS"] = propellant, s.t
        return out

    ra = target.periapsis_m if request.capture == "circular" else dest.radius_m + request.apoapsis_altitude_m
    out["apoapsisTargetM"] = ra
    a_capture = 0.5 * (target.periapsis_m + ra)
    dv = orbits.norm(v) - orbits.vis_viva_speed(mu_dest, orbits.norm(r), 0.5 * (orbits.norm(r) + max(ra, orbits.norm(r))))
    epoch, turn = t_p, (-dv, 0.0, 0.0)
    if request.burn_mode == "finite":
        if behind is None:
            behind = _begin(model, watch)
            flyer.burn(behind, craft.total_propellant_kg, first["epochS"], first["mode"], first["referenceBodyId"], burn)
        s, epoch, turn = _finite_insertion(behind, flyer, propellant, t_p, dv, a_capture, target, ra, dest, g, watch, check)
        ci, di = particle_index(s, flyer.craft_id), particle_index(s, dest.id)
        ignition = s.t
        while trajectory and trajectory[-1][0] >= ignition:
            trajectory.pop()  # sampled on the coast without the burn: replaced by the burn's own samples
    before = propellant
    propellant, pre, window, delivered = flyer.burn(s, propellant, epoch, request.burn_mode, dest.id, turn)
    sample(s)
    out["nodes"].append({"role": "insertion", "label": f"Orbit insertion at {name(dest.id)}", "epochS": epoch, "mode": request.burn_mode,
                         "referenceBodyId": dest.id, "progradeMPerS": turn[0], "normalMPerS": turn[1], "radialMPerS": turn[2], "predictedState": pre})
    out["windows"].append(window)
    out["delivered"].append(delivered)
    out["propellantUsedKg"].append(before - propellant)
    out["feasible"].append(delivered >= orbits.norm(turn) * (1.0 - 1.0e-9))
    out["orbit"] = _predict_orbit(s, ci, di, mu_dest, check, sample)
    out["remarks"] = planner.insertion_remarks(out["orbit"], target.periapsis_m, ra, dest.radius_m, window, orbits.norm(turn), dv)
    out["propellantLeftKg"], out["endS"] = propellant, s.t
    return out


def _planned_trim(s, flyer: _Flyer, propellant: float, target: Target, primary_id: str, g: float, watch: _Watch, check) -> tuple:
    """The change of velocity (inertial) at which the flight `s`, some way behind a flyby, still meets `target`. The shooting met it, but the flight that
    becomes the plan stops at other times, for its samples; that changes the last digits, and the flyby made kilometres at the destination of them."""
    shooter = Shooter(flyer, propellant, s.t, "impulsive", primary_id, target, g, watch, check)
    zero = (0.0, 0.0, 0.0)
    try:
        miss = shooter.miss(s, zero, "periapsis")
        jacobian = shooter.jacobian(s, zero, miss, "periapsis", TRIM_STEP_M_PER_S)
        burn, left = shooter.polish(s, zero, jacobian, "periapsis", MISS_TOL_M)
    except orbits.OrbitError:  # no approach to measure: the flight says itself what it does
        return zero
    if not left < orbits.norm(miss):
        return zero
    c, p = s.particles[particle_index(s, flyer.craft_id)], s.particles[particle_index(s, primary_id)]
    return orbits.vnb_to_inertial(*relative_state(c, p), *burn)


def _finite_insertion(s, flyer: _Flyer, propellant: float, t_p: float, dv: float, a_capture: float, target: Target, apoapsis: float, dest, g: float,
                      watch: _Watch, check) -> tuple:
    """A burn of finite length loses to gravity, turns the orbit and leaves it eccentric. First the delta-v along the track that leaves the requested
    semi-major axis, then all of the orbit (planner.capture_burn). `s`: the flight, coasting to the destination. Returns (it shortly before the ignition, node time, burn in VNB)."""
    longest = flyer.drive.window(1.3 * dv, t_p, True, propellant)
    _integrate(s, longest.start_s - planner.CAPTURE_LEAD * (longest.end_s - longest.start_s) - 10.0)

    def excess(x: float) -> float:
        """1/a after the burn, relative to the target's (monotonic in the delta-v)."""
        check()
        c = _copy(s, watch)
        flyer.burn(c, propellant, t_p, "finite", dest.id, -x)
        p, q = c.particles[particle_index(c, flyer.craft_id)], c.particles[particle_index(c, dest.id)]
        r, v = relative_state(p, q)
        return (2.0 / orbits.norm(r) - orbits.dot(v, v) / (g * (p.m + q.m))) * a_capture - 1.0

    lo, hi = 0.9 * dv, 1.3 * dv
    if excess(lo) * excess(hi) > 0.0:
        return s, t_p, (-dv, 0.0, 0.0)  # out of reach (too little propellant or thrust): the prediction then says what this burn gives
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if excess(mid) < 0.0:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1.0e-4:
            break
    dv = 0.5 * (lo + hi)
    return s, *(planner.capture_burn(s, flyer, propellant, t_p, dv, target.periapsis_m, apoapsis, dest.id, watch, check) or (t_p, (-dv, 0.0, 0.0)))


def _predict_orbit(s, ci: int, di: int, mu: float, check, sample) -> dict:
    """The orbit about the destination right after the insertion, and its extremes over the next revolutions flown on the copy."""
    r, v = relative_state(s.particles[ci], s.particles[di])
    try:
        el = orbits.state_to_elements(r, v, mu)
        bound = el.e < 1.0
        period = orbits.orbital_period(mu, el.a) if bound else None
    except orbits.OrbitError:
        el, bound, period = None, False, None
    lowest = highest = orbits.norm(r)
    if bound:
        start = s.t
        points = int(REVOLUTION_POINTS * VERIFY_REVOLUTIONS)
        for k in range(1, points + 1):
            check()
            _integrate(s, start + VERIFY_REVOLUTIONS * period * k / points)
            sample(s)
            d = orbits.norm(relative_state(s.particles[ci], s.particles[di])[0])
            lowest, highest = min(lowest, d), max(highest, d)
    radius = s.particles[di].r
    return {"bound": bound, "semiMajorAxisM": None if el is None else el.a, "eccentricity": None if el is None else el.e,
            "periapsisRadiusM": None if el is None else el.periapsis, "apoapsisRadiusM": None if (el is None or not bound) else el.apoapsis,
            "periodS": period, "minRadiusM": lowest, "maxRadiusM": highest, "minAltitudeM": lowest - radius, "maxAltitudeM": highest - radius,
            "verifiedRevolutions": VERIFY_REVOLUTIONS if bound else 0.0,
            "note": "osculating elements about the destination right after the insertion burn; min/max radius over the following "
                    "revolutions flown on the N-body copy"}


# ---------- mid-course correction ----------
@dataclass(frozen=True)
class Correction:
    """What it takes, from the present state, to arrive as planned."""

    delta_v: float
    miss_m: float  # how far from the aim point the present course passes (B-plane distance and lateness x approach speed)
    epoch_s: float
    propellant_kg: float
    nodes: tuple  # correction + insertion / observation, to replace the mission's pending nodes
    plan: dict  # the changed parts of the mission's plan
    trajectory: tuple
    needed: bool = True  # False: the present course is good enough as it is


def design_correction(sim, craft_id: str, craft: Spacecraft, craft_ids: set, plan: dict, objective: dict, *, lead_s: float = MIN_CORRECTION_LEAD_S,
                      time_budget_s: float = planner.DEFAULT_TIME_BUDGET_S, clock=time.monotonic, names: Optional[dict] = None) -> Correction:
    """The burn, shortly after the present, that puts a coasting spacecraft back on course for the periapsis and arrival time of its
    committed `plan`: the same shooting as for the departure, started from the ACTUAL state. Raises NoSolution / PlannerTimeout."""
    started = clock()
    names = names or {}
    hierarchy = build_hierarchy(gravitators(sim, craft_ids))
    dest = hierarchy.by_id(plan["destinationBodyId"])
    c = sim.particles[particle_index(sim, craft_id)]
    reference = hierarchy.reference_for((c.x, c.y, c.z))
    if dest is None or reference is None:
        raise NoSolution("the destination body no longer exists")
    if not craft.has_engine or craft.total_propellant_kg <= 0.0:
        raise NoSolution("there is no propellant left for a correction")
    watch = _DESIGN.watch = _Watch(clock, started, time_budget_s)

    def check() -> None:
        if watch.expired or clock() - started > time_budget_s:
            raise PlannerTimeout()

    try:
        arrival = plan["arrival"]["epochS"]
        node = sim.t + lead_s
        passing = plan.get("flyby")
        if passing is not None and passing["epochS"] < node:  # behind it
            passing = None
        if (arrival if passing is None else passing["epochS"]) - node < 600.0:
            raise NoSolution("the arrival is too close for a correction" if passing is None else "the flyby is too close for a correction: check again after it")
        home = plan.get("kind") == "return"
        inner, centre = (hierarchy.by_id(plan["originBodyId"]), dest) if home else (dest, hierarchy.by_id(hierarchy.parent[dest.id]))
        if inner is None:
            raise NoSolution("the body it comes from no longer exists")
        pole = orbits.cross(orbits.sub(inner.position, centre.position), orbits.sub(inner.velocity, centre.velocity))
        if objective["direction"] == "retrograde":
            pole = orbits.scale(pole, -1.0)
        target = Target(dest.id, plan["arrival"]["periapsisRadiusM"], arrival, pole, hierarchy.soi[dest.id], bound=home)
        aim, speed = target, plan["arrival"]["hyperbolicExcessSpeedMPerS"]  # what the present course is measured by
        if passing is not None:
            if hierarchy.by_id(passing["bodyId"]) is None:
                raise NoSolution("the body to fly past no longer exists")
            aim = Target(passing["bodyId"], passing["periapsisRadiusM"], passing["epochS"], tuple(passing["orbitNormal"]), hierarchy.soi[passing["bodyId"]])
            speed = passing["excessSpeedMPerS"]
        full, reduced, _ = models(_copy(sim, watch), centre.id, reference.id, dest.id, craft_ids, craft_id, arrival, watch, lambda i: names.get(i, i),
                                  via=None if passing is None else aim, excess=speed, start_s=node, left_id=plan["originBodyId"])
        flyer = _Flyer(craft_id, craft)
        shooter = (Homing if home else Shooter)(flyer, craft.total_propellant_kg, node, "impulsive", reference.id, aim, sim.G, watch, check)
        shooter.v_inf = shooter.speed = speed
        zero = (0.0, 0.0, 0.0)
        # The miss of the present course, measured as closely to the arrival as it can be: at the planned arrival itself when the craft is
        # then near the destination, else on the straight-line approach outside the sphere of influence.
        close = True
        try:
            miss = orbits.norm(shooter.miss(full, zero, "periapsis"))
        except orbits.OrbitError:
            miss = math.inf
        if not home and not miss < 0.5 * aim.soi_m:
            shooter.v_inf = shooter.speed = speed
            if (aim.time_s - node) * shooter.v_inf > APPROACH_SOI * aim.soi_m:
                miss, close = orbits.norm(shooter.miss(full, zero, "far")), False
            elif not math.isfinite(miss):
                raise NoSolution("the spacecraft is no longer approaching the destination")
        if passing is None:
            burn, left = _shoot(shooter, reduced, full, zero, close)
            if left > max(1.0e3, 1.0e-2 * miss):
                raise NoSolution(f"the correction did not converge ({left / 1e3:.0f} km from the aim point)")
        else:
            from backend.spaceflight import gravity_assist  # it is built on this module

            burn, target, _ = gravity_assist.through(shooter, zero, target, plan["arrival"]["hyperbolicExcessSpeedMPerS"], reduced, full, close)
        request = TransferRequest(dest.id, plan["arrival"]["periapsisRadiusM"] - dest.radius_m,
                                  "none" if objective["type"] == "flyby" else ("elliptical" if objective.get("apoapsisAltitudeM") else "circular"),
                                  objective.get("apoapsisAltitudeM"), objective["direction"],
                                  burn_mode=(plan.get("insertion") or {}).get("mode", "impulsive"))
        trajectory: list = []
        ids = (craft_id, plan["originBodyId"], dest.id)
        if plan.get("kind") in ("interplanetary", "assist"):
            ids = (*ids, centre.id, *((plan["flyby"]["bodyId"],) if plan.get("flyby") else ()))
        sample = sampler(trajectory, ids)
        sample(sim)
        first = {"role": "correction", "label": "Course correction", "epochS": node, "mode": "impulsive", "referenceBodyId": reference.id,
                 "progradeMPerS": burn[0], "normalMPerS": burn[1], "radialMPerS": burn[2]}
        final = _arrive(full, flyer, craft, [first], target, request, dest, lambda i: names.get(i, i), plan["originBodyId"], sim.G, watch, check, sample,
                        trajectory, None if passing is None else aim, centre.id)
        r_p, v_p = final["periapsisState"]
        mu = sim.G * (dest.mass_kg + final["massAtArrivalKg"])
        rp = orbits.state_to_elements(r_p, v_p, mu).periapsis
        insertion = next((n for n in final["nodes"] if n["role"] == "insertion"), None)
        dv = orbits.norm(burn)
        departure = plan["departure"]
        after = {
            "arrival": {**plan["arrival"], "epochS": final["periapsisTimeS"], "transferTimeS": final["periapsisTimeS"] - departure["epochS"],
                        "periapsisRadiusM": rp, "periapsisAltitudeM": rp - dest.radius_m, "periapsisSpeedMPerS": orbits.norm(v_p)},
            "insertion": None if insertion is None else {
                **plan["insertion"], "epochS": insertion["epochS"], "deltaVMPerS": _size(insertion),
                "ignitionS": final["windows"][-1][0], "cutoffS": final["windows"][-1][1], "propellantKg": final["propellantUsedKg"][-1]},
            "predictedOrbit": final["orbit"], **({} if passing is None else {"flyby": final["flyby"]}),
            "corrections": [*plan.get("corrections", []), {"epochS": node, "deltaVMPerS": dv, "missDistanceM": miss, "propellantKg": final["propellantUsedKg"][0]}],
            "trajectoryEndS": final["endS"], "warnings": _warnings(final, all(final["feasible"]))}
        return Correction(dv, miss, node, final["propellantUsedKg"][0], tuple(final["nodes"]), after, tuple(trajectory))
    finally:
        _DESIGN.watch = None
