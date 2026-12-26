// Display formatting for the mission-design panels. Values come from the backend in SI; these only choose a readable unit.

const DAY = 86400;

/** A length with a unit chosen for reading: m, km or thousand km. Three to four significant figures. */
export function formatLength(m: number | null | undefined): string {
  if (m === null || m === undefined || !Number.isFinite(m)) return "—";
  const a = Math.abs(m);
  if (a < 999.5) return `${Number(m.toPrecision(3))} m`; // 999.9998 m reads "1 km"
  if (a < 1e7) return `${(m / 1000).toLocaleString("en-US", { maximumFractionDigits: a < 1e5 ? 2 : 1 })} km`;
  return `${(m / 1000).toLocaleString("en-US", { maximumFractionDigits: 0 })} km`;
}

/** How closely a search met its target. Below a millimetre the number says nothing about the flight. */
export function formatResidual(m: number): string {
  return Math.abs(m) < 1e-3 ? "less than 1 mm" : formatLength(m);
}

export function formatSpeed(mPerS: number | null | undefined): string {
  if (mPerS === null || mPerS === undefined || !Number.isFinite(mPerS)) return "—";
  const a = Math.abs(mPerS);
  if (a >= 1000) return `${(mPerS / 1000).toLocaleString("en-US", { minimumFractionDigits: 3, maximumFractionDigits: 3 })} km/s`;
  return `${Number(mPerS.toPrecision(4))} m/s`;
}

export function formatMass(kg: number | null | undefined): string {
  if (kg === null || kg === undefined || !Number.isFinite(kg)) return "—";
  if (Math.abs(kg) >= 1e6) return `${Number((kg / 1000).toPrecision(4)).toLocaleString("en-US")} t`;
  return `${kg.toLocaleString("en-US", { maximumFractionDigits: Math.abs(kg) < 100 ? 2 : 0 })} kg`;
}

/** A span of simulated time: seconds, minutes, hours or days, two parts at most ("3 d 23 h", "1 h 32 min"). */
export function formatSpan(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "—";
  const s = Math.abs(seconds);
  const sign = seconds < 0 ? "−" : "";
  if (s < 59.95) return `${sign}${Number(s.toPrecision(3))} s`;
  // rounded to the smaller unit first, so that it never reads "59 min 60 s" or "1 d 24 h"
  const whole = Math.round(s), minutes = Math.round(s / 60), hours = Math.round(s / 3600);
  if (whole < 3600) return `${sign}${Math.floor(whole / 60)} min ${whole % 60} s`;
  if (minutes < 1440) return `${sign}${Math.floor(minutes / 60)} h ${minutes % 60} min`;
  return `${sign}${Math.floor(hours / 24)} d ${hours % 24} h`;
}

/** A body's name without what it stands for: "Jupiter (system barycentre)" is Jupiter in a list or beside a point. */
export const plainName = (name: string): string => name.replace(/\s*\([^()]*\)$/, "") || name;

/** How long a flight takes, for comparing flights: hours for a hop between moons, days, and years for the outer planets. */
export function formatFlight(seconds: number): string {
  const days = seconds / DAY;
  return days < 10 ? formatSpan(seconds) : days < 1000 ? `${Math.round(days)} d` : `${(days / 365.25).toFixed(1)} years`;
}

/** "T − 1 h 32 min" before an epoch, "T + 4 min 10 s" after it. */
export function formatCountdown(epochS: number, nowS: number): string {
  const d = epochS - nowS;
  return d >= 0 ? `T − ${formatSpan(d)}` : `T + ${formatSpan(-d)}`;
}

export function formatAngle(deg: number | null | undefined): string {
  if (deg === null || deg === undefined || !Number.isFinite(deg)) return "—";
  return `${Number(deg.toFixed(3))}°`;
}

/** A quantity that can be many orders of magnitude below one, two figures: "0.031", or "2.2" and the power of ten it is multiplied by. */
export function splitSmall(x: number): { digits: string; power: number | null } {
  if (x === 0 || Math.abs(x) >= 0.01) return { digits: String(Number(x.toPrecision(2))), power: null };
  const [digits, power] = x.toExponential(1).split("e") as [string, string];
  return { digits, power: Number(power) };
}

/** How fast an orbit's plane or long axis turns. */
export function formatDrift(degPerDay: number | null | undefined): string {
  if (degPerDay === null || degPerDay === undefined || !Number.isFinite(degPerDay)) return "—";
  const a = Math.abs(degPerDay);
  if (a < 5e-4) return a === 0 ? "0° a day" : "less than 0.001° a day";
  return `${degPerDay < 0 ? "−" : "+"}${a.toFixed(a < 10 ? 3 : 1)}° a day`;
}

/** Parses a user-typed number; empty or non-numeric text is null. */
export function parseNumber(text: string): number | null {
  const t = text.trim().replace(/,/g, "");
  if (t === "") return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
}
