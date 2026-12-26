import React, { useEffect, useMemo, useRef, useState } from 'react';
import type { OrbitDto, OrbitPreviewDto, OrbitPreviewRequestDto, SpacecraftForcesDto, VehiclesDto } from '../../api/types';
import { formatAngle, formatDrift, formatLength, formatSpan, formatSpeed, parseNumber, plainName } from '../../sim/spaceflight/format';
import type { SpaceflightApi } from '../../sim/spaceflight/useSpaceflight';
import type { BodyView } from '../../sim/viewModel';
import type { CraftPrefill } from './WindowExplorer';
import { NO_VEHICLES } from '../../sim/useVehicles';
import { PropulsionFields, SPARE, vehicleText } from './PropulsionFields';
import { SpacecraftForces } from './SpacecraftForces';
import { StageFields, type StageText, stageRequest } from './StageFields';
import { CraftGlyph, ErrorText, Fact, Facts, NumberField, SelectField, grid2 } from './flightUi';
import { btnStyle, drawerSectionStyle, noteTextStyle, primaryBtnStyle, sectionTitleStyle } from './styles';
import { theme } from './theme';

interface SpacecraftPanelProps {
  api: SpaceflightApi;
  bodies: readonly BodyView[];
  selectedBodyId?: string;
  onSelect: (id: string) => void;
  /** A spacecraft was created: the workspace selects it and flies the camera to its orbit. */
  onCreated: (id: string) => void;
  disabled: boolean;
  /** Why spacecraft cannot be added now (history view, an immutable run); shown instead of the form. */
  blockedReason?: string;
  /** Opens the form with an orbit chosen elsewhere (a launch window); a new `nonce` is a new request. */
  prefill?: CraftPrefill;
  /** Real vehicles whose figures the form can start from. */
  vehicles?: VehiclesDto;
}

const WARNINGS: Record<string, string> = {
  escape_trajectory: 'This is an escape trajectory: the spacecraft will leave the body.',
  periapsis_below_surface: 'The periapsis is below the surface: the spacecraft would impact.',
  apoapsis_outside_sphere_of_influence: "The apoapsis lies outside the central body's sphere of influence: other bodies will dominate there.",
};

const DEFAULTS = {
  name: 'Explorer 1', altitudeKm: '300', eccentricity: '0', inclinationDeg: '0', raanDeg: '0', argPeriapsisDeg: '0', trueAnomalyDeg: '0',
  xKm: '7000', yKm: '0', zKm: '0', vxKmS: '0', vyKmS: '7.5', vzKmS: '0',
  dryMassKg: '3000', propellantKg: '12000', thrustN: '50000', ispS: '450', radiusM: '5', colorHex: '#8fd3ff', dragAreaM2: '10', dragCoefficient: '2.2',
};

/** The orbit's plane given by inclination and node on the planet's equator (no body has this id). */
const EQUATOR = ':equator';

const grid3: React.CSSProperties = { display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 8 };

/** One-line description of where a spacecraft is, from the backend's osculating orbit. */
export function orbitSummary(orbit: OrbitDto | null | undefined): string {
  if (!orbit) return 'no body to orbit';
  if (orbit.regime === 'escape') return `escaping ${orbit.referenceBodyName}`;
  if (orbit.regime === 'degenerate') return `near ${orbit.referenceBodyName}`;
  const apsides = `${formatLength(orbit.periapsisAltitudeM)} × ${formatLength(orbit.apoapsisAltitudeM)}`;
  return orbit.regime === 'suborbital' ? `${orbit.referenceBodyName} · impact trajectory` : `${orbit.referenceBodyName} · ${apsides}`;
}

/** The spacecraft of the universe and the form that places a new one into an orbit about a body. */
export const SpacecraftPanel: React.FC<SpacecraftPanelProps> = ({ api, bodies, selectedBodyId, onSelect, onCreated, disabled, blockedReason, prefill, vehicles = NO_VEHICLES }) => {
  const centralOptions = useMemo(() => bodies.filter((b) => b.kind !== 'spacecraft'), [bodies]);
  const [open, setOpen] = useState(false);
  const [v, setV] = useState(DEFAULTS);
  const [centralId, setCentralId] = useState('');
  const [planeOf, setPlaneOf] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [by, setBy] = useState<'orbit' | 'state'>('orbit');
  const [vehicleId, setVehicleId] = useState('');
  const [stages, setStages] = useState<StageText[]>([]);
  const [preview, setPreview] = useState<OrbitPreviewDto | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);

  // A sensible default body to orbit: the selected one, else Earth, else the heaviest planet (a star makes a poor parking orbit).
  const defaultCentral = useMemo(() => {
    const planets = centralOptions.filter((b) => b.kind === 'planet');
    const pick = planets.find((b) => b.id === selectedBodyId) ?? planets.find((b) => /^Earth\b/.test(b.name))
      ?? [...(planets.length ? planets : centralOptions)].sort((a, b) => b.massKg - a.massKg)[0];
    return pick?.id ?? '';
  }, [centralOptions, selectedBodyId]);
  const central = centralOptions.some((b) => b.id === centralId) ? centralId : defaultCentral;
  const planeOptions = centralOptions.filter((b) => b.id !== central);
  // what acts on spacecraft here, and which bodies have a known axis: asked again when the bodies or the choice change
  const [forces, setForces] = useState<SpacecraftForcesDto | null>(null);
  const forcesKey = `${api.forcesOn?.oblateness} ${api.forcesOn?.drag} ${centralOptions.map((b) => `${b.id}:${b.massKg}:${b.radiusM}`).join(' ')}`;
  useEffect(() => {
    let current = true;
    void api.readForces().then((result) => { if (current && result.ok) setForces(result.value); });
    return () => { current = false; };
  }, [api.readForces, forcesKey]);
  const hasEquator = forces?.flattenedBodyIds.includes(central) ?? false;
  const fromEquator = planeOf === EQUATOR && hasEquator;
  const plane = planeOptions.some((b) => b.id === planeOf) ? planeOf : '';
  const centralName = plainName(centralOptions.find((b) => b.id === central)?.name ?? '');

  const form = useRef<HTMLFormElement>(null);
  const [need, setNeed] = useState<number | null>(null);
  useEffect(() => {
    if (!prefill) return;
    setCentralId(prefill.centralBodyId);
    setPlaneOf('');
    setBy('orbit');
    setV((old) => ({ ...old, altitudeKm: prefill.altitudeKm, eccentricity: '0', inclinationDeg: prefill.inclinationDeg, raanDeg: prefill.raanDeg, argPeriapsisDeg: '0', trueAnomalyDeg: '0' }));
    setNeed(prefill.requiredDeltaVMPerS);
    setError(null);
    setOpen(true);
    requestAnimationFrame(() => form.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefill?.nonce]);

  const set = (key: keyof typeof DEFAULTS) => (value: string) => setV((old) => ({ ...old, [key]: value }));
  const orbitKeys = ['altitudeKm', 'eccentricity', 'inclinationDeg', 'raanDeg', 'argPeriapsisDeg', 'trueAnomalyDeg'] as const;
  const stateKeys = ['xKm', 'yKm', 'zKm', 'vxKmS', 'vyKmS', 'vzKmS'] as const;
  const engineKeys = ['dryMassKg', 'propellantKg', 'thrustN', 'ispS', 'radiusM', 'dragAreaM2', 'dragCoefficient'] as const;
  const n = Object.fromEntries([...orbitKeys, ...stateKeys, ...engineKeys].map((k) => [k, parseNumber(v[k])])) as Record<typeof orbitKeys[number] | typeof stateKeys[number] | typeof engineKeys[number], number | null>;
  const placementKeys: readonly (keyof typeof n)[] = by === 'orbit' ? orbitKeys : stateKeys;
  const below = stageRequest(stages);
  const propulsion = engineKeys.every((k) => n[k] !== null) && below ? { dryMassKg: n.dryMassKg!, propellantKg: n.propellantKg!, thrustN: n.thrustN!, ispS: n.ispS!, ...(below.length ? { stages: below } : {}) } : null;
  const placed = central !== '' && placementKeys.every((k) => n[k] !== null);
  const complete = placed && propulsion !== null && n.radiusM! > 0 && v.name.trim() !== '';
  const placement: Pick<OrbitPreviewRequestDto, 'orbit' | 'state'> | null = !placed ? null : by === 'orbit' ? { orbit: {
    centralBodyId: central, periapsisAltitudeM: n.altitudeKm! * 1000, eccentricity: n.eccentricity!,
    argPeriapsisDeg: n.argPeriapsisDeg!, trueAnomalyDeg: n.trueAnomalyDeg!,
    ...(plane ? { matchPlaneOfBodyId: plane } : { inclinationDeg: n.inclinationDeg!, raanDeg: n.raanDeg!, ...(fromEquator ? { anglesFrom: 'equator' as const } : {}) }),
  } } : { state: {
    positionM: { x: n.xKm! * 1000, y: n.yKm! * 1000, z: n.zKm! * 1000 }, velocityMPerS: { x: n.vxKmS! * 1000, y: n.vyKmS! * 1000, z: n.vzKmS! * 1000 },
    relativeToBodyId: central,
  } };
  const request: OrbitPreviewRequestDto | null = placement && propulsion ? { ...placement, propulsion, ...(need !== null ? { requiredDeltaVMPerS: need * (1 + SPARE) } : {}) } : null;
  const requestKey = request ? JSON.stringify(request) : '';

  // The preview is the backend's answer for exactly this request (debounced); nothing is created by it.
  const latest = useRef(0);
  useEffect(() => {
    if (!open || !request) {
      latest.current += 1; // an answer still on its way belongs to a request that is no longer there
      setPreview(null);
      setPreviewError(null);
      return undefined;
    }
    const ticket = ++latest.current;
    const timer = setTimeout(async () => {
      const result = await api.previewOrbit(request);
      if (ticket !== latest.current) return;
      if (result.ok) {
        setPreview(result.value);
        setPreviewError(null);
      } else {
        setPreview(null);
        setPreviewError(result.error);
      }
    }, 300);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, requestKey, api.previewOrbit, api.forcesOn?.oblateness]);

  /** From an orbit to a state vector: the fields start as the same place (the backend's numbers), so there is something to change. */
  const placeBy = (next: string) => {
    if (next === 'state' && by === 'orbit' && preview?.relativePositionM && preview.orbit.referenceBodyId === central) {
      const { relativePositionM: r, relativeVelocityMPerS: u } = preview;
      const km = (m: number) => String(Number((m / 1000).toPrecision(10)));
      setV((old) => ({ ...old, xKm: km(r.x), yKm: km(r.y), zKm: km(r.z), vxKmS: km(u.x), vyKmS: km(u.y), vzKmS: km(u.z) }));
    }
    setBy(next as 'orbit' | 'state');
  };
  const chooseVehicle = (id: string) => {
    setVehicleId(id);
    const vehicle = vehicles.entries.find((e) => e.id === id);
    if (vehicle) setV((old) => ({ ...old, ...vehicleText(vehicle) }));
  };

  const create = async () => {
    if (!complete || !placement || !propulsion || busy) return;
    setBusy(true);
    setError(null);
    const result = await api.createSpacecraft({
      name: v.name.trim(), ...propulsion, ...placement,
      ...(v.radiusM !== DEFAULTS.radiusM ? { radiusM: n.radiusM! } : {}), ...(v.dragAreaM2 !== DEFAULTS.dragAreaM2 ? { dragAreaM2: n.dragAreaM2! } : {}),
      ...(v.dragCoefficient !== DEFAULTS.dragCoefficient ? { dragCoefficient: n.dragCoefficient! } : {}), ...(v.colorHex !== DEFAULTS.colorHex ? { colorHex: v.colorHex } : {}),
    });
    setBusy(false);
    if (result.ok) {
      setOpen(false);
      setNeed(null);
      setBy('orbit');
      setVehicleId('');
      setStages([]);
      setV((old) => ({ ...DEFAULTS, name: nextName(old.name) }));
      onCreated(result.value.body.id);
    } else setError(result.error);
  };

  return (
    <section aria-labelledby="spacecraft-heading" style={{ ...drawerSectionStyle, borderTop: 'none', paddingTop: 0 }}>
      <h3 id="spacecraft-heading" style={sectionTitleStyle}>Spacecraft</h3>
      {api.spacecraft.length === 0 ? (
        <p style={noteTextStyle}>No spacecraft yet. A spacecraft is a body of this universe with propulsion: it is pulled by every other body and moves only by gravity{api.forcesOn?.drag ? ', its own burns and the resistance of air' : ' and its own burns'}.</p>
      ) : (
        <ul aria-label="Spacecraft" style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 6 }}>
          {api.spacecraft.map((craft) => (
            <li key={craft.id}>
              <button type="button" data-testid="spacecraft-row" aria-pressed={craft.id === selectedBodyId} onClick={() => onSelect(craft.id)}
                style={{
                  ...btnStyle, width: '100%', display: 'flex', alignItems: 'center', gap: 9, textAlign: 'left', padding: '8px 10px',
                  border: `1px solid ${craft.id === selectedBodyId ? theme.accentLine : theme.border}`, background: craft.id === selectedBodyId ? theme.accentSoft : theme.tint,
                }}>
                <CraftGlyph color={craft.colorHex} />
                <span style={{ minWidth: 0, flex: 1 }}>
                  <span style={{ display: 'block', fontSize: 12.5, fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{craft.name}</span>
                  <span style={{ display: 'block', fontSize: 11, color: theme.textMuted, fontWeight: 400 }}>{orbitSummary(craft.spacecraft?.orbit)}</span>
                </span>
                <span style={{ fontSize: 11, color: theme.textMuted, fontWeight: 400, fontVariantNumeric: 'tabular-nums' }} title="Delta-v left in the tanks (rocket equation)">
                  Δv {formatSpeed(craft.spacecraft?.deltaVRemainingMPerS)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}

      <SpacecraftForces forces={forces} bodyName={(id) => bodies.find((b) => b.id === id)?.name ?? id} onChange={api.changeForces} disabled={disabled || !!blockedReason} />

      {blockedReason ? (
        <p role="status" style={noteTextStyle}>{blockedReason}</p>
      ) : !open ? (
        <button key={api.spacecraft.length === 0 ? 'first' : 'more'} type="button" style={api.spacecraft.length === 0 ? primaryBtnStyle : btnStyle} disabled={disabled || centralOptions.length === 0}
          onClick={() => { setOpen(true); setError(null); setNeed(null); }}>
          New spacecraft…
        </button>
      ) : (
        <form ref={form} aria-label="New spacecraft" noValidate onSubmit={(e) => { e.preventDefault(); void create(); }}
          style={{ display: 'flex', flexDirection: 'column', gap: 10, padding: 10, borderRadius: 8, background: theme.tint, border: `1px solid ${theme.border}` }}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
            <label htmlFor="craft-name" style={{ fontSize: 12, color: theme.textMuted }}>Name</label>
            <input id="craft-name" value={v.name} maxLength={64} onChange={(e) => set('name')(e.target.value)}
              style={{ background: 'var(--well)', border: `1px solid ${theme.borderStrong}`, color: theme.text, padding: '5px 7px', borderRadius: 7, fontSize: 12.5 }} />
          </div>
          <div style={grid2}>
            <SelectField id="craft-central" label={by === 'orbit' ? 'Orbit about' : 'Relative to'} value={central} onChange={setCentralId}
              options={centralOptions.map((b) => ({ value: b.id, label: b.name }))} />
            <SelectField id="craft-placement" label="Place by" value={by} onChange={placeBy}
              options={[{ value: 'orbit', label: 'Orbit' }, { value: 'state', label: 'Position and velocity' }]} />
          </div>
          {by === 'orbit' ? (
            <>
              <div style={grid2}>
                <NumberField id="craft-altitude" label="Periapsis altitude" unit="km" value={v.altitudeKm} onChange={set('altitudeKm')} invalid={n.altitudeKm === null} />
                <NumberField id="craft-ecc" label="Eccentricity" value={v.eccentricity} onChange={set('eccentricity')} invalid={n.eccentricity === null} hint="0 = circular" />
              </div>
              <SelectField id="craft-plane" label="Orbit plane" value={fromEquator ? EQUATOR : plane} onChange={setPlaneOf}
                options={[{ value: '', label: 'From inclination and node (below)' }, ...(hasEquator ? [{ value: EQUATOR, label: `From inclination and node on ${centralName}'s equator` }] : []), ...planeOptions.map((b) => ({ value: b.id, label: `Match the plane of ${b.name}'s orbit` }))]} />
              <div style={grid2}>
                <NumberField id="craft-inc" label="Inclination" unit="deg" value={v.inclinationDeg} onChange={set('inclinationDeg')} disabled={plane !== ''} invalid={n.inclinationDeg === null} />
                <NumberField id="craft-raan" label="Ascending node" unit="deg" value={v.raanDeg} onChange={set('raanDeg')} disabled={plane !== ''} invalid={n.raanDeg === null} />
                <NumberField id="craft-argp" label="Arg. of periapsis" unit="deg" value={v.argPeriapsisDeg} onChange={set('argPeriapsisDeg')} invalid={n.argPeriapsisDeg === null} />
                <NumberField id="craft-nu" label="True anomaly" unit="deg" value={v.trueAnomalyDeg} onChange={set('trueAnomalyDeg')} invalid={n.trueAnomalyDeg === null} hint="position on the orbit" />
              </div>
            </>
          ) : (
            <>
              <div style={grid3}>
                {(['x', 'y', 'z'] as const).map((a) => <NumberField key={a} id={`craft-${a}`} label={a} unit="km" value={v[`${a}Km`]} onChange={set(`${a}Km`)} invalid={n[`${a}Km`] === null} />)}
              </div>
              <div style={grid3}>
                {(['x', 'y', 'z'] as const).map((a) => <NumberField key={a} id={`craft-v${a}`} label={`v${a}`} unit="km/s" value={v[`v${a}KmS`]} onChange={set(`v${a}KmS`)} invalid={n[`v${a}KmS`] === null} />)}
              </div>
            </>
          )}
          <p style={{ ...noteTextStyle, fontSize: 10.5 }}>
            {by === 'orbit' && fromEquator ? `Angles are measured from ${centralName}'s equator, the node eastward from where the equator goes down through the simulation's x-y plane (for Earth, the vernal equinox).`
              : <>{by === 'orbit' ? 'Angles are measured from' : 'Measured from the centre of the body, along the axes of'} the simulation&apos;s x-y plane and +x axis (the ecliptic of J2000.0 in the Solar System presets, not a planet&apos;s equator).</>}
          </p>
          {preview && (
            <div data-testid="orbit-preview" style={{ borderTop: `1px solid ${theme.border}`, paddingTop: 8 }}>
              <Facts label="Orbit preview">
                <Fact label="Period" value={preview.orbit.periodS === null ? 'not a closed orbit' : formatSpan(preview.orbit.periodS)} testId="preview-period" />
                <Fact label="Speed at start" value={formatSpeed(preview.orbit.speedMPerS)} testId="preview-speed" />
                <Fact label="Apoapsis altitude" value={formatLength(preview.orbit.apoapsisAltitudeM)} />
                {fromEquator ? <Fact label={`Inclination to ${centralName}'s equator`} value={formatAngle(preview.orbit.equatorInclinationDeg)} /> : <Fact label="Inclination" value={formatAngle(preview.orbit.inclinationDeg)} />}
                {preview.orbit.nodeDriftDegPerDay !== null && <Fact label="The bulge turns its plane by" value={formatDrift(preview.orbit.nodeDriftDegPerDay)} testId="preview-node-drift" />}
              </Facts>
              {preview.warnings.map((w) => <p key={w} role="status" style={{ ...noteTextStyle, color: theme.warn, marginTop: 4 }}>{WARNINGS[w] ?? w}</p>)}
            </div>
          )}
          <PropulsionFields vehicles={vehicles} vehicleId={vehicleId} onVehicle={chooseVehicle} values={v} onChange={(key, value) => set(key)(value)}
            invalid={{ dryMassKg: n.dryMassKg === null, propellantKg: n.propellantKg === null, thrustN: n.thrustN === null, ispS: n.ispS === null }}
            performance={preview?.performance ?? null} needMPerS={need} staged={stages.length > 0}
            stages={<StageFields stages={stages} onChange={setStages} vehicles={vehicles} shares={preview?.performance?.stageDeltaVMPerS ?? []} />} />
          <details>
            <summary style={{ ...noteTextStyle, cursor: 'pointer' }}>Size, colour and drag</summary>
            <div style={{ ...grid2, marginTop: 6 }}>
              <NumberField id="craft-radius" label="Collision radius" unit="m" value={v.radiusM} onChange={set('radiusM')} invalid={n.radiusM === null || n.radiusM <= 0} />
              <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
                <label htmlFor="craft-colour" style={{ fontSize: 12, color: theme.textMuted }}>Colour</label>
                <input id="craft-colour" type="color" value={v.colorHex} onChange={(e) => set('colorHex')(e.target.value)} style={{ width: '100%', height: 28, padding: 2, background: 'var(--well)', border: `1px solid ${theme.borderStrong}`, borderRadius: 7 }} />
              </div>
              <NumberField id="craft-drag-area" label="Area facing the air" unit="m²" value={v.dragAreaM2} onChange={set('dragAreaM2')} invalid={n.dragAreaM2 === null || n.dragAreaM2 < 0} hint="counts only with air resistance on" />
              <NumberField id="craft-drag-coefficient" label="Drag coefficient" value={v.dragCoefficient} onChange={set('dragCoefficient')} invalid={n.dragCoefficient === null || n.dragCoefficient < 0} hint="2.2 for most satellites" />
            </div>
          </details>
          {previewError && <p role="status" data-testid="orbit-preview-error" style={{ ...noteTextStyle, color: theme.danger }}>{previewError}</p>}
          <ErrorText>{error}</ErrorText>
          <div style={{ display: 'flex', gap: 6 }}>
            <button type="submit" style={primaryBtnStyle} disabled={disabled || busy || !complete || previewError !== null}>{busy ? 'Creating…' : 'Create spacecraft'}</button>
            <button type="button" style={btnStyle} onClick={() => setOpen(false)} disabled={busy}>Cancel</button>
          </div>
        </form>
      )}
    </section>
  );
};

/** "Explorer 1" -> "Explorer 2": the next default name after a spacecraft was created. */
function nextName(name: string): string {
  const m = name.match(/^(.*?)(\d+)$/);
  return m ? `${m[1]}${Number(m[2]) + 1}` : DEFAULTS.name;
}
