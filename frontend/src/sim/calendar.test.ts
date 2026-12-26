import { describe, expect, it } from "vitest";
import { calendarFor } from "./calendar";

const DAY = 86400;

describe("calendar dates", () => {
  const c = calendarFor("J2000.0")!;

  it("t = 0 is noon on 1 January 2000", () => {
    expect(c.dateTime(0)).toBe("1 Jan 2000, 12:00");
    expect(c.iso(0)).toBe("2000-01-01");
    expect(c.parse("2000-01-01")).toBe(0);
  });

  it("agrees with known Julian dates (J2000.0 is JD 2451545.0)", () => {
    expect(c.date((2459215 - 2451545) * DAY)).toBe("31 Dec 2020"); // JD 2459215.0 = 2020-12-31 12:00
    expect(c.parse("2026-12-25")).toBe((2461400 - 2451545) * DAY); // JD 2461400.0 = 2026-12-25 12:00
  });

  it("goes there and back, before the epoch too, and refuses what is not a date", () => {
    for (const day of ["1969-07-20", "2003-06-07", "2100-02-28"]) expect(c.iso(c.parse(day)!)).toBe(day);
    expect(c.parse("2001-02-29")).toBeNull();
    expect(c.parse("soon")).toBeNull();
  });

  it("says nothing where a calendar has no meaning", () => {
    expect(calendarFor(null)).toBeNull();
    expect(calendarFor("illustrative")).toBeNull();
    expect(c.date(1e16)).toBeNull();
  });
});
