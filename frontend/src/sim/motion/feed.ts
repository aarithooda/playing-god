// Turns what the backend reported (a state, and for a step the events it produced) into the buffer's input. Pure.
import type { ContactFrameDto, SimulationEventDto } from "../../api/types";
import type { SimulationView } from "../viewModel";
import type { MotionSample } from "./MotionBuffer";

/** Bodies named by the events of one step: they were removed, merged or created by a collision, so their motion is not continuous. */
export function cutIdsOf(events: readonly SimulationEventDto[]): Set<string> {
  const ids = new Set<string>();
  for (const e of events) {
    // a contact that stopped the simulation left the pair exactly where it touched, on the path it was flying: the arc up to there is
    // smooth. A stage that drops off takes the velocity it had, so the spacecraft flies on unchanged. A burn changes a spacecraft's
    // velocity inside the step: that arc is not smooth.
    if (e.type === "contact" || e.type === "separation") continue;
    for (const id of e.bodyIds) ids.add(id);
    if (e.type === "merger") ids.add(e.resultBodyId);
    else if (e.type === "collision") for (const id of [...e.survivingBodyIds, ...e.createdBodyIds, ...e.removedBodyIds]) ids.add(id);
  }
  return ids;
}

/**
 * The authoritative states INSIDE a step that resolved contacts (D-072), oldest first, strictly between `startS` and the step's end, and the
 * events they cover. At each contact the bodies arrive (`before`), then the outcome takes over (`after`: the pair is discontinuous there and
 * nowhere else), so the approach is drawn up to the touch and debris is drawn only from the touch on.
 */
export function contactSamples(view: SimulationView, events: readonly SimulationEventDto[], frames: readonly ContactFrameDto[] | undefined, startS: number): { via: MotionSample[]; covered: Set<string> } {
  const via: MotionSample[] = [];
  const covered = new Set<string>();
  const primary = new Map(view.bodies.map((b) => [b.id, b.spacecraft?.orbit ? b.spacecraft.orbit.referenceBodyId : b.primaryId]));
  const bodies = (points: ContactFrameDto["before"]): MotionSample["bodies"] => points.map((b) => ({
    id: b.id, massKg: b.massKg, p: [b.positionM.x, b.positionM.y, b.positionM.z], v: [b.velocityMPerS.x, b.velocityMPerS.y, b.velocityMPerS.z],
    ...(primary.get(b.id) === undefined ? {} : { primaryId: primary.get(b.id)! }),
  }));
  let last = startS;
  for (const f of frames ?? []) {
    if (!(f.contactTimeS > last) || !(f.resolvedTimeS > f.contactTimeS) || !(f.resolvedTimeS < view.simulationTimeS)) continue;
    via.push({ t: f.contactTimeS, bodies: bodies(f.before) });
    via.push({ t: f.resolvedTimeS, bodies: bodies(f.after), cut: cutIdsOf(events.filter((e) => f.eventIds.includes(e.id))) });
    for (const id of f.eventIds) covered.add(id);
    last = f.resolvedTimeS;
  }
  return { via, covered };
}

export function toMotionSample(view: SimulationView, events: readonly SimulationEventDto[] = []): MotionSample {
  const cut = cutIdsOf(events);
  return {
    t: view.simulationTimeS,
    bodies: view.bodies.map((b) => ({
      id: b.id,
      massKg: b.massKg,
      p: [b.positionM.x, b.positionM.y, b.positionM.z],
      v: [b.velocityMPerS.x, b.velocityMPerS.y, b.velocityMPerS.z],
      // a spacecraft rides on the body it orbits NOW (the backend's reference body), so its fast orbit is interpolated about it
      ...(b.spacecraft?.orbit ? { primaryId: b.spacecraft.orbit.referenceBodyId } : b.primaryId === undefined ? {} : { primaryId: b.primaryId }),
    })),
    ...(cut.size ? { cut } : {}),
  };
}
