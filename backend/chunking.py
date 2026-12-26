"""How far the engine may integrate before it looks at the bodies again, so that no contact is missed (REBOUND's `line` detection sweeps a
straight segment over every internal step; see SimulationService._advance_to and D-063).

For every pair the limit is the longest of the times that are safe for a different reason:

1. CURVATURE: a_rel dt^2 / 8 <= fraction x contact distance. The path is then straight enough for the swept test to see a contact.
2. OUT OF REACH: gap - v_rel t - a_rel t^2 / 2 stays positive (halved): the two cannot meet in that time.
3. CLOSED ORBITS: satellites on closed orbits whose shells do not touch cannot meet, as long as the attraction of everything else has not moved
   an apsis by more than a tenth of the room there is. Without this reason a spacecraft in a low parking orbit, 300 km from a contact it can
   never make, held the whole universe to 240 s chunks, and Phobos on its way round Mars holds the Solar System to 1,153 s.

Reason 3 in detail. Every body has at most one primary: the heavier body whose tide is strongest where it is (largest m / d^3: about which a circular
orbit there would be quickest). If it moves about it on an ellipse, it stays in the shell between periapsis and apoapsis. A satellite takes its own
satellites along, so any two bodies that hang on a common one are kept apart by the shells of the two branches, less the reach of what rides on them.

How long the shells hold: let b orbit p with semi-major axis a, eccentricity e, apoapsis Q. Another body k disturbs the orbit by the difference of
its pulls on b and p: at most 2 G m Q / (D - Q)^3 when it stays beyond D > 2 Q from p, at most G m (1 / s^2 + 1 / D^2) when it stays s away from b.
D and s come from the shells of the bodies (nine tenths of the distance they keep now), or from the present distance and the time it needs to
shrink by a tenth. Until two bodies touch, a pull is never more than the surface gravity of k. An acceleration P acting for T changes the
velocity by at most P T, and an apsis by at most S P T with S = 4 sqrt(a^3 / mu) sqrt((1 + e) / (1 - e)) (the tangential impulse at the
opposite apsis, the most effective one). S itself grows a little while the orbit drifts, which SPARE covers. The time is the shortest in which
any apsis the argument rests on, of these bodies and of those that disturb them, could move by its share. Up to then all the distances assumed
hold, so the drifts computed from them do.

The caller names the bodies reason 3 applies to: in a universe with a spacecraft all but those whose engine runs. A body under thrust is not on a
closed orbit. What else acts on a spacecraft in a universe that asks for it (flattened planets, air) comes in through `beyond`
(spaceflight/environment.py, Bounds): flattening widens the shell of its orbit, because it moves the apsides to and fro but not away, and what
flattening of other bodies and drag do is added to the disturbances. Any further force has to be added there. In a universe without spacecraft it is not
used, though it would hold: its chunks, and with them its trajectories to the last bit, are kept as they were validated
(tests/validation/test_stage11_trajectory_baseline.py). Pure functions; SI units.
"""
import math

GEOMETRY_SPEED = 0.05  # part of the distance to a disturbing body that relative motion may cover in the allowed time
GEOMETRY_FALL = 0.28  # ... and with 0.28^2 / 2 of it for the acceleration, KEPT is left
KEPT = 0.9  # part of the distance to a disturbing body that is sure to be left when the time is up
DRIFT_KEPT = 0.05  # part of that distance that the drift of one apsis may use up (two orbits: twice this)
DRIFT_ROOM = 0.1  # the same for the room between two bodies that must not touch
SPARE = 1.4  # an orbit whose apsides have moved by a tenth of its size is at most this much more sensitive (a^1.5 and the factor in e)
LONG = 5.0e4  # [s] what holds for so long needs no closer look: longer chunks save nothing worth having
SMALL = 1.0e-4  # a drift by this part of an orbit's size within LONG does not matter: the surface gravity of the body that causes it is taken as it is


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


class Orbit:
    """The ellipse of a satellite about `primary`. `sensitivity`: metres an apsis moves per m/s of disturbance."""

    __slots__ = ("primary", "periapsis", "apoapsis", "sensitivity")

    def __init__(self, primary: int, periapsis: float, apoapsis: float, sensitivity: float):
        self.primary, self.periapsis, self.apoapsis, self.sensitivity = primary, periapsis, apoapsis, sensitivity


class ClosedOrbits:
    """Reason 3 for one state of the bodies. Everything is computed when it is first asked for."""

    def __init__(self, bodies: list, acc: Accelerations, pulls: list, g: float, eligible, beyond=None):
        """`pulls`: for every body the sum of the attractions of all others, regardless of direction: its acceleration is never more."""
        self.bodies, self.acc, self.pulls, self.g, self.eligible, self.beyond = bodies, acc, pulls, g, eligible, beyond
        self._orbits: dict = {}
        self._apart: dict = {}
        self._disturbances: dict = {}
        self._steady: dict = {}

    def orbit(self, i: int):
        """The closed orbit of body `i`, or None."""
        if i not in self._orbits:
            self._orbits[i] = self._find(i) if i in self.eligible else None
        return self._orbits[i]

    def _find(self, i: int):
        mi, _, xi, vi = self.bodies[i]
        primary, strongest = None, 0.0
        for k, (mk, _, xk, _) in enumerate(self.bodies):
            if mk > mi:
                tide = mk / math.dist(xi, xk) ** 3
                if tide > strongest:
                    primary, strongest = k, tide
        if primary is None:
            return None
        mp, _, xp, vp = self.bodies[primary]
        r, v, mu = _sub(xi, xp), _sub(vi, vp), self.g * (mi + mp)
        energy = 0.5 * (v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) - mu / _norm(r)
        if not energy < 0.0:
            return None
        a = -0.5 * mu / energy
        h = (r[1] * v[2] - r[2] * v[1], r[2] * v[0] - r[0] * v[2], r[0] * v[1] - r[1] * v[0])
        e = math.sqrt(max(0.0, 1.0 - (h[0] * h[0] + h[1] * h[1] + h[2] * h[2]) / (mu * a)))
        if not e < 0.98:
            return None
        periapsis, apoapsis = a * (1.0 - e), a * (1.0 + e)
        if self.beyond is not None:
            periapsis, apoapsis = self.beyond.shell(i, primary, periapsis, apoapsis)
        return Orbit(primary, periapsis, apoapsis, 4.0 * math.sqrt(a * a * a / mu) * math.sqrt((1.0 + e) / (1.0 - e)))

    def _branches(self, i: int, j: int) -> tuple:
        """What `i` rides on and what `j` rides on, each from the body itself upwards, up to a body both hang on. (common body or None, i's, j's)"""
        above, below = [i], [j]
        for line in (above, below):
            while (o := self.orbit(line[-1])) is not None:
                line.append(o.primary)
        common = next((k for k in above if k in below), None)
        return (None, above, below) if common is None else (common, above[:above.index(common)], below[:below.index(common)])

    def apart(self, i: int, j: int):
        """(the distance their orbits keep between the centres of `i` and `j`, the bodies whose orbits they are), or None without a common primary."""
        key = (i, j) if i < j else (j, i)
        if key not in self._apart:
            self._apart[key] = self._distance(*key)
        return self._apart[key]

    def _distance(self, i: int, j: int):
        common, above, below = self._branches(i, j)
        if common is None:
            return None
        riders = sum(self.orbit(k).apoapsis for k in (*above[:-1], *below[:-1]))
        if above and below:
            a, b = self.orbit(above[-1]), self.orbit(below[-1])
            return max(a.periapsis - b.apoapsis, b.periapsis - a.apoapsis) - riders, (*above, *below)
        return self.orbit((above or below)[-1]).periapsis - riders, (*above, *below)

    def _disturbance(self, b: int) -> tuple:
        """(drift of the apsides of `b` [m/s], how long the present geometry it rests on lasts, [(bodies, room)] whose orbits it rests on)"""
        if b in self._disturbances:
            return self._disturbances[b]
        o, g, bodies = self.orbit(b), self.g, self.bodies
        p, far = o.primary, (1.0 + DRIFT_KEPT) * o.apoapsis
        total, lasts, rests, beyond = 0.0, math.inf, [((b,), o.apoapsis)], self.beyond
        if beyond is not None:
            height = o.periapsis - bodies[p][1]
            braked = beyond.braked(b, p, bodies[p][1] + KEPT * height) if height > 0.0 else math.inf
            if braked > 0.0:  # as strong as this only while the periapsis has not come down by a tenth of its height
                total += braked
                rests.append(((b,), max(height, 0.0)))
        for k, (mk, rk, xk, vk) in enumerate(bodies):
            if k == b or k == p:
                continue
            gm = g * mk
            surface = 2.0 * gm / (rk * rk) if rk > 0.0 else math.inf
            if beyond is not None:
                most = beyond.flattened(b, k, 0.0)
                if most * o.sensitivity * LONG > SMALL * o.apoapsis:
                    nearest, holds, on = self._nearest(k, b)
                    most, lasts, rests = beyond.flattened(b, k, nearest), min(lasts, holds), rests + on
                total += most
            if surface * o.sensitivity * LONG <= SMALL * o.apoapsis:
                total += surface
                continue
            d, still = math.dist(xk, bodies[p][2]), 0.0
            if KEPT * d > 2.0 * far:
                speed, fall = math.dist(vk, bodies[p][3]), self.pulls[k] + self.pulls[p]
                still = min(GEOMETRY_SPEED * d / speed if speed > 0.0 else math.inf, GEOMETRY_FALL * math.sqrt(d / fall))
            pull, used = (math.inf, ()) if still >= LONG else self._between_shells(gm, k, b, p, far)
            if pull < surface:
                total += pull
                rests += [(on, room) for room, on in used]
            elif still > 0.0:
                total += min(surface, 2.0 * gm * far / (KEPT * d - far) ** 3)
                lasts = min(lasts, still)
            else:
                total += surface
        self._disturbances[b] = (SPARE * o.sensitivity * total, lasts, rests)
        return self._disturbances[b]

    def _nearest(self, k: int, b: int) -> tuple:
        """(how close `k` and `b` can come, how long that lasts, [(bodies, room)] whose orbits it rests on)"""
        shells = self.apart(k, b)
        if shells is not None and shells[0] > 0.0:
            return KEPT * shells[0], math.inf, [(shells[1], shells[0])]
        d, speed = math.dist(self.bodies[k][2], self.bodies[b][2]), math.dist(self.bodies[k][3], self.bodies[b][3])
        fall = self.pulls[k] + self.pulls[b]
        return KEPT * d, min(GEOMETRY_SPEED * d / speed if speed > 0.0 else math.inf, GEOMETRY_FALL * math.sqrt(d / fall) if fall > 0.0 else math.inf), []

    def _between_shells(self, gm: float, k: int, b: int, p: int, far: float) -> tuple:
        """(how strongly `k` can disturb the orbit of `b` about `p` while the shells keep them apart, what that rests on); inf if they do not."""
        from_p = self.apart(k, p)
        if from_p is None or not from_p[0] > 0.0:
            return math.inf, ()
        d = KEPT * from_p[0]
        if d > 2.0 * far:
            return 2.0 * gm * far / (d - far) ** 3, (from_p,)
        from_b = self.apart(k, b)
        if from_b is None or not from_b[0] > 0.0:
            return math.inf, ()
        return gm * (1.0 / (KEPT * from_b[0]) ** 2 + 1.0 / (d * d)), (from_p, from_b)

    def _share(self, on: tuple, room: float, part: float) -> float:
        """The time in which the apsides of the bodies `on`, drifting together, use up twice the `part` of `room` at most."""
        drift = max(self._disturbance(k)[0] for k in on)
        return part * room / (max(1.0, 0.5 * len(on)) * drift) if drift > 0.0 else math.inf

    def steady(self, i: int, enough: float = 0.0) -> float:
        """How long everything the drift of `i` rests on is sure to last; 0 as soon as that is not more than `enough`."""
        if i not in self._steady:
            seen, todo, time = {i}, [i], math.inf
            while todo:
                _, lasts, rests = self._disturbance(todo.pop())
                time = min(time, lasts)
                for on, room in rests:
                    if not time > enough:
                        return 0.0
                    time = min(time, self._share(on, room, DRIFT_KEPT))
                    todo += [k for k in on if k not in seen]
                    seen.update(on)
            self._steady[i] = time
        return self._steady[i]

    def holds(self, on: tuple, room: float, enough: float = 0.0) -> float:
        """How long the orbits of the bodies `on` leave at least four fifths of `room`; 0 if that is not more than `enough`."""
        time = self._share(on, room, DRIFT_ROOM) if room > 0.0 else 0.0
        for k in on:
            if not time > enough:
                return 0.0
            time = min(time, self.steady(k, enough))
        return time

    def may_keep(self, i: int, j: int, contact: float) -> bool:
        """Whether `clear` can have anything to say (a quick look)."""
        found = self.apart(i, j)
        if found is not None and found[0] > contact:
            return True
        return self.orbit(i) is not None or self.orbit(j) is not None if found is None else len(found[1]) > 2

    def clear(self, i: int, j: int, contact: float, enough: float = 0.0) -> float:
        """How long `i` and `j` surely stay further than `contact` from each other (0: nothing can be said, or not more than `enough`)."""
        found = self.apart(i, j)
        time = 0.0 if found is None else self.holds(found[1], found[0] - contact, enough)
        # A satellite goes where its primary goes: the two bodies they ride on may be out of each other's reach, their satellites' orbits taken off.
        _, above, below = self._branches(i, j)
        a, b = above[-1] if above else i, below[-1] if below else j
        riders = (*above[:-1], *below[:-1])
        if riders:
            gap = math.dist(self.bodies[a][2], self.bodies[b][2]) - contact - 1.1 * sum(self.orbit(k).apoapsis for k in riders)
            if gap > 0.0:
                out = _out_of_reach(gap, math.dist(self.bodies[a][3], self.bodies[b][3]), math.dist(self.acc[a], self.acc[b]))
                if out > max(time, enough):
                    time = max(time, min(out, *(self.holds((k,), self.orbit(k).apoapsis, enough) for k in riders)))
        return time


def _out_of_reach(gap: float, speed: float, acceleration: float) -> float:
    """Half the time before which gap - v t - a t^2 / 2 stays positive."""
    if acceleration > 0.0:
        return 0.5 * (-speed + math.sqrt(speed * speed + 2.0 * acceleration * gap)) / acceleration
    return 0.5 * gap / speed if speed > 0.0 else math.inf


def chunk_limit(bodies: list, g: float, fraction: float, orbiting=frozenset(), beyond=None) -> float:
    """The longest safe chunk [s] for these bodies: (mass, radius, position, velocity). inf when nothing limits it. `orbiting`: the indices
    reason 3 is considered for. `beyond`: what acts on spacecraft besides the attraction of points (environment.Bounds), or None."""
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
    acc = Accelerations(bodies, g)
    if beyond is not None:
        pull = [p + 2.0 * beyond.now(k) for k, p in enumerate(pull)]  # twice: it grows on the way down (`calm`)
    if orbiting:
        return _limit_with_orbits(bodies, pairs, pull, ClosedOrbits(bodies, acc, pull, g, orbiting, beyond), fraction)
    pairs.sort()  # the closest pairs set the limit: with them first nearly all others are recognised as harmless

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
        limit = min(limit, pair)
    return limit


def _limit_with_orbits(bodies: list, pairs: list, pulls: list, closed: ClosedOrbits, fraction: float) -> float:
    """The limit when reason 3 may be used. It takes a closer look at many bodies, so it is asked last and as rarely as possible: only for a pair that
    would set the limit after the pairs it cannot help, and in a crowd of crossing orbits one of those comes first."""
    acc, ranked, beyond = closed.acc, [], closed.beyond
    for room, i, j in pairs:
        speed = math.dist(bodies[i][3], bodies[j][3])
        least = _out_of_reach(room, speed, pulls[i] + pulls[j]) if room > 0.0 else 0.0  # never more than the pair allows
        ranked.append((least if beyond is None else min(least, beyond.calm(i, j)), i, j, room, speed))
    ranked.sort()

    def without(i: int, j: int, room: float, speed: float) -> float:
        a_rel = math.dist(acc[i], acc[j])
        if beyond is not None:
            a_rel += 2.0 * (beyond.now(i) + beyond.now(j))
        if not a_rel > 0.0:
            return math.inf
        curvature = math.sqrt(8.0 * fraction * (bodies[i][1] + bodies[j][1]) / a_rel)
        time = max(curvature, _out_of_reach(room, speed, a_rel)) if room > 0.0 else curvature
        return time if beyond is None else min(time, beyond.calm(i, j))

    limit, waiting = math.inf, []

    def settle(limit: float) -> float:
        for least, i, j, room, speed in waiting:
            if least >= limit:
                break
            time = without(i, j, room, speed)
            if time < limit:
                time = max(time, closed.clear(i, j, bodies[i][1] + bodies[j][1], time))
            limit = min(limit, time)
        waiting.clear()
        return limit

    for pair in ranked:
        least, i, j, room, speed = pair
        if waiting and least >= 8.0 * waiting[0][0]:  # what is known then nearly always makes the rest superfluous
            limit = settle(limit)
        if least >= limit:
            break
        if room > 0.0 and closed.may_keep(i, j, bodies[i][1] + bodies[j][1]):
            waiting.append(pair)
        else:
            limit = min(limit, without(i, j, room, speed))
    return settle(limit)
