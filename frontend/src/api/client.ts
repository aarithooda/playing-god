import { ApiError, describeDetail } from "./errors";
import {
  parseActivation,
  parseBodyDto,
  parseCatalogue,
  parseVehicles,
  parseCollisionDetail,
  parseCollisionList,
  parseComparison,
  parseEventList,
  parseExperiment,
  parseExperimentList,
  parseInitialDifferences,
  parseOrbitLabSystems,
  parseProvenance,
  parseReplayReport,
  parseVisualEvent,
  parseHistoryPage,
  parseManeuver,
  parseManeuverPreview,
  parseMission,
  parseMissionCorrection,
  parseMissionTrajectory,
  parseOrbitChange,
  parseOrbitPreview,
  parseSpacecraftCreated,
  parseTransferWindows,
  parseFlybyRoutes,
  parsePresetList,
  parseSnapshotList,
  parseSnapshotSummary,
  parseStateDto,
  parseStepResponse,
  parseUniverseList,
  parseUniverseSummary,
  parseSpacecraftForces,
} from "./parse";
import type {
  ActivationDto,
  BodyCreateDto,
  BodyDto,
  BodyUpdateDto,
  CatalogueDto,
  VehiclesDto,
  CollisionDetailDto,
  CollisionListDto,
  ReplayReportDto,
  VisualEventDto,
  ComparisonDto,
  CreateUniverseDto,
  ExperimentDto,
  InitialDifferencesDto,
  OrbitLabSystemDto,
  UniverseProvenanceDto,
  HistoryPageDto,
  ManeuverCreateDto,
  ManeuverDto,
  ManeuverPreviewDto,
  MissionCorrectionDto,
  MissionCreateDto,
  MissionDto,
  MissionPlanRequestDto,
  MissionTrajectoryDto,
  OrbitChangeDto,
  OrbitChangeRequestDto,
  OrbitPreviewDto,
  OrbitPreviewRequestDto,
  SpacecraftCreateDto,
  SpacecraftUpdateDto,
  TransferWindowRequestDto,
  TransferWindowsDto,
  FlybyRouteRequestDto,
  FlybyRoutesDto,
  PresetSummaryDto,
  SimulationEventDto,
  SimulationStateDto,
  SnapshotSummaryDto,
  StepResponseDto,
  UniverseListDto,
  UniverseScope,
  UniverseSummaryDto,
  SpacecraftForcesDto,
  SpacecraftForcesUpdateDto,
} from "./types";

const V1 = "/api/v1";

/** What the simulation hook needs from the backend: the legacy single-simulation surface, or one universe's. */
export interface SimulationClient {
  health(): Promise<boolean>;
  getState(): Promise<SimulationStateDto>;
  createBody(body: BodyCreateDto): Promise<BodyDto>;
  updateBody(id: string, patch: BodyUpdateDto): Promise<BodyDto>;
  deleteBody(id: string): Promise<void>;
  step(dtS: number): Promise<StepResponseDto>;
  reset(): Promise<SimulationStateDto>;
  getEvents(): Promise<SimulationEventDto[]>;
}

export interface HistoryQuery {
  generation?: number;
  fromIndex?: number;
  bodyIds?: string[];
  limit?: number;
}

/** A client bound to one universe and one activation epoch: every mutation carries the epoch. */
export interface ScopedClient extends SimulationClient {
  readonly scope: UniverseScope;
  listSnapshots(): Promise<SnapshotSummaryDto[]>;
  createSnapshot(name?: string): Promise<SnapshotSummaryDto>;
  restoreSnapshot(snapshotId: string): Promise<SimulationStateDto>;
  deleteSnapshot(snapshotId: string): Promise<void>;
  getHistory(query?: HistoryQuery): Promise<HistoryPageDto>;
  getProvenance(): Promise<UniverseProvenanceDto>;
  /** Collision records of this universe (empty in a legacy-merge universe). Read-only. */
  getCollisions(query?: { limit?: number; offset?: number }): Promise<CollisionListDto>;
  getCollision(eventId: string): Promise<CollisionDetailDto>;
  /** Dry-run replay: recomputes the event from its record and compares digests; changes nothing. */
  replayCollision(eventId: string): Promise<ReplayReportDto>;
  /** The visual description of an event (404 for a legacy merge): the renderer's only input about the event beyond body states. */
  getCollisionVisual(eventId: string): Promise<VisualEventDto>;
  // ---- Space Mission Design: spacecraft are bodies (state, step, delete as usual); these add what is specific to them ----
  createSpacecraft(request: SpacecraftCreateDto): Promise<{ body: BodyDto; warnings: string[] }>;
  updateSpacecraft(id: string, patch: SpacecraftUpdateDto): Promise<BodyDto>;
  /** Drops the stage that would burn next, with whatever is left in it. */
  separateStage(id: string): Promise<BodyDto>;
  /** What acts on spacecraft besides the gravity of points, and where it is known. */
  getSpacecraftForces(): Promise<SpacecraftForcesDto>;
  updateSpacecraftForces(patch: SpacecraftForcesUpdateDto): Promise<SpacecraftForcesDto>;
  /** What an orbit request would give; creates nothing. */
  previewOrbit(request: OrbitPreviewRequestDto): Promise<OrbitPreviewDto>;
  createManeuver(spacecraftId: string, request: ManeuverCreateDto): Promise<ManeuverDto>;
  /** The orbit a node would give (two-body estimate for a future node); changes nothing. */
  previewManeuver(spacecraftId: string, request: ManeuverCreateDto): Promise<ManeuverPreviewDto>;
  deleteManeuver(maneuverId: string): Promise<void>;
  createMission(request: MissionCreateDto): Promise<MissionDto>;
  /** Designs the transfer (a prediction; nothing is scheduled). Can take several seconds. */
  planMission(missionId: string, request?: MissionPlanRequestDto): Promise<MissionDto>;
  commitMission(missionId: string): Promise<MissionDto>;
  abortMission(missionId: string): Promise<MissionDto>;
  deleteMission(missionId: string): Promise<void>;
  /** Where a coasting interplanetary mission is really heading; with `execute`, schedules the burn that brings it back. */
  correctMission(missionId: string, execute: boolean): Promise<MissionCorrectionDto>;
  /** Launch windows between two bodies that orbit the same body; changes nothing. */
  surveyTransferWindows(request: TransferWindowRequestDto): Promise<TransferWindowsDto>;
  /** Ways past a third body, next to the direct one; changes nothing. Can take half a minute. */
  surveyFlybyRoutes(request: FlybyRouteRequestDto): Promise<FlybyRoutesDto>;
  /** Designs (or, with `execute`, schedules) the burns that reach a requested orbit. */
  changeOrbit(spacecraftId: string, request: OrbitChangeRequestDto): Promise<OrbitChangeDto>;
  /** The planned trajectory of a mission (a prediction). */
  getMissionTrajectory(missionId: string): Promise<MissionTrajectoryDto>;
}

export interface ModifiedRunRequest {
  bodyId: string;
  speedFactor: number;
  replaceExisting?: boolean;
}

export interface ApiClient extends SimulationClient {
  listUniverses(): Promise<UniverseListDto>;
  createUniverse(request: CreateUniverseDto): Promise<UniverseSummaryDto>;
  activateUniverse(universeId: string): Promise<ActivationDto>;
  deleteUniverse(universeId: string): Promise<void>;
  listPresets(): Promise<PresetSummaryDto[]>;
  /** The sourced body catalogue (read-only, independent of any universe). */
  getCatalogue(): Promise<CatalogueDto>;
  getVehicles(): Promise<VehiclesDto>;
  listOrbitLabSystems(): Promise<OrbitLabSystemDto[]>;
  listExperiments(): Promise<ExperimentDto[]>;
  createExperiment(systemId: string): Promise<ExperimentDto>;
  createModifiedRun(experimentId: string, request: ModifiedRunRequest): Promise<ExperimentDto>;
  getInitialDifferences(experimentId: string): Promise<InitialDifferencesDto>;
  getComparison(experimentId: string, bodyId: string): Promise<ComparisonDto>;
  deleteExperiment(experimentId: string): Promise<void>;
  /** A client for one universe; mutations echo `scope.activationEpoch`. */
  scoped(scope: UniverseScope): ScopedClient;
}

export interface ApiClientOptions {
  /** Prefix for all paths; "" uses same-origin (the Vite dev proxy forwards to the backend). */
  baseUrl?: string;
  fetchImpl?: typeof fetch;
  /** Longest wait for a read (health, state, events). The backend answers reads without waiting for a step. */
  readTimeoutMs?: number;
  /** Longest wait for a mutation or step: above the backend's step budget (10 s) and lock wait (15 s). */
  writeTimeoutMs?: number;
  /** Longest wait for a design (transfer, correction, orbit change, launch-window survey): above the backend's 60 s planning budget. */
  designTimeoutMs?: number;
}

export const DEFAULT_READ_TIMEOUT_MS = 8_000;
export const DEFAULT_WRITE_TIMEOUT_MS = 35_000;
export const DEFAULT_DESIGN_TIMEOUT_MS = 75_000;

export function createApiClient(options: ApiClientOptions = {}): ApiClient {
  const base = options.baseUrl ?? "";
  const doFetch = options.fetchImpl ?? ((...a: Parameters<typeof fetch>) => fetch(...a));
  const readTimeoutMs = options.readTimeoutMs ?? DEFAULT_READ_TIMEOUT_MS;
  const writeTimeoutMs = options.writeTimeoutMs ?? DEFAULT_WRITE_TIMEOUT_MS;
  const designTimeoutMs = options.designTimeoutMs ?? Math.max(DEFAULT_DESIGN_TIMEOUT_MS, writeTimeoutMs);

  /**
   * One bounded request. Every call settles: a backend that accepts the connection but never answers (a long or
   * stuck step) ends in an ApiError("timeout") instead of leaving the caller waiting forever. The timer covers the
   * response body too. The deadline both aborts the fetch and rejects directly, so it works even with a `fetch`
   * that ignores the abort signal. A timed-out *write* has an unknown outcome on the server: callers must re-read
   * the state rather than assume it did or did not happen.
   */
  async function call(method: string, path: string, timeoutMs: number, body?: unknown, wantJson = true): Promise<unknown> {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeoutError = () =>
      new ApiError("timeout", `The backend did not answer ${method} ${path} within ${Math.round(timeoutMs / 100) / 10} s`);
    const deadline = new Promise<never>((_, reject) => {
      timer = setTimeout(() => {
        controller.abort();
        reject(timeoutError());
      }, timeoutMs);
    });
    deadline.catch(() => undefined); // never an unhandled rejection when the request wins the race

    const work = (async (): Promise<unknown> => {
      let res: Response;
      try {
        res = await doFetch(base + path, {
          method,
          headers: body === undefined ? undefined : { "Content-Type": "application/json" },
          body: body === undefined ? undefined : JSON.stringify(body),
          signal: controller.signal,
        });
      } catch (e) {
        if (controller.signal.aborted) throw timeoutError();
        throw new ApiError("network", `Cannot reach the backend (${e instanceof Error ? e.message : String(e)})`);
      }
      if (!res.ok) {
        let parsed: unknown;
        try {
          parsed = await res.json();
        } catch {
          parsed = undefined;
        }
        const code = typeof (parsed as { code?: unknown } | undefined)?.code === "string" ? (parsed as { code: string }).code : undefined;
        throw new ApiError("http", describeDetail(parsed, `HTTP ${res.status}`), res.status, code);
      }
      if (!wantJson) return undefined;
      try {
        return await res.json();
      } catch {
        if (controller.signal.aborted) throw timeoutError();
        throw new ApiError("invalid-response", "Response was not valid JSON");
      }
    })();

    try {
      return await Promise.race([work, deadline]);
    } finally {
      clearTimeout(timer);
      work.catch(() => undefined); // a late failure of the abandoned request is not an unhandled rejection
    }
  }

  const health = async () => {
    const data = (await call("GET", "/healthz", readTimeoutMs)) as { status?: unknown } | null;
    return data?.status === "ok";
  };

  function scoped(scope: UniverseScope): ScopedClient {
    const root = `${V1}/universes/${encodeURIComponent(scope.universeId)}`;
    const epoch = `activationEpoch=${scope.activationEpoch}`;
    return {
      scope,
      health,
      async getState() {
        return parseStateDto(await call("GET", `${root}/state`, readTimeoutMs));
      },
      async createBody(body) {
        return parseBodyDto(await call("POST", `${root}/bodies?${epoch}`, writeTimeoutMs, body));
      },
      async updateBody(id, patch) {
        return parseBodyDto(await call("PATCH", `${root}/bodies/${encodeURIComponent(id)}?${epoch}`, writeTimeoutMs, patch));
      },
      async deleteBody(id) {
        await call("DELETE", `${root}/bodies/${encodeURIComponent(id)}?${epoch}`, writeTimeoutMs, undefined, false);
      },
      async step(dtS) {
        return parseStepResponse(await call("POST", `${root}/step?${epoch}`, writeTimeoutMs, { dtS }));
      },
      async reset() {
        return parseStateDto(await call("POST", `${root}/reset?${epoch}`, writeTimeoutMs));
      },
      async getEvents() {
        return parseEventList(await call("GET", `${root}/events`, readTimeoutMs)).events;
      },
      async listSnapshots() {
        return parseSnapshotList(await call("GET", `${root}/snapshots`, readTimeoutMs));
      },
      async createSnapshot(name) {
        return parseSnapshotSummary(await call("POST", `${root}/snapshots?${epoch}`, writeTimeoutMs, name ? { name } : {}));
      },
      async restoreSnapshot(snapshotId) {
        return parseStateDto(
          await call("POST", `${root}/snapshots/${encodeURIComponent(snapshotId)}/restore?${epoch}`, writeTimeoutMs),
        );
      },
      async deleteSnapshot(snapshotId) {
        await call("DELETE", `${root}/snapshots/${encodeURIComponent(snapshotId)}?${epoch}`, writeTimeoutMs, undefined, false);
      },
      async getHistory(query = {}) {
        const p = new URLSearchParams();
        if (query.generation !== undefined) p.set("generation", String(query.generation));
        if (query.fromIndex !== undefined) p.set("fromIndex", String(query.fromIndex));
        if (query.bodyIds?.length) p.set("bodyIds", query.bodyIds.join(","));
        if (query.limit !== undefined) p.set("limit", String(query.limit));
        const qs = p.toString();
        return parseHistoryPage(await call("GET", `${root}/history${qs ? `?${qs}` : ""}`, readTimeoutMs));
      },
      async getProvenance() {
        return parseProvenance(await call("GET", `${root}/provenance`, readTimeoutMs));
      },
      async getCollisions(query = {}) {
        const p = new URLSearchParams();
        if (query.limit !== undefined) p.set("limit", String(query.limit));
        if (query.offset !== undefined) p.set("offset", String(query.offset));
        const qs = p.toString();
        return parseCollisionList(await call("GET", `${root}/collisions${qs ? `?${qs}` : ""}`, readTimeoutMs));
      },
      async getCollision(eventId) {
        return parseCollisionDetail(await call("GET", `${root}/collisions/${encodeURIComponent(eventId)}`, readTimeoutMs));
      },
      async getCollisionVisual(eventId) {
        return parseVisualEvent(await call("GET", `${root}/collisions/${encodeURIComponent(eventId)}/visual`, readTimeoutMs));
      },
      async replayCollision(eventId) {
        return parseReplayReport(await call("POST", `${root}/collisions/${encodeURIComponent(eventId)}/replay`, readTimeoutMs));
      },
      async createSpacecraft(request) {
        return parseSpacecraftCreated(await call("POST", `${root}/spacecraft?${epoch}`, writeTimeoutMs, request));
      },
      async updateSpacecraft(id, patch) {
        return parseBodyDto(await call("PATCH", `${root}/spacecraft/${encodeURIComponent(id)}?${epoch}`, writeTimeoutMs, patch));
      },
      async separateStage(id) {
        return parseBodyDto(await call("POST", `${root}/spacecraft/${encodeURIComponent(id)}/separate?${epoch}`, writeTimeoutMs));
      },
      async getSpacecraftForces() {
        return parseSpacecraftForces(await call("GET", `${root}/spacecraft-forces`, readTimeoutMs));
      },
      async updateSpacecraftForces(patch) {
        return parseSpacecraftForces(await call("PATCH", `${root}/spacecraft-forces?${epoch}`, writeTimeoutMs, patch));
      },
      async previewOrbit(request) {
        return parseOrbitPreview(await call("POST", `${root}/spacecraft/orbit-preview`, writeTimeoutMs, request));
      },
      async createManeuver(spacecraftId, request) {
        return parseManeuver(await call("POST", `${root}/spacecraft/${encodeURIComponent(spacecraftId)}/maneuvers?${epoch}`, writeTimeoutMs, request));
      },
      async previewManeuver(spacecraftId, request) {
        return parseManeuverPreview(await call("POST", `${root}/spacecraft/${encodeURIComponent(spacecraftId)}/maneuvers/preview`, writeTimeoutMs, request));
      },
      async deleteManeuver(maneuverId) {
        await call("DELETE", `${root}/maneuvers/${encodeURIComponent(maneuverId)}?${epoch}`, writeTimeoutMs, undefined, false);
      },
      async createMission(request) {
        return parseMission(await call("POST", `${root}/missions?${epoch}`, writeTimeoutMs, request));
      },
      async planMission(missionId, request = {}) {
        return parseMission(await call("POST", `${root}/missions/${encodeURIComponent(missionId)}/plan?${epoch}`, designTimeoutMs, request));
      },
      async commitMission(missionId) {
        return parseMission(await call("POST", `${root}/missions/${encodeURIComponent(missionId)}/commit?${epoch}`, writeTimeoutMs));
      },
      async abortMission(missionId) {
        return parseMission(await call("POST", `${root}/missions/${encodeURIComponent(missionId)}/abort?${epoch}`, writeTimeoutMs));
      },
      async correctMission(missionId, execute) {
        return parseMissionCorrection(await call("POST", `${root}/missions/${encodeURIComponent(missionId)}/correction?${epoch}`, designTimeoutMs, { execute }));
      },
      async surveyTransferWindows(request) {
        return parseTransferWindows(await call("POST", `${root}/transfer-windows`, designTimeoutMs, request));
      },
      async surveyFlybyRoutes(request) {
        return parseFlybyRoutes(await call("POST", `${root}/flyby-routes`, designTimeoutMs, request));
      },
      async changeOrbit(spacecraftId, request) {
        return parseOrbitChange(await call("POST", `${root}/spacecraft/${encodeURIComponent(spacecraftId)}/orbit-change?${epoch}`, designTimeoutMs, request));
      },
      async deleteMission(missionId) {
        await call("DELETE", `${root}/missions/${encodeURIComponent(missionId)}?${epoch}`, writeTimeoutMs, undefined, false);
      },
      async getMissionTrajectory(missionId) {
        return parseMissionTrajectory(await call("GET", `${root}/missions/${encodeURIComponent(missionId)}/trajectory`, readTimeoutMs));
      },
    };
  }

  return {
    health,
    async getState() {
      return parseStateDto(await call("GET", `${V1}/simulation/state`, readTimeoutMs));
    },
    async createBody(body) {
      return parseBodyDto(await call("POST", `${V1}/bodies`, writeTimeoutMs, body));
    },
    async updateBody(id, patch) {
      return parseBodyDto(await call("PATCH", `${V1}/bodies/${encodeURIComponent(id)}`, writeTimeoutMs, patch));
    },
    async deleteBody(id) {
      await call("DELETE", `${V1}/bodies/${encodeURIComponent(id)}`, writeTimeoutMs, undefined, false);
    },
    async step(dtS) {
      return parseStepResponse(await call("POST", `${V1}/simulation/step`, writeTimeoutMs, { dtS }));
    },
    async reset() {
      return parseStateDto(await call("POST", `${V1}/simulation/reset`, writeTimeoutMs));
    },
    async getEvents() {
      return parseEventList(await call("GET", `${V1}/events`, readTimeoutMs)).events;
    },
    async listUniverses() {
      return parseUniverseList(await call("GET", `${V1}/universes`, readTimeoutMs));
    },
    async createUniverse(request) {
      return parseUniverseSummary(await call("POST", `${V1}/universes`, writeTimeoutMs, request));
    },
    async activateUniverse(universeId) {
      return parseActivation(await call("POST", `${V1}/universes/${encodeURIComponent(universeId)}/activate`, writeTimeoutMs));
    },
    async deleteUniverse(universeId) {
      await call("DELETE", `${V1}/universes/${encodeURIComponent(universeId)}`, writeTimeoutMs, undefined, false);
    },
    async listPresets() {
      return parsePresetList(await call("GET", `${V1}/presets`, readTimeoutMs));
    },
    async getCatalogue() {
      return parseCatalogue(await call("GET", `${V1}/catalogue`, readTimeoutMs));
    },
    async getVehicles() {
      return parseVehicles(await call("GET", `${V1}/catalogue/vehicles`, readTimeoutMs));
    },
    async listOrbitLabSystems() {
      return parseOrbitLabSystems(await call("GET", `${V1}/orbit-lab/systems`, readTimeoutMs));
    },
    async listExperiments() {
      return parseExperimentList(await call("GET", `${V1}/orbit-lab/experiments`, readTimeoutMs));
    },
    async createExperiment(systemId) {
      return parseExperiment(await call("POST", `${V1}/orbit-lab/experiments`, writeTimeoutMs, { systemId }));
    },
    async createModifiedRun(experimentId, request) {
      return parseExperiment(
        await call("POST", `${V1}/orbit-lab/experiments/${encodeURIComponent(experimentId)}/modified-run`, writeTimeoutMs, {
          bodyId: request.bodyId,
          speedFactor: request.speedFactor,
          replaceExisting: request.replaceExisting ?? false,
        }),
      );
    },
    async getInitialDifferences(experimentId) {
      return parseInitialDifferences(await call("GET", `${V1}/orbit-lab/experiments/${encodeURIComponent(experimentId)}/initial-differences`, readTimeoutMs));
    },
    async getComparison(experimentId, bodyId) {
      return parseComparison(
        await call("GET", `${V1}/orbit-lab/experiments/${encodeURIComponent(experimentId)}/comparison?bodyId=${encodeURIComponent(bodyId)}`, readTimeoutMs),
      );
    },
    async deleteExperiment(experimentId) {
      await call("DELETE", `${V1}/orbit-lab/experiments/${encodeURIComponent(experimentId)}`, writeTimeoutMs, undefined, false);
    },
    scoped,
  };
}
