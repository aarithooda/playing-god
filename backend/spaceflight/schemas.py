"""Response models of the spaceflight API (SI units; angles in degrees at this boundary). This module must not import
backend.models (which imports it for the `spacecraft` block of a body and the spaceflight events)."""
from typing import Literal, Optional

from pydantic import BaseModel


class V3(BaseModel):
    x: float
    y: float
    z: float


class OrbitOut(BaseModel):
    """Osculating two-body orbit of a spacecraft about its reference body, from the present state. It is an instantaneous
    description: in an N-body universe the elements drift, most of all near the edge of a sphere of influence."""

    referenceBodyId: str
    referenceBodyName: str
    regime: Literal["bound", "suborbital", "escape", "degenerate"]  # suborbital: bound, but the periapsis is below the surface
    radiusM: float
    altitudeM: float
    speedMPerS: float  # relative to the reference body
    semiMajorAxisM: Optional[float] = None
    eccentricity: Optional[float] = None
    inclinationDeg: Optional[float] = None  # to the simulation's x-y plane
    raanDeg: Optional[float] = None
    equatorInclinationDeg: Optional[float] = None  # to the equator of the reference body, when it is a planet whose axis is known
    equatorRaanDeg: Optional[float] = None  # counted from where that equator goes down through the x-y plane (Earth: the vernal equinox)
    # How fast the bulge of the planet turns the plane and the long axis: first-order averages; null unless flattening is switched on and the orbit is closed.
    nodeDriftDegPerDay: Optional[float] = None
    periapsisDriftDegPerDay: Optional[float] = None
    argPeriapsisDeg: Optional[float] = None
    trueAnomalyDeg: Optional[float] = None
    periapsisRadiusM: Optional[float] = None
    apoapsisRadiusM: Optional[float] = None  # null for an escape trajectory
    periapsisAltitudeM: Optional[float] = None
    apoapsisAltitudeM: Optional[float] = None
    periodS: Optional[float] = None  # null for an escape trajectory
    timeToPeriapsisS: Optional[float] = None
    timeToApoapsisS: Optional[float] = None
    specificEnergyJPerKg: float
    circularSpeedMPerS: float  # at the present radius
    escapeSpeedMPerS: float  # at the present radius
    sphereOfInfluenceM: Optional[float] = None  # of the reference body; null when it has no parent (unbounded)
    gravitationalParameterM3PerS2: float


class StageOut(BaseModel):
    name: str
    dryMassKg: float
    propellantKg: float
    propellantCapacityKg: float
    thrustN: float
    ispS: float
    deltaVMPerS: float  # what this stage still adds, pushing everything above it


class AirOut(BaseModel):
    """The air a spacecraft flies through; only in a universe that counts it."""

    bodyId: str
    densityKgPerM3: float
    dragMPerS2: float
    sizeLostPerRevolutionM: Optional[float] = None  # by how much one revolution at the present rate lowers the semi-major axis; null when there is no next one


class SpacecraftOut(BaseModel):
    """Masses and engine are those of the spacecraft itself; `stages` are attached below it, in the order they burn."""

    dryMassKg: float
    propellantKg: float
    propellantCapacityKg: float
    thrustN: float
    ispS: float
    massFlowKgPerS: float
    stages: list[StageOut] = []
    totalPropellantKg: float  # with the stages
    deltaVRemainingMPerS: float  # Tsiolkovsky, stage after stage, from the propellant on board
    thrusting: bool
    homeBodyId: Optional[str] = None
    dragAreaM2: float
    dragCoefficient: float
    air: Optional[AirOut] = None
    orbit: Optional[OrbitOut] = None  # null only in a universe without any gravitating body


class ManeuverOut(BaseModel):
    id: str
    spacecraftId: str
    epochS: float
    mode: Literal["impulsive", "finite"]
    frame: Literal["vnb", "inertial"]
    referenceBodyId: Optional[str] = None
    progradeMPerS: Optional[float] = None
    normalMPerS: Optional[float] = None
    radialMPerS: Optional[float] = None
    deltaVMPerS: Optional[V3] = None  # inertial-frame nodes
    deltaVMagnitudeMPerS: float
    label: str
    centered: bool
    separateAfter: bool = False
    missionId: Optional[str] = None
    role: Optional[str] = None
    status: Literal["planned", "executing", "executed", "failed"]
    startS: float
    endS: float
    plannedPropellantKg: float
    feasible: bool
    startedAtS: Optional[float] = None
    endedAtS: Optional[float] = None
    deliveredDeltaVMPerS: Optional[float] = None
    propellantUsedKg: Optional[float] = None
    failure: Optional[str] = None


class MissionOut(BaseModel):
    id: str
    name: str
    spacecraftId: str
    originBodyId: Optional[str] = None
    destinationBodyId: str
    objective: dict
    status: Literal["draft", "planned", "in_progress", "completed", "failed", "unsupported"]
    phase: str
    reasons: list[str]
    committed: bool
    planRevision: int
    planStale: bool
    plan: Optional[dict] = None
    maneuverIds: list[str]
    checks: list[dict]
    agreement: list[dict]
    outcome: Optional[dict] = None
    createdAtS: float
    updatedAtS: float


class ForcesOut(BaseModel):
    """What acts on spacecraft besides the gravity of points, and on which bodies of this universe it is known."""

    oblateness: bool
    drag: bool
    flattenedBodyIds: list[str]
    airBodyIds: list[str]


class SpaceflightOut(BaseModel):
    """Manoeuvre nodes, missions and switched-on forces of a universe; part of a state response only when there are any."""

    maneuvers: list[ManeuverOut]
    missions: list[MissionOut]
    forces: Optional[ForcesOut] = None  # null: neither is switched on


class HaltOut(BaseModel):
    """The simulation is stopped at a contact; stepping is refused until the contact is removed."""

    eventId: str
    reason: Literal["collision"]
    bodyIds: list[str]
    simulationTimeS: float
    relativeSpeedMPerS: float
    refined: bool
    message: str


class ManeuverEvent(BaseModel):
    """A burn of a spacecraft changed the simulation state (`phase`: an impulse, or the ignition / cutoff of a finite burn)."""

    id: str
    type: Literal["maneuver"]
    simulationTimeS: float
    bodyIds: list[str]  # [spacecraft]
    maneuverId: str
    phase: Literal["impulse", "ignition", "cutoff"]
    mode: Literal["impulsive", "finite"]
    referenceBodyId: Optional[str] = None
    commandedDeltaVMPerS: float
    deliveredDeltaVMPerS: float  # so far (0 at ignition)
    propellantUsedKg: float
    missionId: Optional[str] = None
    label: str


class SeparationEvent(BaseModel):
    """A stage left a spacecraft: `empty` (its propellant was used up) or `asked`. It is not followed any further."""

    id: str
    type: Literal["separation"]
    simulationTimeS: float
    bodyIds: list[str]  # [spacecraft]
    stageName: str
    stageMassKg: float  # with the propellant left in it
    propellantLeftKg: float
    reason: Literal["empty", "asked"]
    maneuverId: Optional[str] = None  # the burn it happened in or after


class ContactEvent(BaseModel):
    """Two bodies touched and the simulation stopped there (the stop-on-contact policy). Nothing was merged or broken."""

    id: str
    type: Literal["contact"]
    simulationTimeS: float
    estimatedContactTimeS: Optional[float] = None
    bodyIds: list[str]
    relativeSpeedMPerS: float
    refined: bool
    involvesSpacecraft: bool


class TrajectoryOut(BaseModel):
    """The PLANNED trajectory of a mission: a prediction flown on a copy of the universe when the plan was made. The actual path is
    the universe's recorded history."""

    missionId: str
    planRevision: int
    frame: str
    timesS: list[float]
    spacecraftM: list[list[float]]
    originM: list[list[float]]
    destinationM: list[list[float]]
    primaryM: Optional[list[list[float]]] = None  # the body that origin and destination both circle (a transfer between planets)
    viaM: Optional[list[list[float]]] = None  # the body flown past on the way, if there is one


class PerformanceOut(BaseModel):
    """What a propulsion system can do at the start, by the rocket equation. Null where there is no such number (no engine)."""

    deltaVMPerS: float
    massFlowKgPerS: float
    burnTimeS: Optional[float] = None  # full thrust until the tanks are empty
    accelerationMPerS2: float  # at full mass
    thrustToWeight: float  # against the local gravity of the reference body at the start
    propellantForRequiredKg: Optional[float] = None  # what the same dry mass needs for `requiredDeltaVMPerS` (null for a vehicle in stages)
    stageDeltaVMPerS: list[float] = []  # the share of every stage in the order they burn, the spacecraft itself last


class OrbitPreviewOut(BaseModel):
    positionM: V3
    velocityMPerS: V3
    orbit: OrbitOut
    warnings: list[str]
    relativePositionM: V3  # about `orbit.referenceBodyId`: the same placement as a state vector
    relativeVelocityMPerS: V3
    performance: Optional[PerformanceOut] = None


class ManeuverPreviewOut(BaseModel):
    epochS: float
    basis: str
    deltaVMagnitudeMPerS: float
    propellantKg: float
    burnDurationS: float
    feasible: bool
    before: OrbitOut
    after: OrbitOut


class OrbitChangeBurnOut(BaseModel):
    epochS: float
    startS: float
    endS: float
    progradeMPerS: float
    normalMPerS: float
    radialMPerS: float
    deltaVMPerS: float
    propellantKg: float
    feasible: bool
    label: str
    after: OrbitOut  # the orbit this burn leaves, flown on a copy of the universe


class OrbitChangeOut(BaseModel):
    """The burns that reach a requested orbit, and the orbit they give (a prediction flown on a copy of the universe)."""

    referenceBodyId: str
    mode: Literal["impulsive", "finite"]
    before: OrbitOut
    after: OrbitOut
    burns: list[OrbitChangeBurnOut]
    totalDeltaVMPerS: float
    propellantKg: float
    availableDeltaVMPerS: float
    durationS: float  # from now to the last cutoff
    feasible: bool
    scheduled: bool
    maneuverIds: list[str]


class TransferWindowsOut(BaseModel):
    """A launch-window survey. Tables are rows by flight time, columns by departure; null where no transfer is defined."""

    originBodyId: str
    destinationBodyId: str
    primaryBodyId: str
    analysedAtS: float
    capture: Literal["circular", "elliptical", "none"]
    parkingRadiusM: float
    periapsisRadiusM: float
    apoapsisRadiusM: Optional[float] = None
    synodicPeriodS: Optional[float] = None  # null for equal periods
    hohmannFlightTimeS: float
    departuresS: list[float]
    flightTimesS: list[float]
    c3M2PerS2: list[list[Optional[float]]]
    arrivalExcessSpeedMPerS: list[list[Optional[float]]]
    departureDeltaVMPerS: list[list[Optional[float]]]
    insertionDeltaVMPerS: list[list[Optional[float]]]
    totalDeltaVMPerS: list[list[Optional[float]]]
    parkingInclinationDeg: list[list[Optional[float]]]  # the least inclined parking orbit that contains the departure direction
    parkingRaanDeg: list[list[Optional[float]]]
    opportunities: list[dict]
    model: dict


class FlybyRoutesOut(BaseModel):
    """Ways past another body, cheapest first, and the best direct transfer of the same period to compare them with. Paths are relative to the primary."""

    originBodyId: str
    destinationBodyId: str
    primaryBodyId: str
    analysedAtS: float
    firstDepartureS: float
    lastDepartureS: float
    longestFlightS: Optional[float] = None  # null when nothing limits it: there is no direct transfer to compare with
    capture: Literal["circular", "elliptical", "none"]
    parkingRadiusM: float
    periapsisRadiusM: float
    apoapsisRadiusM: Optional[float] = None
    direct: Optional[dict] = None
    routes: list[dict]
    searchedBodyIds: list[str]
    tooFarBodyIds: list[str]  # a way past these takes too long
    orbitsM: dict[str, list[list[float]]]
    model: dict


class MissionCorrectionOut(BaseModel):
    needed: bool
    deltaVMPerS: float
    propellantKg: float
    epochS: float
    missDistanceM: float  # how far from the aim point the present course passes
    toArrivalS: float
    scheduled: bool
    message: str
    mission: MissionOut


class SpacecraftCreated(BaseModel):
    id: str
    warnings: list[str]
