// The picture of the routes past another planet, as pure functions: the orbits and the two arcs of a route seen from above the plane of the
// origin's orbit. Every point is the backend's; here they are only turned, scaled and labelled.
import type { DirectRouteDto, FlybyRouteDto, FlybyRoutesDto } from "../../api/types";
import type { ChosenTransfer } from "./porkchop";

type P3 = readonly [number, number, number];
type P2 = [number, number];

const dot = (a: P3, b: P3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a: P3, b: P3): P3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = (a: P3): P3 => {
  const n = Math.hypot(...a) || 1;
  return [a[0] / n, a[1] / n, a[2] / n];
};

/** Seen from the side from which the origin circles anticlockwise, with the simulation's x axis to the right as far as the plane allows. */
export function view(orbit: readonly P3[]): (p: P3) => P2 {
  const quarter = orbit[Math.floor(orbit.length / 4)] ?? [0, 1, 0], up = unit(cross(orbit[0] ?? [1, 0, 0], quarter));
  const along: P3 = Math.abs(up[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0], rest = dot(along, up);
  const right = unit([along[0] - rest * up[0], along[1] - rest * up[1], along[2] - rest * up[2]]), ahead = cross(up, right);
  return (p) => [dot(p, right), dot(p, ahead)];
}

export interface RouteMark {
  kind: "origin" | "via" | "destination";
  bodyId: string;
  at: P2;
  /** Where its label goes: beside the mark on the outer side, and moved up or down where two would lie on top of one another. */
  label: { x: number; y: number; anchor: "start" | "end" };
}

export interface RouteDrawing {
  /** The primary. */
  centre: P2;
  orbits: { bodyId: string; path: string }[];
  /** To the flyby and on from there; one arc for the direct way. Each with an arrow half-way along it (degrees, clockwise from the right). */
  arcs: { path: string; arrow: { at: P2; angle: number } }[];
  marks: RouteMark[];
}

/** Pixels between two labels one above the other, and what a name with its date takes. */
const LINE = 13, LABEL = 140;

/** Everything in pixels of a picture `width` by `height`, y downwards. */
export function drawRoute(survey: FlybyRoutesDto, route: FlybyRouteDto | DirectRouteDto, width: number, height: number, margin = 16): RouteDrawing {
  const via = "viaBodyId" in route ? route.viaBodyId : null;
  const ids = [survey.originBodyId, ...(via ? [via] : []), survey.destinationBodyId];
  const look = view(survey.orbitsM[survey.originBodyId] ?? []);
  const flat = ids.map((id) => ({ bodyId: id, points: (survey.orbitsM[id] ?? []).map(look) }));
  const arcs = route.pathM.map((leg) => leg.map(look));
  const all = [...flat, ...arcs.map((points) => ({ points }))].flatMap((o) => o.points);
  const reach = (k: 0 | 1) => [Math.min(0, ...all.map((p) => p[k])), Math.max(0, ...all.map((p) => p[k]))] as const;
  const [x0, x1] = reach(0), [y0, y1] = reach(1);
  const scale = Math.min((width - 2 * margin) / (x1 - x0 || 1), (height - 2 * margin) / (y1 - y0 || 1));
  const at = (p: P2): P2 => [width / 2 + scale * (p[0] - (x0 + x1) / 2), height / 2 - scale * (p[1] - (y0 + y1) / 2)];
  const line = (points: P2[], closed = false) => points.map((p, k) => `${k ? "L" : "M"}${at(p).map((x) => x.toFixed(1)).join(" ")}`).join("") + (closed ? "Z" : "");
  const centre = at([0, 0]);
  const stops = [arcs[0]![0]!, ...arcs.map((arc) => arc[arc.length - 1]!)];
  const marks = stops.map((p, k): RouteMark => {
    const kind = k === 0 ? "origin" : k === stops.length - 1 ? "destination" : "via";
    const q = at(p), right = q[0] >= centre[0] ? q[0] + LABEL <= width : q[0] < LABEL; // outwards, unless the picture ends there
    return { kind, bodyId: ids[k]!, at: q, label: { x: q[0] + (right ? 9 : -9), y: q[1], anchor: right ? "start" : "end" } };
  });
  // labels on the same side keep a line's distance, in the order of their marks
  for (const side of ["start", "end"] as const) {
    const column = marks.filter((m) => m.label.anchor === side).sort((a, b) => a.label.y - b.label.y);
    for (let k = 1; k < column.length; k += 1) {
      const above = column[k - 1]!.label, here = column[k]!.label;
      if (Math.abs(above.x - here.x) < 90) here.y = Math.max(here.y, above.y + LINE);
    }
  }
  return {
    centre, marks, orbits: flat.map((o) => ({ bodyId: o.bodyId, path: line(o.points, true) })),
    arcs: arcs.map((points) => {
      const middle = Math.floor(points.length / 2), a = at(points[middle - 1]!), b = at(points[middle]!);
      return { path: line(points), arrow: { at: b, angle: (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI } };
    }),
  };
}

/** A route, or the direct way (index -1) of the same survey, as the transfer to fly. */
export function choiceOf(survey: FlybyRoutesDto, index: number): ChosenTransfer | null {
  const o = index < 0 ? survey.direct : survey.routes[index] ?? null;
  if (!o) return null;
  const { departureS, arrivalS, c3M2PerS2, arrivalExcessSpeedMPerS, departureDeltaVMPerS, insertionDeltaVMPerS, totalDeltaVMPerS, parkingPlane } = o;
  return {
    departureS, arrivalS, c3M2PerS2, arrivalExcessSpeedMPerS, departureDeltaVMPerS, insertionDeltaVMPerS, totalDeltaVMPerS, parkingPlane, opportunity: index,
    via: "viaBodyId" in o ? { bodyId: o.viaBodyId, flybyS: o.flybyS } : null,
  };
}
