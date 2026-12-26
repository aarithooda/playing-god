// Calendar dates of simulated time. Only universes whose t = 0 is a stated epoch have them (the Solar System presets start at J2000.0,
// 2000-01-01 12:00 TDB); everywhere else simulated time is a plain duration. The dates are Barycentric Dynamical Time, about a minute
// ahead of the clock on the wall, which does not matter at the resolution shown.

const J2000_MS = Date.UTC(2000, 0, 1, 12);
/** JavaScript dates end 100 million days from 1970; beyond that no date is shown. */
const LIMIT_MS = 8.64e15;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export interface Calendar {
  /** "18 Feb 2000", or null when the time is outside what a calendar date can say. */
  date: (tS: number) => string | null;
  /** "18 Feb 2000, 14:05". */
  dateTime: (tS: number) => string | null;
  /** "2000-02-18" for a date input. */
  iso: (tS: number) => string | null;
  /** Simulated time of a "YYYY-MM-DD" date at 12:00, or null when it is not a date. */
  parse: (isoDate: string) => number | null;
}

function at(tS: number): Date | null {
  const ms = J2000_MS + tS * 1000;
  return Math.abs(ms) <= LIMIT_MS ? new Date(ms) : null;
}
const pad = (n: number) => String(n).padStart(2, "0");
const year = (y: number) => (y > 0 ? String(y) : `${1 - y} BC`);

const J2000: Calendar = {
  date: (tS) => {
    const d = at(tS);
    return d && `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${year(d.getUTCFullYear())}`;
  },
  dateTime: (tS) => {
    const d = at(tS);
    return d && `${J2000.date(tS)}, ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
  },
  iso: (tS) => {
    const d = at(tS);
    const y = d?.getUTCFullYear();
    return d && y !== undefined && y >= 0 && y <= 9999 ? `${String(y).padStart(4, "0")}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}` : null;
  },
  parse: (isoDate) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate.trim());
    if (!m) return null;
    const d = new Date(0);
    d.setUTCFullYear(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    d.setUTCHours(12);
    return d.getUTCMonth() === Number(m[2]) - 1 && d.getUTCDate() === Number(m[3]) ? (d.getTime() - J2000_MS) / 1000 : null;
  },
};

/** The calendar of a universe whose t = 0 is the epoch `epochLabel`; null when that is not a known epoch. */
export function calendarFor(epochLabel: string | null | undefined): Calendar | null {
  return epochLabel === "J2000.0" ? J2000 : null;
}
