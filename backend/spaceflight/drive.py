"""What a vehicle in stages can do: the burn arithmetic of dynamics.py, applied to one stage after the other.

A stage is dropped at the moment it is empty, and the next one goes on without a gap. So one number, the propellant left in the WHOLE vehicle,
says everything: which stage burns, what the vehicle weighs, how much delta-v is left. The engine and the planners hand that number around;
this module turns it into masses, impulses and burn windows. A spacecraft without stages goes through exactly the formulas of dynamics.py.

Pure arithmetic, SI units, no REBOUND calls.
"""
import math
from dataclasses import dataclass, replace

from backend.spaceflight import orbits
from backend.spaceflight.craft import EMPTY, Spacecraft, Stage
from backend.spaceflight.dynamics import BurnWindow, ImpulseResult, Leg, Vec, burn_window, plan_impulse
from backend.spaceflight.propulsion import delta_v_capacity, exhaust_velocity, mass_flow


@dataclass(frozen=True)
class Drive:
    parts: tuple  # Stage records in order of use; the last is the spacecraft itself (its name is empty)
    dry: tuple  # dry mass attached while part k burns: its own and that of everything after it
    above: tuple  # propellant in the parts after k: what is left when part k is empty

    @classmethod
    def of(cls, craft: Spacecraft) -> "Drive":
        own = Stage("", craft.dry_mass_kg, craft.propellant_kg, craft.propellant_capacity_kg, craft.thrust_n, craft.isp_s)
        parts = (*craft.stages, own)
        dry, above = [own.dry_mass_kg], [0.0]
        for k in range(len(parts) - 2, -1, -1):
            dry.append(dry[-1] + parts[k].dry_mass_kg)
            above.append(above[-1] + parts[k + 1].propellant_kg)
        return cls(parts, tuple(reversed(dry)), tuple(reversed(above)))

    @property
    def propellant(self) -> float:
        return self.above[0] + self.parts[0].propellant_kg

    def index(self, propellant: float) -> int:
        """The part that burns next when `propellant` is left in the whole vehicle."""
        for k in range(len(self.parts) - 1):
            if propellant - self.above[k] > EMPTY * self.parts[k].propellant_capacity_kg:
                return k
        return len(self.parts) - 1

    def part(self, propellant: float) -> Stage:
        return self.parts[self.index(propellant)]

    def mass(self, propellant: float) -> float:
        return self.dry[self.index(propellant)] + propellant

    def separated(self, propellant: float) -> float:
        """The propellant left after the stage that would burn next is dropped with what is in it."""
        k = self.index(propellant)
        return self.above[k] if k < len(self.parts) - 1 else propellant

    def after_burn(self, before: float, used: float, separate: bool) -> float:
        """The propellant left after a burn that used `used`; `separate`: the stage that began it goes, if the burn has not emptied it."""
        left = before - used
        return self.separated(left) if separate and self.index(left) == self.index(before) else left

    def dropped(self, before: float, after: float) -> tuple:
        """The names of the stages that go while the propellant falls from `before` to `after`."""
        return tuple(s.name for s in self.parts[self.index(before):self.index(after)])

    def stronger(self, factor: float) -> "Drive":
        return replace(self, parts=tuple(replace(s, thrust_n=factor * s.thrust_n) for s in self.parts))

    def _capacities(self, propellant: float) -> list:
        """(part, delta-v) of every part from the one that burns next, down to empty tanks."""
        out = []
        for k in range(self.index(propellant), len(self.parts)):
            out.append((k, delta_v_capacity(self.dry[k] + self.above[k], propellant - self.above[k], self.parts[k].isp_s)))
            propellant = self.above[k]
        return out

    def capacity(self, propellant: float) -> float:
        """Delta-v left in the whole vehicle."""
        return sum(dv for _, dv in self._capacities(propellant))

    def shares(self) -> list:
        """What each part contributes to the delta-v, in order of use."""
        return [dv for _, dv in self._capacities(self.propellant)]

    def burn_time(self, propellant: float):
        """Seconds at full thrust until every tank is empty (None: an engine without thrust is among them)."""
        total = 0.0
        for k in range(self.index(propellant), len(self.parts)):
            left, propellant = propellant - self.above[k], self.above[k]
            flow = mass_flow(self.parts[k].thrust_n, self.parts[k].isp_s)
            if left > 0.0 and not flow > 0.0:
                return None
            total += left / flow if left > 0.0 else 0.0
        return total

    def impulse(self, commanded: Vec, propellant: float) -> ImpulseResult:
        """The impulse the vehicle can deliver, dropping the stages it empties."""
        k, last = self.index(propellant), len(self.parts) - 1
        res = plan_impulse(commanded, self.mass(propellant), propellant - self.above[k], self.parts[k].isp_s)
        magnitude = orbits.norm(commanded)
        if k == last or not res.shortfall > 0.0:
            return res
        delivered, used = res.delivered, propellant - self.above[k]
        while k < last:
            k += 1
            res = plan_impulse((magnitude - delivered, 0.0, 0.0), self.dry[k] + self.above[k - 1], self.above[k - 1] - self.above[k], self.parts[k].isp_s)
            delivered, used = delivered + res.delivered, used + res.propellant_used_kg
            if not res.shortfall > 0.0:
                delivered = magnitude
                break
        return ImpulseResult(orbits.scale(commanded, delivered / magnitude), delivered, used, magnitude - delivered)

    def window(self, dv: float, epoch_s: float, centered: bool, propellant: float) -> BurnWindow:
        """Ignition and cutoff of a burn of `dv`, with one leg for every stage that takes part. Centred: half its length lies before `epoch_s`."""
        k, last = self.index(propellant), len(self.parts) - 1
        part = self.parts[k]
        w = burn_window(dv, epoch_s, centered, self.mass(propellant), propellant - self.above[k], part.thrust_n, part.isp_s)
        if k == last or w.feasible:
            legs = () if not w.end_s > w.start_s else (Leg(w.start_s, w.end_s, self.mass(propellant), w.propellant_kg, part.thrust_n, part.isp_s, w.delivered),)
            return replace(w, legs=legs)
        pieces, delivered, length, left = [], 0.0, 0.0, propellant
        while True:
            part = self.parts[k]
            w = burn_window(dv - delivered, 0.0, False, self.dry[k] + left, left - self.above[k], part.thrust_n, part.isp_s)
            if w.end_s > 0.0:
                pieces.append((length, length + w.end_s, self.dry[k] + left, w, part))
            delivered, length = delivered + w.delivered, length + w.end_s
            if w.feasible or k == last:
                break
            left, k = self.above[k], k + 1
        start = epoch_s - 0.5 * length if centered else epoch_s
        legs = tuple(Leg(start + a, start + b, mass, piece.propellant_kg, part.thrust_n, part.isp_s, piece.delivered) for a, b, mass, piece, part in pieces)
        used = sum(leg.propellant_kg for leg in legs)
        return BurnWindow(start, legs[-1].end_s, used, w.feasible, dv if w.feasible else delivered, legs)


def performance(craft: Spacecraft, gravity: float, required_delta_v: float | None = None) -> dict:
    """What a vehicle can do at full mass in the local `gravity` (m/s^2). None where there is no finite answer. `propellantForRequiredKg`: what the
    spacecraft itself would need for `required_delta_v`; not given for a vehicle in stages, where the answer depends on how it is shared out."""
    drive = Drive.of(craft)
    full = drive.propellant
    first = drive.part(full)
    flow, mass = mass_flow(first.thrust_n, first.isp_s), drive.mass(full)
    needed = None
    if required_delta_v is not None and not craft.stages and craft.isp_s > 0.0:
        exponent = required_delta_v / exhaust_velocity(craft.isp_s)
        needed = craft.dry_mass_kg * math.expm1(exponent) if exponent < 100.0 else None  # beyond e^100 no tank exists
    acceleration = first.thrust_n / mass if flow > 0.0 else 0.0
    return {"deltaVMPerS": drive.capacity(full), "massFlowKgPerS": flow, "burnTimeS": drive.burn_time(full) if flow > 0.0 else None,
            "accelerationMPerS2": acceleration, "thrustToWeight": acceleration / gravity if gravity > 0.0 else 0.0,
            "propellantForRequiredKg": needed, "stageDeltaVMPerS": drive.shares()}
