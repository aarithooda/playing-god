"""Lambert's problem: the two-body arc between two positions in a given time. Pure functions, any consistent units.

Method: D. Izzo, "Revisiting Lambert's problem", Celestial Mechanics and Dynamical Astronomy 121 (2015): the time of flight is a monotonic
function of one variable x for the arc without a complete revolution (x < 1 ellipse, x = 1 parabola, x > 1 hyperbola), and has one minimum
for each number of complete revolutions. The root is found with Householder iterations from Izzo's starting points.

The plane of the arc is the plane of the two positions. When they are collinear with the centre (a transfer angle of 0 or 180 degrees) that
plane is undefined and the problem has no unique answer: `LambertError`, never an arbitrary plane. Close to 180 degrees the plane is defined
but steep: such arcs are expensive, which is the well-known ridge of a launch-window chart, not an error.
"""
import math
from typing import NamedTuple

from backend.spaceflight.orbits import cross, dot, norm

Vec = tuple[float, float, float]

COLLINEAR_SINE = 1.0e-9  # below this sine of the transfer angle the plane of the arc is numerically meaningless
MAX_ITERATIONS = 35
_X_TOLERANCE = 1.0e-13


class LambertError(ValueError):
    """The request has no (unique) solution."""


class Arc(NamedTuple):
    v1: Vec
    v2: Vec
    revolutions: int  # complete revolutions made on the way


def _hypergeometric(z: float) -> float:
    """2F1(3, 1; 5/2; z) by its series (used only near the parabola, where |z| is small)."""
    s = c = 1.0
    for j in range(200):
        c *= (3.0 + j) * (1.0 + j) / (2.5 + j) * z / (j + 1.0)
        s += c
        if abs(c) < 1.0e-16:
            break
    return s


def _time(x: float, lam: float, n: int) -> float:
    """Non-dimensional time of flight T(x) for `n` complete revolutions."""
    off = abs(x - 1.0)
    e = x * x - 1.0
    k = lam * lam
    z = math.sqrt(1.0 + k * e)
    if off < 0.01 and n == 0:  # near the parabola the closed form loses digits: Battin's series
        eta = z - lam * x
        s1 = 0.5 * (1.0 - lam - x * eta)
        q = 4.0 / 3.0 * _hypergeometric(s1)
        return 0.5 * (eta ** 3 * q + 4.0 * lam * eta)
    y = math.sqrt(abs(e))
    g = x * z - lam * e
    if e < 0.0:
        d = n * math.pi + math.acos(max(-1.0, min(1.0, g)))
    else:
        d = math.log(max(y * (z - lam * x) + g, 1.0e-300))
    return (x - lam * z - d / y) / e


def _derivatives(x: float, t: float, lam: float) -> tuple:
    k2 = lam * lam
    k3 = k2 * lam
    umx2 = 1.0 - x * x
    y = math.sqrt(1.0 - k2 * umx2)
    d1 = (3.0 * t * x - 2.0 + 2.0 * k3 * x / y) / umx2
    d2 = (3.0 * t + 5.0 * x * d1 + 2.0 * (1.0 - k2) * k3 / (y * y * y)) / umx2
    d3 = (7.0 * x * d2 + 8.0 * d1 - 6.0 * (1.0 - k2) * k2 * k3 * x / y ** 5) / umx2
    return d1, d2, d3


def _householder(x: float, target: float, lam: float, n: int) -> float:
    for _ in range(MAX_ITERATIONS):
        t = _time(x, lam, n)
        if abs(1.0 - x * x) < 1.0e-9:  # on the parabola the derivatives are 0/0: step with a secant instead
            h = 1.0e-5
            slope = (_time(x + h, lam, n) - _time(x - h, lam, n)) / (2.0 * h)
            new = x - (t - target) / slope
        else:
            d1, d2, d3 = _derivatives(x, t, lam)
            f = t - target
            new = x - f * (d1 * d1 - 0.5 * f * d2) / (d1 * (d1 * d1 - f * d2) + d3 * f * f / 6.0)
        if not new > -1.0:
            new = 0.5 * (x - 1.0)  # the physical range is x > -1
        if abs(new - x) <= _X_TOLERANCE * max(1.0, abs(new)):
            return new
        x = new
    if abs(_time(x, lam, n) - target) <= 1.0e-9 * target:
        return x
    raise LambertError("the time-of-flight equation did not converge")


def _geometry(r1: Vec, r2: Vec, tof: float, mu: float, normal: Vec) -> tuple:
    n1, n2 = norm(r1), norm(r2)
    if not (mu > 0.0 and math.isfinite(mu) and tof > 0.0 and math.isfinite(tof) and n1 > 0.0 and n2 > 0.0 and math.isfinite(n1 + n2)):
        raise LambertError("positions, flight time and gravitational parameter must be positive and finite")
    i1 = (r1[0] / n1, r1[1] / n1, r1[2] / n1)
    i2 = (r2[0] / n2, r2[1] / n2, r2[2] / n2)
    h = cross(i1, i2)
    sine = norm(h)
    if sine < COLLINEAR_SINE:
        raise LambertError("the two positions are in line with the centre: the plane of the transfer is undefined")
    ih = (h[0] / sine, h[1] / sine, h[2] / sine)
    chord = math.dist(r1, r2)
    s = 0.5 * (n1 + n2 + chord)
    lam = math.sqrt(max(1.0 - chord / s, 0.0))
    if dot(ih, normal) < 0.0:  # the requested sense goes the long way round
        lam, ih = -lam, (-ih[0], -ih[1], -ih[2])
    return n1, n2, i1, i2, ih, chord, s, lam, math.sqrt(2.0 * mu / (s * s * s)) * tof


def _velocities(x: float, geo: tuple, mu: float) -> tuple[Vec, Vec]:
    n1, n2, i1, i2, ih, chord, s, lam, _ = geo
    t1, t2 = cross(ih, i1), cross(ih, i2)
    y = math.sqrt(1.0 - lam * lam * (1.0 - x * x))
    gamma = math.sqrt(0.5 * mu * s)
    rho = (n1 - n2) / chord
    sigma = math.sqrt(max(1.0 - rho * rho, 0.0))
    vr1 = gamma * ((lam * y - x) - rho * (lam * y + x)) / n1
    vr2 = -gamma * ((lam * y - x) + rho * (lam * y + x)) / n2
    vt = gamma * sigma * (y + lam * x)
    vt1, vt2 = vt / n1, vt / n2
    return ((vr1 * i1[0] + vt1 * t1[0], vr1 * i1[1] + vt1 * t1[1], vr1 * i1[2] + vt1 * t1[2]),
            (vr2 * i2[0] + vt2 * t2[0], vr2 * i2[1] + vt2 * t2[1], vr2 * i2[2] + vt2 * t2[2]))


def _single(geo: tuple) -> float:
    """x of the arc without a complete revolution."""
    lam, t = geo[7], geo[8]
    k2 = lam * lam
    t00 = math.acos(lam) + lam * math.sqrt(1.0 - k2)  # x = 0
    t1 = 2.0 / 3.0 * (1.0 - k2 * lam)  # the parabola
    if t >= t00:
        x0 = (t00 / t) ** (2.0 / 3.0) - 1.0
    elif t <= t1:
        x0 = 2.5 * t1 * (t1 - t) / (t * (1.0 - k2 * k2 * lam)) + 1.0
    else:
        x0 = (t00 / t) ** (math.log(2.0) / math.log(t00 / t1)) - 1.0
    return _householder(x0, t, lam, 0)


def solve(r1: Vec, r2: Vec, tof: float, mu: float, normal: Vec) -> tuple[Vec, Vec]:
    """(velocity at r1, velocity at r2) of the arc that takes `tof` and turns positively about `normal`, without a complete revolution."""
    geo = _geometry(r1, r2, tof, mu, normal)
    return _velocities(_single(geo), geo, mu)


def steer(planned: tuple, actual: tuple, target: Vec, tof: float, mu: float) -> Vec:
    """The change of velocity that brings a craft with the state `actual` (r, v), which should have the state `planned`, to `target` in the time `tof`
    all the same. The difference of two arcs to the target, from both positions, is what the displacement asks for; what else bends the path (other
    bodies) does the same to both and drops out, so the planned velocity need not be that of a two-body arc."""
    (r0, v0), (r1, v1) = planned, actual
    normal = cross(r0, v0)
    a, b = solve(r0, target, tof, mu, normal)[0], solve(r1, target, tof, mu, normal)[0]
    return tuple((q - p) - (w - u) for p, q, u, w in zip(a, b, v0, v1))


def _minimum_time(lam: float, n: int) -> tuple[float, float]:
    """(x, T) of the shortest arc with `n` complete revolutions (Halley's iteration on dT/dx = 0)."""
    x, t = 0.0, _time(0.0, lam, n)
    for _ in range(MAX_ITERATIONS):
        d1, d2, d3 = _derivatives(x, t, lam)
        if d1 == 0.0:
            break
        new = x - 2.0 * d1 * d2 / (2.0 * d2 * d2 - d1 * d3)
        new = max(-0.999999, min(0.999999, new))
        t = _time(new, lam, n)
        if abs(new - x) < 1.0e-13:
            x = new
            break
        x = new
    return x, t


def solve_all(r1: Vec, r2: Vec, tof: float, mu: float, normal: Vec, max_revolutions: int = 0, min_revolutions: int = 0) -> list[Arc]:
    """Every arc with `min_revolutions` to `max_revolutions` complete revolutions: one without any, and a pair for each number that fits in `tof`."""
    geo = _geometry(r1, r2, tof, mu, normal)
    lam, t = geo[7], geo[8]
    arcs = [Arc(*_velocities(_single(geo), geo, mu), 0)] if min_revolutions <= 0 else []
    for n in range(max(1, min_revolutions), min(max_revolutions, int(t / math.pi)) + 1):
        if t < _minimum_time(lam, n)[1]:
            break
        left = ((n * math.pi + math.pi) / (8.0 * t)) ** (2.0 / 3.0)
        right = ((8.0 * t) / (n * math.pi)) ** (2.0 / 3.0)
        for x0 in ((left - 1.0) / (left + 1.0), (right - 1.0) / (right + 1.0)):
            arcs.append(Arc(*_velocities(_householder(x0, t, lam, n), geo, mu), n))
    return arcs
