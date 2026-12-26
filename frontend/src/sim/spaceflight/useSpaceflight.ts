// Space Mission Design actions and derived inputs for one universe. Every write goes through the simulation hook's queue
// (`simulation.mutate`), so it is ordered with steps and edits and the state shown afterwards is the backend's. Nothing here
// computes physics: orbits, plans and mission status are read from the backend's responses.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ScopedClient } from "../../api/client";
import type {
  FlybyRouteRequestDto, FlybyRoutesDto, ManeuverCreateDto, ManeuverPreviewDto, MissionCorrectionDto, MissionCreateDto, MissionDto, MissionPlanRequestDto, MissionTrajectoryDto, OrbitChangeDto,
  OrbitChangeRequestDto, OrbitPreviewDto, OrbitPreviewRequestDto, SpacecraftCreateDto, SpacecraftForcesDto, SpacecraftForcesUpdateDto, SpacecraftUpdateDto, TransferPlanDto, TransferWindowRequestDto, TransferWindowsDto,
} from "../../api/types";
import type { PlannedTrajectoryInput, RelativePoint, SpaceflightSceneInput, SpacecraftPathInput } from "../../render/contract";
import type { HistoryCache } from "../history/historyModel";
import type { ActionResult, SimulationApi } from "../useSimulation";
import type { BodyView } from "../viewModel";
import { conicPoints, interplanetaryPaths, plannedPaths, relativeRecordedPath } from "./orbitGeometry";

function message(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export type Result<T> = { ok: true; value: T } | { ok: false; error: string };

/** A read-only request (it changes nothing, so it does not wait in the queue): its answer or its error message. */
async function ask<T>(task: () => Promise<T>): Promise<Result<T>> {
  try {
    return { ok: true, value: await task() };
  } catch (e) {
    return { ok: false, error: message(e) };
  }
}

export function useSpaceflight(client: ScopedClient, simulation: SimulationApi) {
  const { sim, mutate } = simulation;
  const bodies = sim?.bodies ?? [];
  const spacecraft = useMemo(() => bodies.filter((b) => b.kind === "spacecraft"), [bodies]);
  const maneuvers = sim?.maneuvers ?? [];
  const missions = sim?.missions ?? [];
  /** A transfer is being designed (it can take seconds). */
  const [planning, setPlanning] = useState(false);

  // Planned trajectories, fetched once per (mission, plan revision).
  const [trajectories, setTrajectories] = useState<Record<string, MissionTrajectoryDto>>({});
  const requested = useRef(new Set<string>());
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const planKeys = missions.filter((m) => m.plan !== null).map((m) => `${m.id}:${m.planRevision}`).join("|");
  useEffect(() => {
    for (const key of planKeys ? planKeys.split("|") : []) {
      if (requested.current.has(key)) continue;
      requested.current.add(key);
      const missionId = key.slice(0, key.lastIndexOf(":"));
      client.getMissionTrajectory(missionId).then(
        (t) => { if (mounted.current && `${t.missionId}:${t.planRevision}` === key) setTrajectories((all) => ({ ...all, [key]: t })); },
        () => { requested.current.delete(key); }, // shown without its planned line; retried when the state next changes
      );
    }
  }, [client, planKeys]);

  const run = useCallback(async <T,>(task: () => Promise<T>, layout = false): Promise<Result<T>> => {
    let value: T | undefined;
    const result: ActionResult = await mutate(async () => { value = await task(); }, { layout });
    if (!result.ok) simulation.dismissError(); // the panel that asked shows the message next to its form
    return result.ok ? { ok: true, value: value as T } : result;
  }, [mutate, simulation.dismissError]); // eslint-disable-line react-hooks/exhaustive-deps

  const createSpacecraft = useCallback((request: SpacecraftCreateDto) => run(() => client.createSpacecraft(request)), [client, run]);
  const updateSpacecraft = useCallback((id: string, patch: SpacecraftUpdateDto) => run(() => client.updateSpacecraft(id, patch)), [client, run]);
  const separateStage = useCallback((id: string) => run(() => client.separateStage(id)), [client, run]);
  const changeForces = useCallback((patch: SpacecraftForcesUpdateDto) => run(() => client.updateSpacecraftForces(patch)), [client, run]);
  const addManeuver = useCallback((craftId: string, request: ManeuverCreateDto) => run(() => client.createManeuver(craftId, request)), [client, run]);
  const deleteManeuver = useCallback((id: string) => run(() => client.deleteManeuver(id)), [client, run]);
  const createMission = useCallback((request: MissionCreateDto) => run(() => client.createMission(request)), [client, run]);
  const commitMission = useCallback((id: string) => run(() => client.commitMission(id)), [client, run]);
  const abortMission = useCallback((id: string) => run(() => client.abortMission(id)), [client, run]);
  const deleteMission = useCallback((id: string) => run(() => client.deleteMission(id)), [client, run]);
  const planMission = useCallback(async (id: string, request: MissionPlanRequestDto = {}) => {
    simulation.pause(); // the plan is made for the present state: the simulation must not run past the departure meanwhile
    setPlanning(true);
    try {
      return await run<MissionDto>(() => client.planMission(id, request));
    } finally {
      if (mounted.current) setPlanning(false);
    }
  }, [client, run, simulation.pause]); // eslint-disable-line react-hooks/exhaustive-deps

  // Read-only questions.
  const readForces = useCallback((): Promise<Result<SpacecraftForcesDto>> => ask(() => client.getSpacecraftForces()), [client]);
  const previewOrbit = useCallback((request: OrbitPreviewRequestDto): Promise<Result<OrbitPreviewDto>> => ask(() => client.previewOrbit(request)), [client]);
  const previewManeuver = useCallback((craftId: string, request: ManeuverCreateDto): Promise<Result<ManeuverPreviewDto>> => ask(() => client.previewManeuver(craftId, request)), [client]);
  const surveyRoutes = useCallback((request: FlybyRouteRequestDto): Promise<Result<FlybyRoutesDto>> => ask(() => client.surveyFlybyRoutes(request)), [client]);
  const surveyWindows = useCallback((request: TransferWindowRequestDto): Promise<Result<TransferWindowsDto>> => ask(() => client.surveyTransferWindows(request)), [client]);

  // Designs made for the present state (like a transfer): the simulation is paused first. With `execute` they schedule burns, so they wait their turn.
  const changeOrbit = useCallback((craftId: string, request: OrbitChangeRequestDto): Promise<Result<OrbitChangeDto>> => {
    simulation.pause();
    return request.execute ? run(() => client.changeOrbit(craftId, request)) : ask(() => client.changeOrbit(craftId, request));
  }, [client, run, simulation.pause]); // eslint-disable-line react-hooks/exhaustive-deps
  const correctMission = useCallback((id: string, execute: boolean): Promise<Result<MissionCorrectionDto>> => {
    simulation.pause();
    return execute ? run(() => client.correctMission(id, true)) : ask(() => client.correctMission(id, false));
  }, [client, run, simulation.pause]); // eslint-disable-line react-hooks/exhaustive-deps

  return {
    spacecraft, maneuvers, missions, trajectories, planning, forcesOn: sim?.forces ?? null,
    createSpacecraft, updateSpacecraft, separateStage, addManeuver, deleteManeuver, createMission, planMission, commitMission, abortMission, deleteMission,
    readForces, changeForces, previewOrbit, previewManeuver, surveyWindows, surveyRoutes, changeOrbit, correctMission,
  };
}

export type SpaceflightApi = ReturnType<typeof useSpaceflight>;

/** Missions whose planned line is worth drawing: a current plan that has not been flown to its end. */
function showsPlan(m: MissionDto): boolean {
  return m.plan !== null && (m.status === "planned" || m.status === "in_progress");
}

type PlannedNode = PlannedTrajectoryInput["nodes"][number];

/** The pieces that are long enough to be lines. */
function legs(...pieces: [frameBodyId: string, points: RelativePoint[]][]): PlannedTrajectoryInput["legs"] {
  return pieces.filter(([, points]) => points.length > 1).map(([frameBodyId, points]) => ({ frameBodyId, points }));
}

/** Between planets the long arcs are drawn about the body both circle: about a planet that moves on they would be loops nobody could read. */
function interplanetaryPlan(
  m: MissionDto, plan: TransferPlanDto, primaryId: string, t: MissionTrajectoryDto & { primaryM: RelativePoint[] }, fromS: number, nowS: number, name: (id: string) => string,
): PlannedTrajectoryInput {
  const { flyby, departure, arrival, insertion, originBodyId: origin, destinationBodyId: destination } = plan;
  const paths = interplanetaryPaths(t as Parameters<typeof interplanetaryPaths>[0], {
    departureS: departure.epochS, arrivalS: arrival.epochS, originSphereM: departure.sphereOfInfluenceM ?? 0, destinationSphereM: arrival.sphereOfInfluenceM ?? 0,
    flyby: flyby && { epochS: flyby.epochS, sphereM: flyby.sphereOfInfluenceM },
  }, fromS);
  const nodes: PlannedNode[] = [], places: PlannedTrajectoryInput["places"][number][] = [];
  if (departure.epochS >= nowS) nodes.push({ label: "Departure burn", frameBodyId: origin, position: paths.at(departure.epochS).aboutOrigin });
  if (flyby && flyby.epochS >= nowS) {
    nodes.push({ label: "Closest approach", frameBodyId: flyby.bodyId, position: paths.at(flyby.epochS).aboutVia });
    if (paths.viaAtFlyby) places.push({ when: "flyby", label: `${name(flyby.bodyId)} at the flyby`, frameBodyId: primaryId, position: paths.viaAtFlyby });
  }
  const end = insertion?.epochS ?? arrival.epochS;
  if (end >= nowS) nodes.push({ label: insertion ? "Insertion burn" : "Closest approach", frameBodyId: destination, position: paths.at(end).aboutDestination });
  if (arrival.epochS >= nowS && paths.destinationAtArrival) places.push({ when: "arrival", label: `${name(destination)} at arrival`, frameBodyId: primaryId, position: paths.destinationAtArrival });
  return {
    key: `${m.id}:${m.planRevision}`, places, nodes, committed: m.committed,
    legs: legs([origin, paths.aboutOrigin], ...paths.aboutPrimary.map((piece): [string, RelativePoint[]] => [primaryId, piece]), ...(flyby ? [[flyby.bodyId, paths.aboutVia] as [string, RelativePoint[]]] : []),
      [destination, paths.aboutDestination]),
  };
}

/**
 * What the canvas draws for spacecraft (render contract `SpaceflightSceneInput`): the osculating conic from the backend's
 * elements, the recorded path from the backend's history, the planned path from the planner's samples. `showRecorded`: the
 * user's "Show paths" choice. `proposal`: the orbits a proposed orbit change leads to, planned lines like a mission's. Returns undefined when there is nothing to draw.
 */
export function buildSpaceflightScene(
  bodies: readonly BodyView[], missions: readonly MissionDto[], trajectories: Record<string, MissionTrajectoryDto>,
  history: HistoryCache | null, showRecorded: boolean, nowS: number, proposal: OrbitChangeDto | null = null,
): SpaceflightSceneInput | undefined {
  const names = new Map(bodies.map((b) => [b.id, b.name]));
  const craft: SpacecraftPathInput[] = [];
  for (const b of bodies) {
    const orbit = b.spacecraft?.orbit;
    if (b.kind !== "spacecraft" || !orbit) continue;
    // an escape trajectory is drawn out to the edge of the reference body's sphere of influence (or 40 periapsis radii)
    const reach = orbit.sphereOfInfluenceM ?? (orbit.periapsisRadiusM !== null ? orbit.periapsisRadiusM * 40 : undefined);
    // The flown path is drawn about the body the craft orbits now; if that body has a bounded sphere of influence and the craft
    // came from elsewhere (the body it was placed around), the leg flown outside that sphere stays drawn about where it came from.
    const recorded: { frameBodyId: string; points: RelativePoint[] }[] = [];
    if (showRecorded && history) {
      const frame = orbit.referenceBodyId;
      const soi = orbit.sphereOfInfluenceM;
      const home = b.spacecraft?.homeBodyId;
      const inside = soi === null ? undefined : { bodyId: frame, radiusM: soi, side: "inside" as const };
      for (const piece of relativeRecordedPath(history, b.id, frame, inside)) recorded.push({ frameBodyId: frame, points: piece.points });
      if (soi !== null && home && home !== frame && names.has(home)) {
        for (const piece of relativeRecordedPath(history, b.id, home, { bodyId: frame, radiusM: soi, side: "outside" })) recorded.push({ frameBodyId: home, points: piece.points });
      }
    }
    craft.push({ bodyId: b.id, colorHex: b.colorHex, frameBodyId: orbit.referenceBodyId, orbit: conicPoints(orbit, 180, reach), recorded });
  }
  const plans: PlannedTrajectoryInput[] = [];
  for (const m of missions) {
    const t = trajectories[`${m.id}:${m.planRevision}`];
    if (!showsPlan(m) || !m.plan || !t || !names.has(m.plan.originBodyId) || !names.has(m.plan.destinationBodyId)) continue;
    const plan = m.plan;
    const name = (id: string) => names.get(id) ?? id;
    const from = m.committed ? nowS : -Infinity;
    if ((plan.kind === "interplanetary" || plan.kind === "assist") && plan.primaryBodyId && names.has(plan.primaryBodyId) && t.primaryM) {
      plans.push(interplanetaryPlan(m, plan, plan.primaryBodyId, { ...t, primaryM: t.primaryM }, from, nowS, name));
      continue;
    }
    const meeting = plan.kind === "rendezvous";
    const nodeTimes = [plan.departure.epochS, ...(plan.insertion ? [plan.insertion.epochS] : [plan.arrival.epochS])];
    // what lies behind the present time has been flown (or not): only the part still ahead is a plan
    // On the way to another spacecraft many revolutions lie on top of one another: the last one before the arrival shows them all.
    const start = meeting ? Math.max(plan.departure.epochS, plan.arrival.epochS - plan.parkingOrbit.periodS) : -Infinity;
    const home = plan.kind === "return" ? { leavesS: plan.departure.epochS, reachM: 0.5 * (plan.departure.sphereOfInfluenceM ?? Infinity) } : null;
    const paths = plannedPaths(t, plan.arrival.epochS, plan.kind === "rendezvous" ? -1 : 0.5 * (plan.arrival.sphereOfInfluenceM ?? Infinity), nodeTimes,
      Math.max(start, from), home);
    const nodes: PlannedNode[] = [];
    if (paths.nodes[0] && plan.departure.epochS >= nowS) nodes.push({ label: "Departure burn", frameBodyId: plan.originBodyId, position: paths.nodes[0].aboutOrigin });
    if (paths.nodes[1] && nodeTimes[1]! >= nowS) {
      if (meeting) nodes.push({ label: `Arrival burn at ${name(plan.destinationBodyId)}`, frameBodyId: plan.originBodyId, position: paths.nodes[1].aboutOrigin });
      else nodes.push({ label: plan.insertion ? "Insertion burn" : "Closest approach", frameBodyId: plan.destinationBodyId, position: paths.nodes[1].aboutDestination });
    }
    const places: PlannedTrajectoryInput["places"][number][] = [];
    if (!meeting && !home && plan.arrival.epochS >= nowS && paths.destinationAtArrival) places.push({ when: "arrival", label: `${name(plan.destinationBodyId)} at arrival`, frameBodyId: plan.originBodyId, position: paths.destinationAtArrival });
    if (home && paths.nodes[0] && plan.departure.epochS >= nowS) {
      places.push({ when: "departure", label: `${name(plan.originBodyId)} at departure`, frameBodyId: plan.destinationBodyId, position: paths.nodes[0].aboutDestination.map((x, k) => x - paths.nodes[0]!.aboutOrigin[k]!) as unknown as RelativePoint });
    }
    plans.push({
      key: `${m.id}:${m.planRevision}`, places, nodes, committed: m.committed,
      legs: legs([plan.originBodyId, paths.aboutOrigin], [plan.destinationBodyId, paths.aboutDestination]),
    });
  }
  if (proposal && names.has(proposal.referenceBodyId)) {
    proposal.burns.forEach((burn, i) => {
      const { orbit, last } = { orbit: burn.after, last: i === proposal.burns.length - 1 };
      const about = orbit.referenceBodyId;
      const points = conicPoints(orbit, 180, orbit.sphereOfInfluenceM ?? (orbit.periapsisRadiusM !== null ? orbit.periapsisRadiusM * 40 : undefined));
      // the final orbit is drawn clearly, the ones on the way to it faintly
      if (names.has(about)) plans.push({ key: `orbit-change:${i}`, legs: legs([about, points]), places: [], nodes: [], committed: last });
    });
  }
  return craft.length || plans.length ? { craft, plans } : undefined;
}
