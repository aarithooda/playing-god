import React, { useRef } from 'react';
import { formatDuration } from '../../sim/format';
import type { Calendar } from '../../sim/calendar';
import { MAX_SPEED_EXP, MIN_SPEED_EXP, type Warp } from '../../sim/useSimulation';
import { useObservedRate } from '../../sim/useObservedRate';
import type { SizeMode } from '../../sim/renderTransform';
import type { ViewControlContract } from '../../sim/viewControlContract';
import { AdvanceControl, type TimeTarget } from './AdvanceControl';
import { ConfirmButton } from './ConfirmButton';
import { Icon } from './Icon';
import { theme } from './theme';
import { ViewToolbar, type SolarSystemGuides } from './ViewToolbar';

export interface SimulationBarProps {
  playing: boolean;
  stepping: boolean;
  /** There is something to simulate (at least one body) and nothing holds the simulation. */
  canRun: boolean;
  /** Why the simulation cannot run although it has bodies (it is stopped at a collision); shown on the Play button. */
  runBlockedReason?: string;
  /** The simulation is not loaded: every simulation action is off. */
  disabled: boolean;
  /** Confirmed backend simulation time; null until the first state arrives. */
  simulationTimeS: number | null;
  speedExp: number;
  stepSeconds: number;
  onSpeedChange: (exp: number) => void;
  onPlay: () => void;
  /** `pressedAtMs`: the timestamp of the event that paused (when the button went down), so the picture freezes as it was then. */
  onPause: (pressedAtMs?: number) => void;
  onStep: () => void;
  onReset: () => void;
  /** A recorded state is on screen: stepping and resetting are off; Play returns to live first. */
  historyView?: boolean;
  onReturnToLive?: () => void;
  /** Dates of simulated time, when this universe's t = 0 is a calendar epoch. */
  calendar?: Calendar | null;
  /** An advance to a chosen time that is under way. */
  warp?: Warp | null;
  /** Runs the simulation to a time and stops there; without it the control is not offered. */
  onRunTo?: (targetS: number, label: string) => void;
  /** Upcoming events offered as places to advance to. */
  timeTargets?: readonly TimeTarget[];
  viewControls: ViewControlContract;
  paths?: boolean;
  onPathsChange?: (on: boolean) => void;
  pathsNote?: string;
  sizeMode?: SizeMode;
  onSizeModeChange?: (mode: SizeMode) => void;
  /** Solar System presets only: the display-only guide toggles. */
  guides?: SolarSystemGuides;
  sound?: { on: boolean; available: boolean; toggle: () => void };
}

type ClockState = 'running' | 'paused' | 'history' | 'waiting';

const STATE_LABEL: Record<ClockState, string> = {
  running: 'Running',
  paused: 'Paused',
  history: 'Showing history',
  waiting: 'Waiting for the simulation',
};

/**
 * The instrument bar along the bottom of the workspace: everything about time on the left (run, step, the simulated
 * clock, the step size, reset), everything about looking on the right. The clock shows only confirmed backend time;
 * the measured rate is observed, never predicted from the step size.
 */
export const SimulationBar: React.FC<SimulationBarProps> = ({
  playing, stepping, canRun, runBlockedReason, disabled, simulationTimeS, speedExp, stepSeconds, onSpeedChange, onPlay, onPause, onStep,
  onReset, historyView = false, onReturnToLive, calendar, warp = null, onRunTo, timeTargets, viewControls, paths, onPathsChange, pathsNote, sizeMode, onSizeModeChange, guides, sound,
}) => {
  const rate = useObservedRate(simulationTimeS, playing && !historyView);
  const clockState: ClockState = disabled ? 'waiting' : historyView ? 'history' : playing ? 'running' : 'paused';
  const step = formatDuration(stepSeconds);
  const time = simulationTimeS === null ? '—' : formatDuration(simulationTimeS);
  const progress = warp && simulationTimeS !== null ? Math.min(99, Math.max(0, Math.floor((100 * (simulationTimeS - warp.startS)) / (warp.targetS - warp.startS)))) : 0;
  const date = simulationTimeS === null ? null : calendar?.date(simulationTimeS) ?? null;
  const exact = simulationTimeS === null ? '' : `${simulationTimeS.toExponential(3)} s`;

  // Pause acts on the PRESS. A `click` fires on release, and while the mouse button was held down (tens of milliseconds for a human
  // press) the simulation kept moving: measured in a browser, the planet moved after the press in every Pause, up to a third of a
  // revolution at high speed. Pausing at the press swaps this control to Play in the same place, so the click that ends the press would
  // land on Play: that one click is swallowed (it is cleared after the release whether or not a click follows). Keyboard activation
  // (Enter / Space) produces a click without a press and still pauses through onClick. Both pass the event's timestamp: the browser runs the
  // handler only after the frame it was drawing when the button went down, and the frame to freeze is the one on screen at that moment.
  const swallowClick = useRef(false);
  const pauseOnPress = (e: React.PointerEvent) => {
    if ((e.button ?? 0) > 0) return; // the primary button only (touch and pen presses report 0 too)
    swallowClick.current = true;
    const release = () => {
      window.removeEventListener('pointerup', release, true);
      window.removeEventListener('pointercancel', release, true);
      setTimeout(() => { swallowClick.current = false; }, 0); // after the click that this release may produce
    };
    window.addEventListener('pointerup', release, true);
    window.addEventListener('pointercancel', release, true);
    onPause(e.timeStamp);
  };
  const pauseOnClick = (e: React.MouseEvent) => {
    if (swallowClick.current) return; // already paused by the press
    onPause(e.timeStamp);
  };
  const playOnClick = () => {
    if (swallowClick.current) { swallowClick.current = false; return; } // the release of the press that paused
    onPlay();
  };

  return (
    <footer className="pg-bar" aria-label="Simulation">
      {warp && <div className="pg-bar__progress" role="progressbar" aria-label={`Advancing to ${warp.label}`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress} style={{ width: `${progress}%` }} />}
      <h2 className="sr-only">Simulation</h2>
      <div className="pg-bar__group">
        {playing ? (
          <button type="button" className="pg-icon-btn pg-icon-btn--primary" data-playing="true" aria-label="Pause" title="Pause (the current step finishes first)" onPointerDown={pauseOnPress} onClick={pauseOnClick}>
            <Icon name="pause" />
          </button>
        ) : (
          <button
            type="button"
            className="pg-icon-btn pg-icon-btn--primary"
            aria-label="Play"
            title={historyView ? 'Return to live and play' : canRun ? 'Play: run backend steps back to back' : runBlockedReason ?? 'Add a body to run the simulation'}
            disabled={disabled || !canRun}
            onClick={playOnClick}
          >
            <Icon name="play" />
          </button>
        )}
        <button
          type="button"
          className="pg-icon-btn"
          aria-label="Step Forward"
          title={historyView ? 'Return to live to step' : `Step forward once (${step})`}
          disabled={disabled || stepping || !canRun || historyView}
          aria-busy={stepping}
          onClick={onStep}
        >
          <Icon name="step" />
        </button>
        {onRunTo && (
          <AdvanceControl nowS={simulationTimeS} disabled={disabled || !canRun || historyView || playing} calendar={calendar} targets={timeTargets} onRunTo={onRunTo} />
        )}
      </div>

      <div className="pg-clock" data-testid="sim-clock">
        <span className="sr-only">Sim time: {simulationTimeS === null ? '—' : `${time} (${exact})`}</span>
        <span className="pg-clock__value" data-testid="sim-time" aria-hidden="true" title={exact ? `${exact} of simulated time since this universe's t = 0` : undefined}>
          {time}
        </span>
        <span className="pg-clock__meta" role="status" aria-live="polite">
          <span className="pg-status-dot" data-state={clockState} aria-hidden="true" />
          <span data-testid="sim-state" className="pg-clock__state" title={warp ? `Advancing to ${warp.label}` : undefined}>
            {warp ? `Advancing to ${warp.label}` : stepping && !playing ? 'Stepping…' : STATE_LABEL[clockState]}
          </span>
          {warp && <span aria-hidden="true" data-testid="warp-progress" style={{ color: theme.text }}>{progress}%</span>}
          {!warp && date && !disabled && <span data-testid="sim-date" title="Barycentric Dynamical Time; t = 0 is J2000.0 (1 January 2000, 12:00)">{date}</span>}
          {historyView && onReturnToLive && (
            <button
              type="button"
              onClick={onReturnToLive}
              style={{ border: 0, background: 'transparent', color: theme.info, padding: 0, fontSize: 11, textDecoration: 'underline', textUnderlineOffset: 2 }}
            >
              Back to live
            </button>
          )}
        </span>
      </div>

      <div className="pg-speed">
        <label htmlFor="sim-speed" title="Simulated time advanced by each backend step. Play runs steps back to back.">
          <span>Step size</span>
          <strong>{step}</strong>
        </label>
        <input
          id="sim-speed"
          type="range"
          aria-label={`Sim Speed: ${step} per step`}
          min={MIN_SPEED_EXP}
          max={MAX_SPEED_EXP}
          step={0.25}
          value={speedExp}
          onChange={(e) => onSpeedChange(Number(e.target.value))}
        />
      </div>
      <span className="pg-bar__rate" data-testid="sim-rate" title="Measured from the backend's confirmed times while playing">
        {rate === null ? '' : `≈ ${formatDuration(rate)} per second`}
      </span>

      <ConfirmButton
        label="Reset"
        ariaLabel="Reset Universe"
        confirmLabel="Confirm reset"
        title={historyView ? 'Return to live to reset' : 'Return this universe to its initial state'}
        icon={<Icon name="reset" size={16} />}
        className="pg-bar__reset"
        onConfirm={onReset}
        disabled={disabled || historyView}
        style={{ background: 'transparent', borderColor: theme.border, color: theme.textMuted }}
      />

      <span className="pg-bar__spacer" />

      <ViewToolbar
        controls={viewControls}
        paths={paths}
        onPathsChange={onPathsChange}
        pathsNote={pathsNote}
        sizeMode={sizeMode}
        onSizeModeChange={onSizeModeChange}
        guides={guides}
      />
      {sound?.available && (
        <button
          type="button"
          className="pg-icon-btn"
          aria-label="Ambient sound"
          aria-pressed={sound.on}
          title={sound.on ? 'Stop the ambient sound' : 'Play a quiet ambient sound (optional)'}
          onClick={sound.toggle}
        >
          <Icon name={sound.on ? 'sound' : 'soundOff'} />
        </button>
      )}
    </footer>
  );
};
