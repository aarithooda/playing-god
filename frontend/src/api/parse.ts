// Runtime checks for backend responses. A malformed payload becomes an ApiError instead of
// propagating NaN/undefined into the scene.
import { ApiError } from "./errors";
import { DIAGNOSTICS_VERSION } from "./types";
import type {
  ActivationDto,
  BodyDto,
  BodyType,
  CatalogueDto,
  CollisionDetailDto,
  CollisionListDto,
  CollisionRecordDto,
  CollisionSummaryDto,
  DebrisDto,
  EscapedLedgerDto,
  ReplayReportDto,
  VisualEventDto,
  VisualPhaseDto,
  MaterialDto,
  OrientationDto,
  CataloguePropertyDto,
  ComparisonDto,
  ExperimentDto,
  InitialDifferencesDto,
  ModificationDto,
  OrbitLabSystemDto,
  UniverseProvenanceDto,
  Vec3Tuple,
  DiagnosticsDto,
  EventListDto,
  HistoryPageDto,
  PresetSummaryDto,
  CollisionEventDto,
  ContactEventDto,
  DroppedStageDto,
  HaltDto,
  ManeuverDto,
  ManeuverEventDto,
  ManeuverPreviewDto,
  MissionAgreementDto,
  MissionCheckDto,
  MissionDto,
  MissionCorrectionDto,
  MissionInsertionDto,
  MissionObjectiveDto,
  MissionPlanDto,
  MissionTrajectoryDto,
  OrbitDto,
  OrbitChangeDto,
  OrbitPreviewDto,
  VehicleFigureDto,
  VehiclesDto,
  SurveyTable,
  TransferOpportunityDto,
  TransferWindowsDto,
  FlybyRouteDto,
  FlybyRoutesDto,
  SeparationEventDto,
  AirDto,
  SpacecraftDto,
  SpacecraftForcesDto,
  SpaceflightDto,
  StageDto,
  SimulationEventDto,
  SimulationStateDto,
  SnapshotSummaryDto,
  StepResponseDto,
  ContactFrameDto,
  MotionPointDto,
  UniverseListDto,
  UniverseSummaryDto,
  Vec3,
} from "./types";

const BODY_TYPES: BodyType[] = ["star", "rocky-planet", "gas-giant", "ice-giant", "moon", "asteroid", "default", "spacecraft"];

function bad(what: string): never {
  throw new ApiError("invalid-response", `Unexpected response shape: ${what}`);
}

function obj(v: unknown, what: string): Record<string, unknown> {
  if (typeof v !== "object" || v === null || Array.isArray(v)) bad(what);
  return v as Record<string, unknown>;
}

function num(v: unknown, what: string): number {
  if (typeof v !== "number" || !Number.isFinite(v)) bad(what);
  return v;
}

function str(v: unknown, what: string): string {
  if (typeof v !== "string") bad(what);
  return v;
}

function vec3(v: unknown, what: string): Vec3 {
  const o = obj(v, what);
  return { x: num(o.x, `${what}.x`), y: num(o.y, `${what}.y`), z: num(o.z, `${what}.z`) };
}

/** A finite number or an explicit `null` (undefined quantity). `undefined` (missing key) is rejected. */
function numOrNull(v: unknown, what: string): number | null {
  return v === null ? null : num(v, what);
}

function vec3OrNull(v: unknown, what: string): Vec3 | null {
  return v === null ? null : vec3(v, what);
}

/** Optional collision-engine fields of a body. Absent keys stay absent (older backends, bodies without a material). */
function parseCollisionBodyFields(o: Record<string, unknown>): {
  material?: MaterialDto; spinRadPerS?: Vec3; orientation?: OrientationDto; representation?: "fragment" | "debris-parcel";
  originEventId?: string; debris?: DebrisDto; fragmentClass?: "bound_to_remnant" | "orbiting_system" | "escaping";
} {
  const out: ReturnType<typeof parseCollisionBodyFields> = {};
  if (o.representation !== undefined && o.representation !== null) {
    if (o.representation !== "fragment" && o.representation !== "debris-parcel") bad("body.representation");
    out.representation = o.representation;
  }
  if (o.originEventId !== undefined && o.originEventId !== null) out.originEventId = str(o.originEventId, "body.originEventId");
  if (o.fragmentClass !== undefined && o.fragmentClass !== null) {
    if (o.fragmentClass !== "bound_to_remnant" && o.fragmentClass !== "orbiting_system" && o.fragmentClass !== "escaping") bad("body.fragmentClass");
    out.fragmentClass = o.fragmentClass;
  }
  if (o.debris !== undefined && o.debris !== null) {
    const d = obj(o.debris, "body.debris");
    const sd = d.sizeDistribution;
    let sizeDistribution: DebrisDto["sizeDistribution"] = null;
    if (sd !== undefined && sd !== null) {
      const s = obj(sd, "body.debris.sizeDistribution");
      if (s.kind !== "power-law") bad("body.debris.sizeDistribution.kind");
      sizeDistribution = { kind: "power-law", exponent: num(s.exponent, "body.debris.sizeDistribution.exponent"),
        dMinM: num(s.dMinM, "body.debris.sizeDistribution.dMinM"), dMaxM: num(s.dMaxM, "body.debris.sizeDistribution.dMaxM") };
    }
    out.debris = {
      totalMassKg: num(d.totalMassKg, "body.debris.totalMassKg"), sizeDistribution,
      velocityDispersionMPerS: num(d.velocityDispersionMPerS, "body.debris.velocityDispersionMPerS"),
      materialProfileId: d.materialProfileId === null || d.materialProfileId === undefined ? null : str(d.materialProfileId, "body.debris.materialProfileId"),
      sampleSeed: num(d.sampleSeed, "body.debris.sampleSeed"),
    };
  }
  if (o.material !== undefined && o.material !== null) {
    const m = obj(o.material, "body.material");
    const layers = m.layers;
    if (layers !== undefined && layers !== null && !Array.isArray(layers)) bad("body.material.layers");
    out.material = {
      profileId: str(m.profileId, "body.material.profileId"),
      layers:
        layers === undefined || layers === null
          ? null
          : (layers as unknown[]).map((l, i) => {
              const lo = obj(l, `body.material.layers[${i}]`);
              const phase = lo.phase;
              if (phase !== "solid" && phase !== "molten" && phase !== "partial" && phase !== "gas") bad(`body.material.layers[${i}].phase`);
              return {
                materialId: str(lo.materialId, `body.material.layers[${i}].materialId`),
                massFraction: num(lo.massFraction, `body.material.layers[${i}].massFraction`),
                phase,
                meltFraction: lo.meltFraction == null ? null : num(lo.meltFraction, `body.material.layers[${i}].meltFraction`),
                densityKgPerM3: lo.densityKgPerM3 == null ? null : num(lo.densityKgPerM3, `body.material.layers[${i}].densityKgPerM3`),
              };
            }),
    };
  }
  if (o.spinRadPerS !== undefined && o.spinRadPerS !== null) out.spinRadPerS = vec3(o.spinRadPerS, "body.spinRadPerS");
  if (o.orientation !== undefined && o.orientation !== null) {
    const r = obj(o.orientation, "body.orientation");
    if (!Array.isArray(r.quaternion) || r.quaternion.length !== 4) bad("body.orientation.quaternion");
    const q = r.quaternion.map((c, i) => num(c, `body.orientation.quaternion[${i}]`));
    out.orientation = { quaternion: [q[0], q[1], q[2], q[3]], epochS: num(r.epochS, "body.orientation.epochS") };
  }
  return out;
}

export function parseDiagnosticsDto(v: unknown): DiagnosticsDto {
  const o = obj(v, "diagnostics");
  if (o.version !== DIAGNOSTICS_VERSION) bad(`diagnostics.version (${String(o.version)}, expected ${DIAGNOSTICS_VERSION})`);
  return {
    version: DIAGNOSTICS_VERSION,
    totalMassKg: numOrNull(o.totalMassKg, "diagnostics.totalMassKg"),
    totalMomentumKgMPerS: vec3OrNull(o.totalMomentumKgMPerS, "diagnostics.totalMomentumKgMPerS"),
    kineticEnergyJ: numOrNull(o.kineticEnergyJ, "diagnostics.kineticEnergyJ"),
    potentialEnergyJ: numOrNull(o.potentialEnergyJ, "diagnostics.potentialEnergyJ"),
    angularMomentumAboutOriginKgM2PerS: vec3OrNull(
      o.angularMomentumAboutOriginKgM2PerS,
      "diagnostics.angularMomentumAboutOriginKgM2PerS",
    ),
    bookedSpinKgM2PerS: vec3OrNull(o.bookedSpinKgM2PerS, "diagnostics.bookedSpinKgM2PerS"),
    // additive (Stage 2): absent unless some body has a rotation state; the version stays 1
    ...(o.spinAngularMomentumKgM2PerS === undefined
      ? {}
      : { spinAngularMomentumKgM2PerS: vec3OrNull(o.spinAngularMomentumKgM2PerS, "diagnostics.spinAngularMomentumKgM2PerS") }),
    // additive (Stage 7): the escaped-material ledger, absent until some debris was removed by the escape rule
    ...(o.escaped === undefined || o.escaped === null ? {} : { escaped: parseEscaped(o.escaped) }),
  };
}

/**
 * State-level diagnostics are parsed leniently: a missing, unsupported-version or malformed object yields
 * `diagnostics: null` plus a reason instead of failing the whole state (bodies must stay visible). The strict
 * `parseDiagnosticsDto` is still what accepts a value; an unknown version is never reinterpreted.
 */
function parseDiagnosticsLenient(v: unknown): Pick<SimulationStateDto, "diagnostics" | "diagnosticsIssue"> {
  if (v === undefined || v === null) return { diagnostics: null, diagnosticsIssue: "the response contained no diagnostics" };
  if (typeof v === "object" && !Array.isArray(v)) {
    const version = (v as Record<string, unknown>).version;
    if (version !== DIAGNOSTICS_VERSION) {
      return {
        diagnostics: null,
        diagnosticsIssue: `unsupported diagnostics version (${String(version)}; this client understands ${DIAGNOSTICS_VERSION})`,
      };
    }
  }
  try {
    return { diagnostics: parseDiagnosticsDto(v), diagnosticsIssue: null };
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
    return { diagnostics: null, diagnosticsIssue: `the diagnostics were malformed (${e.message})` };
  }
}

/** Optional renderer metadata shared by live bodies and history metadata. Unknown values degrade to "absent". */
function parseRenderMeta(o: Record<string, unknown>, where: string): { bodyType?: BodyType; assetKey?: string; primaryId?: string } {
  const bodyType = typeof o.bodyType === "string" && BODY_TYPES.includes(o.bodyType as BodyType)
    ? (o.bodyType as BodyType)
    : undefined;
  for (const key of ["assetKey", "primaryId"] as const) {
    const raw = o[key];
    if (raw !== undefined && raw !== null && typeof raw !== "string") bad(`${where}.${key}`);
  }
  return {
    ...(bodyType === undefined ? {} : { bodyType }),
    ...(typeof o.assetKey === "string" ? { assetKey: o.assetKey } : {}),
    ...(typeof o.primaryId === "string" ? { primaryId: o.primaryId } : {}),
  };
}

export function parseBodyDto(v: unknown): BodyDto {
  const o = obj(v, "body");
  return {
    id: str(o.id, "body.id"),
    name: str(o.name, "body.name"),
    massKg: num(o.massKg, "body.massKg"),
    radiusM: num(o.radiusM, "body.radiusM"),
    positionM: vec3(o.positionM, "body.positionM"),
    velocityMPerS: vec3(o.velocityMPerS, "body.velocityMPerS"),
    colorHex: str(o.colorHex, "body.colorHex"),
    // Older backends send neither field: a body without a kind is a planet.
    kind: o.kind === "star" ? "star" : o.kind === "spacecraft" ? "spacecraft" : "planet",
    catalogueEntryId: typeof o.catalogueEntryId === "string" ? o.catalogueEntryId : null,
    ...parseRenderMeta(o, "body"),
    ...parseCollisionBodyFields(o),
    // a spacecraft without its block cannot be shown as one: the block is required for that kind, and ignored on any other
    ...(o.kind === "spacecraft" ? { spacecraft: parseSpacecraft(o.spacecraft) } : {}),
  };
}

export function parseStateDto(v: unknown): SimulationStateDto {
  const o = obj(v, "state");
  const status = o.status;
  if (status !== "paused" && status !== "running") bad("state.status");
  if (!Array.isArray(o.bodies)) bad("state.bodies");
  return {
    status,
    simulationTimeS: num(o.simulationTimeS, "state.simulationTimeS"),
    bodies: (o.bodies as unknown[]).map(parseBodyDto),
    ...parseDiagnosticsLenient(o.diagnostics),
    ...(typeof o.universeId === "string" ? { universeId: o.universeId } : {}),
    ...(typeof o.revision === "number" && Number.isFinite(o.revision) ? { revision: o.revision } : {}),
    ...(o.spaceflight === undefined || o.spaceflight === null ? {} : { spaceflight: parseSpaceflight(o.spaceflight) }),
    ...(o.halt === undefined || o.halt === null ? {} : { halt: parseHalt(o.halt) }),
  };
}

// ---------- Space Mission Design ----------
const ORBIT_REGIMES = ["bound", "suborbital", "escape", "degenerate"] as const;

/** A finite number, or null when the key is null or absent (the backend omits nothing here, but an escape orbit has null fields). */
function optNum(v: unknown, what: string): number | null {
  return v === null || v === undefined ? null : num(v, what);
}

function optStr(v: unknown, what: string): string | null {
  return v === null || v === undefined ? null : str(v, what);
}

export function parseOrbit(v: unknown, what = "orbit"): OrbitDto {
  const o = obj(v, what);
  const regime = ORBIT_REGIMES.find((r) => r === o.regime);
  if (!regime) bad(`${what}.regime`);
  return {
    referenceBodyId: str(o.referenceBodyId, `${what}.referenceBodyId`),
    referenceBodyName: str(o.referenceBodyName, `${what}.referenceBodyName`),
    regime,
    radiusM: num(o.radiusM, `${what}.radiusM`),
    altitudeM: num(o.altitudeM, `${what}.altitudeM`),
    speedMPerS: num(o.speedMPerS, `${what}.speedMPerS`),
    semiMajorAxisM: optNum(o.semiMajorAxisM, `${what}.semiMajorAxisM`),
    eccentricity: optNum(o.eccentricity, `${what}.eccentricity`),
    inclinationDeg: optNum(o.inclinationDeg, `${what}.inclinationDeg`),
    raanDeg: optNum(o.raanDeg, `${what}.raanDeg`),
    argPeriapsisDeg: optNum(o.argPeriapsisDeg, `${what}.argPeriapsisDeg`),
    trueAnomalyDeg: optNum(o.trueAnomalyDeg, `${what}.trueAnomalyDeg`),
    periapsisRadiusM: optNum(o.periapsisRadiusM, `${what}.periapsisRadiusM`),
    apoapsisRadiusM: optNum(o.apoapsisRadiusM, `${what}.apoapsisRadiusM`),
    periapsisAltitudeM: optNum(o.periapsisAltitudeM, `${what}.periapsisAltitudeM`),
    apoapsisAltitudeM: optNum(o.apoapsisAltitudeM, `${what}.apoapsisAltitudeM`),
    periodS: optNum(o.periodS, `${what}.periodS`),
    timeToPeriapsisS: optNum(o.timeToPeriapsisS, `${what}.timeToPeriapsisS`),
    timeToApoapsisS: optNum(o.timeToApoapsisS, `${what}.timeToApoapsisS`),
    specificEnergyJPerKg: num(o.specificEnergyJPerKg, `${what}.specificEnergyJPerKg`),
    circularSpeedMPerS: num(o.circularSpeedMPerS, `${what}.circularSpeedMPerS`),
    escapeSpeedMPerS: num(o.escapeSpeedMPerS, `${what}.escapeSpeedMPerS`),
    sphereOfInfluenceM: optNum(o.sphereOfInfluenceM, `${what}.sphereOfInfluenceM`),
    gravitationalParameterM3PerS2: num(o.gravitationalParameterM3PerS2, `${what}.gravitationalParameterM3PerS2`),
    equatorInclinationDeg: optNum(o.equatorInclinationDeg, `${what}.equatorInclinationDeg`),
    equatorRaanDeg: optNum(o.equatorRaanDeg, `${what}.equatorRaanDeg`),
    nodeDriftDegPerDay: optNum(o.nodeDriftDegPerDay, `${what}.nodeDriftDegPerDay`),
    periapsisDriftDegPerDay: optNum(o.periapsisDriftDegPerDay, `${what}.periapsisDriftDegPerDay`),
  };
}

/** A list the backend may leave out when it is empty. */
function list(v: unknown, what: string): unknown[] {
  if (v === undefined) return [];
  return Array.isArray(v) ? (v as unknown[]) : bad(what);
}

function parseStage(v: unknown): StageDto {
  const what = "spacecraft.stages[]";
  const o = obj(v, what);
  return { name: str(o.name, `${what}.name`), ...nums(o, what, ["dryMassKg", "propellantKg", "propellantCapacityKg", "thrustN", "ispS", "deltaVMPerS"] as const) };
}

const parseDropped = (v: unknown, what: string): DroppedStageDto[] => list(v, what).map((x) => {
  const o = obj(x, `${what}[]`);
  return { name: str(o.name, `${what}[].name`), propellantLeftKg: num(o.propellantLeftKg, `${what}[].propellantLeftKg`) };
});

function parseAir(v: unknown): AirDto {
  const what = "spacecraft.air";
  const o = obj(v, what);
  return { bodyId: str(o.bodyId, `${what}.bodyId`), ...nums(o, what, ["densityKgPerM3", "dragMPerS2"] as const), sizeLostPerRevolutionM: optNum(o.sizeLostPerRevolutionM, `${what}.sizeLostPerRevolutionM`) };
}

export function parseSpacecraftForces(v: unknown): SpacecraftForcesDto {
  const what = "forces";
  const o = obj(v, what);
  return {
    oblateness: bool(o.oblateness, `${what}.oblateness`), drag: bool(o.drag, `${what}.drag`),
    flattenedBodyIds: strArray(o.flattenedBodyIds, `${what}.flattenedBodyIds`), airBodyIds: strArray(o.airBodyIds, `${what}.airBodyIds`),
  };
}

function parseSpacecraft(v: unknown): SpacecraftDto {
  const o = obj(v, "body.spacecraft");
  return {
    dryMassKg: num(o.dryMassKg, "spacecraft.dryMassKg"),
    propellantKg: num(o.propellantKg, "spacecraft.propellantKg"),
    propellantCapacityKg: num(o.propellantCapacityKg, "spacecraft.propellantCapacityKg"),
    thrustN: num(o.thrustN, "spacecraft.thrustN"),
    ispS: num(o.ispS, "spacecraft.ispS"),
    massFlowKgPerS: num(o.massFlowKgPerS, "spacecraft.massFlowKgPerS"),
    stages: list(o.stages, "spacecraft.stages").map(parseStage),
    totalPropellantKg: num(o.totalPropellantKg, "spacecraft.totalPropellantKg"),
    deltaVRemainingMPerS: num(o.deltaVRemainingMPerS, "spacecraft.deltaVRemainingMPerS"),
    thrusting: bool(o.thrusting, "spacecraft.thrusting"),
    homeBodyId: optStr(o.homeBodyId, "spacecraft.homeBodyId"),
    dragAreaM2: num(o.dragAreaM2, "spacecraft.dragAreaM2"),
    dragCoefficient: num(o.dragCoefficient, "spacecraft.dragCoefficient"),
    air: o.air === null || o.air === undefined ? null : parseAir(o.air),
    orbit: o.orbit === null || o.orbit === undefined ? null : parseOrbit(o.orbit, "spacecraft.orbit"),
  };
}

const MANEUVER_STATUSES = ["planned", "executing", "executed", "failed"] as const;

export function parseManeuver(v: unknown): ManeuverDto {
  const o = obj(v, "maneuver");
  const status = MANEUVER_STATUSES.find((s) => s === o.status);
  if (!status) bad("maneuver.status");
  if (o.mode !== "impulsive" && o.mode !== "finite") bad("maneuver.mode");
  if (o.frame !== "vnb" && o.frame !== "inertial") bad("maneuver.frame");
  return {
    id: str(o.id, "maneuver.id"),
    spacecraftId: str(o.spacecraftId, "maneuver.spacecraftId"),
    epochS: num(o.epochS, "maneuver.epochS"),
    mode: o.mode,
    frame: o.frame,
    referenceBodyId: optStr(o.referenceBodyId, "maneuver.referenceBodyId"),
    progradeMPerS: optNum(o.progradeMPerS, "maneuver.progradeMPerS"),
    normalMPerS: optNum(o.normalMPerS, "maneuver.normalMPerS"),
    radialMPerS: optNum(o.radialMPerS, "maneuver.radialMPerS"),
    deltaVMPerS: o.deltaVMPerS === null || o.deltaVMPerS === undefined ? null : vec3(o.deltaVMPerS, "maneuver.deltaVMPerS"),
    deltaVMagnitudeMPerS: num(o.deltaVMagnitudeMPerS, "maneuver.deltaVMagnitudeMPerS"),
    label: str(o.label, "maneuver.label"),
    centered: bool(o.centered, "maneuver.centered"),
    separateAfter: bool(o.separateAfter, "maneuver.separateAfter"),
    missionId: optStr(o.missionId, "maneuver.missionId"),
    role: optStr(o.role, "maneuver.role"),
    status,
    startS: num(o.startS, "maneuver.startS"),
    endS: num(o.endS, "maneuver.endS"),
    plannedPropellantKg: num(o.plannedPropellantKg, "maneuver.plannedPropellantKg"),
    feasible: bool(o.feasible, "maneuver.feasible"),
    startedAtS: optNum(o.startedAtS, "maneuver.startedAtS"),
    endedAtS: optNum(o.endedAtS, "maneuver.endedAtS"),
    deliveredDeltaVMPerS: optNum(o.deliveredDeltaVMPerS, "maneuver.deliveredDeltaVMPerS"),
    propellantUsedKg: optNum(o.propellantUsedKg, "maneuver.propellantUsedKg"),
    failure: optStr(o.failure, "maneuver.failure"),
  };
}

/** Copies the named numeric fields of a plan block; a missing or non-finite one is a malformed plan. */
function nums<K extends string>(v: unknown, what: string, keys: readonly K[]): Record<K, number> {
  const o = obj(v, what);
  const out = {} as Record<K, number>;
  for (const k of keys) out[k] = num(o[k], `${what}.${k}`);
  return out;
}

/** What a direct transfer and one past a third body have in common. */
function parseJourney(o: Record<string, unknown>, what: string) {
  return {
    ...nums(o, what, ["departureS", "arrivalS", "flightTimeS", "c3M2PerS2", "departureExcessSpeedMPerS", "arrivalExcessSpeedMPerS",
      "departureDeltaVMPerS", "insertionDeltaVMPerS", "totalDeltaVMPerS"] as const),
    departureAsymptote: nums(o.departureAsymptote, `${what}.departureAsymptote`, ["longitudeDeg", "latitudeDeg"] as const),
    parkingPlane: nums(o.parkingPlane, `${what}.parkingPlane`, ["inclinationDeg", "raanDeg"] as const),
  };
}

export function parseOpportunity(v: unknown, what = "opportunity"): TransferOpportunityDto {
  const o = obj(v, what);
  return { ...parseJourney(o, what), transferAngleDeg: num(o.transferAngleDeg, `${what}.transferAngleDeg`), arcType: o.arcType === "I" || o.arcType === "II" ? o.arcType : bad(`${what}.arcType`) };
}

const FLYBY = ["altitudeM", "periapsisRadiusM", "turnAngleDeg", "excessSpeedMPerS", "velocityChangeMPerS"] as const;

function points(v: unknown, what: string): [number, number, number][] {
  return Array.isArray(v) && v.length > 1 ? tuples(v, what, v.length) : bad(what);
}

function arcs(v: unknown, what: string, count: number): Vec3Tuple[][] {
  const { pathM } = obj(v, what);
  return Array.isArray(pathM) && pathM.length === count ? pathM.map((leg, i) => points(leg, `${what}.pathM[${i}]`)) : bad(`${what}.pathM`);
}

function parseFlybyRoute(v: unknown, what: string): FlybyRouteDto {
  const o = obj(v, what);
  return {
    ...parseJourney(o, what), viaBodyId: str(o.viaBodyId, `${what}.viaBodyId`), flybyS: num(o.flybyS, `${what}.flybyS`), savesMPerS: optNum(o.savesMPerS, `${what}.savesMPerS`),
    flyby: nums(o.flyby, `${what}.flyby`, [...FLYBY, "speedGainMPerS"] as const), pathM: arcs(o, what, 2) as [Vec3Tuple[], Vec3Tuple[]],
  };
}

function parseMissionPlan(v: unknown): MissionPlanDto {
  const o = obj(v, "mission.plan");
  const model = obj(o.model, "plan.model");
  const pc = obj(o.patchedConic, "plan.patchedConic");
  const dep = obj(o.departure, "plan.departure");
  const arr = obj(o.arrival, "plan.arrival");
  const totals = obj(o.totals, "plan.totals");
  let insertion: MissionInsertionDto | null = null;
  if (o.insertion !== null && o.insertion !== undefined) {
    const i = obj(o.insertion, "plan.insertion");
    insertion = { ...nums(i, "plan.insertion", ["epochS", "deltaVMPerS", "ignitionS", "cutoffS", "propellantKg"] as const), mode: str(i.mode, "plan.insertion.mode"), stagesDropped: parseDropped(i.stagesDropped, "plan.insertion.stagesDropped") };
  }
  let predictedOrbit: MissionPlanDto["predictedOrbit"] = null;
  if (o.predictedOrbit !== null && o.predictedOrbit !== undefined) {
    const p = obj(o.predictedOrbit, "plan.predictedOrbit");
    predictedOrbit = {
      bound: bool(p.bound, "plan.predictedOrbit.bound"),
      semiMajorAxisM: optNum(p.semiMajorAxisM, "plan.predictedOrbit.semiMajorAxisM"),
      eccentricity: optNum(p.eccentricity, "plan.predictedOrbit.eccentricity"),
      periodS: optNum(p.periodS, "plan.predictedOrbit.periodS"),
      ...nums(p, "plan.predictedOrbit", ["minAltitudeM", "maxAltitudeM"] as const),
    };
  }
  if (o.corrections !== undefined && !Array.isArray(o.corrections)) bad("plan.corrections");
  const rendezvous = o.kind === "rendezvous";
  const flown = {
    method: str(model.method, "plan.model.method"),
    reducedModelForBracketing: bool(model.reducedModelForBracketing, "plan.model.reducedModelForBracketing"),
    burnModel: str(model.burnModel, "plan.model.burnModel"),
    ...nums(model, "plan.model", ["bodiesInFinalFlight", "trialFlights", "planningWallTimeS"] as const),
  };
  const common = {
    originBodyId: str(o.originBodyId, "plan.originBodyId"),
    destinationBodyId: str(o.destinationBodyId, "plan.destinationBodyId"),
    corrections: ((o.corrections as unknown[] | undefined) ?? []).map((c) => nums(c, "plan.corrections[]", ["epochS", "deltaVMPerS", "missDistanceM", "propellantKg"] as const)),
    designedAtS: num(o.designedAtS, "plan.designedAtS"),
    parkingOrbit: nums(o.parkingOrbit, "plan.parkingOrbit", ["radiusM", "eccentricity", "periodS", "speedMPerS", "planeMismatchDeg"] as const),
    patchedConic: {
      note: str(pc.note, "plan.patchedConic.note"),
      ...nums(pc, "plan.patchedConic", ["departureDeltaVMPerS", "transferTimeS", "hohmannTransferTimeS"] as const),
      hohmannDepartureDeltaVMPerS: optNum(pc.hohmannDepartureDeltaVMPerS, "plan.patchedConic.hohmannDepartureDeltaVMPerS"),
      insertionDeltaVMPerS: optNum(pc.insertionDeltaVMPerS, "plan.patchedConic.insertionDeltaVMPerS"),
    },
    departure: {
      ...nums(dep, "plan.departure", ["epochS", "ignitionS", "cutoffS", "deltaVMPerS", "propellantKg"] as const), mode: str(dep.mode, "plan.departure.mode"),
      stagesDropped: parseDropped(dep.stagesDropped, "plan.departure.stagesDropped"),
      c3M2PerS2: optNum(dep.c3M2PerS2, "plan.departure.c3M2PerS2"),
      sphereOfInfluenceM: optNum(dep.sphereOfInfluenceM, "plan.departure.sphereOfInfluenceM"),
    },
    predictedOrbit,
    totals: {
      ...nums(totals, "plan.totals", ["deltaVMPerS", "propellantRequiredKg", "propellantAvailableKg", "deltaVAvailableMPerS"] as const),
      feasible: bool(totals.feasible, "plan.totals.feasible"),
    },
    trajectoryEndS: num(o.trajectoryEndS, "plan.trajectoryEndS"),
  };
  if (rendezvous) {
    const r = obj(o.rendezvous, "plan.rendezvous");
    if (insertion === null) return bad("plan.insertion");
    if (r.side !== "ahead" && r.side !== "behind") return bad("plan.rendezvous.side");
    return {
      ...common, kind: "rendezvous", model: { ...flown, aimPointMissM: num(model.aimPointMissM, "plan.model.aimPointMissM") }, arrival: nums(arr, "plan.arrival", ["epochS", "transferTimeS"] as const), insertion,
      rendezvous: {
        side: r.side,
        ...nums(r, "plan.rendezvous", ["distanceM", "closestApproachM", "holdMinM", "holdMaxM", "lowestAltitudeM", "revolutions", "waitS"] as const),
      },
    };
  }
  return {
    ...common,
    kind: o.kind === "interplanetary" || o.kind === "return" || o.kind === "assist" ? o.kind : "satellite",
    flyby: o.kind !== "assist" ? null : {
      bodyId: str(obj(o.flyby, "plan.flyby").bodyId, "plan.flyby.bodyId"), ...nums(o.flyby, "plan.flyby", [...FLYBY, "epochS", "speedMPerS", "sphereOfInfluenceM"] as const),
    },
    route: o.route === null || o.route === undefined ? null : {
      viaBodyId: str(obj(o.route, "plan.route").viaBodyId, "plan.route.viaBodyId"), ...nums(o.route, "plan.route", ["departureS", "flybyS", "arrivalS", "flightTimeS"] as const),
    },
    model: { ...flown, periapsisResidualM: num(model.periapsisResidualM, "plan.model.periapsisResidualM") },
    primaryBodyId: optStr(o.primaryBodyId, "plan.primaryBodyId"),
    window: o.window === null || o.window === undefined ? null : parseOpportunity(o.window, "plan.window"),
    arrival: {
      ...nums(arr, "plan.arrival", ["epochS", "transferTimeS", "periapsisRadiusM", "periapsisAltitudeM", "periapsisSpeedMPerS",
        "inclinationToDestinationOrbitDeg", "hyperbolicExcessSpeedMPerS"] as const),
      sphereOfInfluenceM: optNum(arr.sphereOfInfluenceM, "plan.arrival.sphereOfInfluenceM"),
      direction: str(arr.direction, "plan.arrival.direction"),
    },
    insertion,
  };
}

function parseObjective(v: unknown): MissionObjectiveDto {
  const o = obj(v, "mission.objective");
  const toleranceM = num(o.toleranceM, "mission.objective.toleranceM");
  if (o.type === "rendezvous") return { type: "rendezvous", distanceM: num(o.distanceM, "mission.objective.distanceM"), toleranceM };
  if (o.type !== "orbit" && o.type !== "flyby") return bad("mission.objective.type");
  return {
    type: o.type,
    periapsisAltitudeM: num(o.periapsisAltitudeM, "mission.objective.periapsisAltitudeM"),
    apoapsisAltitudeM: optNum(o.apoapsisAltitudeM, "mission.objective.apoapsisAltitudeM"),
    direction: o.direction === "retrograde" ? "retrograde" : "prograde",
    toleranceM,
  };
}

const MISSION_STATUSES = ["draft", "planned", "in_progress", "completed", "failed", "unsupported"] as const;

export function parseMission(v: unknown): MissionDto {
  const o = obj(v, "mission");
  const status = MISSION_STATUSES.find((s) => s === o.status);
  if (!status) bad("mission.status");
  if (!Array.isArray(o.checks)) bad("mission.checks");
  if (!Array.isArray(o.agreement)) bad("mission.agreement");
  const checks: MissionCheckDto[] = (o.checks as unknown[]).map((c, i) => {
    const k = obj(c, `mission.checks[${i}]`);
    return {
      id: str(k.id, "check.id"), label: str(k.label, "check.label"), ok: bool(k.ok, "check.ok"), actual: optNum(k.actual, "check.actual"),
      target: typeof k.target === "string" ? k.target : optNum(k.target, "check.target"), tolerance: optNum(k.tolerance, "check.tolerance"),
      unit: str(k.unit, "check.unit"),
    };
  });
  const agreement: MissionAgreementDto[] = (o.agreement as unknown[]).map((a, i) => {
    const k = obj(a, `mission.agreement[${i}]`);
    return {
      maneuverId: str(k.maneuverId, "agreement.maneuverId"), role: optStr(k.role, "agreement.role"), ok: bool(k.ok, "agreement.ok"),
      ...nums(k, "agreement", ["positionDifferenceM", "velocityDifferenceMPerS", "positionToleranceM", "velocityToleranceMPerS"] as const),
    };
  });
  let outcome: MissionDto["outcome"] = null;
  if (o.outcome !== null && o.outcome !== undefined) {
    outcome = {};
    for (const [k, val] of Object.entries(obj(o.outcome, "mission.outcome"))) {
      if (val === null || typeof val === "boolean") outcome[k] = val;
      else outcome[k] = num(val, `mission.outcome.${k}`);
    }
  }
  return {
    id: str(o.id, "mission.id"),
    name: str(o.name, "mission.name"),
    spacecraftId: str(o.spacecraftId, "mission.spacecraftId"),
    originBodyId: optStr(o.originBodyId, "mission.originBodyId"),
    destinationBodyId: str(o.destinationBodyId, "mission.destinationBodyId"),
    objective: parseObjective(o.objective),
    status,
    phase: str(o.phase, "mission.phase"),
    reasons: strArray(o.reasons, "mission.reasons"),
    committed: bool(o.committed, "mission.committed"),
    planRevision: num(o.planRevision, "mission.planRevision"),
    planStale: bool(o.planStale, "mission.planStale"),
    plan: o.plan === null || o.plan === undefined ? null : parseMissionPlan(o.plan),
    maneuverIds: strArray(o.maneuverIds, "mission.maneuverIds"),
    checks,
    agreement,
    outcome,
    createdAtS: num(o.createdAtS, "mission.createdAtS"),
    updatedAtS: num(o.updatedAtS, "mission.updatedAtS"),
  };
}

function parseSpaceflight(v: unknown): SpaceflightDto {
  const o = obj(v, "state.spaceflight");
  if (!Array.isArray(o.maneuvers)) bad("spaceflight.maneuvers");
  if (!Array.isArray(o.missions)) bad("spaceflight.missions");
  return {
    maneuvers: (o.maneuvers as unknown[]).map(parseManeuver), missions: (o.missions as unknown[]).map(parseMission),
    forces: o.forces === null || o.forces === undefined ? null : parseSpacecraftForces(o.forces),
  };
}

function parseHalt(v: unknown): HaltDto {
  const o = obj(v, "state.halt");
  return {
    eventId: str(o.eventId, "halt.eventId"),
    reason: "collision",
    bodyIds: strArray(o.bodyIds, "halt.bodyIds"),
    simulationTimeS: num(o.simulationTimeS, "halt.simulationTimeS"),
    relativeSpeedMPerS: num(o.relativeSpeedMPerS, "halt.relativeSpeedMPerS"),
    refined: bool(o.refined, "halt.refined"),
    message: str(o.message, "halt.message"),
  };
}

function tuples(v: unknown, what: string, length: number): [number, number, number][] {
  if (!Array.isArray(v) || v.length !== length) bad(what);
  return (v as unknown[]).map((p, i) => {
    if (!Array.isArray(p) || p.length !== 3) bad(`${what}[${i}]`);
    return [num(p[0], `${what}[${i}][0]`), num(p[1], `${what}[${i}][1]`), num(p[2], `${what}[${i}][2]`)];
  });
}

export function parseMissionTrajectory(v: unknown): MissionTrajectoryDto {
  const o = obj(v, "trajectory");
  if (!Array.isArray(o.timesS)) bad("trajectory.timesS");
  const timesS = (o.timesS as unknown[]).map((t, i) => num(t, `trajectory.timesS[${i}]`));
  return {
    missionId: str(o.missionId, "trajectory.missionId"),
    planRevision: num(o.planRevision, "trajectory.planRevision"),
    timesS,
    spacecraftM: tuples(o.spacecraftM, "trajectory.spacecraftM", timesS.length),
    originM: tuples(o.originM, "trajectory.originM", timesS.length),
    destinationM: tuples(o.destinationM, "trajectory.destinationM", timesS.length),
    primaryM: o.primaryM === null || o.primaryM === undefined ? null : tuples(o.primaryM, "trajectory.primaryM", timesS.length),
    viaM: o.viaM === null || o.viaM === undefined ? null : tuples(o.viaM, "trajectory.viaM", timesS.length),
  };
}

export function parseOrbitPreview(v: unknown): OrbitPreviewDto {
  const o = obj(v, "orbit preview");
  const p = o.performance === null || o.performance === undefined ? null : obj(o.performance, "preview.performance");
  return {
    orbit: parseOrbit(o.orbit, "preview.orbit"), warnings: strArray(o.warnings, "preview.warnings"),
    relativePositionM: vec3(o.relativePositionM, "preview.relativePositionM"), relativeVelocityMPerS: vec3(o.relativeVelocityMPerS, "preview.relativeVelocityMPerS"),
    performance: p && {
      ...nums(p, "performance", ["deltaVMPerS", "massFlowKgPerS", "accelerationMPerS2", "thrustToWeight"] as const),
      burnTimeS: numOrNull(p.burnTimeS, "performance.burnTimeS"), propellantForRequiredKg: numOrNull(p.propellantForRequiredKg, "performance.propellantForRequiredKg"),
      stageDeltaVMPerS: list(p.stageDeltaVMPerS, "performance.stageDeltaVMPerS").map((x) => num(x, "performance.stageDeltaVMPerS[]")),
    },
  };
}

function parseVehicleFigure(v: unknown, what: string): VehicleFigureDto {
  const o = obj(v, what);
  if (!Array.isArray(o.sources)) bad(`${what}.sources`);
  return {
    ...nums(o, what, ["value", "sourceNumber"] as const), sourceUnit: str(o.sourceUnit, `${what}.sourceUnit`), basis: str(o.basis, `${what}.basis`),
    sources: (o.sources as unknown[]).map((s) => {
      const q = obj(s, `${what}.source`);
      return { citation: str(q.citation, "source.citation"), url: str(q.url, "source.url"), retrieved: str(q.retrieved, "source.retrieved") };
    }),
    ...(typeof o.note === "string" ? { note: o.note } : {}),
  };
}

export function parseVehicles(v: unknown): VehiclesDto {
  const o = obj(v, "vehicles");
  if (!Array.isArray(o.entries)) bad("vehicles.entries");
  return {
    notes: str(o.notes, "vehicles.notes"),
    entries: (o.entries as unknown[]).map((e) => {
      const q = obj(e, "vehicle");
      const p = obj(q.properties, "vehicle.properties");
      if (q.kind !== "spacecraft" && q.kind !== "upper-stage") bad("vehicle.kind");
      return {
        id: str(q.id, "vehicle.id"), name: str(q.name, "vehicle.name"), kind: q.kind, summary: str(q.summary, "vehicle.summary"),
        properties: {
          dryMassKg: parseVehicleFigure(p.dryMassKg, "vehicle.dryMassKg"), propellantKg: parseVehicleFigure(p.propellantKg, "vehicle.propellantKg"),
          thrustN: parseVehicleFigure(p.thrustN, "vehicle.thrustN"), ispS: parseVehicleFigure(p.ispS, "vehicle.ispS"),
        },
      };
    }),
  };
}

export function parseManeuverPreview(v: unknown): ManeuverPreviewDto {
  const o = obj(v, "maneuver preview");
  return {
    ...nums(o, "preview", ["epochS", "deltaVMagnitudeMPerS", "propellantKg", "burnDurationS"] as const),
    basis: str(o.basis, "preview.basis"),
    feasible: bool(o.feasible, "preview.feasible"),
    before: parseOrbit(o.before, "preview.before"),
    after: parseOrbit(o.after, "preview.after"),
  };
}

/** A list of finite numbers in strictly increasing order (the axes of a survey). */
function axis(v: unknown, what: string): number[] {
  if (!Array.isArray(v) || v.length < 2) bad(what);
  const out = (v as unknown[]).map((x, i) => num(x, `${what}[${i}]`));
  if (out.some((x, i) => i > 0 && !(x > out[i - 1]!))) bad(`${what} (not increasing)`);
  return out;
}

function surveyTable(v: unknown, what: string, rows: number, columns: number): SurveyTable {
  if (!Array.isArray(v) || v.length !== rows) bad(what);
  return (v as unknown[]).map((row, j) => {
    if (!Array.isArray(row) || row.length !== columns) bad(`${what}[${j}]`);
    return (row as unknown[]).map((x, k) => optNum(x, `${what}[${j}][${k}]`));
  });
}

export function parseTransferWindows(v: unknown): TransferWindowsDto {
  const o = obj(v, "transfer windows");
  const capture = (["circular", "elliptical", "none"] as const).find((c) => c === o.capture);
  if (!capture) bad("windows.capture");
  if (!Array.isArray(o.opportunities)) bad("windows.opportunities");
  const model = obj(o.model, "windows.model");
  const departuresS = axis(o.departuresS, "windows.departuresS");
  const flightTimesS = axis(o.flightTimesS, "windows.flightTimesS");
  const table = (key: string) => surveyTable(o[key], `windows.${key}`, flightTimesS.length, departuresS.length);
  return {
    originBodyId: str(o.originBodyId, "windows.originBodyId"),
    destinationBodyId: str(o.destinationBodyId, "windows.destinationBodyId"),
    primaryBodyId: str(o.primaryBodyId, "windows.primaryBodyId"),
    ...nums(o, "windows", ["analysedAtS", "parkingRadiusM", "periapsisRadiusM", "hohmannFlightTimeS"] as const),
    capture,
    apoapsisRadiusM: optNum(o.apoapsisRadiusM, "windows.apoapsisRadiusM"),
    synodicPeriodS: optNum(o.synodicPeriodS, "windows.synodicPeriodS"),
    departuresS, flightTimesS,
    c3M2PerS2: table("c3M2PerS2"),
    arrivalExcessSpeedMPerS: table("arrivalExcessSpeedMPerS"),
    departureDeltaVMPerS: table("departureDeltaVMPerS"),
    insertionDeltaVMPerS: table("insertionDeltaVMPerS"),
    totalDeltaVMPerS: table("totalDeltaVMPerS"),
    parkingInclinationDeg: table("parkingInclinationDeg"),
    parkingRaanDeg: table("parkingRaanDeg"),
    opportunities: (o.opportunities as unknown[]).map((p, i) => parseOpportunity(p, `windows.opportunities[${i}]`)),
    model: { method: str(model.method, "windows.model.method"), ...nums(model, "windows.model", ["bodiesInModel", "computeWallTimeS"] as const) },
  };
}

export function parseFlybyRoutes(v: unknown): FlybyRoutesDto {
  const o = obj(v, "flyby routes");
  const capture = (["circular", "elliptical", "none"] as const).find((c) => c === o.capture);
  if (!capture) bad("routes.capture");
  const model = obj(o.model, "routes.model");
  return {
    originBodyId: str(o.originBodyId, "routes.originBodyId"),
    destinationBodyId: str(o.destinationBodyId, "routes.destinationBodyId"),
    primaryBodyId: str(o.primaryBodyId, "routes.primaryBodyId"),
    ...nums(o, "routes", ["analysedAtS", "firstDepartureS", "lastDepartureS", "parkingRadiusM", "periapsisRadiusM"] as const),
    capture,
    apoapsisRadiusM: optNum(o.apoapsisRadiusM, "routes.apoapsisRadiusM"),
    direct: o.direct === null || o.direct === undefined ? null : { ...parseOpportunity(o.direct, "routes.direct"), pathM: arcs(o.direct, "routes.direct", 1) as [Vec3Tuple[]] },
    routes: list(o.routes, "routes.routes").map((r, i) => parseFlybyRoute(r, `routes.routes[${i}]`)),
    searchedBodyIds: strArray(o.searchedBodyIds, "routes.searchedBodyIds"),
    tooFarBodyIds: strArray(o.tooFarBodyIds, "routes.tooFarBodyIds"),
    orbitsM: Object.fromEntries(Object.entries(obj(o.orbitsM, "routes.orbitsM")).map(([id, p]) => [id, points(p, `routes.orbitsM.${id}`)])),
    model: { method: str(model.method, "routes.model.method"), ...nums(model, "routes.model", ["bodiesInModel", "computeWallTimeS"] as const) },
  };
}

export function parseOrbitChange(v: unknown): OrbitChangeDto {
  const o = obj(v, "orbit change");
  if (o.mode !== "impulsive" && o.mode !== "finite") bad("orbitChange.mode");
  if (!Array.isArray(o.burns)) bad("orbitChange.burns");
  return {
    referenceBodyId: str(o.referenceBodyId, "orbitChange.referenceBodyId"),
    mode: o.mode,
    before: parseOrbit(o.before, "orbitChange.before"),
    after: parseOrbit(o.after, "orbitChange.after"),
    burns: (o.burns as unknown[]).map((b, i) => {
      const k = obj(b, `orbitChange.burns[${i}]`);
      return {
        ...nums(k, `orbitChange.burns[${i}]`, ["epochS", "startS", "endS", "progradeMPerS", "normalMPerS", "radialMPerS", "deltaVMPerS", "propellantKg"] as const),
        feasible: bool(k.feasible, `orbitChange.burns[${i}].feasible`), label: str(k.label, `orbitChange.burns[${i}].label`),
        after: parseOrbit(k.after, `orbitChange.burns[${i}].after`),
      };
    }),
    ...nums(o, "orbitChange", ["totalDeltaVMPerS", "propellantKg", "availableDeltaVMPerS", "durationS"] as const),
    feasible: bool(o.feasible, "orbitChange.feasible"),
    scheduled: bool(o.scheduled, "orbitChange.scheduled"),
    maneuverIds: strArray(o.maneuverIds, "orbitChange.maneuverIds"),
  };
}

export function parseMissionCorrection(v: unknown): MissionCorrectionDto {
  const o = obj(v, "correction");
  return {
    needed: bool(o.needed, "correction.needed"),
    ...nums(o, "correction", ["deltaVMPerS", "propellantKg", "epochS", "missDistanceM", "toArrivalS"] as const),
    scheduled: bool(o.scheduled, "correction.scheduled"),
    message: str(o.message, "correction.message"),
    mission: parseMission(o.mission),
  };
}

/** POST .../spacecraft answers `{ body, warnings }`. */
export function parseSpacecraftCreated(v: unknown): { body: BodyDto; warnings: string[] } {
  const o = obj(v, "spacecraft created");
  return { body: parseBodyDto(o.body), warnings: strArray(o.warnings, "created.warnings") };
}

function parseManeuverEvent(o: Record<string, unknown>): ManeuverEventDto {
  if (o.phase !== "impulse" && o.phase !== "ignition" && o.phase !== "cutoff") bad("event.phase");
  return {
    id: str(o.id, "event.id"),
    type: "maneuver",
    simulationTimeS: num(o.simulationTimeS, "event.simulationTimeS"),
    bodyIds: strArray(o.bodyIds, "event.bodyIds"),
    maneuverId: str(o.maneuverId, "event.maneuverId"),
    phase: o.phase,
    mode: o.mode === "finite" ? "finite" : "impulsive",
    referenceBodyId: optStr(o.referenceBodyId, "event.referenceBodyId"),
    commandedDeltaVMPerS: num(o.commandedDeltaVMPerS, "event.commandedDeltaVMPerS"),
    deliveredDeltaVMPerS: num(o.deliveredDeltaVMPerS, "event.deliveredDeltaVMPerS"),
    propellantUsedKg: num(o.propellantUsedKg, "event.propellantUsedKg"),
    missionId: optStr(o.missionId, "event.missionId"),
    label: typeof o.label === "string" ? o.label : "",
  };
}

function parseSeparationEvent(o: Record<string, unknown>): SeparationEventDto {
  return {
    id: str(o.id, "event.id"),
    type: "separation",
    bodyIds: strArray(o.bodyIds, "event.bodyIds"),
    stageName: str(o.stageName, "event.stageName"),
    ...nums(o, "event", ["simulationTimeS", "stageMassKg", "propellantLeftKg"] as const),
    reason: o.reason === "empty" || o.reason === "asked" ? o.reason : bad("event.reason"),
    maneuverId: optStr(o.maneuverId, "event.maneuverId"),
  };
}

function parseContactEvent(o: Record<string, unknown>): ContactEventDto {
  return {
    id: str(o.id, "event.id"),
    type: "contact",
    simulationTimeS: num(o.simulationTimeS, "event.simulationTimeS"),
    estimatedContactTimeS: optNum(o.estimatedContactTimeS, "event.estimatedContactTimeS"),
    bodyIds: strArray(o.bodyIds, "event.bodyIds"),
    relativeSpeedMPerS: num(o.relativeSpeedMPerS, "event.relativeSpeedMPerS"),
    refined: o.refined === true,
    involvesSpacecraft: o.involvesSpacecraft === true,
  };
}

function strArray(v: unknown, what: string): string[] {
  if (!Array.isArray(v)) bad(what);
  return (v as unknown[]).map((x) => str(x, `${what}[]`));
}

function parseCollisionEvent(o: Record<string, unknown>): CollisionEventDto {
  const fidelity = obj(o.fidelitySummary, "event.fidelitySummary");
  return {
    id: str(o.id, "event.id"),
    type: "collision",
    schemaVersion: num(o.schemaVersion, "event.schemaVersion"),
    outcome: str(o.outcome, "event.outcome"),
    simulationTimeS: num(o.simulationTimeS, "event.simulationTimeS"),
    estimatedContactTimeS:
      o.estimatedContactTimeS === null || o.estimatedContactTimeS === undefined
        ? null
        : num(o.estimatedContactTimeS, "event.estimatedContactTimeS"),
    bodyIds: strArray(o.bodyIds, "event.bodyIds"),
    survivingBodyIds: strArray(o.survivingBodyIds, "event.survivingBodyIds"),
    createdBodyIds: strArray(o.createdBodyIds, "event.createdBodyIds"),
    removedBodyIds: strArray(o.removedBodyIds, "event.removedBodyIds"),
    parentEventId: o.parentEventId === null || o.parentEventId === undefined ? null : str(o.parentEventId, "event.parentEventId"),
    rootEventId: str(o.rootEventId, "event.rootEventId"),
    generation: num(o.generation, "event.generation"),
    modelId: str(o.modelId, "event.modelId"),
    modelVersion: str(o.modelVersion, "event.modelVersion"),
    impactSpeedMPerS: num(o.impactSpeedMPerS, "event.impactSpeedMPerS"),
    impactAngleDeg: num(o.impactAngleDeg, "event.impactAngleDeg"),
    specificImpactEnergyJPerKg: num(o.specificImpactEnergyJPerKg, "event.specificImpactEnergyJPerKg"),
    largestRemnantMassKg: num(o.largestRemnantMassKg, "event.largestRemnantMassKg"),
    debrisMassKg: num(o.debrisMassKg, "event.debrisMassKg"),
    massResidualRel: num(o.massResidualRel, "event.massResidualRel"),
    momentumResidualRel: num(o.momentumResidualRel, "event.momentumResidualRel"),
    warnings: strArray(o.warnings, "event.warnings"),
    fidelitySummary: Object.fromEntries(Object.entries(fidelity).map(([k, val]) => [k, str(val, `event.fidelitySummary.${k}`)])),
    hasVisual: o.hasVisual === true,
  };
}

export function parseEventDto(v: unknown): SimulationEventDto {
  const o = obj(v, "event");
  if (o.type === "collision") return parseCollisionEvent(o);
  if (o.type === "maneuver") return parseManeuverEvent(o);
  if (o.type === "contact") return parseContactEvent(o);
  if (o.type === "separation") return parseSeparationEvent(o);
  if (o.type !== "merger") bad(`event.type (${String(o.type)})`);
  if (!Array.isArray(o.bodyIds)) bad("event.bodyIds");
  return {
    id: str(o.id, "event.id"),
    type: "merger",
    simulationTimeS: num(o.simulationTimeS, "event.simulationTimeS"),
    estimatedContactTimeS:
      o.estimatedContactTimeS === null || o.estimatedContactTimeS === undefined
        ? null
        : num(o.estimatedContactTimeS, "event.estimatedContactTimeS"),
    bodyIds: (o.bodyIds as unknown[]).map((b) => str(b, "event.bodyIds[]")),
    resultBodyId: str(o.resultBodyId, "event.resultBodyId"),
    resultMassKg: num(o.resultMassKg, "event.resultMassKg"),
    relativeSpeedMPerS: num(o.relativeSpeedMPerS, "event.relativeSpeedMPerS"),
    kineticEnergyLostJ: num(o.kineticEnergyLostJ, "event.kineticEnergyLostJ"),
    spinAddedKgM2PerS: vec3(o.spinAddedKgM2PerS, "event.spinAddedKgM2PerS"),
  };
}

export function parseEventList(v: unknown): EventListDto {
  const o = obj(v, "events");
  if (!Array.isArray(o.events)) bad("events.events");
  return { events: (o.events as unknown[]).map(parseEventDto) };
}

function parseEscaped(v: unknown): EscapedLedgerDto {
  const o = obj(v, "diagnostics.escaped");
  const vec = (x: unknown, what: string): Vec3 => {
    const r = vec3OrNull(x, what);
    if (r === null) bad(what);
    return r;
  };
  return {
    massKg: num(o.massKg, "diagnostics.escaped.massKg"),
    momentumKgMPerS: vec(o.momentumKgMPerS, "diagnostics.escaped.momentumKgMPerS"),
    angularMomentumAboutOriginKgM2PerS: vec(o.angularMomentumAboutOriginKgM2PerS, "diagnostics.escaped.angularMomentumAboutOriginKgM2PerS"),
    bodyCount: num(o.bodyCount, "diagnostics.escaped.bodyCount"),
  };
}

function strOrNullStrict(v: unknown, what: string): string | null {
  return v === null ? null : str(v, what);
}

function parseCollisionSummary(v: unknown): CollisionSummaryDto {
  const o = obj(v, "collision");
  return {
    eventId: str(o.eventId, "collision.eventId"), legacyEventId: strOrNullStrict(o.legacyEventId, "collision.legacyEventId"),
    parentEventId: strOrNullStrict(o.parentEventId, "collision.parentEventId"), rootEventId: str(o.rootEventId, "collision.rootEventId"),
    generation: num(o.generation, "collision.generation"), outcome: strOrNullStrict(o.outcome, "collision.outcome"),
    modelId: strOrNullStrict(o.modelId, "collision.modelId"), modelVersion: strOrNullStrict(o.modelVersion, "collision.modelVersion"),
    timeS: num(o.timeS, "collision.timeS"), bodyIds: strArray(o.bodyIds, "collision.bodyIds"), warnings: strArray(o.warnings, "collision.warnings"),
    hasResult: bool(o.hasResult, "collision.hasResult"), detailDropped: bool(o.detailDropped, "collision.detailDropped"),
    inputDigest: str(o.inputDigest, "collision.inputDigest"), resultDigest: str(o.resultDigest, "collision.resultDigest"),
  };
}

export function parseCollisionList(v: unknown): CollisionListDto {
  const o = obj(v, "collisions");
  if (!Array.isArray(o.records)) bad("collisions.records");
  return {
    total: num(o.total, "collisions.total"), offset: num(o.offset, "collisions.offset"), limit: num(o.limit, "collisions.limit"),
    maxRecords: num(o.maxRecords, "collisions.maxRecords"), records: (o.records as unknown[]).map(parseCollisionSummary),
  };
}

function parseCollisionRecord(v: unknown): CollisionRecordDto {
  const o = obj(v, "record");
  const input = obj(o.input, "record.input");
  const impact = obj(input.impact, "record.input.impact");
  const target = obj(impact.target, "record.input.impact.target");
  const projectile = obj(impact.projectile, "record.input.impact.projectile");
  const profileId = (b: Record<string, unknown>, what: string): string | null =>
    b.materialProfile === null || b.materialProfile === undefined ? null : str(obj(b.materialProfile, what).id, `${what}.id`);
  const fid = obj(o.fidelity, "record.fidelity");
  const fidelity: Record<string, string> = {};
  for (const [k, label] of Object.entries(fid)) fidelity[k] = str(label, `record.fidelity.${k}`);
  let outcome: CollisionRecordDto["outcome"] = null;
  if (o.outcomeSpec !== null && o.outcomeSpec !== undefined) {
    const s = obj(o.outcomeSpec, "record.outcomeSpec");
    const params = obj(s.parameters, "record.outcomeSpec.parameters");
    outcome = {
      outcome: str(s.outcome, "record.outcomeSpec.outcome"), modelId: str(s.modelId, "record.outcomeSpec.modelId"),
      modelVersion: str(s.modelVersion, "record.outcomeSpec.modelVersion"), regimeReasons: strArray(s.regimeReasons, "record.outcomeSpec.regimeReasons"),
      parameters: Object.entries(params).map(([name, p]) => {
        const po = obj(p, `record.outcomeSpec.parameters.${name}`);
        return { name, value: num(po.value, `${name}.value`), unit: str(po.unit, `${name}.unit`), source: str(po.source, `${name}.source`) };
      }),
      debrisMassKg: num(s.debrisMassKg, "record.outcomeSpec.debrisMassKg"),
    };
  }
  let result: CollisionRecordDto["result"] = null;
  if (o.result !== null && o.result !== undefined) {
    const r = obj(o.result, "record.result");
    const c = obj(r.conservation, "record.result.conservation");
    const e = obj(c.energy, "record.result.conservation.energy");
    const ids = (posts: unknown, what: string): string[] => {
      if (!Array.isArray(posts)) bad(what);
      return (posts as unknown[]).map((p) => str(obj(p, `${what}[]`).id, `${what}[].id`));
    };
    const ledger = obj(r.massLedger, "record.result.massLedger");
    const massLedger: Record<string, number> = {};
    for (const [k, x] of Object.entries(ledger)) massLedger[k] = num(x, `record.result.massLedger.${k}`);
    result = {
      removedBodyIds: strArray(r.removedBodyIds, "record.result.removedBodyIds"), survivingBodyIds: ids(r.transformed, "record.result.transformed"),
      createdBodyIds: ids(r.created, "record.result.created"), parcelIds: ids(r.debrisParcels, "record.result.debrisParcels"), massLedger,
      conservation: {
        massResidualRel: num(c.massResidualRel, "conservation.massResidualRel"), momentumResidualRel: num(c.momentumResidualRel, "conservation.momentumResidualRel"),
        angularMomentumResidualRel: numOrNull(c.angularMomentumResidualRel, "conservation.angularMomentumResidualRel"),
        angularMomentumUnmodelled: strOrNullStrict(c.angularMomentumUnmodelled, "conservation.angularMomentumUnmodelled"),
        dissipatedJ: num(e.dissipatedJ, "conservation.energy.dissipatedJ"), dissipatedNonNegative: bool(e.dissipatedNonNegative, "conservation.energy.dissipatedNonNegative"),
        withinTolerance: bool(c.withinTolerance, "conservation.withinTolerance"),
      },
    };
  }
  return {
    eventId: str(o.eventId, "record.eventId"), legacyEventId: strOrNullStrict(o.legacyEventId, "record.legacyEventId"),
    parentEventId: strOrNullStrict(o.parentEventId, "record.parentEventId"), rootEventId: str(o.rootEventId, "record.rootEventId"),
    generation: num(o.generation, "record.generation"), selectionReasons: strArray(o.selectionReasons, "record.selectionReasons"),
    warnings: strArray(o.warnings, "record.warnings"), fidelity, inputDigest: str(o.inputDigest, "record.inputDigest"),
    resultDigest: str(o.resultDigest, "record.resultDigest"),
    impact: {
      detectionTimeS: num(impact.detectionTimeS, "impact.detectionTimeS"), targetId: str(target.id, "impact.target.id"),
      projectileId: str(projectile.id, "impact.projectile.id"), targetMassKg: num(target.massKg, "impact.target.massKg"),
      projectileMassKg: num(projectile.massKg, "impact.projectile.massKg"), impactSpeedMPerS: num(impact.impactSpeedMPerS, "impact.impactSpeedMPerS"),
      impactAngleDeg: num(impact.impactAngleDeg, "impact.impactAngleDeg"),
      specificImpactEnergyJPerKg: num(impact.specificImpactEnergyJPerKg, "impact.specificImpactEnergyJPerKg"),
      contactPointM: vec3(impact.contactPointM, "impact.contactPointM"), targetMaterialId: profileId(target, "impact.target.materialProfile"),
      projectileMaterialId: profileId(projectile, "impact.projectile.materialProfile"),
    },
    outcome, result,
  };
}

export function parseCollisionDetail(v: unknown): CollisionDetailDto {
  const o = obj(v, "collision detail");
  if (!Array.isArray(o.products)) bad("detail.products");
  return {
    record: parseCollisionRecord(o.record), childEventIds: strArray(o.childEventIds, "detail.childEventIds"),
    products: (o.products as unknown[]).map((p, i) => {
      const po = obj(p, `detail.products[${i}]`);
      const cls = po.fragmentClass;
      if (cls !== null && cls !== "bound_to_remnant" && cls !== "orbiting_system" && cls !== "escaping") bad(`detail.products[${i}].fragmentClass`);
      return {
        bodyId: str(po.bodyId, "product.bodyId"), representation: str(po.representation, "product.representation"),
        massKgAtEvent: num(po.massKgAtEvent, "product.massKgAtEvent"), exists: bool(po.exists, "product.exists"), fragmentClass: cls,
        massKgNow: numOrNull(po.massKgNow, "product.massKgNow"),
      };
    }),
    escapedLedger: o.escapedLedger === null || o.escapedLedger === undefined ? null : parseEscaped(o.escapedLedger),
    note: str(o.note, "detail.note"),
  };
}

const PHASE_NAMES = ["contact", "flash", "cratering", "ejecta", "separation", "cloud-expansion", "aftermath"] as const;

export function parseVisualEvent(v: unknown): VisualEventDto {
  const o = obj(v, "visual");
  const site = obj(o.impactSite, "visual.impactSite");
  if (!Array.isArray(o.phases)) bad("visual.phases");
  if (!Array.isArray(o.visualOnly)) bad("visual.visualOnly");
  if (!Array.isArray(o.ejectaSources)) bad("visual.ejectaSources");
  const phases = (o.phases as unknown[]).map((p, i) => {
    const po = obj(p, `visual.phases[${i}]`);
    const name = po.name;
    if (!PHASE_NAMES.includes(name as (typeof PHASE_NAMES)[number])) bad(`visual.phases[${i}].name`);
    if (po.basis !== "simulation-time" && po.basis !== "visual-wall-clock") bad(`visual.phases[${i}].basis`);
    const out: VisualPhaseDto = {
      name: name as VisualPhaseDto["name"], startS: num(po.startS, "phase.startS"),
      endS: po.endS === null || po.endS === undefined ? null : num(po.endS, "phase.endS"), basis: po.basis,
    };
    if (po.durationWallS !== undefined && po.durationWallS !== null) out.durationWallS = num(po.durationWallS, "phase.durationWallS");
    return out;
  });
  const appearance = obj(o.materialAppearance, "visual.materialAppearance");
  const materialAppearance: Record<string, string> = {};
  for (const [k, a] of Object.entries(appearance)) materialAppearance[k] = str(a, `visual.materialAppearance.${k}`);
  let cloud: VisualEventDto["cloud"] = null;
  if (o.cloud !== null && o.cloud !== undefined) {
    const c = obj(o.cloud, "visual.cloud");
    cloud = { initialRadiusM: num(c.initialRadiusM, "cloud.initialRadiusM"), expansionSpeedMPerS: num(c.expansionSpeedMPerS, "cloud.expansionSpeedMPerS"),
      materialAppearance: str(c.materialAppearance, "cloud.materialAppearance") };
  }
  return {
    eventId: str(o.eventId, "visual.eventId"), outcome: str(o.outcome, "visual.outcome"), timeS: num(o.timeS, "visual.timeS"),
    impactSite: { bodyId: str(site.bodyId, "site.bodyId"), centerLocal: vec3(site.centerLocal, "site.centerLocal"),
      centerWorldAtContactM: vec3(site.centerWorldAtContactM, "site.centerWorldAtContactM"), normalWorld: vec3(site.normalWorld, "site.normalWorld") },
    phases, ejectaSourceCount: (o.ejectaSources as unknown[]).length, fragmentBodyIds: strArray(o.fragmentBodyIds, "visual.fragmentBodyIds"),
    debrisParcelIds: strArray(o.debrisParcelIds, "visual.debrisParcelIds"), cloud,
    visualOnly: (o.visualOnly as unknown[]).map((e, i) => {
      const eo = obj(e, `visual.visualOnly[${i}]`);
      if (eo.kind !== "flash" && eo.kind !== "glow" && eo.kind !== "shock-indicator") bad(`visual.visualOnly[${i}].kind`);
      if ("massKg" in eo || "mass" in eo) bad(`visual.visualOnly[${i}] (a visual-only effect has no mass)`);
      return { kind: eo.kind, intensity: num(eo.intensity, "effect.intensity"), lifetimeWallS: num(eo.lifetimeWallS, "effect.lifetimeWallS") };
    }),
    materialAppearance, fidelityNotes: strArray(o.fidelityNotes, "visual.fidelityNotes"),
  };
}

export function parseReplayReport(v: unknown): ReplayReportDto {
  const o = obj(v, "replay");
  if (!Array.isArray(o.checks)) bad("replay.checks");
  return {
    eventId: str(o.eventId, "replay.eventId"), reproduced: bool(o.reproduced, "replay.reproduced"),
    checks: (o.checks as unknown[]).map((c, i) => {
      const co = obj(c, `replay.checks[${i}]`);
      if (co.ok !== null && typeof co.ok !== "boolean") bad(`replay.checks[${i}].ok`);
      return { name: str(co.name, "check.name"), ok: co.ok as boolean | null, detail: str(co.detail, "check.detail") };
    }),
    recordedResultDigest: str(o.recordedResultDigest, "replay.recordedResultDigest"), replayedResultDigest: str(o.replayedResultDigest, "replay.replayedResultDigest"),
    differingFields: strArray(o.differingFields, "replay.differingFields"), mutatesState: bool(o.mutatesState, "replay.mutatesState"),
  };
}

export function parseStepResponse(v: unknown): StepResponseDto {
  const o = obj(v, "step");
  const state = parseStateDto(v);
  if (!Array.isArray(o.events)) bad("step.events");
  let warnings: string[] | undefined;
  if (o.warnings !== undefined && o.warnings !== null) {
    if (!Array.isArray(o.warnings)) bad("step.warnings");
    warnings = (o.warnings as unknown[]).map((w) => str(w, "step.warnings[]"));
  }
  let detection: StepResponseDto["detection"];
  if (o.detection !== undefined && o.detection !== null) {
    const d = obj(o.detection, "step.detection");
    detection = {
      degradedChunks: num(d.degradedChunks, "step.detection.degradedChunks"),
      worstCurvatureRatio: num(d.worstCurvatureRatio, "step.detection.worstCurvatureRatio"),
      chunksAboveLimit: num(d.chunksAboveLimit, "step.detection.chunksAboveLimit"),
    };
  }
  return {
    ...state,
    advancedS: num(o.advancedS, "step.advancedS"),
    events: (o.events as unknown[]).map(parseEventDto),
    ...(warnings && warnings.length ? { warnings } : {}),
    ...(detection ? { detection } : {}),
    ...(o.contactFrames === undefined || o.contactFrames === null ? {} : { contactFrames: parseContactFrames(o.contactFrames) }),
  };
}

function parseContactFrames(v: unknown): ContactFrameDto[] {
  if (!Array.isArray(v)) bad("step.contactFrames");
  const points = (p: unknown, what: string): MotionPointDto[] => {
    if (!Array.isArray(p)) bad(what);
    return (p as unknown[]).map((x) => {
      const b = obj(x, what);
      return { id: str(b.id, `${what}.id`), massKg: num(b.massKg, `${what}.massKg`), positionM: vec3(b.positionM, `${what}.positionM`), velocityMPerS: vec3(b.velocityMPerS, `${what}.velocityMPerS`) };
    });
  };
  return (v as unknown[]).map((f) => {
    const o = obj(f, "step.contactFrames[]");
    return {
      eventIds: strArray(o.eventIds, "contactFrame.eventIds"),
      contactTimeS: num(o.contactTimeS, "contactFrame.contactTimeS"), before: points(o.before, "contactFrame.before"),
      resolvedTimeS: num(o.resolvedTimeS, "contactFrame.resolvedTimeS"), after: points(o.after, "contactFrame.after"),
    };
  });
}

// ---------- Simulation Lab ----------
function bool(v: unknown, what: string): boolean {
  if (typeof v !== "boolean") bad(what);
  return v;
}

function strOrNull(v: unknown, what: string): string | null {
  return v === null || v === undefined ? null : str(v, what);
}

export function parseUniverseSummary(v: unknown): UniverseSummaryDto {
  const o = obj(v, "universe");
  const role = o.role;
  if (role !== "sandbox" && role !== "preset" && role !== "baseline" && role !== "modified") bad("universe.role");
  const lf = o.lastFailure;
  return {
    id: str(o.id, "universe.id"),
    name: str(o.name, "universe.name"),
    role,
    presetId: strOrNull(o.presetId, "universe.presetId"),
    experimentId: strOrNull(o.experimentId, "universe.experimentId"),
    active: bool(o.active, "universe.active"),
    simulationTimeS: num(o.simulationTimeS, "universe.simulationTimeS"),
    bodyCount: num(o.bodyCount, "universe.bodyCount"),
    revision: num(o.revision, "universe.revision"),
    status: o.status === "mutating" ? "mutating" : "idle",
    lastFailure:
      lf === null || lf === undefined
        ? null
        : (() => {
            const f = obj(lf, "universe.lastFailure");
            return {
              kind: str(f.kind, "lastFailure.kind"),
              message: str(f.message, "lastFailure.message"),
              atSimulationTimeS: num(f.atSimulationTimeS, "lastFailure.atSimulationTimeS"),
              atIso: str(f.atIso, "lastFailure.atIso"),
            };
          })(),
    createdAtIso: str(o.createdAtIso, "universe.createdAtIso"),
    epochLabel: strOrNull(o.epochLabel, "universe.epochLabel"),
    historyMode: o.historyMode === "grid" ? "grid" : "step",
    ...(o.collisionMode === "legacy-merge" || o.collisionMode === "outcome-v1" || o.collisionMode === "stop-on-contact"
      ? { collisionMode: o.collisionMode }
      : {}),
  };
}

export function parseUniverseList(v: unknown): UniverseListDto {
  const o = obj(v, "universes");
  if (!Array.isArray(o.universes)) bad("universes.universes");
  return {
    universes: (o.universes as unknown[]).map(parseUniverseSummary),
    activeUniverseId: str(o.activeUniverseId, "universes.activeUniverseId"),
    activationEpoch: num(o.activationEpoch, "universes.activationEpoch"),
  };
}

export function parseActivation(v: unknown): ActivationDto {
  const o = obj(v, "activation");
  return {
    activeUniverseId: str(o.activeUniverseId, "activation.activeUniverseId"),
    activationEpoch: num(o.activationEpoch, "activation.activationEpoch"),
  };
}

export function parsePresetList(v: unknown): PresetSummaryDto[] {
  const o = obj(v, "presets");
  if (!Array.isArray(o.presets)) bad("presets.presets");
  return (o.presets as unknown[]).map((p) => {
    const q = obj(p, "preset");
    return {
      id: str(q.id, "preset.id"),
      name: str(q.name, "preset.name"),
      description: typeof q.description === "string" ? q.description : "",
      available: bool(q.available, "preset.available"),
      unavailableReason: strOrNull(q.unavailableReason, "preset.unavailableReason"),
      bodyCount: typeof q.bodyCount === "number" ? q.bodyCount : 0,
      epochLabel: strOrNull(q.epochLabel, "preset.epochLabel"),
    };
  });
}

export function parseSnapshotSummary(v: unknown): SnapshotSummaryDto {
  const o = obj(v, "snapshot");
  return {
    id: str(o.id, "snapshot.id"),
    name: str(o.name, "snapshot.name"),
    createdAtIso: str(o.createdAtIso, "snapshot.createdAtIso"),
    simulationTimeS: num(o.simulationTimeS, "snapshot.simulationTimeS"),
    bodyCount: num(o.bodyCount, "snapshot.bodyCount"),
    revision: num(o.revision, "snapshot.revision"),
    controlled: bool(o.controlled, "snapshot.controlled"),
  };
}

export function parseSnapshotList(v: unknown): SnapshotSummaryDto[] {
  const o = obj(v, "snapshots");
  if (!Array.isArray(o.snapshots)) bad("snapshots.snapshots");
  return (o.snapshots as unknown[]).map(parseSnapshotSummary);
}

export function parseHistoryPage(v: unknown): HistoryPageDto {
  const o = obj(v, "history");
  if (o.mode !== "grid" && o.mode !== "step") bad("history.mode");
  if (!Array.isArray(o.samples)) bad("history.samples");
  const bodies: HistoryPageDto["bodies"] = {};
  for (const [id, m] of Object.entries(obj(o.bodies, "history.bodies"))) {
    const b = obj(m, "history.bodies[]");
    bodies[id] = {
      name: str(b.name, "history.body.name"),
      colorHex: str(b.colorHex, "history.body.colorHex"),
      radiusM: num(b.radiusM, "history.body.radiusM"),
      kind: str(b.kind, "history.body.kind"),
      ...parseRenderMeta(b, "history.body"),
    };
  }
  return {
    universeId: str(o.universeId, "history.universeId"),
    mode: o.mode,
    sampleIntervalS:
      o.sampleIntervalS === null || o.sampleIntervalS === undefined ? null : num(o.sampleIntervalS, "history.sampleIntervalS"),
    generation: num(o.generation, "history.generation"),
    firstIndex: num(o.firstIndex, "history.firstIndex"),
    nextIndex: num(o.nextIndex, "history.nextIndex"),
    droppedBefore: num(o.droppedBefore, "history.droppedBefore"),
    truncated: bool(o.truncated, "history.truncated"),
    samples: (o.samples as unknown[]).map((s) => {
      const q = obj(s, "history.sample");
      const positions: Record<string, [number, number, number]> = {};
      for (const [id, p] of Object.entries(obj(q.positionsM, "history.sample.positionsM"))) {
        if (!Array.isArray(p) || p.length !== 3) bad("history.sample.positionsM[]");
        positions[id] = [num(p[0], "x"), num(p[1], "y"), num(p[2], "z")];
      }
      return {
        index: num(q.index, "sample.index"),
        simulationTimeS: num(q.simulationTimeS, "sample.simulationTimeS"),
        segment: num(q.segment, "sample.segment"),
        positionsM: positions,
      };
    }),
    bodies,
  };
}

// ---------- Catalogue ----------
function parseCatalogueProperty(v: unknown, what: string): CataloguePropertyDto {
  const o = obj(v, what);
  const basis = o.basis;
  if (basis !== "measured" && basis !== "nominal" && basis !== "estimated" && basis !== "illustrative") bad(`${what}.basis`);
  const u = o.uncertainty;
  let uncertainty: CataloguePropertyDto["uncertainty"] = null;
  if (u !== null && u !== undefined) {
    const q = obj(u, `${what}.uncertainty`);
    if (Array.isArray(q.range)) uncertainty = { range: [num(q.range[0], `${what}.range[0]`), num(q.range[1], `${what}.range[1]`)] };
    else uncertainty = { minus: num(q.minus, `${what}.minus`), plus: num(q.plus, `${what}.plus`) };
  }
  if (!Array.isArray(o.sources)) bad(`${what}.sources`);
  return {
    value: num(o.value, `${what}.value`),
    uncertainty,
    basis,
    sourceValue: str(o.sourceValue, `${what}.sourceValue`),
    conversion: str(o.conversion, `${what}.conversion`),
    sources: (o.sources as unknown[]).map((s) => {
      const q = obj(s, `${what}.source`);
      return { citation: str(q.citation, "source.citation"), url: str(q.url, "source.url"), retrieved: str(q.retrieved, "source.retrieved") };
    }),
    ...(typeof o.note === "string" ? { note: o.note } : {}),
  };
}

export function parseCatalogue(v: unknown): CatalogueDto {
  const o = obj(v, "catalogue");
  if (!Array.isArray(o.entries)) bad("catalogue.entries");
  return {
    notes: Array.isArray(o.notes) ? (o.notes as unknown[]).map((n) => str(n, "catalogue.notes[]")) : [],
    entries: (o.entries as unknown[]).map((e) => {
      const q = obj(e, "catalogue.entry");
      const props = obj(q.properties, "catalogue.entry.properties");
      const visual = obj(q.visual, "catalogue.entry.visual");
      if (q.kind !== "star" && q.kind !== "planet") bad("catalogue.entry.kind");
      const bodyType = q.bodyType === undefined ? undefined : typeof q.bodyType === "string" && BODY_TYPES.includes(q.bodyType as BodyType)
        ? q.bodyType as BodyType : bad("catalogue.entry.bodyType");
      if (q.assetKey !== undefined && typeof q.assetKey !== "string") bad("catalogue.entry.assetKey");
      return {
        id: str(q.id, "entry.id"),
        name: str(q.name, "entry.name"),
        kind: q.kind,
        ...(bodyType === undefined ? {} : { bodyType }),
        ...(typeof q.assetKey === "string" ? { assetKey: q.assetKey } : {}),
        properties: {
          massKg: parseCatalogueProperty(props.massKg, "entry.massKg"),
          radiusM: parseCatalogueProperty(props.radiusM, "entry.radiusM"),
        },
        visual: { colorHex: str(visual.colorHex, "entry.colorHex"), note: str(visual.note, "entry.visual.note") },
        notes: typeof q.notes === "string" ? q.notes : "",
      };
    }),
  };
}

// ---------- Orbit Lab ----------
function tuple3(v: unknown, what: string): Vec3Tuple {
  if (!Array.isArray(v) || v.length !== 3) bad(what);
  return [num(v[0], `${what}[0]`), num(v[1], `${what}[1]`), num(v[2], `${what}[2]`)];
}

function numArray(v: unknown, what: string): number[] {
  if (!Array.isArray(v)) bad(what);
  return (v as unknown[]).map((x, i) => num(x, `${what}[${i}]`));
}

export function parseOrbitLabSystem(v: unknown): OrbitLabSystemDto {
  const o = obj(v, "system");
  return {
    id: str(o.id, "system.id"),
    name: str(o.name, "system.name"),
    presetId: str(o.presetId, "system.presetId"),
    bodyIds: (Array.isArray(o.bodyIds) ? o.bodyIds : bad("system.bodyIds")).map((b: unknown) => str(b, "system.bodyIds[]")),
    selectableBodyIds: (Array.isArray(o.selectableBodyIds) ? o.selectableBodyIds : bad("system.selectableBodyIds")).map((b: unknown) => str(b, "system.selectableBodyIds[]")),
    speedFactors: numArray(o.speedFactors, "system.speedFactors"),
    observationWindowS: num(o.observationWindowS, "system.observationWindowS"),
    sampleIntervalS: num(o.sampleIntervalS, "system.sampleIntervalS"),
    modelNote: str(o.modelNote, "system.modelNote"),
    description: typeof o.description === "string" ? o.description : "",
  };
}

export function parseOrbitLabSystems(v: unknown): OrbitLabSystemDto[] {
  const o = obj(v, "systems");
  if (!Array.isArray(o.systems)) bad("systems.systems");
  return (o.systems as unknown[]).map(parseOrbitLabSystem);
}

function parseModification(v: unknown): ModificationDto | null {
  if (v === null || v === undefined) return null;
  const o = obj(v, "modification");
  return {
    baselineUniverseId: str(o.baselineUniverseId, "modification.baselineUniverseId"),
    baselineInitialDigest: str(o.baselineInitialDigest, "modification.baselineInitialDigest"),
    bodyId: str(o.bodyId, "modification.bodyId"),
    originalVelocityMPerS: tuple3(o.originalVelocityMPerS, "modification.originalVelocityMPerS"),
    modifiedVelocityMPerS: tuple3(o.modifiedVelocityMPerS, "modification.modifiedVelocityMPerS"),
    speedFactor: num(o.speedFactor, "modification.speedFactor"),
    units: str(o.units, "modification.units"),
    createdAtIso: str(o.createdAtIso, "modification.createdAtIso"),
  };
}

export function parseExperiment(v: unknown): ExperimentDto {
  const o = obj(v, "experiment");
  const ini = obj(o.initialState, "experiment.initialState");
  if (!Array.isArray(ini.bodies)) bad("experiment.initialState.bodies");
  return {
    id: str(o.id, "experiment.id"),
    systemId: str(o.systemId, "experiment.systemId"),
    name: str(o.name, "experiment.name"),
    createdAtIso: str(o.createdAtIso, "experiment.createdAtIso"),
    baselineUniverseId: str(o.baselineUniverseId, "experiment.baselineUniverseId"),
    modifiedUniverseId: strOrNull(o.modifiedUniverseId, "experiment.modifiedUniverseId"),
    system: parseOrbitLabSystem(o.system),
    initialState: {
      epoch: strOrNull(ini.epoch, "initialState.epoch"),
      jdTdb: ini.jdTdb === null || ini.jdTdb === undefined ? null : num(ini.jdTdb, "initialState.jdTdb"),
      frame: strOrNull(ini.frame, "initialState.frame"),
      origin: strOrNull(ini.origin, "initialState.origin"),
      units: strOrNull(ini.units, "initialState.units"),
      digest: str(ini.digest, "initialState.digest"),
      bodies: (ini.bodies as unknown[]).map((b) => {
        const q = obj(b, "initialState.body");
        return {
          id: str(q.id, "body.id"),
          name: str(q.name, "body.name"),
          massKg: num(q.massKg, "body.massKg"),
          radiusM: num(q.radiusM, "body.radiusM"),
          positionM: tuple3(q.positionM, "body.positionM"),
          velocityMPerS: tuple3(q.velocityMPerS, "body.velocityMPerS"),
          speedMPerS: num(q.speedMPerS, "body.speedMPerS"),
        };
      }),
      modelNote: str(ini.modelNote, "initialState.modelNote"),
    },
    modification: parseModification(o.modification),
  };
}

export function parseExperimentList(v: unknown): ExperimentDto[] {
  const o = obj(v, "experiments");
  if (!Array.isArray(o.experiments)) bad("experiments.experiments");
  return (o.experiments as unknown[]).map(parseExperiment);
}

export function parseInitialDifferences(v: unknown): InitialDifferencesDto {
  const o = obj(v, "initial-differences");
  if (!Array.isArray(o.differences)) bad("differences");
  return {
    experimentId: str(o.experimentId, "experimentId"),
    baselineUniverseId: str(o.baselineUniverseId, "baselineUniverseId"),
    modifiedUniverseId: str(o.modifiedUniverseId, "modifiedUniverseId"),
    differences: (o.differences as unknown[]).map((d) => {
      const q = obj(d, "difference");
      return { bodyId: str(q.bodyId, "difference.bodyId"), field: str(q.field, "difference.field"), baseline: q.baseline, modified: q.modified };
    }),
    configEqual: bool(o.configEqual, "configEqual"),
  };
}

export function parseComparison(v: unknown): ComparisonDto {
  const o = obj(v, "comparison");
  const run = (r: unknown, what: string) => {
    const q = obj(r, what);
    return { universeId: str(q.universeId, `${what}.universeId`), simulationTimeS: num(q.simulationTimeS, `${what}.simulationTimeS`), sampleCount: num(q.sampleCount, `${what}.sampleCount`) };
  };
  const points = (p: unknown, what: string): Vec3Tuple[] => {
    if (!Array.isArray(p)) bad(what);
    return (p as unknown[]).map((x, i) => tuple3(x, `${what}[${i}]`));
  };
  const times = numArray(o.timesS, "comparison.timesS");
  const baselinePositionM = points(o.baselinePositionM, "comparison.baselinePositionM");
  const modifiedPositionM = points(o.modifiedPositionM, "comparison.modifiedPositionM");
  const separationM = numArray(o.separationM, "comparison.separationM");
  if (![baselinePositionM.length, modifiedPositionM.length, separationM.length].every((n) => n === times.length)) {
    bad("comparison arrays have different lengths");
  }
  if (!Array.isArray(o.issues)) bad("comparison.issues");
  return {
    bodyId: str(o.bodyId, "comparison.bodyId"),
    sampleIntervalS: num(o.sampleIntervalS, "comparison.sampleIntervalS"),
    observationWindowS: num(o.observationWindowS, "comparison.observationWindowS"),
    baseline: run(o.baseline, "comparison.baseline"),
    modified: o.modified === null || o.modified === undefined ? null : run(o.modified, "comparison.modified"),
    commonSampleCount: num(o.commonSampleCount, "comparison.commonSampleCount"),
    timesS: times,
    baselinePositionM,
    modifiedPositionM,
    separationM,
    windowCompleteBoth: bool(o.windowCompleteBoth, "comparison.windowCompleteBoth"),
    complete: bool(o.complete, "comparison.complete"),
    issues: (o.issues as unknown[]).map((i) => str(i, "comparison.issues[]")),
    timesDiffer: bool(o.timesDiffer, "comparison.timesDiffer"),
    comparedUpToS: o.comparedUpToS === null || o.comparedUpToS === undefined ? null : num(o.comparedUpToS, "comparison.comparedUpToS"),
    controlled: bool(o.controlled, "comparison.controlled"),
    firstUncontrolledAtS: o.firstUncontrolledAtS === null || o.firstUncontrolledAtS === undefined ? null : num(o.firstUncontrolledAtS, "comparison.firstUncontrolledAtS"),
    modification: parseModification(o.modification),
  };
}

export function parseProvenance(v: unknown): UniverseProvenanceDto {
  const o = obj(v, "provenance");
  return {
    sourceKind: str(o.sourceKind, "provenance.sourceKind"),
    controlled: bool(o.controlled, "provenance.controlled"),
    firstUncontrolledAtS: o.firstUncontrolledAtS === null || o.firstUncontrolledAtS === undefined ? null : num(o.firstUncontrolledAtS, "provenance.firstUncontrolledAtS"),
    audit: Array.isArray(o.audit)
      ? (o.audit as unknown[]).map((a) => {
          const q = obj(a, "audit");
          return {
            atSimulationTimeS: num(q.atSimulationTimeS, "audit.atSimulationTimeS"),
            op: str(q.op, "audit.op"),
            bodyId: str(q.bodyId, "audit.bodyId"),
            physical: bool(q.physical, "audit.physical"),
            changes: typeof q.changes === "object" && q.changes !== null ? (q.changes as Record<string, unknown>) : {},
          };
        })
      : [],
  };
}
