// What is known to happen at a known time: planned burns and the milestones of committed missions. Every time is the backend's. Used to
// offer places to advance to, and to say what comes next in a mission.
import type { ManeuverDto, MissionDto } from "../../api/types";

/** An advance to a burn stops this long before it, so that the burn itself can be watched. */
export const BEFORE_BURN_S = 60;

export interface Milestone {
  key: string;
  /** What is there, as it reads after "advance to". */
  label: string;
  /** The same, where the spacecraft or the mission is plain from the context (on the mission's own card). */
  shortLabel: string;
  /** The time to advance to. */
  timeS: number;
  missionId: string | null;
}

const burnName = (m: ManeuverDto) =>
  m.role === "departure" ? "departure burn" : m.role === "insertion" ? "insertion burn" : m.role === "arrival" ? "arrival burn" : m.role === "correction" ? "course correction" : m.label ? `burn (${m.label})` : "burn";

/** Upcoming milestones after `nowS`, soonest first. */
export function milestones(missions: readonly MissionDto[], maneuvers: readonly ManeuverDto[], bodyName: (id: string) => string, nowS: number): Milestone[] {
  const out: Milestone[] = [];
  for (const m of maneuvers) {
    if (m.status !== "planned" || m.role === "observation") continue; // an observation is no burn; its mission announces the arrival
    out.push({ key: `burn:${m.id}`, label: `the ${burnName(m)} of ${bodyName(m.spacecraftId)}`, shortLabel: `the ${burnName(m)}`, timeS: m.startS - BEFORE_BURN_S, missionId: m.missionId });
  }
  for (const m of missions) {
    if (!m.committed || m.plan === null || (m.status !== "planned" && m.status !== "in_progress")) continue;
    const place = bodyName(m.destinationBodyId);
    if (m.objective.type === "flyby") out.push({ key: `arrival:${m.id}`, label: `the closest approach to ${place}`, shortLabel: "the closest approach", timeS: m.plan.arrival.epochS, missionId: m.id });
    else out.push({ key: `end:${m.id}`, label: `the outcome of ${m.name}`, shortLabel: "the outcome", timeS: m.plan.trajectoryEndS, missionId: m.id });
  }
  return out.filter((t) => t.timeS > nowS + 1).sort((a, b) => a.timeS - b.timeS);
}

export interface MissionStop {
  key: string;
  label: string;
  timeS: number;
  state: "done" | "next" | "ahead";
}

/** The stops of one mission's plan in order. Before a plan is committed nothing has been done, whatever the time. */
export function missionStops(mission: MissionDto, nowS: number): MissionStop[] {
  const plan = mission.plan;
  if (!plan) return [];
  const stops: Omit<MissionStop, "state">[] = [
    { key: "departure", label: "Departure burn", timeS: plan.departure.ignitionS },
    ...plan.corrections.map((c, i) => ({ key: `correction:${i}`, label: "Course correction", timeS: c.epochS })),
    plan.insertion ? { key: "arrival", label: plan.kind === "rendezvous" ? "Arrival burn" : "Insertion burn", timeS: plan.insertion.ignitionS } : { key: "arrival", label: "Closest approach", timeS: plan.arrival.epochS },
    ...(mission.objective.type === "flyby" ? [] : [{ key: "end", label: "Outcome checked", timeS: plan.trajectoryEndS }]), // a flyby is judged at the closest approach
  ];
  stops.sort((a, b) => a.timeS - b.timeS);
  const over = mission.status === "completed" || mission.status === "failed";
  const next = stops.findIndex((s) => s.timeS > nowS);
  return stops.map((s, i) => ({ ...s, state: mission.committed && s.timeS <= nowS ? "done" : i === next && !over ? "next" : "ahead" }));
}

/** Whether the spacecraft coasts towards its destination now: the time in which its course can be checked and corrected. */
export function canCorrect(mission: MissionDto, nowS: number): boolean {
  const plan = mission.plan;
  return plan !== null && mission.committed && mission.status === "in_progress"
    && nowS > plan.departure.cutoffS && nowS < (plan.insertion?.ignitionS ?? plan.arrival.epochS);
}
