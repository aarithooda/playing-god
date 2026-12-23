import { useEffect, useMemo, useRef, useState } from "react";
import type { ScopedClient } from "../../api/client";
import type { VisualEventDto } from "../../api/types";
import type { CollisionEffectInput, SurfaceMarkInput } from "../../render/contract";
import type { CollisionEventView, EventView } from "../viewModel";
import { burstStrength } from "./burst";
import { appearanceStyle } from "./materialAppearance";

/** Display size of a surface mark (radians of arc): a display constant, not a crater size (crater size is not modelled). */
export const SURFACE_MARK_DISPLAY_RAD = 0.05;
/** Newest impacts drawn at once; the rest of a cascade is still in the event list and in the bodies. */
export const MAX_EFFECTS = 8;
export const EFFECT_LABEL = "visual effect";

/** A body at the displayed time (live state or a history frame). */
export interface BodyPoint {
  id: string;
  positionM: { x: number; y: number; z: number };
  radiusM: number;
}

export interface EffectsInput {
  client: ScopedClient;
  events: readonly EventView[];
  bodies: readonly BodyPoint[];
  /** The displayed simulation time when no motion buffer drives the scene (history view). */
  displayTimeS: number | null;
  enabled: boolean;
}

export interface EffectsOutput {
  effects: CollisionEffectInput[];
  marks: SurfaceMarkInput[];
}

const DESTROYED = new Set(["catastrophic_disruption", "super_catastrophic_disruption"]);

/** The body an impact is drawn on: the struck body while it exists, otherwise the largest thing the impact left (listed first). */
export function anchorOf(event: Pick<CollisionEventView, "survivingBodyIds" | "createdBodyIds">, struckId: string): string | null {
  if (event.survivingBodyIds.includes(struckId)) return struckId;
  return event.survivingBodyIds[0] ?? event.createdBodyIds[0] ?? null;
}

export function effectOf(universeId: string, event: CollisionEventView, d: VisualEventDto, bodies: ReadonlyMap<string, BodyPoint>, displayTimeS: number, live: boolean): CollisionEffectInput {
  const anchorBodyId = anchorOf(event, d.impactSite.bodyId);
  const n = d.impactSite.normalWorld;
  const radiusM = (anchorBodyId ? bodies.get(anchorBodyId)?.radiusM : undefined) ?? 1e6;
  const c = d.impactSite.centerWorldAtContactM;
  return {
    key: `${universeId}:${event.id}`, eventId: event.id, contactTimeS: d.timeS, displayTimeS, live, anchorBodyId,
    anchorM: (anchorBodyId ? bodies.get(anchorBodyId)?.positionM : undefined) ?? { x: c.x - n.x * radiusM, y: c.y - n.y * radiusM, z: c.z - n.z * radiusM },
    anchorRadiusM: radiusM, normal: n, allAround: DESTROYED.has(event.outcome), strength: burstStrength(event.specificImpactEnergyJPerKg),
    colorHex: appearanceStyle(d.materialAppearance[d.impactSite.bodyId]).colorHex, label: EFFECT_LABEL,
  };
}

/** Turns collision events into renderer inputs: which impacts to draw, on which body and how strong. The canvas decides WHEN, from its own
 *  displayed time. Reads only the backend's description of each event; derives no outcome and never writes to the simulation. */
export function useCollisionEffects({ client, events, bodies, displayTimeS, enabled }: EffectsInput): EffectsOutput {
  const universe = `${client.scope.universeId}#${client.scope.activationEpoch}`;
  const [visuals, setVisuals] = useState<ReadonlyMap<string, VisualEventDto | null>>(new Map());
  const requested = useRef(new Set<string>());
  /** Events that already existed when this view first loaded: their moment is past, so they are drawn only if the user seeks back over them. */
  const old = useRef<ReadonlySet<string> | null>(null);
  const generation = useRef(0); // changes with the universe: a late answer for another universe is dropped

  const collisions = useMemo(() => events.filter((e): e is CollisionEventView => e.type === "collision").slice(-MAX_EFFECTS), [events]);

  useEffect(() => {
    generation.current += 1;
    setVisuals(new Map());
    requested.current = new Set();
    old.current = null;
  }, [universe]);

  if (enabled && old.current === null) old.current = new Set(events.map((e) => e.id));

  useEffect(() => {
    if (!enabled) return;
    const mine = generation.current;
    for (const { id } of collisions) {
      if (requested.current.has(id)) continue;
      requested.current.add(id);
      client.getCollisionVisual(id).then(
        (d) => generation.current === mine && setVisuals((m) => new Map(m).set(id, d)),
        () => generation.current === mine && setVisuals((m) => new Map(m).set(id, null)), // a plain merge or a dropped record: nothing to draw
      );
    }
  }, [client, collisions, enabled, universe]);

  return useMemo(() => {
    const effects: CollisionEffectInput[] = [];
    const marks: SurfaceMarkInput[] = [];
    if (!enabled || displayTimeS === null) return { effects, marks };
    const byId = new Map(bodies.map((b) => [b.id, b] as const));
    for (const event of collisions) {
      const d = visuals.get(event.id);
      if (!d) continue;
      effects.push(effectOf(client.scope.universeId, event, d, byId, displayTimeS, !old.current?.has(event.id)));
      if (displayTimeS >= d.timeS && byId.has(d.impactSite.bodyId)) {
        marks.push({
          key: `${client.scope.universeId}:${event.id}:site`, bodyId: d.impactSite.bodyId, centerLocal: d.impactSite.centerLocal,
          angularRadiusRad: SURFACE_MARK_DISPLAY_RAD, colorHex: appearanceStyle(d.materialAppearance[d.impactSite.bodyId]).colorHex,
        });
      }
    }
    return { effects, marks };
  }, [enabled, displayTimeS, bodies, collisions, visuals, client.scope.universeId]);
}
