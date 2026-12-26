import { describe, expect, it } from "vitest";
import { parseTransferWindows } from "../../api/parse";
import real from "../../test/flightWire.json";
import { calendarFor } from "../calendar";
import { bandOf, dateTicks, dayTicks, levels, METRICS, minimumOf, niceStep, paint, ramp, sample, transferAt, transferOf } from "./porkchop";

const survey = parseTransferWindows(real.windows);
const DAY = 86400;

describe("launch-window chart", () => {
  it("draws the levels close together just above the cheapest transfer", () => {
    expect(levels(6.2, false)).toEqual([6.5, 7, 7.5, 8.5, 9.5, 11, 13.5, 17.5]);
    expect(levels(8.63, true)[0]).toBe(10);
    for (const m of [0.013, 1, 4.999, 5, 312]) {
      const l = levels(m, false);
      expect(l[0]!).toBeGreaterThan(m);
      expect([...l].sort((a, b) => a - b)).toEqual(l);
    }
    expect([0.07, 1, 1.4, 3, 7].map(niceStep)).toEqual([0.1, 1, 2, 5, 10]);
  });

  it("has one more colour than levels, monotone in lightness in both themes", () => {
    const luminance = (c: string) => 0.2126 * parseInt(c.slice(1, 3), 16) + 0.7152 * parseInt(c.slice(3, 5), 16) + 0.0722 * parseInt(c.slice(5, 7), 16);
    for (const light of [false, true]) {
      const l = ramp(light).map(luminance);
      expect(l).toHaveLength(levels(1, false).length + 1);
      expect(l).toEqual([...l].sort((a, b) => (light ? a - b : b - a))); // cheap stands out from the panel in both
    }
  });

  it("interpolates between cells and leaves holes open", () => {
    const table = [[0, 10], [20, 30]];
    expect(sample(table, 0.5, 0.5)).toBe(15);
    expect(sample(table, 1, 1)).toBe(30);
    expect(sample([[0, null], [20, 30]], 0.1, 0.1)).toBeNull();
  });

  it("paints the longest flight at the top and the cheapest band where the values are least", () => {
    const px = paint([[1, 1], [9, 9]], [2, 5], 1, ["#000001", "#000002", "#000003"], 3, 3);
    expect([px[2], px[4 * 6 + 2]]).toEqual([3, 1]); // top left: the last row; bottom left: the first
    expect(paint([[null, 1], [1, 1]], [2], 1, ["#000001", "#000002"], 2, 2).filter((_, i) => i % 4 === 3).every((a) => a === 0)).toBe(true);
    expect(bandOf(2, [2, 5])).toBe(1);
  });

  it("puts date ticks on the first of a month and falls back to days for short spans", () => {
    const c = calendarFor("J2000.0")!;
    const ticks = dateTicks(c.parse("2001-01-20")!, c.parse("2003-03-01")!, 6, c)!;
    expect(ticks.map((t) => t.label)).toEqual(["Jul 2001", "Jan 2002", "Jul 2002", "Jan 2003"]);
    expect(c.iso(ticks[0]!.value)).toBe("2001-07-01");
    expect(dateTicks(0, 20 * DAY, 6, c)).toBeNull();
    expect(dayTicks(90 * DAY, 410 * DAY, 5).map((t) => t.label)).toEqual(["100", "200", "300", "400"]);
    expect(dayTicks(0, 1.1 * DAY, 5).map((t) => t.label)).toEqual(["0.0", "0.5", "1.0"]);
  });

  it("a chosen cell carries what the survey says there, a chosen window what the list says", () => {
    const t = transferAt(survey, 2, 5)!;
    expect(t.departureS).toBe(survey.departuresS[5]);
    expect(t.arrivalS - t.departureS).toBeCloseTo(survey.flightTimesS[2]!, 3);
    expect(t.totalDeltaVMPerS).toBe(survey.totalDeltaVMPerS[2]![5]);
    expect(t.parkingPlane.inclinationDeg).toBe(survey.parkingInclinationDeg[2]![5]);
    expect(transferAt(survey, 99, 0)).toBeNull();
    expect(transferOf(survey, 0)).toMatchObject({ opportunity: 0, departureS: survey.opportunities[0]!.departureS });
    expect(minimumOf(METRICS.total.table(survey))!).toBeGreaterThan(5000);
  });
});
