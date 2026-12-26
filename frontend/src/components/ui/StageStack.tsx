import React, { useEffect, useState } from 'react';
import type { SpacecraftDto } from '../../api/types';
import { formatMass, formatSpeed } from '../../sim/spaceflight/format';
import type { ActionResult } from '../../sim/useSimulation';
import { Fact, Facts } from './flightUi';
import { btnStyle, noteTextStyle } from './styles';
import { theme } from './theme';

/** A tank: what is left of what it was filled with. */
export const Tank: React.FC<{ label: string; propellantKg: number; capacityKg: number; note?: React.ReactNode; testId?: string }> = ({ label, propellantKg, capacityKg, note, testId }) => {
  const fill = capacityKg > 0 ? Math.min(1, Math.max(0, propellantKg / capacityKg)) : 0;
  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, fontSize: 11, color: theme.textMuted, marginBottom: 3 }}>
        <span style={{ minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{label}{note}</span>
        <span data-testid={testId} style={{ fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' }}>{formatMass(propellantKg)} of {formatMass(capacityKg)}</span>
      </div>
      <div role="meter" aria-label={label === 'Propellant' ? label : `Propellant of ${label}`} aria-valuemin={0} aria-valuemax={capacityKg} aria-valuenow={propellantKg}
        style={{ height: 6, borderRadius: 3, background: 'var(--well)', overflow: 'hidden' }}>
        <div style={{ width: `${fill * 100}%`, height: '100%', background: fill < 0.1 ? theme.danger : theme.accent, transition: 'width 0.2s' }} />
      </div>
    </div>
  );
};

interface StageStackProps {
  /** Name of the spacecraft on top. */
  name: string;
  spacecraft: SpacecraftDto;
  onSeparate: () => Promise<ActionResult>;
  onError: (message: string | null) => void;
  /** Editing is blocked now (history view, an immutable run). */
  disabled: boolean;
}

/** The vehicle as it stands: the spacecraft on top, its stages below it, the one that burns next at the bottom. */
export const StageStack: React.FC<StageStackProps> = ({ name, spacecraft: sc, onSeparate, onError, disabled }) => {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const next = sc.stages[0]!;
  useEffect(() => setAsking(false), [next.name, sc.stages.length]);
  const separate = async () => {
    setBusy(true);
    onError(null);
    const result = await onSeparate();
    setBusy(false);
    setAsking(false);
    if (!result.ok) onError(result.error);
  };
  return (
    <>
      <ol aria-label="Stages, from the top" data-testid="stage-stack" style={{ listStyle: 'none', margin: '10px 0 0', padding: 0, display: 'flex', flexDirection: 'column', gap: 9 }}>
        <li><Tank label={name} propellantKg={sc.propellantKg} capacityKg={sc.propellantCapacityKg} testId="readout-propellant" note=", the spacecraft itself" /></li>
        {[...sc.stages].reverse().map((s, i) => (
          <li key={`${s.name}-${sc.stages.length - i}`}>
            <Tank label={s.name} propellantKg={s.propellantKg} capacityKg={s.propellantCapacityKg} testId="stage-propellant" note={`, adds ${formatSpeed(s.deltaVMPerS)}`} />
          </li>
        ))}
      </ol>
      <div style={{ marginTop: 10 }}>
        <Facts label={`${next.name}, which burns next`}>
          <Fact label="Burns next" value={next.name} testId="stage-next" />
          <Fact label="Its thrust" value={`${next.thrustN.toLocaleString('en-US', { maximumFractionDigits: 0 })} N`} />
          <Fact label="Its specific impulse" value={`${next.ispS} s`} />
          <Fact label="Its dry mass" value={formatMass(next.dryMassKg)} />
        </Facts>
      </div>
      {asking ? (
        <div role="group" aria-label={`Separate ${next.name}?`} style={{ marginTop: 10, border: `1px solid ${theme.border}`, borderRadius: 8, padding: 10, background: theme.tint }}>
          <strong style={{ fontSize: 12.5 }}>Separate {next.name}?</strong>
          <p style={{ ...noteTextStyle, margin: '5px 0 8px' }}>It leaves with {formatMass(next.propellantKg)} of propellant and cannot be attached again. The simulation does not follow it.</p>
          <div style={{ display: 'flex', gap: 6 }}>
            <button type="button" style={btnStyle} onClick={() => setAsking(false)} disabled={busy}>Keep it</button>
            <button type="button" style={btnStyle} onClick={() => void separate()} disabled={busy || disabled}>{busy ? 'Separating…' : `Separate ${next.name}`}</button>
          </div>
        </div>
      ) : (
        <button type="button" style={{ ...btnStyle, marginTop: 10 }} onClick={() => setAsking(true)} disabled={disabled || sc.thrusting}>Separate {next.name}…</button>
      )}
    </>
  );
};
