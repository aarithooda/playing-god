"""How far the engine may integrate before it looks at the bodies again, so that no contact is missed (REBOUND's `line` detection sweeps a
straight segment over every internal step; see SimulationService._advance_to and D-063).

For every pair the limit is the longest of the times that are safe for a different reason:

1. CURVATURE: a_rel dt^2 / 8 <= fraction x contact distance. The path is then straight enough for the swept test to see a contact.
2. OUT OF REACH: gap - v_rel t - a_rel t^2 / 2 stays positive (halved): the two cannot meet in that time.
3. CONFINED ORBIT: one of the two orbits the other (or a third body) on a closed orbit between its apsides, and the attraction of everything else
   cannot move those apsides by more than a tenth of the room there is within that time. Without this reason a spacecraft in a low parking orbit,
   300 km from a contact it can never make, held the whole universe to 240 s chunks: a day cost 0.3 s and a wait of weeks for a launch
   window did not fit in a step at all.

Reason 3 in detail. Let b orbit the heavier p with the osculating semi-major axis a, eccentricity e, periapsis q and apoapsis Q. The
differential acceleration another body k causes is at most 2 G m_k Q / (d - Q)^3, d being its distance from p; it is doubled and the time is limited so
that d cannot shrink by a fifth meanwhile. An acceleration P acting for T changes the velocity by at most P T, and an apsis by at most
S P T with S = 4 sqrt(a^3 / mu) sqrt((1 + e) / (1 - e)) (the tangential impulse at the opposite apsis, the most effective one). T is chosen
so that this is a tenth of the margin. The caller names the bodies it applies to: spacecraft whose engine is off. A body under thrust is not
on a closed orbit, and for planets and moons the reason would hold too, but the chunks of a universe without spacecraft, and with them its
trajectories to the last bit, are kept as they were validated (tests/validation/test_stage11_trajectory_baseline.py). Pure functions; SI units.
"""
import math

GEOMETRY_SPEED = 0.1  # part of the distance to a perturber that relative motion may cover in the allowed time
GEOMETRY_FALL = 0.4
MARGIN_USED = 0.1  # part of the room that perturbations may use up
NEGLIGIBLE_PULL = 1.0e-7  # a body whose surface gravity is below this part of the orbit's own acceleration never matters, however close


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _norm(a):
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


class Accelerations:
    """Newtonian accelerations of the bodies, each computed when it is first asked for (a long advance asks a thousand times a second, and only
    the few pairs that could set the limit need them)."""

    __slots__ = ("bodies", "g", "known")

    def __init__(self, bodies: list, g: float):
        self.bodies, self.g, self.known = bodies, g, {}

    def __getitem__(self, i: int) -> tuple:
        if i not in self.known:
            xi, yi, zi = self.bodies[i][2]
            ax = ay = az = 0.0
            for k, (m, _, (xk, yk, zk), _) in enumerate(self.bodies):
                if k == i:
                    continue
                # differences are taken from the lower index to the higher: the last bit of the limit, and with it of every trajectory, depends
                # on the order of the operations (tests/validation/test_stage11_trajectory_baseline.py)
                if k > i:
                    dx, dy, dz = xk - xi, yk - yi, zk - zi
                else:
                    dx, dy, dz = xi - xk, yi - yk, zi - zk
                r2 = dx * dx + dy * dy + dz * dz
                f = self.g / (r2 * math.sqrt(r2)) * m
                if k > i:
                    ax += f * dx
                    ay += f * dy
                    az += f * dz
                else:
                    ax -= f * dx
                    ay -= f * dy
                    az -= f * dz
            self.known[i] = (ax, ay, az)
        return self.known[i]


class Confinement:
    """A satellite's closed orbit about `primary`: it stays within [periapsis, apoapsis] up to a drift of `drift` metres per second."""

    __slots__ = ("primary", "periapsis", "apoapsis", "drift", "horizon")

    def __init__(self, primary: int, periapsis: float, apoapsis: float, drift: float, horizon: float):
        self.primary, self.periapsis, self.apoapsis, self.drift, self.horizon = primary, periapsis, apoapsis, drift, horizon

    def holds(self, room: float) -> float:
        """How long perturbations need for a tenth of `room`, but never beyond the time the perturbers stay about where they are."""
        if not room > 0.0:
            return 0.0
        return self.horizon if self.drift <= 0.0 else min(self.horizon, MARGIN_USED * room / self.drift)


def confinement(bodies: list, acc: Accelerations, g: float, b: int, p: int):
    """The confinement of body `b` to the heavier body `p`, or None."""
    mb, _, xb, vb = bodies[b]
    mp, _, xp, vp = bodies[p]
    r, v = _sub(xb, xp), _sub(vb, vp)
    rn = _norm(r)
    mu = g * (mb + mp)
    energy = 0.5 * (v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) - mu / rn
    if not energy < 0.0:
        return None
    a = -0.5 * mu / energy
    h = (r[1] * v[2] - r[2] * v[1], r[2] * v[0] - r[0] * v[2], r[0] * v[1] - r[1] * v[0])
    e = math.sqrt(max(0.0, 1.0 - (h[0] * h[0] + h[1] * h[1] + h[2] * h[2]) / (mu * a)))
    if not e < 0.98:
        return None
    apoapsis = a * (1.0 + e)
    pull = mu / (apoapsis * apoapsis)
    perturbation, horizon = 0.0, math.inf
    for k, (mk, rk, xk, vk) in enumerate(bodies):
        if k == b or k == p:
            continue
        surface = g * mk / (rk * rk) if rk > 0.0 else math.inf
        if surface <= NEGLIGIBLE_PULL * pull:
            perturbation += surface
            continue
        d = math.dist(xk, xp)
        if not d > 2.0 * apoapsis:
            return None
        perturbation += 4.0 * g * mk * apoapsis / (d - apoapsis) ** 3
        speed, fall = math.dist(vk, vp), math.dist(acc[k], acc[p])
        if speed > 0.0:
            horizon = min(horizon, GEOMETRY_SPEED * d / speed)
        if fall > 0.0:
            horizon = min(horizon, GEOMETRY_FALL * math.sqrt(d / fall))
    sensitivity = 4.0 * math.sqrt(a * a * a / mu) * math.sqrt((1.0 + e) / (1.0 - e))
    return Confinement(p, a * (1.0 - e), apoapsis, sensitivity * perturbation, horizon)


def _out_of_reach(gap: float, speed: float, acceleration: float) -> float:
    """Half the time before which gap - v t - a t^2 / 2 stays positive."""
    if acceleration > 0.0:
        return 0.5 * (-speed + math.sqrt(speed * speed + 2.0 * acceleration * gap)) / acceleration
    return 0.5 * gap / speed if speed > 0.0 else math.inf


def chunk_limit(bodies: list, g: float, fraction: float, coasting=frozenset()) -> float:
    """The longest safe chunk [s] for these bodies: (mass, radius, position, velocity). inf when nothing limits it. `coasting`: the indices
    reason 3 is considered for (spacecraft without a running engine)."""
    n = len(bodies)
    if n < 2:
        return math.inf
    # A first, cheap look at every pair: distances, and how strongly each body can possibly be accelerated.
    pairs, pull = [], [0.0] * n
    for i in range(n):
        mi, ri, xi, _ = bodies[i]
        total = 0.0
        for j in range(i + 1, n):
            mj, rj, xj, _ = bodies[j]
            d = math.dist(xi, xj)
            if d == 0.0:
                return 0.0  # coincident centres: caught by the finiteness check / floor
            gd2 = g / (d * d)
            total += gd2 * mj
            pull[j] += gd2 * mi
            pairs.append((d - (ri + rj), i, j))
        pull[i] += total
    pairs.sort()  # the closest pairs set the limit: with them first nearly all others are recognised as harmless
    acc = Accelerations(bodies, g)
    confined: dict = {}

    def home(i: int):
        """Confinement of `i` to the heavier body that attracts it most (computed when first needed)."""
        if i not in confined:
            best, strongest = None, 0.0
            if i in coasting:
                mi, _, xi, _ = bodies[i]
                for k, (mk, _, xk, _) in enumerate(bodies):
                    if mk > mi and k != i:
                        pull = mk / math.dist(xi, xk) ** 2
                        if pull > strongest:
                            best, strongest = k, pull
            confined[i] = None if best is None else confinement(bodies, acc, g, i, best)
        return confined[i]

    limit = math.inf
    for room, i, j in pairs:
        # With the largest acceleration and the present speed the two are still apart after twice the limit (and a margin for rounding), so by
        # reason 2 this pair allows more than the limit: it cannot change it.
        reach = 2.001 * limit
        if room > 0.0 and room > reach * (math.dist(bodies[i][3], bodies[j][3]) + 0.5 * reach * (pull[i] + pull[j])):
            continue
        a_rel = math.dist(acc[i], acc[j])
        if not a_rel > 0.0:
            continue
        (_, ri, xi, vi), (_, rj, xj, vj) = bodies[i], bodies[j]
        contact = ri + rj
        pair = math.sqrt(8.0 * fraction * contact / a_rel)
        gap = math.dist(xi, xj) - contact
        if gap > 0.0:
            pair = max(pair, _out_of_reach(gap, math.dist(vi, vj), a_rel))
            if pair < limit and (i in coasting or j in coasting):  # only a pair that would set the limit is worth the closer look
                pair = max(pair, _confined_pair(bodies, acc, i, j, home(i), home(j), contact))
        limit = min(limit, pair)
    return limit


def _confined_pair(bodies: list, acc: Accelerations, i: int, j: int, hi, hj, contact: float) -> float:
    if hj is not None and hj.primary == i:
        return hj.holds(hj.periapsis - contact)
    if hi is not None and hi.primary == j:
        return hi.holds(hi.periapsis - contact)
    if hi is None and hj is None:
        return 0.0
    if hi is not None and hj is not None and hi.primary == hj.primary:  # two satellites of one body: separate shells never meet
        room = max(hi.periapsis - hj.apoapsis, hj.periapsis - hi.apoapsis) - contact
        return min(hi.holds(room), hj.holds(room))
    # a satellite goes where its primary goes: compare the primaries, with the satellites' reach taken off the gap
    ci, cj = i if hi is None else hi.primary, j if hj is None else hj.primary
    reach = (0.0 if hi is None else 1.1 * hi.apoapsis) + (0.0 if hj is None else 1.1 * hj.apoapsis)
    gap = math.dist(bodies[ci][2], bodies[cj][2]) - contact - reach
    if not gap > 0.0:
        return 0.0
    safe = _out_of_reach(gap, math.dist(bodies[ci][3], bodies[cj][3]), math.dist(acc[ci], acc[cj]))
    for home in (hi, hj):
        if home is not None:
            safe = min(safe, home.holds(home.apoapsis))
    return safe
