// Wire types for the backend API (SI units, camelCase). Source of truth: backend/models.py and
// context/API_CONTRACT.md. Do not rename or rescale fields here.

export interface Vec3 {
  x: number;
  y: number;
  z: number;
}

export type BodyType = "star" | "rocky-planet" | "gas-giant" | "ice-giant" | "moon" | "asteroid" | "default" | "spacecraft";

/** Stable rendering-asset identity assigned by the backend for recognized bodies; custom bodies omit it. */
export type BodyAssetKey =
  | "sun"
  | "mercury"
  | "venus"
  | "earth"
  | "mars"
  | "jupiter"
  | "saturn"
  | "uranus"
  | "neptune"
  | "moon"
  | "io"
  | "europa"
  | "ganymede"
  | "callisto"
  | "titan"
  | "rhea"
  | "iapetus"
  | "dione"
  | "tethys"
  | "proxima-centauri"
  | "trappist-1"
  | "sirius-a"
  | "betelgeuse";
/** What a body can be created as through the body form. */
export type CreatableBodyKind = "star" | "planet";
/** What the backend reports: a spacecraft is its own kind of entity (created through the spaceflight routes). */
export type BodyKind = CreatableBodyKind | "spacecraft";

export interface BodyDto {
  id: string;
  name: string;
  massKg: number;
  radiusM: number;
  positionM: Vec3;
  velocityMPerS: Vec3;
  colorHex: string;
  /** Physics role: a star shines, a planet is lit. The renderer never derives anything else from it. */
  kind: BodyKind;
  /** Catalogue provenance only (a catalogue entry is a copy, never a live reference). */
  catalogueEntryId: string | null;
  /** Renderer metadata, optional until the backend supplies it (feature/body-render-metadata). Absent -> derived from `kind`. */
  bodyType?: BodyType;
  /** Stable identity for a specific licensed visual asset set; custom or unknown bodies omit it. */
  assetKey?: string;
  /** Id of the body this one orbits (a moon's planet). Relationship metadata only: positions are always the simulated ones. */
  primaryId?: string;
  /** Collision engine (optional, present only when set): material profile, spin (rad/s, inertial frame) and orientation. */
  material?: MaterialDto;
  spinRadPerS?: Vec3;
  orientation?: OrientationDto;
  /** Bodies created by a collision: absent for ordinary bodies. A parcel carries a mass but stands for many pieces. */
  representation?: "fragment" | "debris-parcel";
  originEventId?: string;
  debris?: DebrisDto;
  /** Fragments and parcels: dynamical class from the present state (Stage 7). Not a prediction. */
  fragmentClass?: "bound_to_remnant" | "orbiting_system" | "escaping";
  /** Present only for kind "spacecraft": propulsion state and the osculating orbit about its reference body. */
  spacecraft?: SpacecraftDto;
}

/** POST /api/v1/bodies request (the server generates `id`). `kind` defaults to "planet" on the server. */
export type BodyCreateDto = Omit<BodyDto, "id" | "kind" | "catalogueEntryId" | "bodyType" | "assetKey" | "primaryId" | "spacecraft"> & {
  kind?: BodyKind;
  catalogueEntryId?: string | null;
  bodyType?: BodyType;
  assetKey?: string;
};

/** PATCH /api/v1/bodies/{id} request: any non-empty subset; vectors are replaced whole. */
export type BodyUpdateDto = Partial<BodyCreateDto>;

export type SimulationStatus = "paused" | "running";

/** Diagnostics semantics version this client understands (backend `DIAGNOSTICS_VERSION`). */
export const DIAGNOSTICS_VERSION = 1;

/**
 * System-level quantities of exactly the state in `bodies` (backend/diagnostics.py, API_CONTRACT.md "Diagnostics").
 * Each value is finite or `null` (undefined or overflowed); a vector is all-or-nothing. Computed by the backend only.
 */
export interface MaterialLayerDto {
  materialId: string;
  massFraction: number;
  phase: "solid" | "molten" | "partial" | "gas";
  meltFraction: number | null;
  densityKgPerM3: number | null;
}

/** A body's material: a backend registry profile id (GET /api/v1/materials), optionally with layer overrides. */
export interface MaterialDto {
  profileId: string;
  layers: MaterialLayerDto[] | null;
}

/** Unit quaternion [w, x, y, z] (body -> world) at simulation time `epochS`. Present only for a body with a rotation state. */
export interface OrientationDto {
  quaternion: [number, number, number, number];
  epochS: number;
}

/** What a debris parcel stands for (a statistical population, not a single object). `sizeDistribution` is set for parcels of Stage 5 fragmentation (null only for the single-parcel hit-and-run path). */
export interface DebrisDto {
  totalMassKg: number;
  sizeDistribution: { kind: "power-law"; exponent: number; dMinM: number; dMaxM: number } | null;
  velocityDispersionMPerS: number;
  materialProfileId: string | null;
  sampleSeed: number;
}

export interface DiagnosticsDto {
  version: typeof DIAGNOSTICS_VERSION;
  totalMassKg: number | null;
  totalMomentumKgMPerS: Vec3 | null;
  kineticEnergyJ: number | null;
  potentialEnergyJ: number | null;
  /** About the fixed simulation origin (0,0,0), not the centre of mass. */
  angularMomentumAboutOriginKgM2PerS: Vec3 | null;
  /** Sum of spin booked by mergers (bookkeeping only; no rotation dynamics). */
  bookedSpinKgM2PerS: Vec3 | null;
  /** Sum of I*omega over bodies WITH a rotation state. Absent (not null) in every state without one. */
  spinAngularMomentumKgM2PerS?: Vec3 | null;
  /** Material that left the simulation through the explicit escape rule (Stage 7); totals including it are conserved. Absent until then. */
  escaped?: EscapedLedgerDto;
}

/** One row of the collision-record list (GET .../collisions). */
export interface CollisionSummaryDto {
  eventId: string;
  legacyEventId: string | null;
  parentEventId: string | null;
  rootEventId: string;
  generation: number;
  outcome: string | null;
  modelId: string | null;
  modelVersion: string | null;
  timeS: number;
  bodyIds: string[];
  warnings: string[];
  hasResult: boolean;
  detailDropped: boolean;
  inputDigest: string;
  resultDigest: string;
}

export interface CollisionListDto {
  total: number;
  offset: number;
  limit: number;
  maxRecords: number;
  records: CollisionSummaryDto[];
}

/** The parts of a collision record the inspector shows (spec 10.2). Everything in it is a field of the API; nothing is derived. */
export interface CollisionRecordDto {
  eventId: string;
  legacyEventId: string | null;
  parentEventId: string | null;
  rootEventId: string;
  generation: number;
  selectionReasons: string[];
  warnings: string[];
  fidelity: Record<string, string>;
  inputDigest: string;
  resultDigest: string;
  impact: {
    detectionTimeS: number;
    targetId: string;
    projectileId: string;
    targetMassKg: number;
    projectileMassKg: number;
    impactSpeedMPerS: number;
    impactAngleDeg: number;
    specificImpactEnergyJPerKg: number;
    contactPointM: Vec3;
    targetMaterialId: string | null;
    projectileMaterialId: string | null;
  };
  outcome: {
    outcome: string;
    modelId: string;
    modelVersion: string;
    regimeReasons: string[];
    parameters: { name: string; value: number; unit: string; source: string }[];
    debrisMassKg: number;
  } | null;
  result: {
    removedBodyIds: string[];
    survivingBodyIds: string[];
    createdBodyIds: string[];
    parcelIds: string[];
    massLedger: Record<string, number>;
    conservation: {
      massResidualRel: number;
      momentumResidualRel: number;
      angularMomentumResidualRel: number | null;
      angularMomentumUnmodelled: string | null;
      dissipatedJ: number;
      dissipatedNonNegative: boolean;
      withinTolerance: boolean;
    };
  } | null;
}

export interface CollisionProductDto {
  bodyId: string;
  representation: string;
  massKgAtEvent: number;
  exists: boolean;
  fragmentClass: "bound_to_remnant" | "orbiting_system" | "escaping" | null;
  massKgNow: number | null;
}

export interface CollisionDetailDto {
  record: CollisionRecordDto;
  childEventIds: string[];
  products: CollisionProductDto[];
  escapedLedger: EscapedLedgerDto | null;
  note: string;
}

export interface ReplayCheckDto {
  name: string;
  ok: boolean | null;
  detail: string;
}

export interface ReplayReportDto {
  eventId: string;
  reproduced: boolean;
  checks: ReplayCheckDto[];
  recordedResultDigest: string;
  replayedResultDigest: string;
  differingFields: string[];
  mutatesState: boolean;
}

/** What the renderer reads of an event (GET .../collisions/{id}/visual). Built by the backend from the validated result only. */
export interface VisualPhaseDto {
  name: "contact" | "flash" | "cratering" | "ejecta" | "separation" | "cloud-expansion" | "aftermath";
  startS: number;
  endS: number | null;
  /** "simulation-time" phases follow the displayed simulation time (they represent material); "visual-wall-clock" ones are visual only. */
  basis: "simulation-time" | "visual-wall-clock";
  durationWallS?: number;
}

export interface VisualEventDto {
  eventId: string;
  outcome: string;
  timeS: number;
  impactSite: { bodyId: string; centerLocal: Vec3; centerWorldAtContactM: Vec3; normalWorld: Vec3 };
  phases: VisualPhaseDto[];
  ejectaSourceCount: number;
  fragmentBodyIds: string[];
  debrisParcelIds: string[];
  cloud: { initialRadiusM: number; expansionSpeedMPerS: number; materialAppearance: string } | null;
  /** Visual only: there is deliberately NO mass field. */
  visualOnly: { kind: "flash" | "glow" | "shock-indicator"; intensity: number; lifetimeWallS: number }[];
  materialAppearance: Record<string, string>;
  fidelityNotes: string[];
}

export interface EscapedLedgerDto {
  massKg: number;
  momentumKgMPerS: Vec3;
  angularMomentumAboutOriginKgM2PerS: Vec3;
  bodyCount: number;
}

export interface SimulationStateDto {
  status: SimulationStatus;
  simulationTimeS: number;
  bodies: BodyDto[];
  /**
   * Backend diagnostics, or `null` when the response had none or they cannot be trusted (see `diagnosticsIssue`).
   * A diagnostics problem never prevents the bodies from being shown.
   */
  diagnostics: DiagnosticsDto | null;
  /** Why `diagnostics` is null (missing, unsupported version, malformed); null when diagnostics are present. */
  diagnosticsIssue: string | null;
  /** Universe-scoped responses only: which universe this state belongs to and its commit counter. */
  universeId?: string;
  revision?: number;
  /** Manoeuvre nodes and missions; absent when the universe has none. */
  spaceflight?: SpaceflightDto;
  /** Present only while the simulation is stopped at a contact (stepping is refused until the contact is removed). */
  halt?: HaltDto;
}

/** The legacy perfectly inelastic merger (unchanged shape). */
export interface MergerEventDto {
  id: string;
  type: "merger";
  simulationTimeS: number;
  estimatedContactTimeS: number | null;
  bodyIds: string[]; // [survivor, absorbed]
  resultBodyId: string;
  resultMassKg: number;
  relativeSpeedMPerS: number;
  kineticEnergyLostJ: number;
  spinAddedKgM2PerS: Vec3;
}

/** Collision engine event (backend mode outcome-v1): a summary; the physics, residuals and reasons are the backend's. */
export interface CollisionEventDto {
  id: string;
  type: "collision";
  schemaVersion: number;
  outcome: string;
  simulationTimeS: number;
  estimatedContactTimeS: number | null;
  bodyIds: string[]; // [target, projectile]
  survivingBodyIds: string[];
  createdBodyIds: string[];
  removedBodyIds: string[];
  parentEventId: string | null;
  rootEventId: string;
  generation: number;
  modelId: string;
  modelVersion: string;
  impactSpeedMPerS: number;
  impactAngleDeg: number;
  specificImpactEnergyJPerKg: number;
  largestRemnantMassKg: number;
  debrisMassKg: number;
  massResidualRel: number;
  momentumResidualRel: number;
  warnings: string[];
  /** quantity -> computed | model | approximation | statistical | visual | unsupported */
  fidelitySummary: Record<string, string>;
  hasVisual: boolean;
}

/** A burn of a spacecraft changed the simulation state. */
export interface ManeuverEventDto {
  id: string;
  type: "maneuver";
  simulationTimeS: number;
  bodyIds: string[]; // [spacecraft]
  maneuverId: string;
  phase: "impulse" | "ignition" | "cutoff";
  mode: "impulsive" | "finite";
  referenceBodyId: string | null;
  commandedDeltaVMPerS: number;
  deliveredDeltaVMPerS: number;
  propellantUsedKg: number;
  missionId: string | null;
  label: string;
}

/** Two bodies touched and the simulation stopped there (stop-on-contact). Nothing was merged or broken. */
export interface ContactEventDto {
  id: string;
  type: "contact";
  simulationTimeS: number;
  estimatedContactTimeS: number | null;
  bodyIds: string[];
  relativeSpeedMPerS: number;
  refined: boolean;
  involvesSpacecraft: boolean;
}

/** A stage left a spacecraft, because it was empty or because it was asked for. It is not followed any further. */
export interface SeparationEventDto {
  id: string;
  type: "separation";
  simulationTimeS: number;
  bodyIds: string[]; // [spacecraft]
  stageName: string;
  /** With the propellant left in it. */
  stageMassKg: number;
  propellantLeftKg: number;
  reason: "empty" | "asked";
  /** The burn it happened in or after. */
  maneuverId: string | null;
}

export type SimulationEventDto = MergerEventDto | CollisionEventDto | ManeuverEventDto | ContactEventDto | SeparationEventDto;

export interface StepResponseDto extends SimulationStateDto {
  advancedS: number;
  /** Present only when non-empty: "collision_stopped" = a contact stopped the simulation during this step (see `halt`);
   *  "collision_budget_reached" = the step ended early (advancedS < dtS), by design (DQ-10);
   *  "collisions_merged_fallback" = a collision-engine failure was repaired by merging (this step only); "collision_detection_degraded";
   *  "product_material_unspecified" = a legacy merger of two different materials left its remnant without a material (D-035, D-069). */
  warnings?: string[];
  /** Present only when collision detection was degraded during the step (a contact may have been missed). */
  detection?: DetectionSummaryDto;
  /** Contacts resolved inside this step, in time order; absent when there were none (D-072). */
  contactFrames?: ContactFrameDto[];
  events: SimulationEventDto[];
}

/** One body of a contact frame: what drawing its motion needs. */
export interface MotionPointDto {
  id: string;
  massKg: number;
  positionM: Vec3;
  velocityMPerS: Vec3;
}

/** The whole system at one resolved contact inside a step: at the first touch, and right after the outcome was applied. */
export interface ContactFrameDto {
  eventIds: string[];
  contactTimeS: number;
  before: MotionPointDto[];
  resolvedTimeS: number;
  after: MotionPointDto[];
}

export interface DetectionSummaryDto {
  degradedChunks: number;
  worstCurvatureRatio: number;
  chunksAboveLimit: number;
}

export interface EventListDto {
  events: SimulationEventDto[];
}

/** Request bounds enforced by the backend (mirrors backend/models.py; the server stays authoritative). */
export const LIMITS = {
  maxMassKg: 1.0e45,
  maxRadiusM: 1.0e15,
  maxPositionM: 1.0e18,
  maxSpeedMPerS: 2.99792458e8,
  minStepS: 1.0e-6,
  maxStepS: 1.0e8,
  maxNameLength: 64,
} as const;

// ---------- Simulation Lab: universes, presets, snapshots, history ----------
export type UniverseRole = "sandbox" | "preset" | "baseline" | "modified";

export interface LastFailureDto {
  kind: string;
  message: string;
  atSimulationTimeS: number;
  atIso: string;
}

export interface UniverseSummaryDto {
  id: string;
  name: string;
  role: UniverseRole;
  presetId: string | null;
  experimentId: string | null;
  active: boolean;
  simulationTimeS: number;
  bodyCount: number;
  revision: number;
  status: "idle" | "mutating";
  lastFailure: LastFailureDto | null;
  createdAtIso: string;
  epochLabel: string | null;
  historyMode: "grid" | "step";
  /** What a contact of two bodies does in this universe (absent on older backends). */
  collisionMode?: "legacy-merge" | "outcome-v1" | "stop-on-contact";
}

export interface UniverseListDto {
  universes: UniverseSummaryDto[];
  activeUniverseId: string;
  activationEpoch: number;
}

export interface ActivationDto {
  activeUniverseId: string;
  activationEpoch: number;
}

export type CreateUniverseDto = {
  name?: string;
  source: { kind: "empty" } | { kind: "preset"; presetId: string };
  activate?: boolean;
};

export interface PresetSummaryDto {
  id: string;
  name: string;
  description: string;
  available: boolean;
  unavailableReason: string | null;
  bodyCount: number;
  epochLabel: string | null;
}

export interface SnapshotSummaryDto {
  id: string;
  name: string;
  createdAtIso: string;
  simulationTimeS: number;
  bodyCount: number;
  revision: number;
  controlled: boolean;
}

export interface HistorySampleDto {
  index: number;
  simulationTimeS: number;
  segment: number;
  positionsM: Record<string, [number, number, number]>;
}

export interface HistoryBodyMetaDto {
  name: string;
  colorHex: string;
  radiusM: number;
  kind: string;
  /** Present when the backend records renderer metadata (older backends omit them). */
  bodyType?: BodyType;
  assetKey?: string;
  primaryId?: string;
}

export interface HistoryPageDto {
  universeId: string;
  mode: "grid" | "step";
  sampleIntervalS: number | null;
  generation: number;
  firstIndex: number;
  nextIndex: number;
  droppedBefore: number;
  truncated: boolean;
  samples: HistorySampleDto[];
  bodies: Record<string, HistoryBodyMetaDto>;
}

/** The universe a client acts on: every mutation echoes `activationEpoch` so a stale request is refused. */
export interface UniverseScope {
  universeId: string;
  activationEpoch: number;
}

// ---------- Body catalogue ----------
export type CatalogueBasis = "measured" | "nominal" | "estimated" | "illustrative";

export interface CataloguePropertyDto {
  /** SI value (kg or m). For a range the value is the midpoint, disclosed in `note`. */
  value: number;
  uncertainty: { minus: number; plus: number } | { range: [number, number] } | null;
  basis: CatalogueBasis;
  /** The number exactly as published, with its unit. */
  sourceValue: string;
  conversion: string;
  sources: { citation: string; url: string; retrieved: string }[];
  note?: string;
}

export interface CatalogueEntryDto {
  id: string;
  name: string;
  kind: BodyKind;
  /** Renderer classification and stable texture identity; omitted on older catalogue responses. */
  bodyType?: BodyType;
  assetKey?: string;
  properties: { massKg: CataloguePropertyDto; radiusM: CataloguePropertyDto };
  visual: { colorHex: string; note: string };
  notes: string;
}

export interface CatalogueDto {
  notes: string[];
  entries: CatalogueEntryDto[];
}

// ---------- Orbit Lab (Experiment 01) ----------
export type Vec3Tuple = [number, number, number];

export interface OrbitLabSystemDto {
  id: string;
  name: string;
  presetId: string;
  bodyIds: string[];
  selectableBodyIds: string[];
  speedFactors: number[];
  observationWindowS: number;
  sampleIntervalS: number;
  modelNote: string;
  description: string;
}

export interface ModificationDto {
  baselineUniverseId: string;
  baselineInitialDigest: string;
  bodyId: string;
  originalVelocityMPerS: Vec3Tuple;
  modifiedVelocityMPerS: Vec3Tuple;
  speedFactor: number;
  units: string;
  createdAtIso: string;
}

export interface ExperimentBodyDto {
  id: string;
  name: string;
  massKg: number;
  radiusM: number;
  positionM: Vec3Tuple;
  velocityMPerS: Vec3Tuple;
  speedMPerS: number;
}

export interface ExperimentDto {
  id: string;
  systemId: string;
  name: string;
  createdAtIso: string;
  baselineUniverseId: string;
  modifiedUniverseId: string | null;
  system: OrbitLabSystemDto;
  initialState: {
    epoch: string | null;
    jdTdb: number | null;
    frame: string | null;
    origin: string | null;
    units: string | null;
    digest: string;
    bodies: ExperimentBodyDto[];
    modelNote: string;
  };
  modification: ModificationDto | null;
}

export interface InitialDifferencesDto {
  experimentId: string;
  baselineUniverseId: string;
  modifiedUniverseId: string;
  differences: { bodyId: string; field: string; baseline: unknown; modified: unknown }[];
  configEqual: boolean;
}

export interface ComparisonDto {
  bodyId: string;
  sampleIntervalS: number;
  observationWindowS: number;
  baseline: { universeId: string; simulationTimeS: number; sampleCount: number };
  modified: { universeId: string; simulationTimeS: number; sampleCount: number } | null;
  commonSampleCount: number;
  timesS: number[];
  baselinePositionM: Vec3Tuple[];
  modifiedPositionM: Vec3Tuple[];
  separationM: number[];
  windowCompleteBoth: boolean;
  complete: boolean;
  issues: string[];
  timesDiffer: boolean;
  comparedUpToS: number | null;
  controlled: boolean;
  firstUncontrolledAtS: number | null;
  modification: ModificationDto | null;
}

export interface AuditEntryDto {
  atSimulationTimeS: number;
  op: string;
  bodyId: string;
  physical: boolean;
  changes: Record<string, unknown>;
}

export interface UniverseProvenanceDto {
  sourceKind: string;
  controlled: boolean;
  firstUncontrolledAtS: number | null;
  audit: AuditEntryDto[];
}

// ---------- Space Mission Design ----------
/** Osculating two-body orbit of a spacecraft about its reference body (instantaneous; computed by the backend). Angles in degrees. */
export interface OrbitDto {
  referenceBodyId: string;
  referenceBodyName: string;
  /** suborbital: bound, but the periapsis is below the surface. */
  regime: "bound" | "suborbital" | "escape" | "degenerate";
  radiusM: number;
  altitudeM: number;
  /** Relative to the reference body. */
  speedMPerS: number;
  semiMajorAxisM: number | null;
  eccentricity: number | null;
  inclinationDeg: number | null;
  raanDeg: number | null;
  argPeriapsisDeg: number | null;
  trueAnomalyDeg: number | null;
  periapsisRadiusM: number | null;
  apoapsisRadiusM: number | null;
  periapsisAltitudeM: number | null;
  apoapsisAltitudeM: number | null;
  periodS: number | null;
  timeToPeriapsisS: number | null;
  timeToApoapsisS: number | null;
  specificEnergyJPerKg: number;
  circularSpeedMPerS: number;
  escapeSpeedMPerS: number;
  sphereOfInfluenceM: number | null;
  gravitationalParameterM3PerS2: number;
  /** To the equator of the reference body, where that is known; the node is counted from where the equator goes down through the x-y plane. */
  equatorInclinationDeg: number | null;
  equatorRaanDeg: number | null;
  /** How fast the flattened planet turns the plane and the long axis (first-order averages); null unless flattening is switched on. */
  nodeDriftDegPerDay: number | null;
  periapsisDriftDegPerDay: number | null;
}

/** The air a spacecraft flies through; only in a universe that counts it. */
export interface AirDto {
  bodyId: string;
  densityKgPerM3: number;
  dragMPerS2: number;
  /** By how much a revolution at the present rate lowers the semi-major axis; null when there is no next one. */
  sizeLostPerRevolutionM: number | null;
}

/** A propulsion stage as it is asked for: full, and dropped when it is empty. */
export interface StageSpecDto {
  name: string;
  dryMassKg: number;
  propellantKg: number;
  thrustN: number;
  ispS: number;
}

export interface StageDto extends StageSpecDto {
  propellantCapacityKg: number;
  /** What this stage still adds, pushing everything above it. */
  deltaVMPerS: number;
}

/** Masses and engine are those of the spacecraft itself; `stages` are attached below it, in the order they burn. */
export interface SpacecraftDto {
  dryMassKg: number;
  propellantKg: number;
  propellantCapacityKg: number;
  thrustN: number;
  ispS: number;
  massFlowKgPerS: number;
  stages: StageDto[];
  /** With the stages. */
  totalPropellantKg: number;
  /** Of the whole vehicle, stage after stage. */
  deltaVRemainingMPerS: number;
  thrusting: boolean;
  homeBodyId: string | null;
  dragAreaM2: number;
  dragCoefficient: number;
  air: AirDto | null;
  orbit: OrbitDto | null;
}

/** What acts on spacecraft besides the gravity of points, and on which bodies of this universe it is known. */
export interface SpacecraftForcesDto {
  oblateness: boolean;
  drag: boolean;
  flattenedBodyIds: string[];
  airBodyIds: string[];
}

export type SpacecraftForcesUpdateDto = Partial<Pick<SpacecraftForcesDto, "oblateness" | "drag">>;

export type ManeuverStatus = "planned" | "executing" | "executed" | "failed";

export interface ManeuverDto {
  id: string;
  spacecraftId: string;
  epochS: number;
  mode: "impulsive" | "finite";
  frame: "vnb" | "inertial";
  referenceBodyId: string | null;
  progradeMPerS: number | null;
  normalMPerS: number | null;
  radialMPerS: number | null;
  deltaVMPerS: Vec3 | null;
  deltaVMagnitudeMPerS: number;
  label: string;
  centered: boolean;
  /** The stage that began the burn is dropped when the burn is over. */
  separateAfter: boolean;
  missionId: string | null;
  role: string | null;
  status: ManeuverStatus;
  startS: number;
  endS: number;
  plannedPropellantKg: number;
  feasible: boolean;
  startedAtS: number | null;
  endedAtS: number | null;
  deliveredDeltaVMPerS: number | null;
  propellantUsedKg: number | null;
  failure: string | null;
}

export type MissionStatus = "draft" | "planned" | "in_progress" | "completed" | "failed" | "unsupported";

export type MissionObjectiveDto =
  | { type: "orbit" | "flyby"; periapsisAltitudeM: number; apoapsisAltitudeM: number | null; direction: "prograde" | "retrograde"; toleranceM: number }
  /** The destination is another spacecraft: be `distanceM` from it, on its own path, and stay there. */
  | { type: "rendezvous"; distanceM: number; toleranceM: number };

/** One evaluated condition of the ACTUAL simulated state. */
export interface MissionCheckDto {
  id: string;
  label: string;
  ok: boolean;
  actual: number | null;
  target: number | string | null;
  tolerance: number | null;
  unit: string;
}

/** Plan against simulation at one node (the same instant). */
export interface MissionAgreementDto {
  maneuverId: string;
  role: string | null;
  positionDifferenceM: number;
  velocityDifferenceMPerS: number;
  positionToleranceM: number;
  velocityToleranceMPerS: number;
  ok: boolean;
}

/** One transfer of a launch-window survey (two-body; the plan is flown with N-body gravity). */
export interface TransferOpportunityDto {
  departureS: number;
  arrivalS: number;
  flightTimeS: number;
  /** Launch energy: the square of the departure excess speed. */
  c3M2PerS2: number;
  departureExcessSpeedMPerS: number;
  arrivalExcessSpeedMPerS: number;
  departureDeltaVMPerS: number;
  insertionDeltaVMPerS: number;
  totalDeltaVMPerS: number;
  transferAngleDeg: number;
  /** Type I: less than half a revolution about the primary; type II: more. */
  arcType: "I" | "II";
  departureAsymptote: { longitudeDeg: number; latitudeDeg: number };
  /** The parking orbit that contains the departure direction with the least inclination. */
  parkingPlane: { inclinationDeg: number; raanDeg: number };
}

/** What a flyby does to the flight. Speeds are relative to the body flown past, `speedGainMPerS` to the one it circles. */
export interface FlybyDto {
  altitudeM: number; periapsisRadiusM: number; turnAngleDeg: number; excessSpeedMPerS: number;
  /** The change of velocity that no propellant pays for. */
  velocityChangeMPerS: number;
}

/** One way past a third body (two-body; the plan is flown with N-body gravity). */
export interface FlybyRouteDto extends Omit<TransferOpportunityDto, "transferAngleDeg" | "arcType"> {
  viaBodyId: string;
  flybyS: number;
  /** Compared with the best direct transfer of the same period; negative when it costs more. Null: there is none to compare with. */
  savesMPerS: number | null;
  flyby: FlybyDto & { speedGainMPerS: number };
  /** The arc to the flyby and the one from there on, relative to the primary. */
  pathM: [Vec3Tuple[], Vec3Tuple[]];
}

export interface MissionCorrectionRecordDto {
  epochS: number;
  deltaVMPerS: number;
  missDistanceM: number;
  propellantKg: number;
}

/** A stage that leaves the vehicle in or right after a burn of the plan. */
export interface DroppedStageDto { name: string; propellantLeftKg: number }

export interface MissionInsertionDto { epochS: number; deltaVMPerS: number; mode: string; ignitionS: number; cutoffS: number; propellantKg: number; stagesDropped: DroppedStageDto[] }

interface PlanModelDto { method: string; bodiesInFinalFlight: number; reducedModelForBracketing: boolean; burnModel: string; trialFlights: number; planningWallTimeS: number }

/** What the plans of all missions have in common. */
interface MissionPlanBase {
  /** The body the spacecraft orbits at first. */
  originBodyId: string;
  destinationBodyId: string;
  /** Mid-course corrections that were scheduled, oldest first. */
  corrections: MissionCorrectionRecordDto[];
  designedAtS: number;
  parkingOrbit: { radiusM: number; eccentricity: number; periodS: number; speedMPerS: number; planeMismatchDeg: number };
  /** Two-body estimates. A satellite transfer has the Hohmann burn; an interplanetary one has the insertion of its Lambert arc. */
  patchedConic: {
    note: string; departureDeltaVMPerS: number; transferTimeS: number; hohmannTransferTimeS: number; hohmannDepartureDeltaVMPerS: number | null;
    insertionDeltaVMPerS: number | null;
  };
  departure: {
    epochS: number; ignitionS: number; cutoffS: number; deltaVMPerS: number; mode: string; propellantKg: number; stagesDropped: DroppedStageDto[]; c3M2PerS2: number | null;
    /** Of the origin body; null where the planner does not say (a satellite transfer, a rendezvous). */
    sphereOfInfluenceM: number | null;
  };
  predictedOrbit: { bound: boolean; semiMajorAxisM: number | null; eccentricity: number | null; periodS: number | null; minAltitudeM: number; maxAltitudeM: number } | null;
  totals: { deltaVMPerS: number; propellantRequiredKg: number; propellantAvailableKg: number; deltaVAvailableMPerS: number; feasible: boolean };
  trajectoryEndS: number;
}

export interface TransferPlanDto extends MissionPlanBase {
  /** "satellite": to a satellite of the body the spacecraft orbits. "return": from a satellite back to the body it orbits.
   *  "interplanetary": between two bodies with the same primary. "assist": the same, past a third body on the way. */
  kind: "satellite" | "interplanetary" | "return" | "assist";
  model: PlanModelDto & { periapsisResidualM: number };
  /** Interplanetary and assist only: the body both ends orbit. */
  primaryBodyId: string | null;
  /** Assist only: the flyby as flown in the plan, and the route the plan was refined from. */
  flyby: (FlybyDto & { bodyId: string; epochS: number; speedMPerS: number; sphereOfInfluenceM: number }) | null;
  route: { viaBodyId: string; departureS: number; flybyS: number; arrivalS: number; flightTimeS: number } | null;
  /** Interplanetary only: the launch window the plan was refined from. */
  window: TransferOpportunityDto | null;
  arrival: { epochS: number; transferTimeS: number; periapsisRadiusM: number; periapsisAltitudeM: number; periapsisSpeedMPerS: number; direction: string; inclinationToDestinationOrbitDeg: number; hyperbolicExcessSpeedMPerS: number; /** null: the destination orbits nothing, so it has none. */ sphereOfInfluenceM: number | null };
  insertion: MissionInsertionDto | null;
}

export interface RendezvousPlanDto extends MissionPlanBase {
  kind: "rendezvous";
  /** `aimPointMissM`: how closely the trial flights met the arrival point. */
  model: PlanModelDto & { aimPointMissM: number };
  arrival: { epochS: number; transferTimeS: number };
  /** The arrival burn, which matches the target's velocity. */
  insertion: MissionInsertionDto;
  rendezvous: {
    distanceM: number;
    /** Of the target, along its path: the side the spacecraft comes from. */
    side: "ahead" | "behind";
    closestApproachM: number;
    /** Least and greatest distance over the revolution after the arrival, without further burns. */
    holdMinM: number; holdMaxM: number;
    lowestAltitudeM: number;
    revolutions: number;
    waitS: number;
  };
}

/** The planner's result as the UI shows it. Every number is the backend's; a missing block is null. */
export type MissionPlanDto = TransferPlanDto | RendezvousPlanDto;

export interface MissionDto {
  id: string;
  name: string;
  spacecraftId: string;
  originBodyId: string | null;
  destinationBodyId: string;
  objective: MissionObjectiveDto;
  status: MissionStatus;
  phase: string;
  reasons: string[];
  committed: boolean;
  planRevision: number;
  planStale: boolean;
  plan: MissionPlanDto | null;
  maneuverIds: string[];
  checks: MissionCheckDto[];
  agreement: MissionAgreementDto[];
  /** The actual result as last evaluated (keys depend on the objective); display values only. */
  outcome: Record<string, number | boolean | null> | null;
  createdAtS: number;
  updatedAtS: number;
}

export interface SpaceflightDto {
  maneuvers: ManeuverDto[];
  missions: MissionDto[];
  /** Null: neither is switched on. */
  forces: SpacecraftForcesDto | null;
}

export interface HaltDto {
  eventId: string;
  reason: "collision";
  bodyIds: string[];
  simulationTimeS: number;
  relativeSpeedMPerS: number;
  refined: boolean;
  message: string;
}

/** The PLANNED trajectory of a mission (a prediction made when the transfer was designed), inertial frame, SI metres. */
export interface MissionTrajectoryDto {
  missionId: string;
  planRevision: number;
  timesS: number[];
  spacecraftM: Vec3Tuple[];
  originM: Vec3Tuple[];
  destinationM: Vec3Tuple[];
  /** Between planets: the body both ends circle, and the one flown past on the way. */
  primaryM: Vec3Tuple[] | null;
  viaM: Vec3Tuple[] | null;
}

export interface OrbitSpecDto {
  centralBodyId: string;
  periapsisAltitudeM?: number;
  semiMajorAxisM?: number;
  eccentricity?: number;
  inclinationDeg?: number;
  raanDeg?: number;
  argPeriapsisDeg?: number;
  trueAnomalyDeg?: number;
  matchPlaneOfBodyId?: string;
  /** What inclination and node are measured from; the equator only where it is known. */
  anglesFrom?: "reference" | "equator";
}

export interface SpacecraftCreateDto {
  name: string;
  colorHex?: string;
  radiusM?: number;
  dryMassKg: number;
  propellantKg?: number;
  thrustN?: number;
  ispS?: number;
  /** Below the spacecraft, in the order they burn. */
  stages?: StageSpecDto[];
  /** What the air pushes against; the backend's default when left out. */
  dragAreaM2?: number;
  dragCoefficient?: number;
  /** Exactly one of `orbit` and `state`. */
  orbit?: OrbitSpecDto;
  state?: StateSpecDto;
}

/** A state vector, absolute or relative to a body. */
export interface StateSpecDto {
  positionM: Vec3;
  velocityMPerS: Vec3;
  relativeToBodyId?: string;
}

export type SpacecraftUpdateDto = Partial<Pick<SpacecraftDto, "dryMassKg" | "propellantKg" | "thrustN" | "ispS" | "dragAreaM2" | "dragCoefficient">>;

/** Where a spacecraft would be (exactly one of `orbit` and `state`) and what its propulsion could do; creates nothing. */
export interface OrbitPreviewRequestDto {
  orbit?: OrbitSpecDto;
  state?: StateSpecDto;
  propulsion?: { dryMassKg: number; propellantKg: number; thrustN: number; ispS: number; stages?: StageSpecDto[] };
  /** Asks for the propellant the same dry mass needs for this delta-v (not answered for a vehicle in stages). */
  requiredDeltaVMPerS?: number;
}

/** By the rocket equation, at the start; null where there is no such number (no engine). */
export interface PerformanceDto {
  deltaVMPerS: number;
  massFlowKgPerS: number;
  burnTimeS: number | null;
  accelerationMPerS2: number;
  thrustToWeight: number;
  propellantForRequiredKg: number | null;
  /** What each part adds, in the order they burn; the last is the spacecraft itself. */
  stageDeltaVMPerS: number[];
}

export interface OrbitPreviewDto {
  orbit: OrbitDto;
  warnings: string[];
  /** The same placement as a state vector about the orbit's reference body. */
  relativePositionM: Vec3;
  relativeVelocityMPerS: Vec3;
  performance: PerformanceDto | null;
}

/** One published figure of a vehicle, with the number and unit it was printed with. */
export interface VehicleFigureDto {
  value: number;
  sourceNumber: number;
  sourceUnit: string;
  basis: string;
  sources: { citation: string; url: string; retrieved: string }[];
  note?: string;
}

/** A real vehicle to start a spacecraft from. */
export interface VehicleDto {
  id: string;
  name: string;
  kind: "spacecraft" | "upper-stage";
  summary: string;
  properties: { dryMassKg: VehicleFigureDto; propellantKg: VehicleFigureDto; thrustN: VehicleFigureDto; ispS: VehicleFigureDto };
}

export interface VehiclesDto {
  notes: string;
  entries: VehicleDto[];
}

export interface ManeuverCreateDto {
  at: "epoch" | "now" | "periapsis" | "apoapsis";
  epochS?: number;
  delayS?: number;
  mode?: "impulsive" | "finite";
  referenceBodyId?: string;
  progradeMPerS?: number;
  normalMPerS?: number;
  radialMPerS?: number;
  label?: string;
  /** Drop the stage that began the burn when the burn is over. */
  separateAfter?: boolean;
}

export interface ManeuverPreviewDto {
  epochS: number;
  basis: string;
  deltaVMagnitudeMPerS: number;
  propellantKg: number;
  burnDurationS: number;
  feasible: boolean;
  before: OrbitDto;
  after: OrbitDto;
}

export interface MissionCreateDto {
  name: string;
  spacecraftId: string;
  destinationBodyId: string;
  objective:
    | { type: "orbit" | "flyby"; periapsisAltitudeM: number; apoapsisAltitudeM?: number; direction?: "prograde" | "retrograde"; toleranceM?: number }
    | { type: "rendezvous"; distanceM: number; toleranceM?: number };
}

export interface MissionPlanRequestDto {
  transferTimeS?: number;
  burnMode?: "impulsive" | "finite";
  /** Not before this time (the cheapest window after it is used). */
  earliestDepartureS?: number;
  /** A window chosen from a survey. */
  departureS?: number;
  arrivalS?: number;
  /** Fly past this body on the way; with the three dates of a route from a survey, or alone (the cheapest route past it). */
  viaBodyId?: string;
  flybyS?: number;
  /** A rendezvous takes this and none of the times above: arrive at most this long from now (absent: eight revolutions of the target). */
  withinS?: number;
  /** Drop the stage that began the departure burn when that burn is over. */
  separateAfterDeparture?: boolean;
}

export interface TransferWindowRequestDto {
  originBodyId: string;
  destinationBodyId: string;
  parkingAltitudeM: number;
  periapsisAltitudeM: number;
  capture?: "circular" | "elliptical" | "none";
  /** With capture = "elliptical" only. */
  apoapsisAltitudeM?: number;
  earliestDepartureS?: number;
  departureSpanS?: number;
  minFlightS?: number;
  maxFlightS?: number;
  departures?: number;
  flights?: number;
}

export interface FlybyRouteRequestDto {
  originBodyId: string;
  destinationBodyId: string;
  /** Absent: every body that could help. */
  viaBodyId?: string;
  parkingAltitudeM: number;
  periapsisAltitudeM: number;
  capture?: "circular" | "elliptical" | "none";
  apoapsisAltitudeM?: number;
  earliestDepartureS?: number;
  departureSpanS?: number;
  longestFlightS?: number;
}

export interface DirectRouteDto extends TransferOpportunityDto {
  /** Its one arc, relative to the primary. */
  pathM: [Vec3Tuple[]];
}

/** A survey of the ways past a third body, cheapest first, next to the best direct one. */
export interface FlybyRoutesDto {
  originBodyId: string;
  destinationBodyId: string;
  primaryBodyId: string;
  analysedAtS: number;
  firstDepartureS: number;
  lastDepartureS: number;
  capture: "circular" | "elliptical" | "none";
  parkingRadiusM: number;
  periapsisRadiusM: number;
  apoapsisRadiusM: number | null;
  direct: DirectRouteDto | null;
  routes: FlybyRouteDto[];
  searchedBodyIds: string[];
  /** A way past these would take too long. */
  tooFarBodyIds: string[];
  /** One revolution of every body in the picture, relative to the primary. */
  orbitsM: Record<string, Vec3Tuple[]>;
  model: { method: string; bodiesInModel: number; computeWallTimeS: number };
}

/** Rows by flight time, columns by departure; null where no transfer is defined. */
export type SurveyTable = (number | null)[][];

/** A launch-window survey ("porkchop" data). */
export interface TransferWindowsDto {
  originBodyId: string;
  destinationBodyId: string;
  primaryBodyId: string;
  analysedAtS: number;
  capture: "circular" | "elliptical" | "none";
  parkingRadiusM: number;
  periapsisRadiusM: number;
  apoapsisRadiusM: number | null;
  synodicPeriodS: number | null;
  hohmannFlightTimeS: number;
  departuresS: number[];
  flightTimesS: number[];
  c3M2PerS2: SurveyTable;
  arrivalExcessSpeedMPerS: SurveyTable;
  departureDeltaVMPerS: SurveyTable;
  insertionDeltaVMPerS: SurveyTable;
  totalDeltaVMPerS: SurveyTable;
  /** The least inclined parking orbit from which each transfer can leave. */
  parkingInclinationDeg: SurveyTable;
  parkingRaanDeg: SurveyTable;
  /** Local minima of the total delta-v that a real flight can hold, cheapest first. */
  opportunities: TransferOpportunityDto[];
  model: { method: string; bodiesInModel: number; computeWallTimeS: number };
}

export type OrbitChangeGoal = "circularize" | "apoapsis" | "periapsis" | "orbit" | "plane" | "inclination" | "escape";

/** An orbit change by goal. `execute` false only designs it; true schedules its burns. */
export interface OrbitChangeRequestDto {
  goal: OrbitChangeGoal;
  at?: "best" | "periapsis" | "apoapsis" | "now";
  altitudeM?: number;
  apoapsisAltitudeM?: number;
  planeOfBodyId?: string;
  inclinationDeg?: number;
  excessSpeedMPerS?: number;
  mode?: "impulsive" | "finite";
  execute?: boolean;
}

export interface OrbitChangeBurnDto {
  epochS: number;
  startS: number;
  endS: number;
  progradeMPerS: number;
  normalMPerS: number;
  radialMPerS: number;
  deltaVMPerS: number;
  propellantKg: number;
  feasible: boolean;
  label: string;
  /** The orbit this burn leaves (flown on a copy of the universe). */
  after: OrbitDto;
}

export interface OrbitChangeDto {
  referenceBodyId: string;
  mode: "impulsive" | "finite";
  before: OrbitDto;
  after: OrbitDto;
  burns: OrbitChangeBurnDto[];
  totalDeltaVMPerS: number;
  propellantKg: number;
  availableDeltaVMPerS: number;
  /** From now to the last cutoff. */
  durationS: number;
  feasible: boolean;
  scheduled: boolean;
  maneuverIds: string[];
}

export interface MissionCorrectionDto {
  needed: boolean;
  deltaVMPerS: number;
  propellantKg: number;
  epochS: number;
  /** How far from the aim point the present course passes. */
  missDistanceM: number;
  toArrivalS: number;
  scheduled: boolean;
  message: string;
  mission: MissionDto;
}
