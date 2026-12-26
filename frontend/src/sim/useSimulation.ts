// Synchronises React with the backend. The backend owns all physical state; this hook only holds the
// latest authoritative snapshot plus transient UI state (playing, speed, errors). There is no local
// integrator: every position shown comes from a state/step response.
//
// Concurrency: every request that touches the simulation goes through one FIFO queue, so at most one
// is in flight and responses are applied in request order. The API client bounds every request with a
// timeout, so a request the backend never answers fails instead of blocking the queue (and with it every
// later load, retry and action) forever. Connection health (/healthz) and simulation loading are separate
// states: the backend can be reachable while the simulation is busy or unresponsive. Play schedules the next step only after
// the previous one resolved (never an unbounded queue); Pause stops scheduling and lets any
// in-flight step finish and apply.
//
// Smooth motion has two separate halves, each with one job:
//  - PRODUCING states (below, the Play loop): the backend, the only authority, computes up to LOOKAHEAD_STEPS finished steps ahead
//    and they are released to the screen at a steady tickMs cadence, so network jitter does not decide when a state is shown;
//  - DRAWING them (`motion`, sim/motion): every released state is also fed to a MotionBuffer that interpolates BETWEEN the
//    released states at each animation frame. The renderer never advances physics and never extrapolates past a released state.
// `sim` is always the latest RELEASED authoritative state (the clock, inspector and diagnostics read it, never the interpolated
// positions). A step that is not the plain continuation of the previous one (load, edit, create, delete, reset, pause-flush) is a
// discontinuity: it flushes the buffer, and a lookahead step computed BEFORE such an edit is discarded rather than shown after it.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ApiError } from "../api/errors";
import type { SimulationClient } from "../api/client";
import { LIMITS } from "../api/types";
import type { BodyCreateDto, BodyUpdateDto, ContactFrameDto, SimulationEventDto } from "../api/types";
import { contactSamples, toMotionSample } from "./motion/feed";
import { MotionBuffer } from "./motion/MotionBuffer";
import { WARP_MIN_INTERVAL_MS, WarpPace, warpTolerance } from "./warp";
import {
  mergeEvents,
  toEventView,
  toSimulationView,
  type EventView,
  type SimulationView,
} from "./viewModel";

export type LoadStatus = "loading" | "ready" | "error";
export type Health = "unknown" | "ok" | "down";
export type ActionResult = { ok: true } | { ok: false; error: string };
/** Like ActionResult, but a successful create also reports the id the backend assigned. */
export type CreateResult = { ok: true; id: string } | { ok: false; error: string };

/** An advance to a chosen time that is under way. */
export interface Warp {
  targetS: number;
  startS: number;
  /** What is at the target, in words ("the departure burn"). */
  label: string;
}
/** How an advance ended: at its target; stopped before it (Pause, Play, a collision, a reset); or on an error (shown as `actionError`). */
export type WarpOutcome = "arrived" | "stopped" | "failed";

export interface SimulationOptions {
  /** Pause between the end of one Play step and the start of the next. */
  tickMs?: number;
  healthPollMs?: number;
  /** log10 of simulated seconds advanced per step request. */
  initialSpeedExp?: number;
  /** The backend refused because this universe is gone, inactive or the activation epoch is stale: resync the scope. */
  onScopeInvalid?: (error: ApiError) => void;
  /** The backend answers again after it did not: it may have restarted, which moves the activation epoch. */
  onReconnected?: () => void;
  /** True while a non-step write (edit, create, delete, reset) is in flight: the universe must not be switched. */
  onBusyWriteChange?: (pending: boolean) => void;
  /** The simulation-speed slider moved (so the owner can keep it across a universe switch). */
  onSpeedExpChange?: (exp: number) => void;
}

const SCOPE_INVALID_CODES = ["stale_activation", "universe_not_active", "deactivated_during_step"];

/** A refusal that means "your idea of the active universe is out of date" rather than "this action failed". */
export function isScopeInvalid(e: unknown): e is ApiError {
  return (
    e instanceof ApiError &&
    e.kind === "http" &&
    ((e.status === 404 && e.code === "universe_not_found") || (e.status === 409 && SCOPE_INVALID_CODES.includes(e.code ?? "")))
  );
}

/** How many finished steps the Play loop keeps ahead of the screen. */
export const LOOKAHEAD_STEPS = 3;

export const COLLISION_FALLBACK_NOTICE = "Could not simulate the collision in detail, so the bodies were merged instead.";

export const MIN_SPEED_EXP = 2;
export const MAX_SPEED_EXP = 7;

export function stepSecondsForExp(exp: number): number {
  const dt = 10 ** exp;
  return Math.min(LIMITS.maxStepS, Math.max(LIMITS.minStepS, dt));
}

function messageOf(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export function useSimulation(client: SimulationClient, options: SimulationOptions = {}) {
  const tickMs = options.tickMs ?? 150;
  const healthPollMs = options.healthPollMs ?? 10_000;

  const [sim, setSim] = useState<SimulationView | null>(null);
  const [events, setEvents] = useState<EventView[]>([]);
  const [loadStatus, setLoadStatus] = useState<LoadStatus>("loading");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  /** A calm, non-error message (for example: collisions could not be simulated, so contacts were merged). */
  const [notice, setNotice] = useState<string | null>(null);
  const [health, setHealth] = useState<Health>("unknown");
  const [playing, setPlaying] = useState(false);
  const [stepping, setStepping] = useState(false);
  const [warp, setWarp] = useState<Warp | null>(null);
  /** The advance under way; Pause, Play, Step, Reset and unmounting cancel it here at once (state updates come later). */
  const warpToken = useRef<{ cancelled: boolean } | null>(null);
  const [speedExp, setSpeedExpState] = useState(options.initialSpeedExp ?? 5);
  const setSpeedExp = useCallback((exp: number) => {
    setSpeedExpState(exp);
    onSpeedRef.current?.(exp);
  }, []);
  /** Bumped when the set of bodies changes through a user action (load/create/delete/reset). */
  const [layoutEpoch, setLayoutEpoch] = useState(0);

  const [writePending, setWritePending] = useState(false);
  const pendingWrites = useRef(0);
  const onScopeInvalidRef = useRef(options.onScopeInvalid);
  onScopeInvalidRef.current = options.onScopeInvalid;
  const onReconnectedRef = useRef(options.onReconnected);
  onReconnectedRef.current = options.onReconnected;
  const onBusyRef = useRef(options.onBusyWriteChange);
  onBusyRef.current = options.onBusyWriteChange;
  const onSpeedRef = useRef(options.onSpeedExpChange);
  onSpeedRef.current = options.onSpeedExpChange;

  const mounted = useRef(false);
  const tail = useRef<Promise<unknown>>(Promise.resolve());
  const stepPending = useRef(false);
  /** Set by Reset: the Play loop's unshown lookahead belongs to the old state and must not be flushed over it. */
  const discardLookahead = useRef(false);
  /**
   * True from the Pause click until Play. Pausing used to take effect only when React re-rendered and ran the play-loop effect's cleanup,
   * tens of milliseconds after the click (more on a busy page), and until then the picture kept moving and the loop's timer could still
   * release a step. The click itself now freezes the picture and this flag stops the loop at once.
   */
  const pausedRef = useRef(false);
  /** The newest state handed to `setSim` (it may not be on screen yet). */
  const latestSim = useRef<SimulationView | null>(null);
  const speedRef = useRef(speedExp);
  speedRef.current = speedExp;
  /** Every body name ever seen, so events can name bodies that no longer exist. */
  const names = useRef(new Map<string, string>());

  const enqueue = useCallback(<T,>(task: () => Promise<T>): Promise<T> => {
    const run = tail.current.then(task, task);
    tail.current = run.then(
      () => undefined,
      () => undefined,
    );
    return run;
  }, []);

  const motion = useState(() => new MotionBuffer())[0];
  const tickMsRef = useRef(tickMs);
  tickMsRef.current = tickMs;
  const playingRef = useRef(false);
  playingRef.current = playing || warp !== null;
  /** Bumped by every mutation (and reset): a lookahead step fetched under an older value predates it and is never shown after it. */
  const generation = useRef(0);
  /** The states put on screen (React committed them), newest last, with when: Pause keeps the one that was on screen at the press. */
  const shownSims = useRef<{ view: SimulationView | null; atMs: number }[]>([]);
  /** The states applied as a Play-loop release (not a load, edit or reset): only those may be taken back by a Pause. */
  const releasedViews = useRef(new WeakSet<SimulationView>());
  useLayoutEffect(() => {
    const shown = shownSims.current;
    if (shown.length && shown[shown.length - 1]!.view === sim) return;
    shown.push({ view: sim, atMs: performance.now() });
    if (shown.length > 8) shown.shift();
  });

  /** Applies an authoritative state. Without `step` it is a discontinuity (the buffer is flushed); with it, the continuation of the previous state. */
  const applySim = useCallback((view: SimulationView, step?: { events: readonly SimulationEventDto[]; contactFrames?: readonly ContactFrameDto[]; nextStepS: number; intervalS?: number }, commit = true) => {
    for (const b of view.bodies) names.current.set(b.id, b.name);
    if (!mounted.current) return;
    const inside = step ? contactSamples(view, step.events, step.contactFrames, motion.latestTimeS ?? view.simulationTimeS) : null;
    motion.push(toMotionSample(view, step?.events.filter((e) => !inside!.covered.has(e.id))), {
      ...(inside?.via.length ? { via: inside.via } : {}),
      wallMs: performance.now(),
      flush: step === undefined,
      hold: !commit,
      playing: playingRef.current,
      ...(step ? { nextStepS: step.nextStepS, ...(step.intervalS === undefined ? {} : { intervalS: step.intervalS }) } : {}),
    });
    if (commit) {
      if (step) releasedViews.current.add(view);
      latestSim.current = view;
      setSim(view);
    }
  }, [motion]);

  const noteFailure = useCallback((e: unknown): string => {
    const msg = messageOf(e);
    if (mounted.current) {
      setActionError(msg);
      if (e instanceof ApiError && e.kind === "network") setHealth("down");
      if (isScopeInvalid(e)) onScopeInvalidRef.current?.(e);
    }
    return msg;
  }, []);

  const noteSuccess = useCallback(() => {
    if (mounted.current) {
      setHealth("ok");
      setActionError(null);
    }
  }, []);

  /** Runs a queued mutation and converts failures to an ActionResult. */
  const act = useCallback(
    async (task: () => Promise<void>): Promise<ActionResult> => {
      generation.current += 1; // lookahead steps already fetched predate this mutation
      pendingWrites.current += 1;
      if (mounted.current) setWritePending(true);
      onBusyRef.current?.(true);
      try {
        await enqueue(task);
        noteSuccess();
        return { ok: true };
      } catch (e) {
        return { ok: false, error: noteFailure(e) };
      } finally {
        pendingWrites.current -= 1;
        if (pendingWrites.current === 0) {
          if (mounted.current) setWritePending(false);
          onBusyRef.current?.(false);
        }
      }
    },
    [enqueue, noteFailure, noteSuccess],
  );

  const refreshState = useCallback(async () => {
    applySim(toSimulationView(await client.getState()));
  }, [client, applySim]);

  const load = useCallback(async () => {
    if (mounted.current) {
      setLoadStatus("loading");
      setLoadError(null);
    }
    try {
      await enqueue(async () => {
        const state = await client.getState();
        const evs = await client.getEvents();
        applySim(toSimulationView(state));
        if (mounted.current) setEvents(mergeEvents([], evs.map(toEventView)));
      });
      if (mounted.current) {
        setLoadStatus("ready");
        setHealth("ok");
        setLayoutEpoch((n) => n + 1);
      }
    } catch (e) {
      if (mounted.current) {
        setLoadStatus("error");
        setLoadError(messageOf(e));
        if (e instanceof ApiError && e.kind === "network") setHealth("down");
        if (isScopeInvalid(e)) onScopeInvalidRef.current?.(e);
      }
    }
  }, [client, enqueue, applySim]);

  // Initial load + lifecycle flag. The flag is re-armed on every effect run so StrictMode's
  // mount/unmount/mount cycle leaves it true.
  useEffect(() => {
    mounted.current = true;
    void load();
    return () => {
      mounted.current = false;
      if (warpToken.current) warpToken.current.cancelled = true;
    };
  }, [load]);

  // Health polling (/healthz), infrequent by design; more often while the backend is away.
  useEffect(() => {
    let cancelled = false;
    let wasDown = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const check = async () => {
      const ok = await client.health().catch(() => false);
      if (cancelled) return;
      setHealth(ok ? "ok" : "down");
      if (ok && wasDown) onReconnectedRef.current?.();
      wasDown = !ok;
      timer = setTimeout(check, ok ? healthPollMs : Math.min(healthPollMs, 2_000));
    };
    void check();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [client, healthPollMs]);

  type FetchedStep = {
    view: SimulationView;
    events: EventView[];
    /** The events as the API sent them (the motion buffer needs the body ids). */
    rawEvents: SimulationEventDto[];
    contactFrames?: ContactFrameDto[];
    stepS: number;
    /** `generation` when the request was made. */
    gen: number;
    merged?: boolean;
  };

  /** Failure path shared by single steps and the Play loop. */
  const handleStepFailure = useCallback(async (e: unknown) => {
    noteFailure(e);
    if (e instanceof ApiError && (e.kind === "timeout" || e.kind === "network" || e.kind === "invalid-response")) {
      // The outcome of the step is unknown (it may or may not have run). Never guess: re-read the committed
      // state. The failed response itself is never applied, so the displayed time cannot jump ahead on a failure.
      if (mounted.current) {
        setActionError(`${e.message}. The step may not have completed; showing the last state the backend reported.`);
      }
      try {
        await enqueue(() => refreshState());
      } catch {
        /* the last known state stays on screen and the error above stays visible */
      }
    }
  }, [enqueue, noteFailure, refreshState]);

  const fetchStep = useCallback(async (stepS = stepSecondsForExp(speedRef.current)): Promise<FetchedStep> => {
    const gen = generation.current;
    const res = await enqueue(() => client.step(stepS));
    return { view: toSimulationView(res), events: res.events.map(toEventView), rawEvents: res.events, ...(res.contactFrames ? { contactFrames: res.contactFrames } : {}), stepS, gen, merged: res.warnings?.includes('collisions_merged_fallback') === true };
  }, [client, enqueue]);

  /**
   * Releases steps to the screen, in order, each as the continuation of the previous one (so the motion buffer interpolates through them
   * and the dense orbit trail is kept, never restarted). A step whose `gen` is older than the current generation was computed before a
   * mutation: its events still happened and are recorded, but its state is not shown (the mutation already put the backend's latest state
   * on screen, and showing this one would resurrect a deleted body or undo an edit).
   *
   * `hold` is for Pause and errors: the already-computed steps go into the motion buffer WITHOUT being played or committed to `sim`, and
   * the displayed time is frozen where it is at that instant. Playing them out (what this did first) kept the planet moving for up to
   * a second after Pause was pressed. They stay buffered, so Resume carries on through them from the frozen time with no jump.
   */
  const showSteps = useCallback((steps: FetchedStep[], hold = false, intervalS = tickMsRef.current / 1000) => {
    for (const s of steps) {
      if (s.gen !== generation.current) continue;
      // `hold` (pause, error): the steps are computed and the backend is already there, but the screen is not: they go into the motion
      // buffer (so Resume carries on through them from where the picture stopped) without committing `sim` or playing them.
      applySim(s.view, { events: s.rawEvents, ...(s.contactFrames ? { contactFrames: s.contactFrames } : {}), nextStepS: s.stepS, intervalS }, !hold);
    }
    const events = steps.flatMap((s) => s.events);
    if (mounted.current && steps.some((s) => s.merged)) setNotice(COLLISION_FALLBACK_NOTICE);
    if (mounted.current && events.length) setEvents((prev) => mergeEvents(prev, events));
    noteSuccess();
  }, [applySim, motion, noteSuccess]);
  const showStep = useCallback((step: FetchedStep) => showSteps([step]), [showSteps]);

  /** One bounded backend step; "skipped" when another step is still in flight (never overlaps). */
  const doStep = useCallback(async (): Promise<"ok" | "skipped" | "failed"> => {
    if (stepPending.current) return "skipped";
    stepPending.current = true;
    if (mounted.current) setStepping(true);
    try {
      showStep(await fetchStep());
      return "ok";
    } catch (e) {
      await handleStepFailure(e);
      return "failed";
    } finally {
      stepPending.current = false;
      if (mounted.current) setStepping(false);
    }
  }, [fetchStep, showStep, handleStepFailure]);

  // Play loop with lookahead: the backend (still the only authority) computes up to LOOKAHEAD_STEPS ahead of what is
  // shown, and the screen consumes those finished snapshots at a steady tickMs cadence, so network jitter no longer
  // makes motion stutter. On pause or error the already-computed steps are held in the motion buffer and the picture freezes where it is
  // (see showSteps); Resume carries on from there.
  useEffect(() => {
    if (!playing) return;
    let cancelled = false;
    let failed = false;
    let fetching = false;
    let started = false;
    let halted = false;
    let ended = false;
    const buffer: FetchedStep[] = [];
    let timer: ReturnType<typeof setTimeout> | undefined;

    const flush = () => {
      if (buffer.length === 0) return;
      if (discardLookahead.current) {
        buffer.length = 0;
        return;
      }
      const pending = buffer.slice();
      buffer.length = 0;
      showSteps(pending, true);
    };
    const consume = () => {
      if (cancelled || pausedRef.current) return;
      const next = buffer.shift();
      if (next) showStep(next);
      if (next?.view.halt) {
        // The backend stopped the simulation at a contact during this step: there is nothing further to play. Stop here, with the
        // state of the contact on screen; the halt itself is shown by the workspace from `sim.halt`.
        pausedRef.current = true;
        ended = true;
        motion.settle();
        setPlaying(false);
        return;
      }
      timer = setTimeout(consume, tickMs);
      void fill();
    };
    const fill = async () => {
      if (cancelled || pausedRef.current || failed || halted || fetching || buffer.length >= LOOKAHEAD_STEPS || stepPending.current) return;
      fetching = true;
      stepPending.current = true;
      if (mounted.current) setStepping(true);
      try {
        const step = await fetchStep();
        buffer.push(step);
        if (step.view.halt) halted = true; // a halted universe refuses further steps: do not ask for them
        if (cancelled || pausedRef.current) flush(); // paused while this step was in flight: its result is still the backend's truth (held, not played)
      } catch (e) {
        failed = true;
        flush();
        await handleStepFailure(e);
        setPlaying(false);
      } finally {
        fetching = false;
        stepPending.current = false;
        if (mounted.current) setStepping(false);
      }
      if (cancelled || pausedRef.current || failed) return;
      if (!started) {
        started = true;
        consume();
      } else {
        void fill();
      }
    };
    discardLookahead.current = false;
    pausedRef.current = false;
    void fill();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
      flush();
      if (!ended) motion.hold(performance.now()); // freeze at once, also when nothing was buffered; a run that ended by itself runs on to its end
    };
  }, [playing, fetchStep, showStep, showSteps, handleStepFailure, tickMs, motion]);

  const cancelWarp = useCallback(() => {
    if (!warpToken.current) return;
    warpToken.current.cancelled = true;
    warpToken.current = null;
    if (mounted.current) setWarp(null);
  }, []);

  /**
   * Advances the simulation to exactly `targetS` in bounded steps (`WarpPace`: their size follows what they cost), one at a time
   * through the same queue as everything else, each shown as it arrives. Nothing is skipped: burns, collisions and missions on the way
   * happen as in Play. It ends at the target, at a collision, on an error, or when the user pauses.
   */
  const runTo = useCallback(async (targetS: number, label: string): Promise<WarpOutcome> => {
    const wasMoving = playingRef.current || stepPending.current;
    cancelWarp();
    const token = { cancelled: false };
    warpToken.current = token;
    pausedRef.current = true; // the Play loop stops now; steps it still has in flight are held as on Pause
    setPlaying(false);
    const finish = (outcome: WarpOutcome): WarpOutcome => {
      if (warpToken.current === token) {
        warpToken.current = null;
        if (mounted.current) setWarp(null);
        motion.settle(); // it ended by itself: the picture runs on to the state it ended at (a pause freezes it instead)
      }
      return outcome;
    };
    try {
      // Play may be a few steps ahead of the screen: start from where the simulation really is
      if (wasMoving || latestSim.current === null || (motion.latestTimeS ?? 0) > latestSim.current.simulationTimeS) await enqueue(() => refreshState());
    } catch (e) {
      await handleStepFailure(e);
      return finish("failed");
    }
    const startS = latestSim.current?.simulationTimeS ?? 0;
    const totalS = targetS - startS;
    if (token.cancelled) return finish("stopped");
    if (!(totalS > warpTolerance(targetS))) return finish("arrived");
    setWarp({ targetS, startS, label });
    let nowS = startS;
    const pace = new WarpPace(totalS);
    let refusals = 0;
    while (!token.cancelled && mounted.current) {
      const remainingS = targetS - nowS;
      if (remainingS <= warpTolerance(targetS)) return finish("arrived");
      const stepS = Math.min(LIMITS.maxStepS, pace.next(remainingS));
      const beganMs = performance.now();
      stepPending.current = true;
      setStepping(true);
      try {
        const step = await fetchStep(stepS);
        const wallMs = performance.now() - beganMs;
        pace.done(stepS, wallMs);
        refusals = 0;
        nowS = step.view.simulationTimeS;
        showSteps([step], false, Math.max(wallMs, WARP_MIN_INTERVAL_MS) / 1000);
        if (step.view.halt) return finish("stopped");
        const early = WARP_MIN_INTERVAL_MS - wallMs;
        if (early > 0) await new Promise((r) => setTimeout(r, early));
      } catch (e) {
        // too much for one step (the backend rolled it back): ask for less, a few times
        if (e instanceof ApiError && e.code === "step_timeout" && ++refusals <= 5) {
          pace.refused(stepS);
          continue;
        }
        await handleStepFailure(e);
        return finish("failed");
      } finally {
        stepPending.current = false;
        if (mounted.current) setStepping(false);
      }
    }
    return finish("stopped");
  }, [cancelWarp, enqueue, fetchStep, handleStepFailure, motion, refreshState, showSteps]);

  const play = useCallback(() => {
    cancelWarp();
    pausedRef.current = false;
    setPlaying(true);
  }, [cancelWarp]);
  /**
   * `pressedAtMs`: when the Pause button physically went down (the event's timestamp). The browser runs this handler only after the frame
   * and the tasks that were due at the press (a frame being drawn, the release timer), so the picture freezes at the frame on screen at
   * the press, and a state released after the press is taken back: the clock and the inspector keep the state that was on screen then (it
   * stays in the motion buffer, held like the look-ahead, so Resume carries on through it).
   */
  const pause = useCallback((pressedAtMs?: number) => {
    cancelWarp();
    pausedRef.current = true;
    motion.hold(performance.now(), pressedAtMs); // the picture stops now, not when React gets round to the effect cleanup
    if (pressedAtMs !== undefined) {
      const shown = shownSims.current;
      let i = shown.length - 1;
      while (i > 0 && shown[i]!.atMs > pressedAtMs) i--;
      const onScreen = shown[i];
      if (onScreen?.view && onScreen.view !== latestSim.current) {
        // only Play-loop releases may be taken back (never a load, an edit or a reset that came in meanwhile)
        const later = shown.slice(i + 1).map((s) => s.view);
        if (latestSim.current && !later.includes(latestSim.current)) later.push(latestSim.current);
        if (later.every((v) => v !== null && releasedViews.current.has(v))) {
          latestSim.current = onScreen.view;
          setSim(onScreen.view);
        }
      }
    }
    setPlaying(false);
  }, [cancelWarp, motion]);
  const stepOnce = useCallback(() => {
    cancelWarp();
    pausedRef.current = true;
    motion.hold(performance.now());
    setPlaying(false);
    return doStep();
  }, [cancelWarp, doStep, motion]);

  const reset = useCallback(async (): Promise<ActionResult> => {
    cancelWarp();
    discardLookahead.current = true;
    generation.current += 1;
    setPlaying(false);
    return act(async () => {
      applySim(toSimulationView(await client.reset()));
      const evs = await client.getEvents();
      if (mounted.current) {
        setEvents(mergeEvents([], evs.map(toEventView)));
        setLayoutEpoch((n) => n + 1);
      }
    });
  }, [act, cancelWarp, client, applySim]);

  const createBody = useCallback(
    async (body: BodyCreateDto): Promise<CreateResult> => {
      let id = "";
      const result = await act(async () => {
        id = (await client.createBody(body)).id;
        await refreshState();
        if (mounted.current) setLayoutEpoch((n) => n + 1);
      });
      return result.ok ? { ok: true, id } : result;
    },
    [act, client, refreshState],
  );

  const updateBody = useCallback(
    (id: string, patch: BodyUpdateDto): Promise<ActionResult> =>
      act(async () => {
        await client.updateBody(id, patch);
        await refreshState();
      }),
    [act, client, refreshState],
  );

  const deleteBody = useCallback(
    (id: string): Promise<ActionResult> =>
      act(async () => {
        await client.deleteBody(id);
        await refreshState();
        if (mounted.current) setLayoutEpoch((n) => n + 1);
      }),
    [act, client, refreshState],
  );

  /**
   * Any other write of this universe (the spaceflight routes): queued like the body edits, followed by a re-read of the state and the
   * events, so what is shown afterwards is what the backend holds. `layout`: the set of bodies changed (refit the view).
   */
  const mutate = useCallback(
    (task: () => Promise<void>, options: { layout?: boolean } = {}): Promise<ActionResult> =>
      act(async () => {
        await task();
        await refreshState();
        const evs = await client.getEvents();
        if (mounted.current) {
          setEvents((prev) => mergeEvents(prev, evs.map(toEventView)));
          if (options.layout) setLayoutEpoch((n) => n + 1);
        }
      }),
    [act, client, refreshState],
  );

  const bodyName = useCallback((id: string) => names.current.get(id) ?? id, []);
  const dismissError = useCallback(() => setActionError(null), []);

  return {
    sim,
    motion,
    events,
    loadStatus,
    loadError,
    actionError,
    notice,
    dismissNotice: () => setNotice(null),
    health,
    /** The simulation is moving: in Play, or on the way to a chosen time. */
    playing: playing || warp !== null,
    /** The advance to a chosen time under way, or null. */
    warp,
    runTo,
    stepping,
    speedExp,
    stepSeconds: stepSecondsForExp(speedExp),
    layoutEpoch,
    writePending,
    revision: sim?.revision ?? null,
    setSpeedExp,
    play,
    pause,
    stepOnce,
    reset,
    createBody,
    updateBody,
    deleteBody,
    mutate,
    reload: load,
    bodyName,
    dismissError,
  };
}

export type SimulationApi = ReturnType<typeof useSimulation>;
