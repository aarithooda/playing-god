import React, { useEffect, useRef, useState } from 'react';
import type { OrbitChangeDto, OrbitChangeGoal, OrbitChangeRequestDto, OrbitDto } from '../../api/types';
import { formatAngle, formatCountdown, formatLength, formatMass, formatSpan, formatSpeed, parseNumber } from '../../sim/spaceflight/format';
import type { SpaceflightApi } from '../../sim/spaceflight/useSpaceflight';
import type { BodyView } from '../../sim/viewModel';
import { ErrorText, Fact, Facts, NumberField, SelectField, grid2 } from './flightUi';
import { btnStyle, noteTextStyle, primaryBtnStyle } from './styles';
import { theme } from './theme';

const GOALS: readonly { value: OrbitChangeGoal; label: string }[] = [
  { value: 'circularize', label: 'Make it circular' },
  { value: 'apoapsis', label: 'Set the apoapsis' },
  { value: 'periapsis', label: 'Set the periapsis' },
  { value: 'orbit', label: 'Reach another orbit' },
  { value: 'inclination', label: 'Set the inclination' },
  { value: 'plane', label: 'Match the plane of a body' },
  { value: 'escape', label: 'Escape' },
];
const PLACES = [
  { value: 'best', label: 'Where it is cheapest' }, { value: 'periapsis', label: 'At the next periapsis' }, { value: 'apoapsis', label: 'At the next apoapsis' }, { value: 'now', label: 'Now' },
] as const;

function shape(o: OrbitDto): string {
  if (o.regime === 'escape') return 'escape';
  return `${formatLength(o.periapsisAltitudeM)} × ${formatLength(o.apoapsisAltitudeM)}, ${formatAngle(o.inclinationDeg === null ? null : Number(o.inclinationDeg.toFixed(2)))}`;
}

interface OrbitChangeFormProps {
  api: Pick<SpaceflightApi, 'changeOrbit'>;
  craft: BodyView;
  bodies: readonly BodyView[];
  nowS: number;
  disabled: boolean;
  halted: boolean;
  /** The orbits of the proposal on display (none: null), to be drawn as planned lines. */
  onProposal: (proposal: OrbitChangeDto | null) => void;
}

/** Change the orbit by saying what it should become: the backend works out the burns, shows them, and schedules them when asked. */
export const OrbitChangeForm: React.FC<OrbitChangeFormProps> = ({ api, craft, bodies, nowS, disabled, halted, onProposal }) => {
  const [goal, setGoal] = useState<OrbitChangeGoal>('circularize');
  const [at, setAt] = useState<(typeof PLACES)[number]['value']>('best');
  const [altitude, setAltitude] = useState('400');
  const [apoapsis, setApoapsis] = useState('400');
  const [inclination, setInclination] = useState('0');
  const [planeOf, setPlaneOf] = useState('');
  const [excess, setExcess] = useState('0');
  const [mode, setMode] = useState<'impulsive' | 'finite'>('impulsive');
  const [proposal, setProposal] = useState<OrbitChangeDto | null>(null);
  const [busy, setBusy] = useState<'design' | 'schedule' | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reference = craft.spacecraft?.orbit?.referenceBodyId;
  const planes = bodies.filter((b) => b.id !== craft.id && b.id !== reference && (b.primaryId === reference || b.spacecraft?.orbit?.referenceBodyId === reference));
  const plane = planes.find((b) => b.id === planeOf) ?? planes[0];
  const alt = parseNumber(altitude), apo = parseNumber(apoapsis), inc = parseNumber(inclination), v = parseNumber(excess);
  const altOk = alt !== null && alt > 0, apoOk = apo !== null && altOk && apo >= alt, incOk = inc !== null && inc >= 0 && inc <= 180, vOk = v !== null && v >= 0;
  const request: OrbitChangeRequestDto | null =
    goal === 'circularize' ? { goal, at, mode }
      : goal === 'apoapsis' || goal === 'periapsis' ? (altOk ? { goal, altitudeM: alt * 1000, mode } : null)
        : goal === 'orbit' ? (apoOk ? { goal, altitudeM: alt! * 1000, apoapsisAltitudeM: apo * 1000, mode } : null)
          : goal === 'inclination' ? (incOk ? { goal, inclinationDeg: inc, mode } : null)
            : goal === 'plane' ? (plane ? { goal, planeOfBodyId: plane.id, mode } : null)
              : vOk ? { goal, excessSpeedMPerS: v * 1000, mode } : null;

  const ticket = useRef(0);
  const drop = () => {
    ticket.current += 1; // an answer still on its way is for something else now
    setProposal(null);
    setError(null);
    setBusy(null);
  };
  const requestKey = `${craft.id}|${JSON.stringify(request)}`;
  useEffect(drop, [requestKey]);
  // Once its first burn has gone by (or the propulsion or the orbit was changed by a burn), a proposal says nothing about this spacecraft any more.
  const past = proposal !== null && proposal.burns[0] !== undefined && nowS > proposal.burns[0].startS;
  const massKg = craft.massKg;
  useEffect(() => { if (past) drop(); }, [past]);
  useEffect(drop, [massKg]);
  useEffect(() => { onProposal(proposal); }, [proposal]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => onProposal(null), []); // eslint-disable-line react-hooks/exhaustive-deps

  const ask = async (execute: boolean) => {
    if (!request || busy) return;
    const mine = ++ticket.current;
    setBusy(execute ? 'schedule' : 'design');
    setError(null);
    const result = await api.changeOrbit(craft.id, { ...request, execute });
    if (mine !== ticket.current) return;
    setBusy(null);
    if (!result.ok) setError(result.error);
    else setProposal(execute ? null : result.value);
  };

  return (
    <form aria-label="Orbit change" noValidate onSubmit={(e) => { e.preventDefault(); void ask(false); }} style={{ display: 'flex', flexDirection: 'column', gap: 9 }}>
      <div style={grid2}>
        <SelectField id="chg-goal" label="Change the orbit" value={goal} onChange={(x) => setGoal(x as OrbitChangeGoal)} options={GOALS.filter((g) => g.value !== 'plane' || planes.length > 0)} />
        {goal === 'circularize' && <SelectField id="chg-at" label="Where" value={at} onChange={(x) => setAt(x as typeof at)} options={PLACES} />}
        {(goal === 'apoapsis' || goal === 'periapsis') && <NumberField id="chg-altitude" label="Altitude" unit="km" value={altitude} onChange={setAltitude} invalid={!altOk} />}
        {goal === 'orbit' && <NumberField id="chg-altitude" label="Lowest altitude" unit="km" value={altitude} onChange={setAltitude} invalid={!altOk} />}
        {goal === 'orbit' && <NumberField id="chg-apoapsis" label="Highest altitude" unit="km" value={apoapsis} onChange={setApoapsis} invalid={!apoOk} hint="equal = circular" />}
        {goal === 'inclination' && <NumberField id="chg-inclination" label="New inclination" unit="deg" value={inclination} onChange={setInclination} invalid={!incOk} />}
        {goal === 'plane' && <SelectField id="chg-plane" label="Body" value={plane?.id ?? ''} onChange={setPlaneOf} options={planes.map((b) => ({ value: b.id, label: b.name }))} />}
        {goal === 'escape' && <NumberField id="chg-excess" label="Speed left far away" unit="km/s" value={excess} onChange={setExcess} invalid={!vOk} />}
        <SelectField id="chg-mode" label="Engine" value={mode} onChange={(x) => setMode(x as 'impulsive' | 'finite')}
          options={[{ value: 'impulsive', label: 'Impulsive (instant)' }, { value: 'finite', label: 'Finite (engine thrust)' }]} />
      </div>

      {proposal && (
        <div data-testid="orbit-change" style={{ padding: 9, borderRadius: 8, background: theme.tint, display: 'flex', flexDirection: 'column', gap: 7 }}>
          {proposal.burns.length === 0 ? <p role="status" style={noteTextStyle}>The orbit is already like that: no burn is needed.</p> : (
            <ol aria-label="Proposed burns" style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 6, fontSize: 12, lineHeight: 1.45 }}>
              {proposal.burns.map((b) => (
                <li key={b.epochS} data-testid="orbit-change-burn">
                  <span style={{ display: 'flex', justifyContent: 'space-between', gap: 8, fontVariantNumeric: 'tabular-nums' }}>
                    <strong style={{ fontWeight: 600 }}>{b.label}</strong><span>{formatSpeed(b.deltaVMPerS)} · {formatCountdown(b.startS, nowS)}</span>
                  </span>
                  <span style={{ color: theme.textMuted }}>then {shape(b.after)}{b.endS > b.startS ? ` · burn ${formatSpan(b.endS - b.startS)}` : ''}</span>
                </li>
              ))}
            </ol>
          )}
          {proposal.burns.length > 0 && (
            <>
              <Facts label="Totals">
                <Fact label="Total delta-v" testId="orbit-change-total" value={`${formatSpeed(proposal.totalDeltaVMPerS)} of ${formatSpeed(proposal.availableDeltaVMPerS)}`} tone={proposal.feasible ? undefined : 'danger'} />
                <Fact label="Propellant" value={formatMass(proposal.propellantKg)} tone={proposal.feasible ? undefined : 'danger'} />
                <Fact label="Finished in" value={formatSpan(proposal.durationS)} />
              </Facts>
              {!proposal.feasible && <p role="status" style={{ ...noteTextStyle, color: theme.danger }}>Not enough propellant for all of it.</p>}
              <p style={{ ...noteTextStyle, fontSize: 10.5 }}>A prediction, flown on a copy of this universe. Nothing is scheduled yet. In the scene it is dashed violet.</p>
              <div>
                <button type="button" style={primaryBtnStyle} disabled={disabled || halted || busy !== null || !proposal.feasible} onClick={() => void ask(true)}>
                  {busy === 'schedule' ? 'Scheduling…' : proposal.burns.length === 1 ? 'Schedule this burn' : 'Schedule these burns'}
                </button>
              </div>
            </>
          )}
        </div>
      )}
      <ErrorText>{error}</ErrorText>
      {!proposal && (
        <div>
          <button type="submit" style={btnStyle} disabled={disabled || halted || busy !== null || !request}>{busy === 'design' ? 'Working it out…' : 'Work out the burns'}</button>
        </div>
      )}
    </form>
  );
};
