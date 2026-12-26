// The launch-window chart ("porkchop plot") as pure functions: contour levels, colours, axis ticks and the cell under the pointer.
// The values are the backend's survey; nothing here computes a transfer.
import type { SurveyTable, TransferWindowsDto } from "../../api/types";
import type { Calendar } from "../calendar";

const DAY = 86400;

export type Metric = "total" | "c3" | "arrival";

export const METRICS: Record<Metric, { label: string; unit: string; scale: number; table: (w: TransferWindowsDto) => SurveyTable }> = {
  total: { label: "Total delta-v", unit: "km/s", scale: 1e-3, table: (w) => w.totalDeltaVMPerS },
  c3: { label: "Launch energy C3", unit: "km²/s²", scale: 1e-6, table: (w) => w.c3M2PerS2 },
  arrival: { label: "Arrival excess speed", unit: "km/s", scale: 1e-3, table: (w) => w.arrivalExcessSpeedMPerS },
};

/** 1, 2 or 5 times a power of ten, at least `x`. */
export function niceStep(x: number): number {
  const p = 10 ** Math.floor(Math.log10(x));
  const m = x / p;
  return (m <= 1.0000001 ? 1 : m <= 2.0000001 ? 2 : m <= 5.0000001 ? 5 : 10) * p;
}

/** The levels between the colour bands: close together near the cheapest transfer, wider above it. In the metric's display unit. */
export function levels(minimum: number, quadratic: boolean): number[] {
  const step = niceStep(minimum * (quadratic ? 0.12 : 0.06));
  const first = Math.floor(minimum / step + 1e-9) + 1;
  return [0, 1, 2, 4, 6, 9, 14, 22].map((k) => Number(((first + k) * step).toPrecision(12)));
}

export function minimumOf(table: SurveyTable): number | null {
  let least = Infinity;
  for (const row of table) for (const x of row) if (x !== null && x < least) least = x;
  return Number.isFinite(least) ? least : null;
}

// One hue, by lightness. What matters is cheap, so cheap stands out from the panel and expensive recedes into it: light on the dark
// theme, dark on the light one. Steps of the validated blue ramp of the design notes; the last band is the surface-near end.
const RAMP_DARK = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#123f7a", "#102b50", "#0f1c30"];
const RAMP_LIGHT = ["#0e3d7e", "#1757ac", "#2370cd", "#338ced", "#6aabf1", "#9dc8f7", "#bcd8f7", "#d6e6f7", "#e9f0f6"];
export const ramp = (light: boolean): readonly string[] => (light ? RAMP_LIGHT : RAMP_DARK);

/** Which colour band a value falls in: 0 = below the first level. */
export function bandOf(value: number, limits: readonly number[]): number {
  let k = 0;
  while (k < limits.length && value >= limits[k]!) k++;
  return k;
}

/** Bilinear value of a table at fractional indices, or null next to a hole. */
export function sample(table: SurveyTable, row: number, column: number): number | null {
  const j = Math.min(table.length - 2, Math.max(0, Math.floor(row))), k = Math.min(table[0]!.length - 2, Math.max(0, Math.floor(column)));
  const a = table[j]![k]!, b = table[j]![k + 1]!, c = table[j + 1]![k]!, d = table[j + 1]![k + 1]!;
  if (a === null || b === null || c === null || d === null) return null;
  const y = row - j, x = column - k;
  return (a * (1 - x) + b * x) * (1 - y) + (c * (1 - x) + d * x) * y;
}

/** RGBA pixels of the banded chart, first row at the top (longest flight). Holes stay transparent. */
export function paint(table: SurveyTable, limits: readonly number[], scale: number, colours: readonly string[], width: number, height: number): Uint8ClampedArray {
  const rgb = colours.map((c) => [parseInt(c.slice(1, 3), 16), parseInt(c.slice(3, 5), 16), parseInt(c.slice(5, 7), 16)] as const);
  const out = new Uint8ClampedArray(width * height * 4);
  const rows = table.length - 1, columns = table[0]!.length - 1;
  for (let y = 0; y < height; y++) {
    const row = rows * (1 - y / Math.max(height - 1, 1));
    for (let x = 0; x < width; x++) {
      const v = sample(table, row, (columns * x) / Math.max(width - 1, 1));
      if (v === null) continue;
      const c = rgb[bandOf(v * scale, limits)]!;
      const i = 4 * (y * width + x);
      out[i] = c[0];
      out[i + 1] = c[1];
      out[i + 2] = c[2];
      out[i + 3] = 255;
    }
  }
  return out;
}

export interface Tick {
  value: number;
  label: string;
}

/** Ticks of a span of days: round numbers, about `count` of them. `value` is in seconds. */
export function dayTicks(fromS: number, toS: number, count: number): Tick[] {
  const step = niceStep((toS - fromS) / DAY / count);
  const digits = Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
  const out: Tick[] = [];
  for (let k = Math.ceil(fromS / DAY / step - 1e-9); k * step * DAY <= toS * (1 + 1e-12); k++) out.push({ value: k * step * DAY, label: (k * step).toFixed(digits) });
  return out;
}

const MONTH_STEPS = [1, 2, 3, 6, 12, 24, 60, 120, 240, 600, 1200];

/** Ticks at the first of a month, about `count` of them; for spans too short for months, null (use days from now). */
export function dateTicks(fromS: number, toS: number, count: number, calendar: Calendar): Tick[] | null {
  const months = (toS - fromS) / DAY / 30.44;
  if (months < count) return null;
  const step = MONTH_STEPS.find((m) => months / m <= count) ?? 1200;
  const start = calendar.iso(fromS);
  if (start === null) return null;
  const y0 = Number(start.slice(0, 4)), m0 = Number(start.slice(5, 7)) - 1;
  const out: Tick[] = [];
  for (let k = Math.ceil((y0 * 12 + m0) / step) * step; out.length < 60; k += step) {
    const value = calendar.parse(`${String(Math.floor(k / 12)).padStart(4, "0")}-${String((k % 12) + 1).padStart(2, "0")}-01`);
    if (value === null || value > toS) break;
    if (value < fromS) continue;
    const text = calendar.date(value)!.split(" ");
    out.push({ value, label: step >= 12 ? text[2]! : `${text[1]} ${text[2]}` });
  }
  return out;
}

/** A transfer the user chose on the chart or from the list. */
export interface ChosenTransfer {
  departureS: number;
  arrivalS: number;
  c3M2PerS2: number;
  arrivalExcessSpeedMPerS: number;
  departureDeltaVMPerS: number;
  insertionDeltaVMPerS: number;
  totalDeltaVMPerS: number;
  parkingPlane: { inclinationDeg: number; raanDeg: number };
  /** Its place in the list of best windows, or null for a point picked on the chart. */
  opportunity: number | null;
  /** The body flown past on the way, and when. */
  via?: { bodyId: string; flybyS: number } | null;
}

/** The transfer of a grid cell; null at a hole. */
export function transferAt(w: TransferWindowsDto, row: number, column: number): ChosenTransfer | null {
  const at = (t: SurveyTable) => t[row]?.[column] ?? null;
  const c3 = at(w.c3M2PerS2), arrival = at(w.arrivalExcessSpeedMPerS), out = at(w.departureDeltaVMPerS), into = at(w.insertionDeltaVMPerS);
  const total = at(w.totalDeltaVMPerS), i = at(w.parkingInclinationDeg), raan = at(w.parkingRaanDeg);
  if (c3 === null || arrival === null || out === null || into === null || total === null || i === null || raan === null) return null;
  const departureS = w.departuresS[column]!;
  return {
    departureS, arrivalS: departureS + w.flightTimesS[row]!, c3M2PerS2: c3, arrivalExcessSpeedMPerS: arrival, departureDeltaVMPerS: out,
    insertionDeltaVMPerS: into, totalDeltaVMPerS: total, parkingPlane: { inclinationDeg: i, raanDeg: raan }, opportunity: null,
  };
}

export function transferOf(w: TransferWindowsDto, opportunity: number): ChosenTransfer {
  const o = w.opportunities[opportunity]!;
  const { departureS, arrivalS, c3M2PerS2, arrivalExcessSpeedMPerS, departureDeltaVMPerS, insertionDeltaVMPerS, totalDeltaVMPerS, parkingPlane } = o;
  return { departureS, arrivalS, c3M2PerS2, arrivalExcessSpeedMPerS, departureDeltaVMPerS, insertionDeltaVMPerS, totalDeltaVMPerS, parkingPlane, opportunity };
}

/** How long before the departure to stop an advance: time to build and plan, but not a long wait in the parking orbit (which is slow to
 * simulate and lets the orbit drift from the plan). */
export function leadTime(flightTimeS: number): number {
  return Math.min(DAY, 0.05 * flightTimeS);
}
