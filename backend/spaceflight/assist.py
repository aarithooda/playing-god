"""Orbit changes by goal: "circularise", "raise the apoapsis to 2000 km", "a 500 x 35786 km orbit", "match the Moon's plane", "escape with
3 km/s": the manoeuvre nodes that do it, for a spacecraft orbiting one body.

Two-body theory says which burn is needed at a given point (vis-viva, plane rotation), but the numbers it needs come from flying: every burn is
designed on a private copy of the universe, at the place the perturbed craft really reaches, from the state it really has there, with the engine's own
burn code (planner._Flyer), and the next burn starts from the result. A finite burn is retuned until the flown orbit has the requested
apsis or energy, so gravity losses are included. The returned orbit is therefore the one the simulation will give, not a formula.

    in-plane burns   horizontal, at an apsis (anywhere on a near-circular orbit): v = sqrt(2 mu (1/r - 1/(r + x))) makes x the opposite apsis
    two apsides      the cheapest of the four orders (leave from either apsis, set either target first): Hohmann's transfer between circles
    plane change     at the line of nodes, by turning the horizontal velocity; of the two nodes the slower (cheaper) one
    escape           at the periapsis (Oberth), v = sqrt(v_inf^2 + 2 mu / r)
"""
import math
import time
from dataclasses import dataclass
from typing import Callable, Optional

from backend.spaceflight import orbits
from backend.spaceflight.craft import Spacecraft
from backend.spaceflight.dynamics import build_hierarchy, burn_window, gravitators, particle_index, relative_state
from backend.spaceflight.planner import _DESIGN, _Flyer, _Watch, PlannerTimeout, _copy, _integrate

LEAD_S = 60.0  # the first ignition is at least this far ahead, so that the plan can be read before it happens
CIRCULAR_E = 1.0e-4  # below this an apsis means nothing: burn anywhere
NEGLIGIBLE_M_PER_S = 1.0e-3
SAME_PLANE_RAD = 1.0e-6
MAX_TUNING = 8
TUNED_REL = 1.0e-9


class AssistError(ValueError):
    """The goal cannot be reached this way (the message says why)."""


@dataclass(frozen=True)
class Goal:
    kind: str  # "circularize" | "apoapsis" | "periapsis" | "orbit" | "plane" | "inclination" | "escape"
    at: str = "best"  # circularize: "periapsis" | "apoapsis" | "now" | "best"
    altitude_m: Optional[float] = None  # apoapsis / periapsis; orbit: its periapsis
    apoapsis_altitude_m: Optional[float] = None  # orbit (None: circular)
    plane_of_id: Optional[str] = None  # plane: a body or spacecraft orbiting the same body
    inclination_deg: Optional[float] = None  # inclination
    excess_speed: float = 0.0  # escape
    mode: str = "impulsive"


@dataclass(frozen=True)
class Burn:
    epoch_s: float
    components: tuple  # prograde, normal, radial-out [m/s]
    label: str
    start_s: float
    end_s: float
    propellant_kg: float
    feasible: bool
    state: tuple  # (r, v) relative to the reference body after the burn
    mass_kg: float


@dataclass(frozen=True)
class Proposal:
    reference_id: str
    before: tuple  # (r, v)
    burns: tuple
    delta_v: float
    propellant_kg: float
    feasible: bool


def _opposite_speed(mu: float, r: float, x: float) -> float:
    """Horizontal speed at r that makes x the other apsis."""
    return math.sqrt(2.0 * mu * x / (r * (r + x)))


class _Designer:
    def __init__(self, sim, craft_id: str, craft: Spacecraft, reference, mode: str, watch, name: Callable):
        self.sim, self.craft_id, self.reference, self.mode, self.watch, self.name = sim, craft_id, reference, mode, watch, name
        self.craft, self.flyer, self.propellant = craft, _Flyer(craft_id, craft), craft.propellant_kg
        self.start = sim.t
        self.burns: list[Burn] = []

    @property
    def mu(self) -> float:
        return self.sim.G * (self.reference.mass_kg + self.craft.dry_mass_kg + self.propellant)

    def state(self, sim=None) -> tuple:
        sim = sim or self.sim
        return relative_state(sim.particles[particle_index(sim, self.craft_id)], sim.particles[particle_index(sim, self.reference.id)])

    def elements(self, sim=None) -> orbits.Elements:
        try:
            return orbits.state_to_elements(*self.state(sim), self.mu)
        except orbits.OrbitError as exc:
            raise AssistError(f"the present orbit about {self.name(self.reference.id)} is degenerate: {exc}") from exc

    # ---------- where ----------
    def when(self, anomaly: Callable, delta_v: float) -> float:
        """When the craft is next at the true anomaly `anomaly(elements)`, on its perturbed path; late enough for the ignition of `delta_v`."""
        duration = 0.0
        if self.mode == "finite":
            w = burn_window(delta_v, 0.0, False, self.craft.dry_mass_kg + self.propellant, self.propellant, self.craft.thrust_n, self.craft.isp_s)
            duration = w.end_s
        earliest = self.sim.t + (LEAD_S if not self.burns else 1.0) + 0.5 * duration
        el = self.elements()
        wait = orbits.time_to_true_anomaly(el, self.mu, anomaly(el))
        if el.e < 1.0:
            period = orbits.orbital_period(self.mu, el.a)
            if self.sim.t + wait < earliest:
                wait += period * math.ceil((earliest - self.sim.t - wait) / period)
        elif self.sim.t + wait < earliest:
            raise AssistError("on this escape trajectory that point has already passed (or comes too soon for the burn)")
        self._not_through_the_ground(el, wait)
        probe = _copy(self.sim, self.watch)
        epoch = probe.t + wait
        for _ in range(5):
            _integrate(probe, epoch)
            el = self.elements(probe)
            shift = orbits.time_to_true_anomaly(el, self.mu, anomaly(el))
            if el.e < 1.0:
                period = orbits.orbital_period(self.mu, el.a)
                shift = (shift + 0.5 * period) % period - 0.5 * period
            epoch += shift
            if abs(shift) < 1.0e-3:
                break
        return max(epoch, earliest)

    def soon(self, delta_v: float) -> float:
        """The first time a burn of `delta_v` can be centred on (for a near-circular orbit, where every point will do)."""
        half = 0.0
        if self.mode == "finite":
            half = 0.5 * burn_window(delta_v, 0.0, False, self.craft.dry_mass_kg + self.propellant, self.propellant, self.craft.thrust_n, self.craft.isp_s).end_s
        return self.sim.t + (LEAD_S if not self.burns else 1.0) + half

    def _not_through_the_ground(self, el: orbits.Elements, wait: float) -> None:
        radius = self.reference.radius_m + self.sim.particles[particle_index(self.sim, self.craft_id)].r
        if el.periapsis > radius:
            return
        cos_nu = (el.a * (1.0 - el.e ** 2) / radius - 1.0) / el.e
        if abs(cos_nu) <= 1.0 and 0.0 <= orbits.time_to_true_anomaly(el, self.mu, orbits.TWO_PI - math.acos(cos_nu)) < wait:
            raise AssistError(f"the spacecraft hits {self.name(self.reference.id)} before it gets to that point")

    # ---------- what ----------
    def burn(self, epoch: float, wanted: Callable, label: str, measure: Optional[Callable] = None) -> None:
        """Burn at `epoch` so that the velocity becomes `wanted(r, v)`. `measure(r, v)`: a number the flown finite burn must give, too."""
        probe = _copy(self.sim, self.watch)
        _integrate(probe, epoch)
        r, v = self.state(probe)
        after = wanted(r, v)
        components = tuple(orbits.dot(orbits.sub(after, v), axis) for axis in orbits.vnb_axes(r, v))
        if orbits.norm(components) < NEGLIGIBLE_M_PER_S:
            return
        if self.mode == "finite" and measure is not None:
            components = self._tuned(epoch, components, measure, measure(r, after))
        left, _, window, delivered = self.flyer.burn(self.sim, self.propellant, epoch, self.mode, self.reference.id, components)
        dv = orbits.norm(components)
        self.burns.append(Burn(epoch, components, label, window[0], window[1], self.propellant - left, delivered >= dv * (1.0 - 1.0e-9), self.state(),
                               self.craft.dry_mass_kg + left))
        self.propellant = left

    def _tuned(self, epoch: float, components: tuple, measure: Callable, target: float) -> tuple:
        """Scale the finite burn until the flown orbit measures `target` (secant)."""
        def miss(k: float) -> float:
            trial = _copy(self.sim, self.watch)
            scaled = orbits.scale(components, k)
            _, _, _, delivered = self.flyer.burn(trial, self.propellant, epoch, "finite", self.reference.id, scaled)
            if delivered < orbits.norm(scaled) * (1.0 - 1.0e-9):
                raise _OutOfPropellant()
            return measure(*self.state(trial)) - target

        try:
            k0, f0 = 1.0, miss(1.0)
            k1 = 1.001
            for _ in range(MAX_TUNING):
                f1 = miss(k1)
                if abs(f1) <= TUNED_REL * abs(target) or f1 == f0:
                    break
                k0, f0, k1 = k1, f1, max(0.5, min(2.0, k1 - f1 * (k1 - k0) / (f1 - f0)))
            return orbits.scale(components, k1)
        except _OutOfPropellant:
            return components  # reported as not feasible

    # ---------- the goals ----------
    def set_opposite(self, epoch: float, x: float, label: str) -> None:
        """A horizontal burn at `epoch` that puts the opposite apsis at the radius `x`."""
        mu = self.mu

        def wanted(r: tuple, v: tuple) -> tuple:
            forward = orbits.unit(orbits.cross(orbits.cross(r, v), r))
            return orbits.scale(forward, _opposite_speed(mu, orbits.norm(r), x))

        def measure(r: tuple, v: tuple) -> float:  # 1 / (opposite apsis): continuous through the parabola, unlike the apsis itself
            h, rn = orbits.norm(orbits.cross(r, v)), orbits.norm(r)
            e = orbits.norm(orbits.sub(orbits.scale(orbits.cross(v, orbits.cross(r, v)), 1.0 / mu), orbits.unit(r)))
            if abs(x / start - 1.0) < CIRCULAR_E:
                return 0.5 * orbits.dot(v, v) - mu / rn  # a circle: its energy
            return (1.0 - e if x > start else 1.0 + e) * mu / (h * h)

        probe = _copy(self.sim, self.watch)
        _integrate(probe, epoch)
        start = orbits.norm(self.state(probe)[0])
        self.burn(epoch, wanted, label, measure)

    def apsis(self, which: str, delta_v: float) -> float:
        """When the craft is next at its periapsis / apoapsis (any time will do on a near-circular orbit)."""
        el = self.elements()
        if el.e < CIRCULAR_E:
            return self.soon(delta_v)
        if which == "apoapsis" and el.e >= 1.0:
            raise AssistError("an escape trajectory has no apoapsis")
        return self.when(lambda _: math.pi if which == "apoapsis" else 0.0, delta_v)

    def circularize(self, at: str) -> None:
        el = self.elements()
        if el.e < 1.0e-9:
            return
        if at == "now":
            r, v = self.state()
            speed = orbits.circular_speed(self.mu, orbits.norm(r))
            epoch = self.soon(orbits.norm(v) + speed if el.e >= 1.0 else abs(orbits.norm(v) - speed) + abs(orbits.dot(v, orbits.unit(r))))
            probe = _copy(self.sim, self.watch)
            _integrate(probe, epoch)
            self.set_opposite(epoch, orbits.norm(self.state(probe)[0]), "Circularise")
            return
        if at == "best":  # the apoapsis is always the cheaper place, but it may be far away or absent
            at = "periapsis" if el.e >= 1.0 else "apoapsis"
        if el.e >= 1.0 and at == "apoapsis":
            raise AssistError("an escape trajectory has no apoapsis; circularise at the periapsis")
        r = el.apoapsis if at == "apoapsis" else el.periapsis
        if not r > self.reference.radius_m:
            raise AssistError(f"the periapsis is below the surface of {self.name(self.reference.id)}; circularise at the apoapsis")
        speed = orbits.vis_viva_speed(self.mu, r, el.a)
        epoch = self.apsis(at, abs(orbits.circular_speed(self.mu, r) - speed))
        probe = _copy(self.sim, self.watch)
        _integrate(probe, epoch)
        self.set_opposite(epoch, orbits.norm(self.state(probe)[0]), f"Circularise at {at}")

    def one_apsis(self, which: str, radius: float) -> None:
        el = self.elements()
        if which == "apoapsis":
            if radius < el.periapsis * (1.0 - CIRCULAR_E):
                raise AssistError(f"the apoapsis cannot be below the periapsis ({(el.periapsis - self.reference.radius_m) / 1e3:.0f} km altitude): "
                                  "lower the periapsis first, or ask for the whole orbit")
            r = el.periapsis
        else:
            if el.e >= 1.0:
                raise AssistError("on an escape trajectory set the apoapsis first (a burn at the periapsis)")
            if radius > el.apoapsis * (1.0 + CIRCULAR_E):
                raise AssistError(f"the periapsis cannot be above the apoapsis ({(el.apoapsis - self.reference.radius_m) / 1e3:.0f} km altitude): "
                                  "raise the apoapsis first, or ask for the whole orbit")
            r = el.apoapsis
        now = math.sqrt(max(0.0, self.mu * (2.0 / r - 1.0 / el.a)))
        epoch = self.apsis("periapsis" if which == "apoapsis" else "apoapsis", abs(_opposite_speed(self.mu, r, radius) - now))
        self.set_opposite(epoch, radius, f"Set {which}")

    def whole_orbit(self, periapsis: float, apoapsis: float) -> None:
        el, mu = self.elements(), self.mu
        starts = [("periapsis", el.periapsis)] + ([("apoapsis", el.apoapsis)] if el.e < 1.0 else [])
        if el.e < CIRCULAR_E:
            starts = [("periapsis", orbits.norm(self.state()[0]))]
        best = None
        for which, r in starts:
            if not r > self.reference.radius_m:
                continue
            v0 = math.sqrt(max(0.0, mu * (2.0 / r - 1.0 / el.a)))
            for first, second in ((apoapsis, periapsis), (periapsis, apoapsis)):
                one = abs(_opposite_speed(mu, r, first) - v0)
                two = abs(_opposite_speed(mu, first, second) - _opposite_speed(mu, first, r))
                if best is None or one + two < best[0] - 1.0e-6:
                    best = (one + two, which, r, first, second, one, two)
        if best is None:
            raise AssistError(f"the present orbit does not clear {self.name(self.reference.id)}: raise the periapsis first")
        _, which, r, first, second, one, two = best
        if one >= NEGLIGIBLE_M_PER_S:
            self.set_opposite(self.apsis(which, one), first, "Transfer burn")
        if two >= NEGLIGIBLE_M_PER_S:
            arrival = ("apoapsis" if first > r else "periapsis") if one >= NEGLIGIBLE_M_PER_S else ("apoapsis" if which == "periapsis" else "periapsis")
            self.set_opposite(self.apsis(arrival, two), second, "Arrival burn" if one >= NEGLIGIBLE_M_PER_S else "Transfer burn")

    def turn(self, normal: tuple, label: str) -> None:
        """Rotate the orbit plane to the unit `normal`."""
        r, v = self.state()
        el, h = self.elements(), orbits.cross(r, v)
        angle = orbits.plane_angle(h, normal)
        if angle < SAME_PLANE_RAD:
            return
        if math.pi - angle < 1.0e-3:
            raise AssistError("the wanted plane is the present one flown the other way round: reversing an orbit costs twice the orbital speed; "
                              "launch in the other direction instead")
        line = orbits.unit(orbits.cross(h, normal))

        def anomaly(side: float) -> Callable:
            def of(e: orbits.Elements) -> float:
                p, q, _ = orbits.perifocal_axes(e.i, e.raan, e.argp)
                return orbits.wrap(math.atan2(side * orbits.dot(line, q), side * orbits.dot(line, p)))
            return of

        semi_latus = el.a * (1.0 - el.e ** 2)
        options = []
        for side in (1.0, -1.0):
            nu = anomaly(side)(el)
            if 1.0 + el.e * math.cos(nu) <= 1.0e-6:
                continue  # that direction lies beyond the asymptote
            horizontal = math.sqrt(self.mu / semi_latus) * (1.0 + el.e * math.cos(nu))
            wait = orbits.time_to_true_anomaly(el, self.mu, nu)
            if wait >= 0.0:
                options.append((2.0 * horizontal * math.sin(0.5 * angle), wait, side))
        if not options:
            raise AssistError("this escape trajectory does not cross the wanted plane again")
        options.sort()
        if len(options) == 2 and options[1][0] < 1.01 * options[0][0] and options[1][1] < options[0][1]:
            options.reverse()  # equally cheap: the one that comes first
        delta_v, _, side = options[0]

        def wanted(r: tuple, v: tuple) -> tuple:
            up = orbits.unit(r)
            radial = orbits.dot(v, up)
            horizontal = orbits.norm(orbits.sub(v, orbits.scale(up, radial)))
            return orbits.add(orbits.scale(up, radial), orbits.scale(orbits.unit(orbits.cross(normal, up)), horizontal))

        self.burn(self.when(anomaly(side), delta_v), wanted, label)

    def escape(self, excess: float) -> None:
        el, mu = self.elements(), self.mu
        r = el.periapsis if el.e >= CIRCULAR_E else orbits.norm(self.state()[0])
        if not r > self.reference.radius_m:
            raise AssistError(f"the periapsis is below the surface of {self.name(self.reference.id)}: raise it first")
        now, then = math.sqrt(max(0.0, mu * (2.0 / r - 1.0 / el.a))), math.sqrt(excess * excess + 2.0 * mu / r)
        if then <= now:
            raise AssistError(f"the spacecraft already escapes with {math.sqrt(max(0.0, -mu / el.a)):.0f} m/s of excess speed")

        def wanted(q: tuple, v: tuple) -> tuple:
            return orbits.scale(orbits.unit(v), math.sqrt(excess * excess + 2.0 * mu / orbits.norm(q)))

        self.burn(self.apsis("periapsis", then - now), wanted, "Escape burn",
                  lambda q, v: orbits.dot(v, v) - 2.0 * mu / orbits.norm(q) + 2.0 * mu / r)  # v_inf^2, shifted off zero


class _OutOfPropellant(Exception):
    pass


def design(sim, craft_id: str, craft: Spacecraft, craft_ids: set, goal: Goal, *, time_budget_s: float = 25.0, clock=time.monotonic,
           names: Optional[dict] = None) -> Proposal:
    """The burns that reach `goal`, designed on copies of `sim`. Raises AssistError (with the reason) or PlannerTimeout."""
    names = names or {}

    def name(body_id: str) -> str:
        return names.get(body_id, body_id)

    p = sim.particles[particle_index(sim, craft_id)]
    hierarchy = build_hierarchy(gravitators(sim, craft_ids))
    reference = hierarchy.reference_for((p.x, p.y, p.z))
    if reference is None:
        raise AssistError("the spacecraft is not near any body")
    if not craft.has_engine or not craft.propellant_kg > 0.0:
        raise AssistError("the spacecraft has no usable propulsion (specific impulse and propellant are needed)")
    if goal.mode == "finite" and not craft.thrust_n > 0.0:
        raise AssistError("finite burns need a thrust above zero")
    soi = hierarchy.soi[reference.id]
    watch = _DESIGN.watch = _Watch(clock, clock(), time_budget_s)
    try:
        d = _Designer(_copy(sim, watch), craft_id, craft, reference, goal.mode, watch, name)
        before = d.state()

        def radius(altitude: float) -> float:
            x = reference.radius_m + altitude
            if not x > reference.radius_m + p.r:
                raise AssistError(f"that altitude is not above the surface of {name(reference.id)}")
            if not x < soi:
                raise AssistError(f"that altitude is outside the sphere of influence of {name(reference.id)} "
                                  f"({(soi - reference.radius_m) / 1e3:.0f} km altitude): the orbit would not hold")
            return x

        if goal.kind == "circularize":
            d.circularize(goal.at)
        elif goal.kind in ("apoapsis", "periapsis"):
            d.one_apsis(goal.kind, radius(goal.altitude_m))
        elif goal.kind == "orbit":
            low = radius(goal.altitude_m)
            high = low if goal.apoapsis_altitude_m is None else radius(goal.apoapsis_altitude_m)
            d.whole_orbit(min(low, high), max(low, high))
        elif goal.kind == "plane":
            d.turn(_plane_of(sim, goal.plane_of_id, reference, name), f"Match plane of {name(goal.plane_of_id)}"[:64])
        elif goal.kind == "inclination":
            el = d.elements()
            i = math.radians(goal.inclination_deg)
            _, _, normal = orbits.perifocal_axes(i, el.raan, 0.0)
            d.turn(normal, "Change inclination")
        elif goal.kind == "escape":
            d.escape(goal.excess_speed)
        else:
            raise AssistError(f"unknown goal: {goal.kind}")
    except orbits.OrbitError as exc:
        raise AssistError(str(exc)) from exc
    finally:
        _DESIGN.watch = None
    if not d.burns:
        raise AssistError("the orbit is already as requested: no burn is needed")
    return Proposal(reference.id, before, tuple(d.burns), sum(orbits.norm(b.components) for b in d.burns), sum(b.propellant_kg for b in d.burns),
                    all(b.feasible for b in d.burns))


def _plane_of(sim, other_id: str, reference, name: Callable) -> tuple:
    """Unit normal of the orbit of `other_id` about the reference body."""
    if other_id == reference.id:
        raise AssistError(f"the spacecraft orbits {name(other_id)} itself: choose a body or spacecraft that orbits it")
    r, v = relative_state(sim.particles[particle_index(sim, other_id)], sim.particles[particle_index(sim, reference.id)])
    h = orbits.cross(r, v)
    if orbits.norm(h) == 0.0:
        raise AssistError(f"{name(other_id)} moves radially: it has no orbit plane")
    return orbits.unit(h)


__all__ = ["AssistError", "Burn", "Goal", "PlannerTimeout", "Proposal", "design"]
