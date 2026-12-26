import React, { useEffect, useMemo, useRef, useState } from 'react';
import type { TransferWindowRequestDto } from '../../api/types';
import type { Calendar } from '../../sim/calendar';
import { formatAngle, formatSpan, formatSpeed, parseNumber } from '../../sim/spaceflight/format';
import { leadTime, METRICS, transferAt, transferOf, type Metric } from '../../sim/spaceflight/porkchop';
import type { SpaceflightApi } from '../../sim/spaceflight/useSpaceflight';
import type { WindowExplorerState } from '../../sim/spaceflight/useWindowExplorer';
import type { BodyView } from '../../sim/viewModel';
import { ErrorText, Fact, Facts, NumberField, SelectField } from './flightUi';
import { Icon } from './Icon';
import { PorkchopChart } from './PorkchopChart';
import { btnStyle, noteTextStyle, primaryBtnStyle } from './styles';
import { theme } from './theme';

const DAY = 86400;

export interface CraftPrefill {
  nonce: number;
  centralBodyId: string;
  altitudeKm: string;
  inclinationDeg: string;
  raanDeg: string;
  /** What the journey needs, to compare the propulsion with. */
  requiredDeltaVMPerS: number;
}

interface WindowExplorerProps {
  state: WindowExplorerState;
  api: SpaceflightApi;
  bodies: readonly BodyView[];
  nowS: number;
  calendar: Calendar | null;
  bodyName: (id: string) => string;
  selectedBodyId?: string;
  disabled: boolean;
  halted: boolean;
  moving: boolean;
  onRunTo: (targetS: number, label: string) => void;
  onNewCraft: (prefill: Omit<CraftPrefill, 'nonce'>) => void;
  onPlanned: (missionId: string) => void;
}

/** Bodies that circle the same body as `id`. A body without a recorded primary circles the star. */
export function siblings(bodies: readonly BodyView[], id: string): BodyView[] {
  const me = bodies.find((b) => b.id === id);
  if (!me) return [];
  return bodies.filter((b) => b.id !== id && b.kind === 'planet' && (b.primaryId ?? null) === (me.primaryId ?? null));
}

const Step: React.FC<{ n: number; done: boolean; title: string; children: React.ReactNode }> = ({ n, done, title, children }) => (
  <li data-testid={`journey-step-${n}`} data-done={done} style={{ display: 'flex', gap: 9, flex: '1 1 210px', minWidth: 0 }}>
    <span aria-hidden="true" style={{
      flex: '0 0 auto', width: 20, height: 20, borderRadius: '50%', display: 'grid', placeItems: 'center', fontSize: 11, fontWeight: 600,
      border: `1px solid ${done ? theme.ok : theme.borderStrong}`, color: done ? theme.ok : theme.textMuted,
    }}>{done ? '✓' : n}</span>
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6, minWidth: 0, flex: 1 }}>
      <strong style={{ fontWeight: 600, fontSize: 12.5, lineHeight: '20px' }}>{title}<span className="sr-only">{done ? ' (done)' : ''}</span></strong>
      {children}
    </div>
  </li>
);

/**
 * Launch windows: when to leave one body for another that circles the same primary, how long the flight takes and what it costs; then the
 * three things that turn a chosen window into a mission. The survey and the design are the backend's.
 */
export const WindowExplorer: React.FC<WindowExplorerProps> = ({
  state, api, bodies, nowS, calendar, bodyName, selectedBodyId, disabled, halted, moving, onRunTo, onNewCraft, onPlanned,
}) => {
  const { form, set, survey, chosen, choose, searching, error } = state;
  const [metric, setMetric] = useState<Metric>('total');
  const [craftId, setCraftId] = useState('');
  const [busy, setBusy] = useState(false);
  const [designError, setDesignError] = useState<string | null>(null);

  const origins = useMemo(() => bodies.filter((b) => b.kind === 'planet' && siblings(bodies, b.id).length > 0), [bodies]);
  const selected = bodies.find((b) => b.id === selectedBodyId);
  const suggested = selected?.kind === 'spacecraft' ? selected.spacecraft?.orbit?.referenceBodyId : selected?.id;
  const origin = origins.find((b) => b.id === form.originId) ?? origins.find((b) => b.id === suggested) ?? origins.find((b) => b.name.startsWith('Earth')) ?? origins[0];
  const destinations = origin ? siblings(bodies, origin.id) : [];
  // the natural next stop: the neighbour outside
  const distance = (b: BodyView) => Math.hypot(b.positionM.x, b.positionM.y, b.positionM.z);
  const destination = destinations.find((b) => b.id === form.destinationId)
    ?? (origin?.name.startsWith('Earth') ? destinations.find((b) => b.name.startsWith('Mars')) : undefined)
    ?? [...destinations].filter((b) => origin && distance(b) > distance(origin)).sort((a, b) => distance(a) - distance(b))[0] ?? destinations[0];

  const parking = parseNumber(form.parkingKm), periapsis = parseNumber(form.periapsisKm), apoapsis = parseNumber(form.apoapsisKm);
  const after = parseNumber(form.afterDays), span = parseNumber(form.spanDays), least = parseNumber(form.minDays), most = parseNumber(form.maxDays);
  const custom = form.search === 'custom';
  const valid = origin !== undefined && destination !== undefined && parking !== null && parking > 0 && periapsis !== null && periapsis > 0
    && (form.capture !== 'elliptical' || (apoapsis !== null && apoapsis >= periapsis))
    && (!custom || (after !== null && after >= 0 && span !== null && span > 0 && least !== null && least > 0 && most !== null && most > least));
  const request = (): TransferWindowRequestDto => ({
    originBodyId: origin!.id, destinationBodyId: destination!.id, parkingAltitudeM: parking! * 1000, periapsisAltitudeM: periapsis! * 1000, capture: form.capture,
    ...(form.capture === 'elliptical' ? { apoapsisAltitudeM: apoapsis! * 1000 } : {}),
    ...(custom ? { earliestDepartureS: nowS + after! * DAY, departureSpanS: span! * DAY, minFlightS: least! * DAY, maxFlightS: most! * DAY } : {}),
  });

  // The first survey starts by itself: an empty chart teaches nothing.
  const first = useRef(false);
  useEffect(() => {
    if (first.current || survey || !valid || disabled) return;
    first.current = true;
    void state.search(request());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [valid, disabled]);

  const when = (t: number) => calendar?.date(t) ?? `${formatSpan(t - nowS)} from now`;
  const leadS = chosen ? leadTime(chosen.arrivalS - chosen.departureS) : 0;
  const gone = chosen !== null && nowS > chosen.departureS;
  const there = chosen !== null && !gone && nowS >= chosen.departureS - 1.5 * leadS;

  const open = new Map(api.missions.filter((m) => m.status === 'draft' || m.status === 'planned' || m.status === 'in_progress').map((m) => [m.spacecraftId, m]));
  const candidates = api.spacecraft.filter((c) => {
    const mission = open.get(c.id);
    return survey !== null && c.spacecraft?.orbit?.referenceBodyId === survey.originBodyId && (!mission || (!mission.committed && mission.destinationBodyId === survey.destinationBodyId));
  });
  const craft = candidates.find((c) => c.id === craftId) ?? candidates.find((c) => c.id === selectedBodyId) ?? candidates[candidates.length - 1];
  const deltaV = craft?.spacecraft?.deltaVRemainingMPerS ?? 0;
  const enough = chosen !== null && craft !== undefined && deltaV >= chosen.totalDeltaVMPerS;

  const design = async () => {
    if (!survey || !chosen || !craft || busy) return;
    setBusy(true);
    setDesignError(null);
    const surface = bodies.find((b) => b.id === survey.destinationBodyId)?.radiusM ?? 0;
    let missionId = open.get(craft.id)?.id;
    if (!missionId) {
      const made = await api.createMission({
        name: `${craft.name} to ${bodyName(survey.destinationBodyId)}`.slice(0, 64), spacecraftId: craft.id, destinationBodyId: survey.destinationBodyId,
        objective: {
          type: survey.capture === 'none' ? 'flyby' : 'orbit', periapsisAltitudeM: survey.periapsisRadiusM - surface, direction: 'prograde', toleranceM: 50e3,
          ...(survey.capture === 'elliptical' && survey.apoapsisRadiusM !== null ? { apoapsisAltitudeM: survey.apoapsisRadiusM - surface } : {}),
        },
      });
      if (!made.ok) {
        setBusy(false);
        setDesignError(made.error);
        return;
      }
      missionId = made.value.id;
    }
    const planned = await api.planMission(missionId, { departureS: chosen.departureS, arrivalS: chosen.arrivalS });
    setBusy(false);
    if (!planned.ok) setDesignError(planned.error);
    else if (planned.value.plan === null) setDesignError(planned.value.reasons.join('; ') || 'No transfer was found.');
    else onPlanned(missionId);
  };

  return (
    <section className="pg-sheet" role="dialog" aria-label="Launch windows" data-testid="window-explorer">
      <div className="pg-panel-head">
        <div>
          <h2>Launch windows{survey ? `: ${bodyName(survey.originBodyId)} to ${bodyName(survey.destinationBodyId)}` : ''}</h2>
          <p>When to leave, how long the flight takes and what it costs.</p>
        </div>
        <button type="button" className="pg-icon-btn pg-icon-btn--sm" aria-label="Close launch windows" title="Close" onClick={state.close}><Icon name="close" size={16} /></button>
      </div>
      <div className="pg-sheet__body">
        {origins.length === 0 ? (
          <p style={noteTextStyle}>This universe has no two bodies that circle the same body, so there are no launch windows. Open a Solar System preset to try it.</p>
        ) : (
          <>
            <form aria-label="Launch-window search" noValidate className="pg-sheet__form" onSubmit={(e) => { e.preventDefault(); if (valid) void state.search(request()); }}>
              <SelectField id="win-from" label="From" value={origin?.id ?? ''} onChange={(v) => set({ originId: v, destinationId: '' })} options={origins.map((b) => ({ value: b.id, label: b.name }))} />
              <SelectField id="win-to" label="To" value={destination?.id ?? ''} onChange={(v) => set({ destinationId: v })} options={destinations.map((b) => ({ value: b.id, label: b.name }))} />
              <NumberField id="win-parking" label="Parking orbit" unit="km" value={form.parkingKm} onChange={(v) => set({ parkingKm: v })} invalid={parking === null || parking <= 0} />
              <SelectField id="win-capture" label="On arrival" value={form.capture} onChange={(v) => set({ capture: v as typeof form.capture })}
                options={[{ value: 'circular', label: 'Circular orbit' }, { value: 'elliptical', label: 'Elliptical orbit' }, { value: 'none', label: 'Fly past' }]} />
              <NumberField id="win-periapsis" label={form.capture === 'none' ? 'Closest approach' : form.capture === 'elliptical' ? 'Periapsis' : 'Orbit altitude'} unit="km" value={form.periapsisKm} onChange={(v) => set({ periapsisKm: v })} invalid={periapsis === null || periapsis <= 0} />
              {form.capture === 'elliptical' && <NumberField id="win-apoapsis" label="Apoapsis" unit="km" value={form.apoapsisKm} onChange={(v) => set({ apoapsisKm: v })} invalid={apoapsis === null || (periapsis !== null && apoapsis < periapsis)} />}
              <SelectField id="win-search" label="Search" value={form.search} onChange={(v) => set({ search: v as typeof form.search })}
                options={[{ value: 'next', label: 'The next cycle' }, { value: 'custom', label: 'A chosen period' }]} />
              {custom && (
                <>
                  <NumberField id="win-after" label="Leave after" unit="days" value={form.afterDays} onChange={(v) => set({ afterDays: v })} invalid={after === null || after < 0} />
                  <NumberField id="win-span" label="Within" unit="days" value={form.spanDays} onChange={(v) => set({ spanDays: v })} invalid={span === null || span <= 0} />
                  <NumberField id="win-min" label="Flight from" unit="days" value={form.minDays} onChange={(v) => set({ minDays: v })} invalid={least === null || least <= 0} />
                  <NumberField id="win-max" label="Flight up to" unit="days" value={form.maxDays} onChange={(v) => set({ maxDays: v })} invalid={most === null || (least !== null && most <= least)} />
                </>
              )}
              <button key={survey ? 'again' : 'first'} type="submit" style={{ ...(survey ? btnStyle : primaryBtnStyle), alignSelf: 'end', minHeight: 30 }} disabled={disabled || searching || !valid}>{searching ? 'Searching…' : 'Find windows'}</button>
            </form>
            <ErrorText>{error}</ErrorText>

            {survey && (
              <div className="pg-sheet__columns" style={searching ? { opacity: 0.5 } : undefined}>
                <div style={{ minWidth: 0 }}>
                  <PorkchopChart survey={survey} metric={metric} calendar={calendar} nowS={nowS} chosen={chosen}
                    onChoose={(row, column) => choose(transferAt(survey, row, column))} onChooseOpportunity={(i) => choose(transferOf(survey, i))} />
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 10, minWidth: 0 }}>
                  <SelectField id="win-metric" label="Colour shows" value={metric} onChange={(v) => setMetric(v as Metric)}
                    options={(Object.keys(METRICS) as Metric[]).map((k) => ({ value: k, label: METRICS[k].label }))} />
                  {survey.opportunities.length > 0 ? (
                    <table className="pg-table" aria-label="Best windows">
                      <thead><tr><th scope="col"><span className="sr-only">Window</span></th><th scope="col">Leave</th><th scope="col">Flight</th><th scope="col">Delta-v</th></tr></thead>
                      <tbody>
                        {survey.opportunities.slice(0, 5).map((o, i) => (
                          <tr key={i} data-chosen={chosen?.opportunity === i} onClick={() => choose(transferOf(survey, i))}>
                            <td><button type="button" aria-pressed={chosen?.opportunity === i} aria-label={`Choose window ${i + 1}`} onClick={(e) => { e.stopPropagation(); choose(transferOf(survey, i)); }}>{i + 1}</button></td>
                            <td>{when(o.departureS)}</td>
                            <td>{Math.round(o.flightTimeS / DAY) >= 10 ? `${Math.round(o.flightTimeS / DAY)} d` : formatSpan(o.flightTimeS)}</td>
                            <td>{formatSpeed(o.totalDeltaVMPerS)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  ) : <p style={noteTextStyle}>No window in this period can be flown reliably. Search a longer one.</p>}
                  {chosen && (
                    <div data-testid="chosen-window">
                      <Facts label="Chosen transfer">
                        <Fact label="Leave" value={when(chosen.departureS)} testId="chosen-departure" />
                        <Fact label="Arrive" value={when(chosen.arrivalS)} />
                        <Fact label="Departure burn" value={formatSpeed(chosen.departureDeltaVMPerS)} />
                        {survey.capture !== 'none' && <Fact label="Capture burn" value={formatSpeed(chosen.insertionDeltaVMPerS)} />}
                        <Fact label="Launch energy C3" value={`${(chosen.c3M2PerS2 / 1e6).toFixed(2)} km²/s²`} />
                        <Fact label="Arrival excess speed" value={formatSpeed(chosen.arrivalExcessSpeedMPerS)} />
                        <Fact label="Departure plane" value={`${formatAngle(Number(chosen.parkingPlane.inclinationDeg.toFixed(1)))}, node ${formatAngle(Number(chosen.parkingPlane.raanDeg.toFixed(1)))}`} />
                      </Facts>
                    </div>
                  )}
                </div>
              </div>
            )}

            {survey && chosen && (
              <div style={{ borderTop: `1px solid ${theme.border}`, paddingTop: 12 }}>
                <ol aria-label="Fly this window" style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexWrap: 'wrap', gap: '12px 18px' }}>
                  <Step n={1} done={there} title={gone ? 'This window has passed' : there ? 'At the window' : 'Go to the window'}>
                    {gone ? <p style={noteTextStyle}>Choose a later one, or search again from today.</p>
                      : there ? <p style={noteTextStyle}>The departure is {formatSpan(chosen.departureS - nowS)} away.</p>
                        : <>
                          <p style={noteTextStyle}>{formatSpan(chosen.departureS - nowS)} to the departure. Waiting without a spacecraft is quick to simulate.</p>
                          <div><button type="button" style={primaryBtnStyle} disabled={disabled || halted || moving} onClick={() => onRunTo(chosen.departureS - leadS, `the window to ${bodyName(survey.destinationBodyId)}`)}>
                            {moving ? 'Advancing…' : 'Advance to the window'}
                          </button></div>
                        </>}
                  </Step>
                  <Step n={2} done={craft !== undefined} title="Spacecraft">
                    {craft ? (
                      <>
                        {candidates.length > 1 && <SelectField id="win-craft" label={`In orbit about ${bodyName(survey.originBodyId)}`} value={craft.id} onChange={setCraftId} options={candidates.map((c) => ({ value: c.id, label: c.name }))} />}
                        <p style={{ ...noteTextStyle, ...(enough ? {} : { color: theme.warn }) }}>
                          {craft.name} has {formatSpeed(deltaV)}; this transfer needs {formatSpeed(chosen.totalDeltaVMPerS)}{enough ? '.' : ' from the right parking orbit.'}
                        </p>
                      </>
                    ) : <p style={noteTextStyle}>None circles {bodyName(survey.originBodyId)} yet. Put one in the plane the departure needs.</p>}
                    <div><button key={craft || !there ? 'plain' : 'primary'} type="button" style={craft || !there ? btnStyle : primaryBtnStyle} disabled={disabled || moving || gone}
                      onClick={() => onNewCraft({
                        centralBodyId: survey.originBodyId, altitudeKm: String(Number(((survey.parkingRadiusM - (bodies.find((b) => b.id === survey.originBodyId)?.radiusM ?? 0)) / 1000).toFixed(3))),
                        inclinationDeg: chosen.parkingPlane.inclinationDeg.toFixed(3), raanDeg: chosen.parkingPlane.raanDeg.toFixed(3), requiredDeltaVMPerS: chosen.totalDeltaVMPerS,
                      })}>New spacecraft in this plane…</button></div>
                  </Step>
                  <Step n={3} done={false} title="Transfer">
                    <p style={noteTextStyle}>{there || !craft ? 'Refines the window by flying it with the gravity of every body, both burns included.' : 'Best designed close to the departure: a long wait in the parking orbit turns its plane and takes time to compute.'}</p>
                    <div><button key={craft && there ? 'primary' : 'plain'} type="button" style={craft && there ? primaryBtnStyle : btnStyle} disabled={disabled || halted || moving || gone || busy || !craft} onClick={() => void design()}>
                      {busy ? 'Designing the transfer…' : 'Design transfer'}
                    </button></div>
                  </Step>
                </ol>
                <ErrorText>{designError}</ErrorText>
              </div>
            )}
            {survey && (
              <p style={{ ...noteTextStyle, fontSize: 10.5 }}>
                Survey of {survey.departuresS.length * survey.flightTimesS.length} transfers: two-body arcs between the simulated positions of the bodies, and one burn at each end from the
                orbits above. {survey.synodicPeriodS !== null ? `Windows come back about every ${formatSpan(survey.synodicPeriodS)}.` : ''} The numbered marks are the best transfers a
                real flight can hold; close to half a revolution (the ridge) small tilts between the orbits cost much more.
              </p>
            )}
          </>
        )}
      </div>
    </section>
  );
};
