"""Request models of the spaceflight API. Bounds are request limits (like backend/models.py), not physical claims."""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.models import MAX_MASS_KG, MAX_POSITION_M, MAX_SPEED_M_PER_S, Position3, Velocity3
from backend.spaceflight.craft import Stage
from backend.spaceflight.environment import AREA_M2, DRAG_COEFFICIENT

MAX_DELTA_V_M_PER_S = 1.0e6
MAX_THRUST_N = 1.0e12
MAX_ISP_S = 1.0e6
MAX_CRAFT_RADIUS_M = 1.0e5
MAX_STAGES = 4
MAX_TIME_S = 1.0e15
MAX_AREA_M2, MAX_DRAG_COEFFICIENT = 1.0e6, 10.0
MIN_RENDEZVOUS_M, MAX_RENDEZVOUS_M = 50.0, 1.0e5


class OrbitSpec(BaseModel):
    """An orbit about `centralBodyId`. Exactly one of `periapsisAltitudeM` (above the body's surface) and `semiMajorAxisM`."""

    model_config = ConfigDict(extra="forbid")

    centralBodyId: str = Field(min_length=1, max_length=64)
    periapsisAltitudeM: Optional[float] = Field(default=None, ge=0, le=MAX_POSITION_M, allow_inf_nan=False)
    semiMajorAxisM: Optional[float] = Field(default=None, ge=-MAX_POSITION_M, le=MAX_POSITION_M, allow_inf_nan=False)
    eccentricity: float = Field(default=0.0, ge=0, le=100, allow_inf_nan=False)
    inclinationDeg: float = Field(default=0.0, ge=0, le=180, allow_inf_nan=False)
    raanDeg: float = Field(default=0.0, ge=-360, le=360, allow_inf_nan=False)
    # What inclination and node are measured from: the universe's x-y plane, or the equator of the central body (only where it is known).
    anglesFrom: Literal["reference", "equator"] = "reference"
    argPeriapsisDeg: float = Field(default=0.0, ge=-360, le=360, allow_inf_nan=False)
    trueAnomalyDeg: float = Field(default=0.0, ge=-360, le=360, allow_inf_nan=False)
    # Put the orbit in the plane of this body's orbit about the central body (inclination and node are then taken from it).
    matchPlaneOfBodyId: Optional[str] = Field(default=None, min_length=1, max_length=64)

    @model_validator(mode="after")
    def _one_size(self) -> "OrbitSpec":
        if (self.periapsisAltitudeM is None) == (self.semiMajorAxisM is None):
            raise ValueError("give exactly one of periapsisAltitudeM and semiMajorAxisM")
        return self


class StateSpec(BaseModel):
    """A state vector, absolute or relative to a body."""

    model_config = ConfigDict(extra="forbid")

    positionM: Position3
    velocityMPerS: Velocity3
    relativeToBodyId: Optional[str] = Field(default=None, min_length=1, max_length=64)


class StageSpec(BaseModel):
    """A propulsion stage below a spacecraft. It burns first and is dropped when it is empty."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=40)
    dryMassKg: float = Field(gt=0, le=MAX_MASS_KG, allow_inf_nan=False)
    propellantKg: float = Field(gt=0, le=MAX_MASS_KG, allow_inf_nan=False)
    thrustN: float = Field(gt=0, le=MAX_THRUST_N, allow_inf_nan=False)
    ispS: float = Field(gt=0, le=MAX_ISP_S, allow_inf_nan=False)

    def record(self) -> Stage:
        return Stage(self.name, self.dryMassKg, self.propellantKg, self.propellantKg, self.thrustN, self.ispS)


class AirResistance(BaseModel):
    """What the air meets: matters only in a universe that counts it."""

    dragAreaM2: float = Field(default=AREA_M2, ge=0, le=MAX_AREA_M2, allow_inf_nan=False)
    dragCoefficient: float = Field(default=DRAG_COEFFICIENT, ge=0, le=MAX_DRAG_COEFFICIENT, allow_inf_nan=False)


class SpacecraftCreate(AirResistance):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    colorHex: str = Field(default="#8fd3ff", pattern=r"^#[0-9a-fA-F]{6}$")
    radiusM: float = Field(default=5.0, gt=0, le=MAX_CRAFT_RADIUS_M, allow_inf_nan=False)  # collision radius
    dryMassKg: float = Field(gt=0, le=MAX_MASS_KG, allow_inf_nan=False)
    propellantKg: float = Field(default=0.0, ge=0, le=MAX_MASS_KG, allow_inf_nan=False)
    thrustN: float = Field(default=0.0, ge=0, le=MAX_THRUST_N, allow_inf_nan=False)
    ispS: float = Field(default=0.0, ge=0, le=MAX_ISP_S, allow_inf_nan=False)
    stages: list[StageSpec] = Field(default_factory=list, max_length=MAX_STAGES)  # below the spacecraft, in the order they burn
    orbit: Optional[OrbitSpec] = None
    state: Optional[StateSpec] = None

    @model_validator(mode="after")
    def _one_placement(self) -> "SpacecraftCreate":
        if (self.orbit is None) == (self.state is None):
            raise ValueError("give exactly one of orbit and state")
        return self


class PropulsionSpec(AirResistance):
    model_config = ConfigDict(extra="forbid")

    dryMassKg: float = Field(gt=0, le=MAX_MASS_KG, allow_inf_nan=False)
    propellantKg: float = Field(ge=0, le=MAX_MASS_KG, allow_inf_nan=False)
    thrustN: float = Field(ge=0, le=MAX_THRUST_N, allow_inf_nan=False)
    ispS: float = Field(ge=0, le=MAX_ISP_S, allow_inf_nan=False)
    stages: list[StageSpec] = Field(default_factory=list, max_length=MAX_STAGES)


class OrbitPreviewRequest(BaseModel):
    """Where a spacecraft would be (exactly one of `orbit` and `state`) and, with `propulsion`, what it could do."""

    model_config = ConfigDict(extra="forbid")

    orbit: Optional[OrbitSpec] = None
    state: Optional[StateSpec] = None
    massKg: float = Field(default=1000.0, gt=0, le=MAX_MASS_KG, allow_inf_nan=False)  # ignored when `propulsion` gives the masses
    radiusM: float = Field(default=5.0, gt=0, le=MAX_CRAFT_RADIUS_M, allow_inf_nan=False)
    propulsion: Optional[PropulsionSpec] = None
    requiredDeltaVMPerS: Optional[float] = Field(default=None, gt=0, le=MAX_DELTA_V_M_PER_S, allow_inf_nan=False)

    @model_validator(mode="after")
    def _one_placement(self) -> "OrbitPreviewRequest":
        if (self.orbit is None) == (self.state is None):
            raise ValueError("give exactly one of orbit and state")
        if self.requiredDeltaVMPerS is not None and self.propulsion is None:
            raise ValueError("requiredDeltaVMPerS needs propulsion")
        return self


class SpacecraftUpdate(BaseModel):
    """Any non-empty subset. Position, velocity, name and colour are edited like any body's (PATCH .../bodies/{id})."""

    model_config = ConfigDict(extra="forbid")

    dryMassKg: Optional[float] = Field(default=None, gt=0, le=MAX_MASS_KG, allow_inf_nan=False)
    propellantKg: Optional[float] = Field(default=None, ge=0, le=MAX_MASS_KG, allow_inf_nan=False)
    thrustN: Optional[float] = Field(default=None, ge=0, le=MAX_THRUST_N, allow_inf_nan=False)
    ispS: Optional[float] = Field(default=None, ge=0, le=MAX_ISP_S, allow_inf_nan=False)
    dragAreaM2: Optional[float] = Field(default=None, ge=0, le=MAX_AREA_M2, allow_inf_nan=False)
    dragCoefficient: Optional[float] = Field(default=None, ge=0, le=MAX_DRAG_COEFFICIENT, allow_inf_nan=False)

    @model_validator(mode="after")
    def _non_empty(self) -> "SpacecraftUpdate":
        if not self.model_fields_set or any(getattr(self, f) is None for f in self.model_fields_set):
            raise ValueError("give at least one field; fields must not be null")
        return self


class ForcesUpdate(BaseModel):
    """Which forces act on spacecraft besides the gravity of points. A field left out stays as it is."""

    model_config = ConfigDict(extra="forbid")

    oblateness: Optional[bool] = None
    drag: Optional[bool] = None

    @model_validator(mode="after")
    def _non_empty(self) -> "ForcesUpdate":
        if self.oblateness is None and self.drag is None:
            raise ValueError("give at least one of oblateness and drag")
        return self


class ManeuverCreate(BaseModel):
    """A manoeuvre node. `at`: "epoch" (absolute `epochS`), "now" (+ `delayS`), or the next "periapsis" / "apoapsis" of the osculating
    orbit about the reference body (a two-body estimate of when that is). VNB components or an inertial vector, not both."""

    model_config = ConfigDict(extra="forbid")

    at: Literal["epoch", "now", "periapsis", "apoapsis"] = "epoch"
    epochS: Optional[float] = Field(default=None, ge=-MAX_TIME_S, le=MAX_TIME_S, allow_inf_nan=False)
    delayS: float = Field(default=0.0, ge=0, le=MAX_TIME_S, allow_inf_nan=False)
    mode: Literal["impulsive", "finite"] = "impulsive"
    frame: Literal["vnb", "inertial"] = "vnb"
    referenceBodyId: Optional[str] = Field(default=None, min_length=1, max_length=64)
    progradeMPerS: float = Field(default=0.0, ge=-MAX_DELTA_V_M_PER_S, le=MAX_DELTA_V_M_PER_S, allow_inf_nan=False)
    normalMPerS: float = Field(default=0.0, ge=-MAX_DELTA_V_M_PER_S, le=MAX_DELTA_V_M_PER_S, allow_inf_nan=False)
    radialMPerS: float = Field(default=0.0, ge=-MAX_DELTA_V_M_PER_S, le=MAX_DELTA_V_M_PER_S, allow_inf_nan=False)
    deltaVMPerS: Optional[Velocity3] = None
    centered: bool = True
    separateAfter: bool = False  # drop the stage that began the burn when the burn is over (if it is still there)
    label: str = Field(default="", max_length=64)

    @model_validator(mode="after")
    def _consistent(self) -> "ManeuverCreate":
        if (self.at == "epoch") != (self.epochS is not None):
            raise ValueError('epochS is required with at = "epoch" and not allowed otherwise')
        vnb = (self.progradeMPerS, self.normalMPerS, self.radialMPerS) != (0.0, 0.0, 0.0)
        if self.frame == "inertial":
            if self.deltaVMPerS is None or vnb:
                raise ValueError("an inertial manoeuvre needs deltaVMPerS and no VNB components")
        elif self.deltaVMPerS is not None:
            raise ValueError("deltaVMPerS is only for frame = inertial")
        return self

    def components(self) -> tuple:
        if self.frame == "inertial":
            return (self.deltaVMPerS.x, self.deltaVMPerS.y, self.deltaVMPerS.z)
        return (self.progradeMPerS, self.normalMPerS, self.radialMPerS)


class MissionObjective(BaseModel):
    """What the mission must achieve at the destination, judged on the ACTUAL simulated state.
    orbit: a bound orbit whose periapsis and apoapsis altitudes are within `toleranceM` of the targets (apoapsis = periapsis when
    `apoapsisAltitudeM` is omitted: a circular orbit), kept for one full revolution. flyby: a closest approach within `toleranceM`
    of `periapsisAltitudeM`. rendezvous (the destination is another spacecraft): `distanceM` from the target on its own path (behind
    or ahead of it: the side it comes from), within `toleranceM` at the arrival and still so one revolution later."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["orbit", "flyby", "rendezvous"] = "orbit"
    periapsisAltitudeM: Optional[float] = Field(default=None, gt=0, le=MAX_POSITION_M, allow_inf_nan=False)  # orbit and flyby: required
    apoapsisAltitudeM: Optional[float] = Field(default=None, gt=0, le=MAX_POSITION_M, allow_inf_nan=False)
    direction: Literal["prograde", "retrograde"] = "prograde"
    distanceM: Optional[float] = Field(default=None, ge=MIN_RENDEZVOUS_M, le=MAX_RENDEZVOUS_M, allow_inf_nan=False)  # rendezvous only; default 1 km
    toleranceM: Optional[float] = Field(default=None, gt=0, le=MAX_POSITION_M, allow_inf_nan=False)  # default 50 km; a rendezvous: a fifth of the distance

    @model_validator(mode="after")
    def _by_type(self) -> "MissionObjective":
        if self.type == "rendezvous":
            if self.periapsisAltitudeM is not None or self.apoapsisAltitudeM is not None or self.direction != "prograde":
                raise ValueError("a rendezvous has a distance from its target, not an altitude or a direction")
            self.distanceM = 1000.0 if self.distanceM is None else self.distanceM
            self.toleranceM = 0.2 * self.distanceM if self.toleranceM is None else self.toleranceM
            if self.toleranceM >= self.distanceM:
                raise ValueError("toleranceM must be less than distanceM")
            return self
        if self.distanceM is not None:
            raise ValueError("distanceM belongs to a rendezvous")
        if self.periapsisAltitudeM is None:
            raise ValueError("periapsisAltitudeM is required")
        self.toleranceM = 50_000.0 if self.toleranceM is None else self.toleranceM
        if self.apoapsisAltitudeM is not None and self.apoapsisAltitudeM < self.periapsisAltitudeM:
            raise ValueError("apoapsisAltitudeM must not be below periapsisAltitudeM")
        if self.type == "flyby" and self.apoapsisAltitudeM is not None:
            raise ValueError("a flyby has no apoapsis altitude")
        return self

    def record(self) -> dict:
        """The objective as it is stored and reported: only what belongs to its type."""
        return self.model_dump(include={"type", "distanceM", "toleranceM"}) if self.type == "rendezvous" else self.model_dump(exclude={"distanceM"})


class MissionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    spacecraftId: str = Field(min_length=1, max_length=64)
    destinationBodyId: str = Field(min_length=1, max_length=64)
    objective: MissionObjective


class MissionPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transferTimeS: Optional[float] = Field(default=None, gt=0, le=MAX_TIME_S, allow_inf_nan=False)
    burnMode: Literal["impulsive", "finite"] = "impulsive"
    earliestDepartureS: Optional[float] = Field(default=None, ge=-MAX_TIME_S, le=MAX_TIME_S, allow_inf_nan=False)
    # A launch window chosen from the survey (transfers between bodies with the same primary only). Without them the cheapest window of
    # the next synodic period is used.
    departureS: Optional[float] = Field(default=None, ge=-MAX_TIME_S, le=MAX_TIME_S, allow_inf_nan=False)
    arrivalS: Optional[float] = Field(default=None, ge=-MAX_TIME_S, le=MAX_TIME_S, allow_inf_nan=False)
    # Rendezvous only, and the only one of these times it takes: arrive at most this long from now (default: eight revolutions of the target).
    withinS: Optional[float] = Field(default=None, gt=0, le=MAX_TIME_S, allow_inf_nan=False)
    separateAfterDeparture: bool = False  # drop the stage that began the departure burn when that burn is over (if it is still there)
    # Fly past this body on the way (a gravity assist): on the dates of a route from the survey, or, without dates, on the cheapest one.
    viaBodyId: Optional[str] = Field(default=None, min_length=1, max_length=64)
    flybyS: Optional[float] = Field(default=None, ge=-MAX_TIME_S, le=MAX_TIME_S, allow_inf_nan=False)

    @model_validator(mode="after")
    def _window(self) -> "MissionPlanRequest":
        dates = (self.departureS, self.flybyS, self.arrivalS)
        if self.viaBodyId is None:
            if self.flybyS is not None:
                raise ValueError("flybyS needs viaBodyId")
        else:
            if self.transferTimeS is not None:
                raise ValueError("a route past another body has dates, not a transfer time")
            if any(x is not None for x in dates) and any(x is None for x in dates):
                raise ValueError("a route past another body needs departureS, flybyS and arrivalS, or none of them")
            if self.flybyS is not None and not self.departureS < self.flybyS < self.arrivalS:
                raise ValueError("flybyS must lie between departureS and arrivalS")
        if self.arrivalS is not None and self.departureS is None:
            raise ValueError("arrivalS needs departureS")
        if self.departureS is not None and self.earliestDepartureS is not None:
            raise ValueError("give departureS or earliestDepartureS, not both")
        if self.arrivalS is not None and self.transferTimeS is not None:
            raise ValueError("give arrivalS or transferTimeS, not both")
        if self.arrivalS is not None and not self.arrivalS > self.departureS:
            raise ValueError("arrivalS must be after departureS")
        return self


class OrbitChangeRequest(BaseModel):
    """An orbit change by goal, about the body the spacecraft orbits now. `execute` false: only design it; true: schedule its burns.

    circularize: at the next periapsis / apoapsis, now, or where it is cheapest ("best"). apoapsis, periapsis: move that apsis to
    `altitudeM`. orbit: to `altitudeM` x `apoapsisAltitudeM` (circular when omitted). plane: into the orbit plane of `planeOfBodyId` (a body
    or spacecraft). inclination: to `inclinationDeg` from the simulation's x-y plane. escape: with `excessSpeedMPerS` left far away."""

    model_config = ConfigDict(extra="forbid")

    goal: Literal["circularize", "apoapsis", "periapsis", "orbit", "plane", "inclination", "escape"]
    at: Literal["best", "periapsis", "apoapsis", "now"] = "best"
    altitudeM: Optional[float] = Field(default=None, gt=0, le=MAX_POSITION_M, allow_inf_nan=False)
    apoapsisAltitudeM: Optional[float] = Field(default=None, gt=0, le=MAX_POSITION_M, allow_inf_nan=False)
    planeOfBodyId: Optional[str] = Field(default=None, min_length=1, max_length=64)
    inclinationDeg: Optional[float] = Field(default=None, ge=0, le=180, allow_inf_nan=False)
    excessSpeedMPerS: float = Field(default=0.0, ge=0, le=MAX_DELTA_V_M_PER_S, allow_inf_nan=False)
    mode: Literal["impulsive", "finite"] = "impulsive"
    execute: bool = False

    @model_validator(mode="after")
    def _fields_of_the_goal(self) -> "OrbitChangeRequest":
        needs = {"apoapsis": "altitudeM", "periapsis": "altitudeM", "orbit": "altitudeM", "plane": "planeOfBodyId",
                 "inclination": "inclinationDeg"}.get(self.goal)
        for field in ("altitudeM", "planeOfBodyId", "inclinationDeg"):
            if (getattr(self, field) is not None) != (field == needs):
                raise ValueError(f"{field} is {'required' if field == needs else 'not allowed'} with goal = {self.goal}")
        for field, goal in (("apoapsisAltitudeM", "orbit"), ("excessSpeedMPerS", "escape"), ("at", "circularize")):
            if field in self.model_fields_set and getattr(self, field) is not None and self.goal != goal:
                raise ValueError(f"{field} is not allowed with goal = {self.goal}")
        if self.apoapsisAltitudeM is not None and self.apoapsisAltitudeM < self.altitudeM:
            raise ValueError("apoapsisAltitudeM must not be below altitudeM (the periapsis)")
        return self


class MissionCorrectionRequest(BaseModel):
    """A mid-course correction. `execute` false: only say what it would take; true: schedule it (and the re-timed arrival)."""

    model_config = ConfigDict(extra="forbid")

    execute: bool = False


def _capture_matches(self):
    if (self.capture == "elliptical") != (self.apoapsisAltitudeM is not None):
        raise ValueError('apoapsisAltitudeM is required with capture = "elliptical" and not allowed otherwise')
    if self.apoapsisAltitudeM is not None and self.apoapsisAltitudeM < self.periapsisAltitudeM:
        raise ValueError("apoapsisAltitudeM must not be below periapsisAltitudeM")
    return self


class TransferWindowRequest(BaseModel):
    """A launch-window survey between two bodies that orbit the same body. Times default to the next synodic period and to 0.35 to 2 times
    the Hohmann flight time."""

    model_config = ConfigDict(extra="forbid")

    originBodyId: str = Field(min_length=1, max_length=64)
    destinationBodyId: str = Field(min_length=1, max_length=64)
    parkingAltitudeM: float = Field(gt=0, le=MAX_POSITION_M, allow_inf_nan=False)
    periapsisAltitudeM: float = Field(gt=0, le=MAX_POSITION_M, allow_inf_nan=False)
    capture: Literal["circular", "elliptical", "none"] = "circular"
    apoapsisAltitudeM: Optional[float] = Field(default=None, gt=0, le=MAX_POSITION_M, allow_inf_nan=False)
    earliestDepartureS: Optional[float] = Field(default=None, ge=-MAX_TIME_S, le=MAX_TIME_S, allow_inf_nan=False)
    departureSpanS: Optional[float] = Field(default=None, gt=0, le=MAX_TIME_S, allow_inf_nan=False)
    minFlightS: Optional[float] = Field(default=None, gt=0, le=MAX_TIME_S, allow_inf_nan=False)
    maxFlightS: Optional[float] = Field(default=None, gt=0, le=MAX_TIME_S, allow_inf_nan=False)
    departures: int = Field(default=72, ge=8, le=120)
    flights: int = Field(default=48, ge=8, le=120)

    _capture = model_validator(mode="after")(_capture_matches)


class FlybyRouteRequest(BaseModel):
    """A survey of the ways from one body to another past a third (all orbit the same body), next to the direct one. Without `viaBodyId` every body
    heavy enough to help is tried. Times default to a few cycles and to flights that are not much longer than the direct one."""

    model_config = ConfigDict(extra="forbid")

    originBodyId: str = Field(min_length=1, max_length=64)
    destinationBodyId: str = Field(min_length=1, max_length=64)
    viaBodyId: Optional[str] = Field(default=None, min_length=1, max_length=64)
    parkingAltitudeM: float = Field(gt=0, le=MAX_POSITION_M, allow_inf_nan=False)
    periapsisAltitudeM: float = Field(gt=0, le=MAX_POSITION_M, allow_inf_nan=False)
    capture: Literal["circular", "elliptical", "none"] = "circular"
    apoapsisAltitudeM: Optional[float] = Field(default=None, gt=0, le=MAX_POSITION_M, allow_inf_nan=False)
    earliestDepartureS: Optional[float] = Field(default=None, ge=-MAX_TIME_S, le=MAX_TIME_S, allow_inf_nan=False)
    departureSpanS: Optional[float] = Field(default=None, gt=0, le=MAX_TIME_S, allow_inf_nan=False)
    longestFlightS: Optional[float] = Field(default=None, gt=0, le=MAX_TIME_S, allow_inf_nan=False)
    lowestFlybyAltitudeM: Optional[float] = Field(default=None, ge=0, le=MAX_POSITION_M, allow_inf_nan=False)

    _capture = model_validator(mode="after")(_capture_matches)


__all__ = ["OrbitSpec", "StateSpec", "PropulsionSpec", "SpacecraftCreate", "SpacecraftUpdate", "ForcesUpdate", "OrbitPreviewRequest", "ManeuverCreate", "OrbitChangeRequest", "MissionObjective",
           "MissionCreate", "MissionPlanRequest", "MissionCorrectionRequest", "TransferWindowRequest", "FlybyRouteRequest", "MAX_SPEED_M_PER_S"]
