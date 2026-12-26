import React, { useMemo, useState } from 'react';
import type { MissionCorrectionDto, MissionDto, MissionPlanRequestDto } from '../../api/types';
import type { Calendar } from '../../sim/calendar';
import { formatAngle, formatCountdown, formatFlight, formatLength, formatMass, formatResidual, formatSpan, formatSpeed, parseNumber, plainName } from '../../sim/spaceflight/format';
import { canCorrect, milestones, missionStops } from '../../sim/spaceflight/timeline';
import type { SpaceflightApi } from '../../sim/spaceflight/useSpaceflight';
import type { BodyView } from '../../sim/viewModel';
import { MissionTimeline } from './MissionTimeline';
import { DropStage, ErrorText, Fact, Facts, MissionStatusBadge, NumberField, SelectField, grid2 } from './flightUi';
import { btnStyle, drawerSectionStyle, noteTextStyle, primaryBtnStyle, sectionTitleStyle } from './styles';
import { theme } from './theme';

interface MissionPanelProps {
  api: SpaceflightApi;
  bodies: readonly BodyView[];
  nowS: number;
  /** Preselects the spacecraft of a new mission. */
  selectedBodyId?: string;
  bodyName: (id: string) => string;
  disabled: boolean;
  halted: boolean;
  /** Start the simulation (offered once a plan is committed). */
  onPlay: () => void;
  playing: boolean;
  /** Opens the launch-window explorer. */
  onOpenWindows: () => void;
  /** Dates of simulated time, where the universe has them. */
  calendar?: Calendar | null;
  /** Runs the simulation to a moment (absent: not offered). */
  onRunTo?: (targetS: number, label: string) => void;
}

const OPEN: MissionDto['status'][] = ['draft', 'planned', 'in_progress'];

function formatCheckValue(value: number | string | null, unit: string): string {
  if (value === null) return '—';
  if (typeof value === 'string') return value;
  return unit === 'm' ? formatLength(value) : Number(value.toPrecision(4)).toString();
}

/** What a plan node of a mission is called in the comparison of plan and flight. */
const COMPARED: Record<string, string> = { assist: 'At the flyby', trim: 'Before the trim', observation: 'At the closest approach' };

const MissionCard: React.FC<{
  mission: MissionDto; api: SpaceflightApi; nowS: number; bodyName: (id: string) => string; disabled: boolean; halted: boolean; onPlay: () => void; playing: boolean;
  calendar?: Calendar | null; onRunTo?: (targetS: number, label: string) => void;
}> = ({ mission, api, nowS, bodyName, disabled, halted, onPlay, playing, calendar, onRunTo }) => {
  const plan = mission.plan, objective = mission.objective;
  // The two kinds of plan: a transfer to a body, and a rendezvous with another spacecraft.
  const transferPlan = plan !== null && plan.kind !== 'rendezvous' ? plan : null;
  const meetingPlan = plan !== null && plan.kind === 'rendezvous' ? plan : null;
  const meeting = objective.type === 'rendezvous';
  // A transfer between planets was designed for a launch window: designing it again keeps that window unless another one is asked for.
  const window = transferPlan?.window ?? null;
  const launch = window && nowS < window.departureS ? window : null;
  // The same for a route past a third body; when its date has gone, another route past the same body is the natural one.
  const route = transferPlan?.route ?? null, flyby = transferPlan?.flyby ?? null;
  const thisRoute = route && nowS < route.departureS ? route : null;
  type Transfer = 'window' | 'route' | 'nextRoute' | 'minimum' | 'fixed';
  const usual: Transfer = thisRoute ? 'route' : route ? 'nextRoute' : launch ? 'window' : 'minimum';
  const [chosenTransfer, setTransfer] = useState<Transfer | null>(null);
  const gone = chosenTransfer === null || (chosenTransfer === 'window' && !launch) || (chosenTransfer === 'route' && !thisRoute) || (chosenTransfer === 'nextRoute' && !route);
  const transfer = gone ? usual : chosenTransfer;
  const [typedDays, setDays] = useState<string | null>(null);
  const days = typedDays ?? (window ? String(Math.round(window.flightTimeS / 86400)) : route ? String(Math.round(route.flightTimeS / 86400)) : '3');
  const [hours, setHours] = useState('');
  const [course, setCourse] = useState<MissionCorrectionDto | null>(null);
  const [burnMode, setBurnMode] = useState<'impulsive' | 'finite'>('impulsive');
  const [drop, setDrop] = useState(false);
  const stage = api.spacecraft.find((c) => c.id === mission.spacecraftId)?.spacecraft?.stages[0];
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const over = mission.status === 'completed' || mission.status === 'failed';
  const canDesign = !mission.committed && !over;
  const fixedDays = parseNumber(days);
  const within = hours.trim() === '' ? undefined : parseNumber(hours);
  const timeValid = meeting ? within === undefined || (within !== null && within > 0) : transfer !== 'fixed' || (fixedDays !== null && fixedDays > 0);

  const act = async (name: string, task: () => Promise<{ ok: true } | { ok: false; error: string }>) => {
    setBusy(name);
    setError(null);
    const result = await task();
    setBusy(null);
    if (!result.ok) setError(result.error);
  };
  const design = () => {
    const request: MissionPlanRequestDto = { burnMode, ...(stage && drop ? { separateAfterDeparture: true } : {}) };
    if (meeting) {
      if (within) request.withinS = within * 3600;
    } else if (transfer === 'fixed' && fixedDays !== null) request.transferTimeS = fixedDays * 86400;
    else if (transfer === 'window' && launch) Object.assign(request, { departureS: launch.departureS, arrivalS: launch.arrivalS });
    else if (transfer === 'route' && thisRoute) Object.assign(request, { viaBodyId: thisRoute.viaBodyId, departureS: thisRoute.departureS, flybyS: thisRoute.flybyS, arrivalS: thisRoute.arrivalS });
    else if (transfer === 'nextRoute' && route) request.viaBodyId = route.viaBodyId;
    return act('design', () => api.planMission(mission.id, request));
  };
  const coasting = canCorrect(mission, nowS);
  // An answer about the course holds until the flight goes on.
  React.useEffect(() => setCourse(null), [nowS, mission.id]);
  const correct = (execute: boolean) => act(execute ? 'correct' : 'course', async () => {
    const result = await api.correctMission(mission.id, execute);
    if (result.ok) setCourse(result.value);
    return result;
  });
  const looser = mission.agreement.find((a) => a.positionToleranceM > mission.agreement[0]!.positionToleranceM);
  // before a flyby the course is measured there: only from the point beside that body does the way lead on
  const aimedAt = flyby && nowS < flyby.epochS ? `its aim point beside ${plainName(bodyName(flyby.bodyId))}` : 'its aim point';
  const next = onRunTo && mission.committed && !over ? milestones([mission], api.maneuvers.filter((m) => m.missionId === mission.id), bodyName, nowS)[0] : undefined;

  const target = objective.type === 'rendezvous' ? `keep ${formatLength(objective.distanceM)} away`
    : `${objective.type === 'flyby' ? `flyby at ${formatLength(objective.periapsisAltitudeM)}`
      : objective.apoapsisAltitudeM === null ? `${formatLength(objective.periapsisAltitudeM)} circular orbit`
        : `${formatLength(objective.periapsisAltitudeM)} × ${formatLength(objective.apoapsisAltitudeM)} orbit`}, ${objective.direction}`;
  const burns = (
    <SelectField id={`${mission.id}-burns`} label="Burns" value={burnMode} onChange={(x) => setBurnMode(x as 'impulsive' | 'finite')}
      options={[{ value: 'impulsive', label: 'Impulsive' }, { value: 'finite', label: 'Finite (engine thrust)' }]} />
  );

  return (
    <li data-testid="mission-card" data-mission-id={mission.id} style={{ padding: 11, borderRadius: 10, background: theme.tint, border: `1px solid ${theme.border}`, display: 'flex', flexDirection: 'column', gap: 9 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
        <div style={{ minWidth: 0 }}>
          <strong style={{ fontSize: 13.5, fontWeight: 600 }}>{mission.name}</strong>
          <div style={{ fontSize: 11.5, color: theme.textMuted }}>
            {bodyName(mission.spacecraftId)} → {bodyName(mission.destinationBodyId)}{flyby ? `, past ${plainName(bodyName(flyby.bodyId))}` : ''} · {target}
          </div>
        </div>
        <MissionStatusBadge status={mission.status} committed={mission.committed} />
      </div>
      <div data-testid="mission-phase" style={{ fontSize: 12 }}>{mission.phase}</div>
      {mission.reasons.length > 0 && (
        <ul data-testid="mission-reasons" style={{ margin: 0, paddingLeft: 16, fontSize: 11.5, lineHeight: 1.45, color: mission.status === 'failed' ? theme.danger : mission.status === 'unsupported' ? theme.warn : theme.textMuted }}>
          {mission.reasons.map((r) => <li key={r}>{r}</li>)}
        </ul>
      )}

      {canDesign && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {meeting ? (
            <div style={grid2}>
              <NumberField id={`${mission.id}-within`} label="Arrive within" unit="hours" value={hours} onChange={setHours} invalid={!timeValid} hint="more time costs less; empty = 8 revolutions of the target" />
              {burns}
            </div>
          ) : (
            <div style={grid2}>
              <SelectField id={`${mission.id}-transfer`} label="Transfer" value={transfer} onChange={(x) => setTransfer(x as Transfer)}
                options={[
                  ...(launch ? [{ value: 'window', label: 'This launch window' }] : []),
                  ...(thisRoute ? [{ value: 'route', label: `This route past ${plainName(bodyName(thisRoute.viaBodyId))}` }] : []),
                  ...(route ? [{ value: 'nextRoute', label: `The cheapest route past ${plainName(bodyName(route.viaBodyId))}` }] : []),
                  { value: 'minimum', label: route ? 'Direct, the cheapest window' : window ? 'The cheapest window' : 'Minimum energy' },
                  { value: 'fixed', label: route ? 'Direct, fixed flight time' : 'Fixed flight time' },
                ]} />
              {transfer === 'fixed' && <NumberField id={`${mission.id}-days`} label="Flight time" unit="days" value={days} onChange={setDays} invalid={!timeValid} />}
              {burns}
            </div>
          )}
          {stage && <DropStage name={stage.name} after="the departure burn" checked={drop} onChange={setDrop} />}
          <div>
            <button key={plan ? 'again' : 'first'} type="button" style={plan ? btnStyle : primaryBtnStyle} disabled={disabled || halted || busy !== null || !timeValid} onClick={() => void design()}>
              {busy === 'design' ? `Designing the ${meeting ? 'rendezvous' : 'transfer'}…` : plan ? 'Design again' : meeting ? 'Design rendezvous' : 'Design transfer'}
            </button>
          </div>
        </div>
      )}

      {plan && (
        <div data-testid="mission-plan" style={{ borderTop: `1px solid ${theme.border}`, paddingTop: 8 }}>
          <div style={{ fontSize: 11, color: theme.textMuted, marginBottom: 4 }}>
            {mission.committed ? 'Plan (the prediction this flight is compared with)' : 'Proposed plan (a prediction; nothing is scheduled yet)'}
          </div>
          <MissionTimeline stops={missionStops(mission, nowS, bodyName)} nowS={nowS} calendar={calendar} />
          <Facts label="Transfer plan">
            <Fact label="Departure burn" testId="plan-departure"
              value={`${formatSpeed(plan.departure.deltaVMPerS)} · ${nowS <= plan.departure.epochS ? formatCountdown(plan.departure.ignitionS, nowS) : 'done'}`} />
            {plan.departure.c3M2PerS2 !== null && (plan.kind === 'interplanetary' || plan.kind === 'assist') && <Fact label="Launch energy C3" value={`${(plan.departure.c3M2PerS2 / 1e6).toFixed(2)} km²/s²`} testId="plan-c3" />}
            <Fact label="Flight time" testId="plan-flight-time"
              value={`${flyby ? formatFlight(plan.arrival.transferTimeS) : formatSpan(plan.arrival.transferTimeS)}${meetingPlan && meetingPlan.rendezvous.revolutions > 0 ? `, ${meetingPlan.rendezvous.revolutions} full revolution${meetingPlan.rendezvous.revolutions === 1 ? '' : 's'}` : ''}`} />
            {flyby && <Fact label={`Flyby of ${plainName(bodyName(flyby.bodyId))}`} testId="plan-flyby" value={`${formatLength(flyby.altitudeM)} up at ${formatSpeed(flyby.speedMPerS)}`} />}
            {flyby && <Fact label="Turned by" value={formatAngle(Number(flyby.turnAngleDeg.toFixed(1)))} />}
            {flyby && <Fact label="Velocity change without fuel" testId="plan-free" value={formatSpeed(flyby.velocityChangeMPerS)} />}
            {transferPlan && <Fact label="Arrival periapsis" value={`${formatLength(transferPlan.arrival.periapsisAltitudeM)} at ${formatSpeed(transferPlan.arrival.periapsisSpeedMPerS)}`} />}
            {meetingPlan && <Fact label="Lowest altitude on the way" value={formatLength(meetingPlan.rendezvous.lowestAltitudeM)} testId="plan-lowest" />}
            {plan.insertion && <Fact label={meetingPlan ? 'Arrival burn' : 'Insertion burn'} value={formatSpeed(plan.insertion.deltaVMPerS)} testId="plan-insertion" />}
            {plan.corrections.length > 0 && <Fact label={plan.corrections.length === 1 ? 'Course correction' : 'Course corrections'} testId="plan-corrections" value={plan.corrections.map((c) => formatSpeed(c.deltaVMPerS)).join(' + ')} />}
            <Fact label={plan.corrections.length > 0 ? 'Total delta-v as designed' : 'Total delta-v'} value={`${formatSpeed(plan.totals.deltaVMPerS)} of ${formatSpeed(plan.totals.deltaVAvailableMPerS)}`}
              tone={plan.totals.feasible ? undefined : 'danger'} testId="plan-total" />
            <Fact label="Propellant" value={`${formatMass(plan.totals.propellantRequiredKg)} of ${formatMass(plan.totals.propellantAvailableKg)}`} tone={plan.totals.feasible ? undefined : 'danger'} />
            {([['departure', plan.departure], [meetingPlan ? 'arrival' : 'insertion', plan.insertion]] as const).flatMap(([burn, b]) => (b?.stagesDropped ?? []).map((s, i) => (
              <Fact key={`${burn}-${i}`} label={`Drops ${s.name}`} testId="plan-drops"
                value={s.propellantLeftKg > 0 ? `after the ${burn} burn, ${formatMass(s.propellantLeftKg)} unused` : `in the ${burn} burn, once empty`} />
            )))}
            {meetingPlan && <Fact label="Arrives" value={`${formatLength(meetingPlan.rendezvous.distanceM)} ${meetingPlan.rendezvous.side === 'ahead' ? 'ahead of it' : 'behind it'}`} testId="plan-stay" />}
            {meetingPlan && <Fact label="Distance over the next revolution" testId="plan-hold"
              value={formatLength(meetingPlan.rendezvous.holdMinM) === formatLength(meetingPlan.rendezvous.holdMaxM) ? formatLength(meetingPlan.rendezvous.holdMaxM)
                : `${formatLength(meetingPlan.rendezvous.holdMinM)} to ${formatLength(meetingPlan.rendezvous.holdMaxM)}`} />}
            {transferPlan && plan.predictedOrbit && (
              <Fact label="Predicted orbit" testId="plan-orbit"
                value={plan.predictedOrbit.bound ? `${formatLength(plan.predictedOrbit.minAltitudeM)} to ${formatLength(plan.predictedOrbit.maxAltitudeM)}` : 'not captured'}
                tone={plan.predictedOrbit.bound ? undefined : 'danger'} />
            )}
            <Fact label="Two-body estimate" tone="muted" testId="plan-estimate"
              value={plan.patchedConic.hohmannDepartureDeltaVMPerS !== null
                ? `${formatSpeed(plan.patchedConic.hohmannDepartureDeltaVMPerS)}, ${formatSpan(plan.patchedConic.hohmannTransferTimeS)}`
                : [plan.patchedConic.departureDeltaVMPerS, plan.patchedConic.insertionDeltaVMPerS].filter((x) => x !== null).map((x) => formatSpeed(x)).join(' + ')} />
          </Facts>
          <p style={{ ...noteTextStyle, fontSize: 10.5, marginTop: 5 }}>
            Designed by flying {plan.model.trialFlights} trial trajectories on a copy of this universe ({plan.model.bodiesInFinalFlight} gravitating
            bodies, {plan.model.burnModel} burns); {meetingPlan ? 'arrival point met' : 'periapsis found'} to {formatResidual(plan.kind === 'rendezvous' ? plan.model.aimPointMissM : plan.model.periapsisResidualM)}. The two-body estimate ({plan.kind === 'satellite'
              ? 'Hohmann ellipse, destination massless' : plan.kind === 'return' ? 'a hyperbola away from the satellite, then an ellipse down' : plan.kind === 'assist' ? 'two arcs about the primary, joined by a flyby without a burn' : `one arc about ${meetingPlan ? 'the body both orbit' : 'the primary'}, one burn at each end`}) is shown for comparison only.
          </p>
          {flyby && nowS < flyby.epochS && (
            <p data-testid="plan-trim" style={{ ...noteTextStyle, marginTop: 5 }}>
              A flyby magnifies every small deviation. A few days after it the spacecraft trims its course by itself, usually by centimetres per second.
            </p>
          )}
          {plan.kind === 'return' && plan.departure.epochS - plan.designedAtS > 86400 && nowS < plan.departure.ignitionS && (
            <p data-testid="plan-wait" style={{ ...noteTextStyle, marginTop: 5 }}>
              It waits until leaving costs least: {bodyName(plan.originBodyId)} moves on while the plane of this orbit keeps its direction, so the way to {bodyName(plan.destinationBodyId)} does not always lie in it.
            </p>
          )}
          {mission.planStale && mission.committed && <p role="status" style={{ ...noteTextStyle, color: theme.warn }}>The universe changed after this plan was made: it no longer predicts this flight.</p>}
        </div>
      )}

      {mission.agreement.length > 0 && (
        <div data-testid="mission-agreement">
          <div style={{ fontSize: 11, color: theme.textMuted, marginBottom: 3 }}>Plan against simulation, at the same instant</div>
          <Facts label="Plan against simulation">
            {mission.agreement.map((a) => (
              <Fact key={a.maneuverId} label={COMPARED[a.role ?? ''] ?? `Before the ${a.role ?? 'node'}`} tone={a.ok ? 'ok' : 'danger'}
                value={`${formatLength(a.positionDifferenceM)}, ${a.velocityDifferenceMPerS.toExponential(1)} m/s`} />
            ))}
          </Facts>
          <p style={{ ...noteTextStyle, fontSize: 10.5 }}>
            Tolerance {formatLength(mission.agreement[0]!.positionToleranceM)} and {mission.agreement[0]!.velocityToleranceMPerS} m/s{looser ? `; after the flyby ${formatLength(looser.positionToleranceM)}, the tolerance of the mission` : ''}.
          </p>
        </div>
      )}

      {mission.checks.length > 0 && (
        <ul data-testid="mission-checks" aria-label="Mission conditions" style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 2, fontSize: 11.5, lineHeight: 1.45 }}>
          {mission.checks.map((c) => (
            <li key={c.id} data-ok={c.ok} style={{ display: 'flex', gap: 6 }}>
              <span aria-hidden="true" style={{ color: c.ok ? theme.ok : theme.danger, flex: '0 0 auto' }}>{c.ok ? '✓' : '✗'}</span>
              <span style={{ flex: 1 }}>
                {c.label}
                <span style={{ color: theme.textMuted }}>
                  {' '}· actual {formatCheckValue(c.actual, c.unit)}{typeof c.target === 'number' ? `, target ${formatCheckValue(c.target, c.unit)}` : ''}
                  {c.tolerance !== null ? ` ± ${formatLength(c.tolerance)}` : ''}
                </span>
              </span>
              <span className="sr-only">{c.ok ? 'met' : 'not met'}</span>
            </li>
          ))}
        </ul>
      )}
      {mission.status === 'completed' && <p data-testid="mission-outcome" role="status" style={{ ...noteTextStyle, color: theme.ok }}>These conditions hold in the simulated state, not only in the plan.</p>}

      {coasting && (
        <div data-testid="mission-course" style={{ borderTop: `1px solid ${theme.border}`, paddingTop: 8, display: 'flex', flexDirection: 'column', gap: 6, fontSize: 12, lineHeight: 1.45 }}>
          {course === null ? <span style={{ color: theme.textMuted }}>The flight can be compared with its aim point and corrected on the way. The earlier, the cheaper.</span>
            : course.scheduled ? <span role="status">A correction of {formatSpeed(course.deltaVMPerS)} is scheduled for {calendar?.date(course.epochS) ?? formatCountdown(course.epochS, nowS)}.</span>
              : <span role="status">
                  Left alone, the spacecraft passes {formatLength(course.missDistanceM)} from {aimedAt}. {course.needed
                    ? `${formatSpeed(course.deltaVMPerS)} would correct that, with ${formatMass(course.propellantKg)} of propellant.` : 'It is on course and needs no correction.'}
                </span>}
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            <button type="button" style={btnStyle} disabled={disabled || halted || busy !== null} onClick={() => void correct(false)}>{busy === 'course' ? 'Checking…' : course ? 'Check again' : 'Check the course'}</button>
            {course?.needed && !course.scheduled && (
              <button type="button" style={primaryBtnStyle} disabled={disabled || halted || busy !== null} onClick={() => void correct(true)}>{busy === 'correct' ? 'Scheduling…' : 'Schedule the correction'}</button>
            )}
          </div>
        </div>
      )}

      <ErrorText>{error}</ErrorText>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
        {mission.status === 'planned' && !mission.committed && (
          <button type="button" style={primaryBtnStyle} disabled={disabled || halted || busy !== null} onClick={() => void act('commit', () => api.commitMission(mission.id))}
            title="Schedule the planned burns in the simulation">
            {busy === 'commit' ? 'Scheduling…' : 'Commit plan'}
          </button>
        )}
        {mission.committed && !over && !playing && (
          <button type="button" style={primaryBtnStyle} disabled={disabled || halted} onClick={onPlay}>Run the simulation</button>
        )}
        {next && !playing && (
          <button type="button" style={btnStyle} disabled={disabled || halted || busy !== null} onClick={() => onRunTo!(next.timeS, next.label)}>Advance to {next.shortLabel}</button>
        )}
        {mission.committed && !over && (
          <button type="button" style={btnStyle} disabled={disabled || busy !== null} onClick={() => void act('abort', () => api.abortMission(mission.id))}>Abort mission</button>
        )}
        <button type="button" style={{ ...btnStyle, color: theme.danger, borderColor: theme.dangerLine }} disabled={disabled || busy !== null}
          onClick={() => void act('delete', () => api.deleteMission(mission.id))}>Delete</button>
      </div>
    </li>
  );
};

/** Missions: a spacecraft, a destination and an objective; a designed transfer; and what actually happened. */
export const MissionPanel: React.FC<MissionPanelProps> = ({ api, bodies, nowS, selectedBodyId, bodyName, disabled, halted, onPlay, playing, onOpenWindows, calendar, onRunTo }) => {
  const busyCraft = useMemo(() => new Set(api.missions.filter((m) => OPEN.includes(m.status)).map((m) => m.spacecraftId)), [api.missions]);
  const freeCraft = api.spacecraft.filter((c) => !busyCraft.has(c.id));
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [craftId, setCraftId] = useState('');
  const [destinationId, setDestinationId] = useState('');
  const [chosenType, setType] = useState<'orbit' | 'flyby' | 'rendezvous'>('orbit');
  const [distance, setDistance] = useState('1000');
  const [typedPeriapsisKm, setPeriapsisKm] = useState<string | null>(null);
  const [apoapsisKm, setApoapsisKm] = useState('');
  const [direction, setDirection] = useState<'prograde' | 'retrograde'>('prograde');
  const [toleranceKm, setToleranceKm] = useState('50');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const craft = freeCraft.find((c) => c.id === craftId) ?? freeCraft.find((c) => c.id === selectedBodyId) ?? freeCraft[0];
  const referenceId = craft?.spacecraft?.orbit?.referenceBodyId;
  const others = api.spacecraft.filter((c) => c.id !== craft?.id);
  const type = chosenType === 'rendezvous' && others.length === 0 ? 'orbit' : chosenType;
  const destinations = type === 'rendezvous' ? others : bodies.filter((b) => b.kind !== 'spacecraft' && b.id !== referenceId);
  // the natural destination: a satellite of the body the craft orbits, else the body that one orbits; or a spacecraft about the same body
  const homeId = bodies.find((b) => b.id === referenceId)?.primaryId;
  const destination = destinations.find((b) => b.id === destinationId)
    ?? destinations.find((b) => (type === 'rendezvous' ? b.spacecraft?.orbit?.referenceBodyId : b.primaryId) === referenceId)
    ?? (type === 'rendezvous' ? undefined : destinations.find((b) => b.id === homeId)) ?? destinations[0];
  // 100 km is a usual orbit about a moon, but would be inside Earth's air
  const periapsisKm = typedPeriapsisKm ?? (homeId !== undefined && destination?.id === homeId ? '400' : '100');
  const rp = parseNumber(periapsisKm), ra = apoapsisKm.trim() === '' ? undefined : parseNumber(apoapsisKm), tol = parseNumber(toleranceKm);
  const keep = parseNumber(distance);
  const valid = craft !== undefined && destination !== undefined && (type === 'rendezvous' ? keep !== null && keep >= 50 && keep <= 1e5 : rp !== null && rp > 0 && ra !== null && (ra === undefined || ra >= rp) && tol !== null && tol > 0);

  const create = async () => {
    if (!valid || busy || rp === null || ra === null || tol === null || keep === null) return;
    setBusy(true);
    setError(null);
    const result = await api.createMission({
      name: name.trim() || `${craft.name} to ${destination.name}`, spacecraftId: craft.id, destinationBodyId: destination.id,
      objective: type === 'rendezvous' ? { type, distanceM: keep }
        : { type, periapsisAltitudeM: rp * 1000, ...(type === 'orbit' && ra !== undefined ? { apoapsisAltitudeM: ra * 1000 } : {}), direction, toleranceM: tol * 1000 },
    });
    setBusy(false);
    if (result.ok) {
      setOpen(false);
      setName('');
    } else setError(result.error);
  };

  return (
    <section aria-labelledby="missions-heading" style={drawerSectionStyle}>
      <h3 id="missions-heading" style={sectionTitleStyle}>Missions</h3>
      {api.missions.length === 0 && !open && (
        <p style={noteTextStyle}>
          A mission takes a spacecraft to another body, or to another spacecraft. The transfer is designed on a copy of this universe; the simulation then flies it, and
          the result is judged on what actually happens.
        </p>
      )}
      {api.missions.length > 0 && (
        <ul aria-label="Missions" style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 10 }}>
          {[...api.missions].reverse().map((m) => (
            <MissionCard key={m.id} mission={m} api={api} nowS={nowS} bodyName={bodyName} disabled={disabled || api.planning} halted={halted} onPlay={onPlay} playing={playing} calendar={calendar} onRunTo={onRunTo} />
          ))}
        </ul>
      )}
      {api.missions.length > 0 && (
        <p data-testid="trajectory-legend" style={{ ...noteTextStyle, fontSize: 10.5 }}>
          In the scene: <span style={{ color: '#c4b5fd' }}>dashed violet</span> is a planned trajectory (a prediction), a solid line is the path actually flown,
          the thin ring is the spacecraft&apos;s present orbit. Lines are drawn relative to the body the spacecraft orbits.
        </p>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: 6, padding: 10, borderRadius: 8, border: `1px solid ${theme.border}` }}>
        <span style={{ fontSize: 12, lineHeight: 1.45 }}>Between planets, or between the moons of one planet, the time of departure decides what a flight costs.</span>
        <div><button type="button" style={btnStyle} onClick={() => onOpenWindows()}>Find launch windows…</button></div>
      </div>

      {!open ? (
        <button key={api.missions.length === 0 && api.spacecraft.length > 0 ? 'first' : 'more'} type="button" style={api.missions.length === 0 && api.spacecraft.length > 0 ? primaryBtnStyle : btnStyle} disabled={disabled || freeCraft.length === 0 || destinations.length === 0}
          title={api.spacecraft.length === 0 ? 'Create a spacecraft first' : freeCraft.length === 0 ? 'Every spacecraft already has an open mission' : undefined}
          onClick={() => { setOpen(true); setError(null); }}>
          New mission…
        </button>
      ) : (
        <form aria-label="New mission" noValidate onSubmit={(e) => { e.preventDefault(); void create(); }}
          style={{ display: 'flex', flexDirection: 'column', gap: 9, padding: 10, borderRadius: 8, background: theme.tint, border: `1px solid ${theme.border}` }}>
          <div style={grid2}>
            <SelectField id="msn-craft" label="Spacecraft" value={craft?.id ?? ''} onChange={setCraftId} options={freeCraft.map((c) => ({ value: c.id, label: c.name }))} />
            <SelectField id="msn-type" label="Objective" value={type} onChange={(x) => setType(x as typeof type)}
              options={[{ value: 'orbit', label: 'Enter orbit' }, { value: 'flyby', label: 'Fly by' }, ...(others.length > 0 ? [{ value: 'rendezvous', label: 'Meet a spacecraft' }] : [])]} />
            <SelectField id="msn-destination" label={type === 'rendezvous' ? 'Meet' : 'Destination'} value={destination?.id ?? ''} onChange={setDestinationId} options={destinations.map((b) => ({ value: b.id, label: b.name }))} />
            {type === 'rendezvous' && <NumberField id="msn-distance" label="Distance to keep" unit="m" value={distance} onChange={setDistance} invalid={keep === null || keep < 50 || keep > 1e5} hint="50 m to 100 km" />}
            {type !== 'rendezvous' && <><SelectField id="msn-direction" label="Direction" value={direction} onChange={(x) => setDirection(x as 'prograde' | 'retrograde')}
              options={[{ value: 'prograde', label: 'Prograde' }, { value: 'retrograde', label: 'Retrograde' }]} />
            <NumberField id="msn-periapsis" label={type === 'flyby' ? 'Closest approach' : 'Periapsis altitude'} unit="km" value={periapsisKm} onChange={setPeriapsisKm} invalid={rp === null || rp <= 0} />
            {type === 'orbit' && <NumberField id="msn-apoapsis" label="Apoapsis altitude" unit="km" value={apoapsisKm} onChange={setApoapsisKm} invalid={ra === null || (ra !== undefined && rp !== null && ra < rp)} hint="empty = circular" />}
            <NumberField id="msn-tolerance" label="Tolerance" unit="km" value={toleranceKm} onChange={setToleranceKm} invalid={tol === null || tol <= 0} hint="how close counts as success" /></>}
          </div>
          <p style={{ ...noteTextStyle, fontSize: 10.5 }}>
            {type === 'rendezvous' ? `Both must orbit the same body. ${craft?.name ?? 'The spacecraft'} arrives on the target's own path, on the side it comes from, matches its speed, and must still be there one revolution later, within a fifth of the distance.`
              : <>From a near-circular orbit about a body, a mission can go to one of its satellites (Earth to the Moon), back from a satellite to the body it circles (the Moon to Earth), or to
            a body that circles the same primary (Earth to Mars, Io to Europa), directly or past a third one: look for that route under Find launch windows. Anything else is reported as unsupported, not approximated.</>}
          </p>
          <ErrorText>{error}</ErrorText>
          <div style={{ display: 'flex', gap: 6 }}>
            <button type="submit" style={primaryBtnStyle} disabled={disabled || busy || !valid}>{busy ? 'Creating…' : 'Create mission'}</button>
            <button type="button" style={btnStyle} onClick={() => setOpen(false)} disabled={busy}>Cancel</button>
          </div>
        </form>
      )}
    </section>
  );
};
