// The timing and size rules of an impact burst (pure). A burst is VISUAL ONLY: it says that and where bodies hit; it has no mass and is
// never read by the simulation. The outcome (what merged, what broke, where the debris went) is drawn from the backend's bodies.
//
// Clock: a burst starts when the DISPLAYED simulation time reaches the contact, then plays for a fixed wall-clock time. It freezes while the
// picture is paused, goes back to "not started" when the view seeks before the contact, and a contact that was already past when the view
// first saw it (a reload) is never replayed on its own.

export const BURST_LIFE_S = 2.6;

export interface BurstClock {
  /** Wall-clock seconds played; null = not started. */
  ageS: number | null;
  /** The displayed time has been seen before the contact (or the contact happened live), so reaching it starts the burst. */
  armed: boolean;
}

export function newBurstClock(live: boolean): BurstClock {
  return { ageS: null, armed: live };
}

/** Advance by one frame. Pure. */
export function stepBurst(clock: BurstClock, input: { displayTimeS: number; contactTimeS: number; deltaS: number; frozen: boolean }): BurstClock {
  if (input.displayTimeS < input.contactTimeS) return { ageS: null, armed: true };
  if (clock.ageS === null) return clock.armed ? { ageS: 0, armed: false } : clock;
  if (input.frozen || clock.ageS >= BURST_LIFE_S) return clock;
  return { ...clock, ageS: Math.min(BURST_LIFE_S, clock.ageS + Math.max(0, input.deltaS)) };
}

/** Is there anything to draw? */
export function burstVisible(clock: BurstClock): boolean {
  return clock.ageS !== null && clock.ageS < BURST_LIFE_S;
}

/** How big a burst is drawn, relative to the struck body: grows with the backend's specific impact energy, so a pebble does not look like a
 *  giant impact. The mapping itself is a display choice. */
export function burstStrength(specificImpactEnergyJPerKg: number): number {
  if (!(specificImpactEnergyJPerKg > 0)) return 0.3;
  return Math.min(1.3, Math.max(0.3, 0.35 + Math.log10(specificImpactEnergyJPerKg / 1e4) / 4));
}

/** mulberry32 seeded by an FNV-1a hash: the same event always gives the same spray. */
function randomOf(id: string): () => number {
  let a = 0x811c9dc5;
  for (let i = 0; i < id.length; i += 1) a = Math.imul(a ^ id.charCodeAt(i), 0x01000193) >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * Unit directions about +Y with a speed factor in w, `count` x 4 values: a hollow cone leaning away from the surface, or every direction
 * when the body was destroyed (`allAround`).
 */
export function sprayDirections(id: string, count: number, allAround: boolean): Float32Array {
  const next = randomOf(id);
  const out = new Float32Array(count * 4);
  for (let i = 0; i < count; i += 1) {
    const y = allAround ? next() * 2 - 1 : Math.cos(0.25 + 0.95 * next());
    const phi = next() * 2 * Math.PI;
    const s = Math.sqrt(Math.max(0, 1 - y * y));
    out.set([s * Math.cos(phi), y, s * Math.sin(phi), 0.25 + 0.75 * next() ** 1.6], i * 4);
  }
  return out;
}
