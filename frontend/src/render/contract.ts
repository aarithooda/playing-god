// UI-0: the renderer integration boundary (plan section 11A).
//
// The 3D canvas consumes only defined inputs: bodies in display form (`SceneBody`), view options, and these
// trajectories. It owns every visual choice (displayed size, minimum on-screen size, materials, colours, camera,
// starfield). No other feature changes the renderer except through these inputs. Positions here are SI metres in the
// simulation frame; the renderer converts them with the current RenderTransform. Nothing in this file may import from
// `components/canvas/*`.

/**
 * D-064: display-only reference orbits of a Solar System preset. Not simulation state: the guides are J2000 osculating
 * ellipses, the outer-body markers and the main-belt sample move by two-body propagation of JPL elements, and none of
 * it is ever sent to the backend. Absent = the canvas is drawn as before.
 */
export interface ReferenceOrbitsInput {
  /** The body whose displayed position is the common focus (the Sun). */
  sunBodyId: string;
  orbits: readonly ReferenceOrbitGuide[];
  /** Simulation time of the displayed state (s since J2000.0, live or a recorded sample). */
  displayTimeS: number;
  /** The guides and labels; when false only the canvas's Solar System framing remains. */
  showGuides: boolean;
  showMainBelt: boolean;
}

/** One heliocentric two-body guide (sim/referenceOrbits.ts builds these from committed JPL elements). */
export interface ReferenceOrbitGuide {
  id: string;
  name: string;
  /** "planet": guide of a simulated planet (`bodyId`); "outer": a non-simulated object, drawn with a moving marker. */
  group: "planet" | "outer";
  bodyId?: string;
  color: string;
  opacity: number;
  /** Lower wins label conflicts. */
  priority: number;
  /** Osculating elements in the simulation frame: semi-major axis (m), mean anomaly at `epochJd` (rad), mean motion (rad/day), perifocal unit vectors. */
  elements: { aM: number; e: number; meanAnomaly: number; meanMotionPerDay: number; epochJd: number; p: EffectPoint; q: EffectPoint };
}

/** A position sample produced from backend state. The renderer converts it to scene units. */
export interface PositionSample {
  simulationTimeS: number;
  positionM: { x: number; y: number; z: number };
  /** A change of `segment` between neighbours means the path is discontinuous there: never connect across it. */
  segment: number;
}

/** A massless visual sample point (simulation metres). It carries no mass and is never fed back into the simulation. */
export interface EffectPoint {
  x: number;
  y: number;
  z: number;
}

/**
 * UI-0 (D-053, amended by D-072): one impact burst. Visual only and massless: the renderer draws it and reports nothing back. It carries the
 * contact time, not an already evaluated picture, because the renderer alone knows the time it is displaying (one step behind the newest state).
 */
export interface CollisionEffectInput {
  /** `${universeId}:${eventId}`. */
  key: string;
  eventId: string;
  /** Simulation time of the contact: the burst starts when the displayed time reaches it. */
  contactTimeS: number;
  /** The displayed time when no motion buffer drives the scene (history view). */
  displayTimeS: number;
  /** The contact happened while this view was open. Otherwise it is drawn only if the view seeks back over it. */
  live: boolean;
  /** The body the burst rides on; null = `anchorM`. */
  anchorBodyId: string | null;
  anchorM: EffectPoint;
  anchorRadiusM: number;
  /** Unit vector (simulation axes) from the struck body towards where it was hit. */
  normal: EffectPoint;
  /** The body was destroyed: the spray goes in every direction from its centre. */
  allAround: boolean;
  /** Display size factor. */
  strength: number;
  colorHex: string;
  /** Shown with the burst: what the viewer is looking at is a visual, not a computed result. */
  label: string;
}

/** UI-0 (Stage 9): a mark on a body's surface, in the BODY-LOCAL frame so it stays attached while the body rotates. */
export interface SurfaceMarkInput {
  key: string;
  bodyId: string;
  /** Unit vector in the body's own frame. */
  centerLocal: EffectPoint;
  /** Display size only (radians of arc). */
  angularRadiusRad: number;
  colorHex: string;
}

export interface TrajectoryInput {
  /** `${universeId}:${generation}:${bodyId}`: a stable React key, never reused across universes or generations. */
  key: string;
  universeId: string;
  bodyId: string;
  /** "reference" is the other Orbit Lab run: drawn dashed and muted. */
  role: 'active' | 'reference';
  colorHex: string;
  /** Ascending in time. */
  samples: readonly PositionSample[];
}

/** A position relative to a body, in simulation metres (x, y, z in the simulation's axes). */
export type RelativePoint = readonly [number, number, number];

/**
 * Space Mission Design (D-070): what the canvas draws for spacecraft beyond their markers. Display only: every point was supplied
 * by the backend (the elements of the present state, the recorded history, the planner's prediction) and is only re-expressed
 * relative to a body, so an orbit about a moving body reads as an orbit. The canvas reports nothing back.
 */
export interface SpaceflightSceneInput {
  craft: readonly SpacecraftPathInput[];
  /** Planned trajectories of missions: predictions, always drawn dashed so they cannot be mistaken for a flown path. */
  plans: readonly PlannedTrajectoryInput[];
}

export interface SpacecraftPathInput {
  bodyId: string;
  colorHex: string;
  /** The body the lines are drawn around (the spacecraft's reference body). */
  frameBodyId: string;
  /** The osculating conic about the frame body (an instantaneous two-body description of the present state). Empty: none. */
  orbit: readonly RelativePoint[];
  /** The recorded (actual) path, in pieces that must not be joined. Each piece is relative to its own frame body: the leg flown
   *  about one body and the leg flown inside another's sphere of influence are each drawn about the body they belong to. */
  recorded: readonly { frameBodyId: string; points: readonly RelativePoint[] }[];
}

export interface PlannedTrajectoryInput {
  /** `${missionId}:${planRevision}`. */
  key: string;
  originBodyId: string;
  destinationBodyId: string;
  /** The planned path about the origin body up to the arrival, and about the destination from its approach on. */
  aboutOrigin: readonly RelativePoint[];
  aboutDestination: readonly RelativePoint[];
  /** Where the destination will be at the arrival, relative to the origin body. */
  destinationAtArrival: RelativePoint | null;
  /** On the way home from a satellite: where that satellite will be at the departure, relative to the destination (null once it has left). */
  originAtDeparture: { name: string; position: RelativePoint } | null;
  destinationName: string;
  /** Planned burns: where they happen (relative to `frameBodyId`) and what they are called. */
  nodes: readonly { label: string; frameBodyId: string; position: RelativePoint }[];
  /** The plan's nodes are scheduled in the simulation (otherwise it is only a proposal). */
  committed: boolean;
}
