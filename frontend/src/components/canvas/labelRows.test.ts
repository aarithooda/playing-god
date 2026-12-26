import { describe, expect, it } from "vitest";
import { labelRow } from "./labelRows";

describe("labelRow: name tags of spacecraft that are close together on screen", () => {
  it("stays beside its marker while nothing is near", () => {
    expect(labelRow({ x: 100, y: 100 }, [])).toBe(0);
    expect(labelRow({ x: 100, y: 100 }, [{ x: 100, y: 130 }, { x: 300, y: 100 }])).toBe(0);
  });

  it("goes one row down for every tag already in its place", () => {
    expect(labelRow({ x: 100, y: 100 }, [{ x: 101, y: 100 }])).toBe(1);
    expect(labelRow({ x: 100, y: 100 }, [{ x: 101, y: 100 }, { x: 99, y: 102 }])).toBe(2);
  });

  it("does not take part when a marker is behind the camera", () => {
    expect(labelRow(null, [{ x: 0, y: 0 }])).toBe(0);
    expect(labelRow({ x: 100, y: 100 }, [null])).toBe(0);
  });
});
