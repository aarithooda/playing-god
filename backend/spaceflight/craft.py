"""The spaceflight state of ONE universe: spacecraft, manoeuvre nodes, missions and the collision halt.

Everything here is a value. The records are frozen dataclasses and the book only swaps whole records, so `copy()` (new dicts over the
same immutable records) is an exact, cheap rollback point: the engine takes one for every step, mutation, snapshot and reset, exactly
as it does for its other side tables (materials, rotations, ...). Nothing in this module touches REBOUND.

A spacecraft is a particle of the universe's REBOUND simulation whose id is in `SpaceflightBook.craft`. Its gravitational mass is
dry mass + propellant, of itself and of the stages still attached; the book is the only place that knows the split.
"""
from dataclasses import dataclass, field, replace
from typing import Optional

from backend.spaceflight.environment import AREA_M2, DRAG_COEFFICIENT, Forces

Vec = tuple[float, float, float]
State = tuple[Vec, Vec]  # (position, velocity) relative to a reference body

MANEUVER_STATUSES = ("planned", "executing", "executed", "failed")
MISSION_STATUSES = ("draft", "planned", "in_progress", "completed", "failed", "unsupported")


EMPTY = 1.0e-9  # share of its propellant below which a stage counts as empty (round-off of a burn that ends exactly with the tank)


@dataclass(frozen=True)
class Stage:
    """A propulsion stage below a spacecraft. It pushes everything above it and is dropped when it is empty, or on request."""

    name: str
    dry_mass_kg: float
    propellant_kg: float
    propellant_capacity_kg: float
    thrust_n: float
    isp_s: float

    @property
    def mass_kg(self) -> float:
        return self.dry_mass_kg + self.propellant_kg


@dataclass(frozen=True)
class Spacecraft:
    """The masses and the engine are those of the spacecraft itself; `stages` are attached below it, in the order they burn (drive.py)."""

    id: str
    dry_mass_kg: float
    propellant_kg: float
    propellant_capacity_kg: float  # what it was loaded with (gauge reference); never less than propellant_kg
    thrust_n: float  # 0 = no engine fitted
    isp_s: float  # 0 = no engine fitted
    home_body_id: Optional[str]  # the body it was placed around (provenance only; the live reference body is computed)
    created_at_s: float
    stages: tuple = ()
    drag_area_m2: float = AREA_M2  # what the air meets, on average (environment.py)
    drag_coefficient: float = DRAG_COEFFICIENT

    @property
    def total_propellant_kg(self) -> float:
        return self.propellant_kg if not self.stages else self.propellant_kg + sum(s.propellant_kg for s in reversed(self.stages))

    @property
    def mass_kg(self) -> float:
        mass = self.dry_mass_kg + self.propellant_kg
        return mass if not self.stages else mass + sum(s.mass_kg for s in self.stages)

    @property
    def has_engine(self) -> bool:
        return bool(self.stages) or self.isp_s > 0.0

    @property
    def active_thrust_n(self) -> float:
        """Thrust of the engine that burns next."""
        return self.stages[0].thrust_n if self.stages else self.thrust_n

    def spent(self, propellant: float) -> "Spacecraft":
        """The same spacecraft with `propellant` left in the whole vehicle: the first stages are used up first, and an empty one is gone."""
        stages, above = list(self.stages), self.total_propellant_kg
        while stages:
            above -= stages[0].propellant_kg
            left = propellant - above
            if left > EMPTY * stages[0].propellant_capacity_kg:
                stages[0] = replace(stages[0], propellant_kg=left)
                return replace(self, stages=tuple(stages))
            stages.pop(0)
        return replace(self, propellant_kg=max(propellant, 0.0), stages=())

    def to_digest(self) -> list:
        own = [float(v).hex() for v in (self.dry_mass_kg, self.propellant_kg, self.thrust_n, self.isp_s)]
        if (self.drag_area_m2, self.drag_coefficient) != (AREA_M2, DRAG_COEFFICIENT):
            own += [float(self.drag_area_m2).hex(), float(self.drag_coefficient).hex()]
        return own + [[s.name, *(float(v).hex() for v in (s.dry_mass_kg, s.propellant_kg, s.thrust_n, s.isp_s))] for s in self.stages]


@dataclass(frozen=True)
class Guide:
    """What a trim steers for: this position relative to the node's reference body at this time. The burn is known only when the node is due: it takes
    away the difference between the actual state and the planned one (lambert.steer), on top of `burn` (inertial), which the plan itself makes there."""

    position: Vec
    epoch_s: float
    burn: Vec = (0.0, 0.0, 0.0)


@dataclass(frozen=True)
class Maneuver:
    """One manoeuvre node. `epoch_s` is the node time: the instant of an impulsive burn, and the centre (or, with
    `centered=False`, the ignition) of a finite burn. `dv` is (prograde, normal, radial-out) in the VNB frame of `reference_body_id`,
    or (x, y, z) in the inertial frame. A zero delta-v node is an OBSERVATION: the engine lands exactly on it and records the state."""

    id: str
    craft_id: str
    epoch_s: float
    mode: str  # "impulsive" | "finite"
    frame: str  # "vnb" | "inertial"
    reference_body_id: Optional[str]
    dv: Vec
    label: str = ""
    centered: bool = True
    separate_after: bool = False  # drop the stage that began the burn when it is over (if it is still attached)
    mission_id: Optional[str] = None
    role: Optional[str] = None  # "departure" | "insertion" | "arrival" | "correction" | "assist" (a flyby on the way) | "trim" | "observation" for mission nodes
    status: str = "planned"
    # schedule of a finite burn, from the mass predicted at ignition (recomputed whenever the craft's node list changes)
    start_s: float = 0.0
    end_s: float = 0.0
    planned_propellant_kg: float = 0.0
    feasible: bool = True  # False: the propellant predicted to be on board does not cover the commanded delta-v
    # execution record
    started_at_s: Optional[float] = None
    ended_at_s: Optional[float] = None
    ignition_mass_kg: Optional[float] = None
    ignition_propellant_kg: float = 0.0  # in the whole vehicle
    ignition_stages: int = 0  # how many were attached
    legs: tuple = ()  # dynamics.Leg: one for every stage that takes part
    burn_direction: Optional[Vec] = None  # inertial unit vector of an inertial-frame finite burn (fixed at ignition)
    delivered_dv: Optional[float] = None  # integral of the thrust acceleration actually applied [m/s]
    propellant_used_kg: Optional[float] = None
    failure: Optional[str] = None
    # state relative to the reference body just BEFORE the burn: predicted by the planner / recorded by the engine
    predicted_state: Optional[State] = None
    actual_state: Optional[State] = None
    actual_state_after: Optional[State] = None
    guide: Optional[Guide] = None  # a trim: planned without a burn, which is worked out when the node is due

    @property
    def dv_magnitude(self) -> float:
        return (self.dv[0] ** 2 + self.dv[1] ** 2 + self.dv[2] ** 2) ** 0.5

    @property
    def is_observation(self) -> bool:
        return self.dv_magnitude == 0.0

    @property
    def pending(self) -> bool:
        return self.status in ("planned", "executing")


@dataclass(frozen=True)
class Mission:
    id: str
    name: str
    craft_id: str
    destination_body_id: str
    objective: dict  # {"type": "orbit" | "flyby", "periapsisAltitudeM", "apoapsisAltitudeM", "direction", "toleranceM"}, or {"type": "rendezvous", "distanceM", "toleranceM"}
    status: str = "draft"
    phase: str = "not designed"
    reasons: tuple = ()  # why it is unsupported / failed / flagged (plain sentences)
    origin_body_id: Optional[str] = None
    plan: Optional[dict] = None  # the planner's result (JSON-like; never mutated in place)
    plan_revision: int = 0  # +1 per accepted plan: the client refetches the planned trajectory when it changes
    plan_fingerprint: Optional[tuple] = None  # (physics epoch, body ids) the plan was computed for
    trajectory: tuple = ()  # planned samples: (t, craft xyz, origin xyz, destination xyz[, primary xyz[, xyz of the body flown past]])
    plan_nodes: tuple = ()  # the designed manoeuvre nodes (dicts, with the predicted pre-burn state), scheduled on commit
    committed: bool = False  # the plan's manoeuvre nodes are scheduled in the simulation
    maneuver_ids: tuple = ()
    checks: tuple = ()  # evaluated conditions of the ACTUAL state: dicts {id, label, ok, actual, target, unit}
    agreement: tuple = ()  # planned-vs-actual comparisons at the plan's nodes
    outcome: Optional[dict] = None
    capture_started_at_s: Optional[float] = None  # when the actual orbit about the destination first met the conditions
    created_at_s: float = 0.0
    updated_at_s: float = 0.0


@dataclass(frozen=True)
class Halt:
    """The simulation is stopped at a contact (collision policy of this phase: stop, report, keep a consistent state)."""

    event_id: str
    body_ids: tuple
    time_s: float
    relative_speed_m_per_s: float
    refined: bool  # True: the whole system was put back to the instant of first contact; False: state at detection (slight overlap)
    reason: str = "collision"


@dataclass
class SpaceflightBook:
    craft: dict = field(default_factory=dict)  # body id -> Spacecraft, creation order
    maneuvers: dict = field(default_factory=dict)  # manoeuvre id -> Maneuver, creation order
    missions: dict = field(default_factory=dict)  # mission id -> Mission, creation order
    halt: Optional[Halt] = None
    seq: int = 0  # ids of manoeuvres and missions; never reused inside one engine state lineage
    physics_epoch: int = 0  # +1 whenever the universe changes in a way a stored plan did not foresee
    forces: Forces = Forces()  # what acts on spacecraft besides the gravity of points

    def copy(self) -> "SpaceflightBook":
        return SpaceflightBook(dict(self.craft), dict(self.maneuvers), dict(self.missions), self.halt, self.seq, self.physics_epoch, self.forces)

    @property
    def empty(self) -> bool:
        return not (self.craft or self.maneuvers or self.missions or self.halt or self.forces)

    def next_id(self, prefix: str) -> str:
        self.seq += 1
        return f"{prefix}-{self.seq}"

    def put(self, record) -> None:
        table = self.craft if isinstance(record, Spacecraft) else self.maneuvers if isinstance(record, Maneuver) else self.missions
        table[record.id] = record

    def amend(self, record, **changes):
        updated = replace(record, **changes)
        self.put(updated)
        return updated

    def pending_maneuvers(self, craft_id: Optional[str] = None) -> list:
        return [m for m in self.maneuvers.values() if m.pending and (craft_id is None or m.craft_id == craft_id)]

    def has_pending(self) -> bool:
        return any(m.pending for m in self.maneuvers.values())

    def executing(self) -> list:
        return [m for m in self.maneuvers.values() if m.status == "executing"]
