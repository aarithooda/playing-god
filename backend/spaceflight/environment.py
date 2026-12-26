"""Forces on a spacecraft besides the gravity of points: the flattening of real planets (J2) and the drag of the Earth's air. Both are off unless a
universe switches them on, and both act on spacecraft only, so the bodies move exactly as they do without them.

Flattening. The potential of a planet that bulges at the equator adds
    a = -(3/2) J2 GM R^2 / r^4 [ (1 - 5 s^2) u + 2 s p ],   u = the direction from its centre, p = its pole, s = u . p
to the pull of a point. The node of an orbit then turns by -(3/2) n J2 (R/P)^2 cos i per second (P: semi-latus rectum), which keeps a sun-synchronous
satellite over the same local time and turns the orbit of the ISS by five degrees a day. Higher terms are left out.

Drag. a = -(1/2) rho (Cd A / m) |w| w with w the velocity through the air, which turns with the planet. The density is the U.S. Standard Atmosphere
1976 at the height above the mean sphere: a still, average atmosphere. The real one at 400 km is up to ten times denser when the Sun is active. No
lift and no heating: a spacecraft that comes down reaches the ground instead of burning up.

Which body has a shape: one that looks like the planet of the table (asset key) and has its mass and size within 2 %. A body that was edited or has
merged is not that planet any more, and stays a point. The table and its sources: figures_data.json. SI units.
"""
import ctypes
import json
import math
from bisect import bisect_right
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

import rebound

from backend.spaceflight import orbits

Vec = tuple[float, float, float]

OBLIQUITY = math.radians(84381.448 / 3600.0)  # of the ecliptic of J2000 (IAU 1976, as JPL Horizons uses it): the universes' x-y plane
ALIKE = 0.02  # a body is the planet of the table if its GM and its mean radius are within this part of the planet's
DRAG_COEFFICIENT = 2.2  # what is commonly used for a compact satellite above 150 km
AREA_M2 = 10.0
# How far flattening alone takes an orbit out of the shell between its apsides, in units of J2 R^2 / periapsis: below at most 3.0, above at most 4.3 times
# ((1 + e) / (1 - e))^2 in 1,900 orbits over five to nine revolutions, e up to 0.8 (tests/spaceflight/test_environment.py). Twice that is allowed for.
WOBBLE_BELOW, WOBBLE_ABOVE = 6.0, 9.0
# a REBOUND particle as numbers: how many, and where the velocity, the acceleration and the mass begin
WIDTH, SPEED, PULL, MASS = (n // 8 for n in (ctypes.sizeof(rebound.Particle), rebound.Particle.vx.offset, rebound.Particle.ax.offset, rebound.Particle.m.offset))
UNFELT = 1.0e-16  # [m/s^2] flattening that pulls less than this is left out: five centimetres in a year
# [1/s] drag takes away at most this part of the speed through the air per second. Only a body that has already lost its orbital speed (below about 1 km/s)
# meets the limit. Without it a light one floats down in steps of a tenth of a second and less, and the simulation stands still. Nothing falls slower than
# 98 m/s with it; a compact satellite, some hundred kilograms per square metre, does not anyway.
STOPPING = 0.1
GROWTH = 1.05  # what still acts on a spacecraft while its shell holds, compared with the value at the border of the shell


@dataclass(frozen=True)
class Air:
    heights_m: tuple
    logs: tuple  # natural logarithm of the density [kg/m^3]
    source: str

    @property
    def top_m(self) -> float:
        return self.heights_m[-1]

    def density(self, height_m: float) -> float:
        """Exponential between the heights of the table; the surface value below it, nothing above it."""
        heights = self.heights_m
        if height_m >= heights[-1]:
            return 0.0
        if height_m <= 0.0:
            return math.exp(self.logs[0])
        k = bisect_right(heights, height_m) - 1
        part = (height_m - heights[k]) / (heights[k + 1] - heights[k])
        return math.exp(self.logs[k] + part * (self.logs[k + 1] - self.logs[k]))


@dataclass(frozen=True)
class Figure:
    """The shape, axis and air of a real planet."""

    asset_key: str
    name: str
    gm: float
    mean_radius_m: float
    j2: float
    equatorial_radius_m: float
    pole: Vec  # north pole in the axes of the universe
    spin: float  # [rad/s] about it; negative: backwards
    air: Optional[Air] = None

    @property
    def strength(self) -> float:
        """J2 GM R^2 [m^5/s^2]"""
        return self.j2 * self.gm * self.equatorial_radius_m ** 2

    def equator(self) -> tuple[Vec, Vec, Vec]:
        """Axes for angles measured from the equator: x where the equator crosses the universe's x-y plane going down (for the Earth the vernal
        equinox, from which its nodes are counted), z the pole."""
        x = orbits.cross(self.pole, (0.0, 0.0, 1.0))
        x = orbits.unit(x) if orbits.norm(x) > 1.0e-9 else (1.0, 0.0, 0.0)
        return x, orbits.cross(self.pole, x), self.pole

    def is_like(self, gm: float, radius_m: float) -> bool:
        return abs(gm - self.gm) <= ALIKE * self.gm and abs(radius_m - self.mean_radius_m) <= ALIKE * self.mean_radius_m


def pole_vector(right_ascension_deg: float, declination_deg: float) -> Vec:
    """An equatorial direction (J2000) in ecliptic axes."""
    ra, dec = math.radians(right_ascension_deg), math.radians(declination_deg)
    x, y, z = math.cos(dec) * math.cos(ra), math.cos(dec) * math.sin(ra), math.sin(dec)
    c, s = math.cos(OBLIQUITY), math.sin(OBLIQUITY)
    return orbits.unit((x, c * y + s * z, -s * y + c * z))


@lru_cache(maxsize=1)
def table() -> dict:
    """asset key -> Figure"""
    data = json.loads((Path(__file__).parent / "figures_data.json").read_text(encoding="utf-8"))
    found = {}
    for b in data["bodies"]:
        air = b.get("air")
        rows = air["altitudeKmDensityKgPerM3"] if air else ()
        found[b["assetKey"]] = Figure(
            b["assetKey"], b["name"], b["gmM3PerS2"], b["meanRadiusM"], b["j2"], b["equatorialRadiusM"], pole_vector(b["poleRaDeg"], b["poleDecDeg"]),
            2.0 * math.pi / (3600.0 * b["rotationPeriodH"]),
            Air(tuple(1.0e3 * h for h, _ in rows), tuple(math.log(d) for _, d in rows), air["source"]) if air else None)
    return found


def figure_of(asset_key: Optional[str], gm: float, radius_m: float) -> Optional[Figure]:
    figure = table().get(asset_key) if asset_key else None
    return figure if figure is not None and figure.is_like(gm, radius_m) else None


@dataclass(frozen=True)
class Forces:
    """What a universe has switched on."""

    oblateness: bool = False
    drag: bool = False

    def __bool__(self) -> bool:
        return self.oblateness or self.drag


def flattening(figure: Figure, r: Vec) -> Vec:
    """Acceleration at `r` from the centre [m/s^2]."""
    x, y, z = r
    px, py, pz = figure.pole
    r2 = x * x + y * y + z * z
    d = math.sqrt(r2)
    s = (x * px + y * py + z * pz) / d
    k = -1.5 * figure.strength / (r2 * r2)
    radial, axial = k * (1.0 - 5.0 * s * s) / d, 2.0 * k * s
    return radial * x + axial * px, radial * y + axial * py, radial * z + axial * pz


def drift(figure: Figure, a: float, e: float, inclination: float) -> tuple[float, float]:
    """Mean rates (rad/s) at which flattening turns the node along the equator and the periapsis within the plane, to first order in J2
    (Vallado, Fundamentals of Astrodynamics, chapter 9). `inclination`: to the planet's equator."""
    rate = 1.5 * math.sqrt(figure.gm / a ** 3) * figure.j2 * (figure.equatorial_radius_m / (a * (1.0 - e * e))) ** 2
    c = math.cos(inclination)
    return -rate * c, 0.5 * rate * (5.0 * c * c - 1.0)


def through_air(figure: Figure, r: Vec, v: Vec) -> Vec:
    """Velocity relative to air that turns with the planet."""
    px, py, pz = figure.pole
    w = figure.spin
    return (v[0] - w * (py * r[2] - pz * r[1]), v[1] - w * (pz * r[0] - px * r[2]), v[2] - w * (px * r[1] - py * r[0]))


def drag(figure: Figure, r: Vec, v: Vec, radius_m: float, ballistic: float) -> Vec:
    """Acceleration [m/s^2]. `ballistic`: Cd A / m [m^2/kg]; `radius_m`: of the body in the universe, from which heights are measured.
    Near the ground it is held at what stops a body within ten seconds (`STOPPING`)."""
    density = figure.air.density(orbits.norm(r) - radius_m) if figure.air is not None else 0.0
    if density == 0.0:
        return 0.0, 0.0, 0.0
    w = through_air(figure, r, v)
    k = -min(0.5 * density * ballistic * orbits.norm(w), STOPPING)
    return k * w[0], k * w[1], k * w[2]


@dataclass(frozen=True)
class Surroundings:
    """Everything the force callback needs to know: the forces switched on, the planets (body id -> Figure) and the spacecraft (id -> Cd A [m^2])."""

    forces: Forces
    figures: dict = field(default_factory=dict)
    craft: dict = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.forces and self.figures and self.craft)

    def pairs(self, particles) -> list:
        """What acts on each spacecraft that is there: (its place, its id, Cd A, flattened planets, planets with air). A place is where the body's
        position begins in the particles seen as one array of numbers (`numbers`); a planet comes with what the formulas need."""
        index = {p.name: k for k, p in enumerate(particles)}
        planets = [(WIDTH * index[k], f, particles[index[k]].r) for k, f in self.figures.items() if k in index]
        flat = tuple((j, math.sqrt(3.0 * f.strength / UNFELT), -1.5 * f.strength, *f.pole) for j, f, _ in planets) if self.forces.oblateness else ()
        airy = tuple((j, (r + f.air.top_m) ** 2, r, f) for j, f, r in planets if f.air is not None) if self.forces.drag else ()
        return [(WIDTH * index[c], c, area, flat, airy if area > 0.0 else ()) for c, area in self.craft.items() if c in index]

    @staticmethod
    def numbers(particles):
        """The particles of a simulation as one array, to read and to write: valid as long as none is added or removed."""
        return (ctypes.c_double * (WIDTH * len(particles))).from_address(ctypes.addressof(particles[0]))

    @staticmethod
    def push(a, pairs: list, burning: dict) -> None:
        """Add the accelerations to `a`, the `numbers`. `burning`: id -> mass of a spacecraft whose engine runs (its particle has the mass at the
        ignition). REBOUND asks for this some twenty times a step, hence the array, and `flattening` written out."""
        for i, name, area, flat, airy in pairs:
            x0, y0, z0 = a[i], a[i + 1], a[i + 2]
            ax = ay = az = 0.0
            for j, far, k, px, py, pz in flat:
                x, y, z = x0 - a[j], y0 - a[j + 1], z0 - a[j + 2]
                r2 = x * x + y * y + z * z
                if r2 > far:
                    continue
                f, axis = k / (r2 * r2 * math.sqrt(r2)), x * px + y * py + z * pz
                radial, axial = f * (1.0 - 5.0 * axis * axis / r2), 2.0 * f * axis
                ax += radial * x + axial * px
                ay += radial * y + axial * py
                az += radial * z + axial * pz
            for j, within, radius, figure in airy:
                r = (x0 - a[j], y0 - a[j + 1], z0 - a[j + 2])
                if r[0] * r[0] + r[1] * r[1] + r[2] * r[2] < within:
                    v = (a[i + SPEED] - a[j + SPEED], a[i + SPEED + 1] - a[j + SPEED + 1], a[i + SPEED + 2] - a[j + SPEED + 2])
                    d = drag(figure, r, v, radius, area / (burning.get(name) or a[i + MASS]))
                    ax, ay, az = ax + d[0], ay + d[1], az + d[2]
            a[i + PULL] += ax
            a[i + PULL + 1] += ay
            a[i + PULL + 2] += az


class Bounds:
    """How much of this can act on a spacecraft before the engine looks at the bodies again: what backend/chunking.py needs to know so that no contact
    is missed. Bodies are given by their index in the list `chunk_limit` works on."""

    def __init__(self, surroundings: Surroundings, names: list, bodies: list):
        index = {name: k for k, name in enumerate(names)}
        self.bodies, self.forces = bodies, surroundings.forces
        self.figures = {index[k]: f for k, f in surroundings.figures.items() if k in index}
        self.craft = {index[c]: area for c, area in surroundings.craft.items() if c in index}
        self._now: dict = {}
        self._calm: dict = {}

    def shell(self, i: int, p: int, periapsis: float, apoapsis: float) -> tuple:
        """The shell between the apsides of spacecraft `i` about body `p`, widened by what the flattening of `p` does within some revolutions."""
        figure = self.figures.get(p) if i in self.craft and self.forces.oblateness else None
        if figure is None:
            return periapsis, apoapsis
        unit = figure.j2 * figure.equatorial_radius_m ** 2 / periapsis
        return periapsis - WOBBLE_BELOW * unit, apoapsis + WOBBLE_ABOVE * unit * (apoapsis / periapsis) ** 2

    def flattened(self, i: int, k: int, distance: float) -> float:
        """The most the flattening of body `k` can pull spacecraft `i` with, at this distance or further away."""
        figure = self.figures.get(k) if i in self.craft and self.forces.oblateness else None
        return 0.0 if figure is None else 3.0 * figure.strength / max(distance, figure.mean_radius_m * 0.9) ** 4

    def braked(self, i: int, p: int, lowest: float) -> float:
        """The most drag spacecraft `i` can meet about body `p` while it stays above `lowest` (from the centre)."""
        figure = self.figures.get(p) if i in self.craft and self.forces.drag else None
        if figure is None or figure.air is None:
            return 0.0
        m, _, _, _ = self.bodies[i]
        density = figure.air.density(lowest - self.bodies[p][1])
        fastest = GROWTH * math.sqrt(2.0 * figure.gm / max(lowest, 0.9 * figure.mean_radius_m)) + abs(figure.spin) * (figure.mean_radius_m + figure.air.top_m)
        return 0.5 * density * self.craft[i] / m * fastest * fastest

    def now(self, i: int) -> float:
        """The size of these accelerations of body `i` at its present place."""
        if i not in self.craft:
            return 0.0
        if i not in self._now:
            self._now[i] = self._accelerations(i)
        return self._now[i]

    def _accelerations(self, i: int) -> float:
        total, (m, _, x, v) = 0.0, self.bodies[i]
        for k, figure in self.figures.items():
            r = orbits.sub(x, self.bodies[k][2])
            if self.forces.oblateness:
                total += orbits.norm(flattening(figure, r))
            if self.forces.drag:
                total += orbits.norm(drag(figure, r, orbits.sub(v, self.bodies[k][3]), self.bodies[k][1], self.craft[i] / m))
        return total

    def calm(self, i: int, j: int) -> float:
        """How long the drag of two spacecraft stays within twice its present value. inf for other pairs: drag never brings a spacecraft to a body
        sooner than it would get there without."""
        if i not in self.craft or j not in self.craft or not self.forces.drag:
            return math.inf
        for k in (i, j):
            if k not in self._calm:
                self._calm[k] = self._steady_drag(k)
        return min(self._calm[i], self._calm[j])

    def _steady_drag(self, i: int) -> float:
        """Until it has sunk half the height in which the density grows e-fold (never less than 5 km in the table)."""
        for k, figure in self.figures.items():
            r = orbits.sub(self.bodies[i][2], self.bodies[k][2])
            d = orbits.norm(r)
            if figure.air is not None and d < self.bodies[k][1] + figure.air.top_m:
                sinking = -orbits.dot(r, orbits.sub(self.bodies[i][3], self.bodies[k][3])) / d
                return 2.5e3 / sinking if sinking > 0.0 else math.inf
        return math.inf
