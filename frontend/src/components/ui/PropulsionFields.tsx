import React from 'react';
import type { PerformanceDto, VehicleDto, VehiclesDto } from '../../api/types';
import { formatMass, formatSpan, formatSpeed } from '../../sim/spaceflight/format';
import { Fact, Facts, NumberField, SelectField, grid2 } from './flightUi';
import { btnStyle, noteTextStyle } from './styles';
import { theme } from './theme';

export type PropulsionText = { dryMassKg: string; propellantKg: string; thrustN: string; ispS: string };
const KEYS = ['dryMassKg', 'propellantKg', 'thrustN', 'ispS'] as const;

/** A published figure as it is put into a field: whole kilograms and newtons (the sources are no finer), tenths of a second. */
export function vehicleText(v: VehicleDto): PropulsionText {
  const p = v.properties;
  return { dryMassKg: String(Math.round(p.dryMassKg.value)), propellantKg: String(Math.round(p.propellantKg.value)), thrustN: String(Math.round(p.thrustN.value)), ispS: String(Number(p.ispS.value.toFixed(1))) };
}

/** What is spare on top of the delta-v a transfer needs, when the tanks are filled for it. */
export const SPARE = 0.05;

interface PropulsionFieldsProps {
  vehicles: VehiclesDto;
  vehicleId: string;
  onVehicle: (id: string) => void;
  values: PropulsionText;
  onChange: (key: keyof PropulsionText, value: string) => void;
  invalid: Record<keyof PropulsionText, boolean>;
  /** The backend's answer for these figures (null while it is being asked or the form is incomplete). */
  performance: PerformanceDto | null;
  /** Delta-v a chosen transfer needs, if the form was opened from one. */
  needMPerS: number | null;
  /** The fields of the stages below it, shown before what the whole vehicle can do. */
  stages?: React.ReactNode;
  staged?: boolean;
}

/** Masses and engine of a new spacecraft: from a real vehicle or typed in, and what they can do. */
export const PropulsionFields: React.FC<PropulsionFieldsProps> = ({ vehicles, vehicleId, onVehicle, values, onChange, invalid, performance: p, needMPerS, stages, staged = false }) => {
  const vehicle = vehicles.entries.find((v) => v.id === vehicleId);
  const published = vehicle ? vehicleText(vehicle) : null;
  const changed = published !== null && KEYS.some((k) => published[k] !== values[k]);
  const sources = vehicle ? [...new Map(KEYS.flatMap((k) => vehicle.properties[k].sources).map((s) => [s.url, s])).values()] : [];
  const notes = vehicle ? KEYS.flatMap((k) => (vehicle.properties[k].note ? [`${LABELS[k]}: ${vehicle.properties[k].note}`] : [])) : [];
  const short = needMPerS !== null && p !== null && p.deltaVMPerS < needMPerS;
  return (
    <fieldset style={{ border: 0, margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 9, minWidth: 0 }}>
      <legend className="sr-only">Masses and engine</legend>
      {vehicles.entries.length > 0 && (
        <SelectField id="craft-vehicle" label="Vehicle" value={vehicleId} onChange={onVehicle}
          options={[{ value: '', label: 'My own figures' }, ...vehicles.entries.map((v) => ({ value: v.id, label: v.name }))]} />
      )}
      {vehicle && (
        <div style={{ ...noteTextStyle, fontSize: 11 }}>
          <span>{vehicle.summary}{changed ? ' You changed its published figures.' : ''}</span>
          <details style={{ marginTop: 3 }}>
            <summary style={{ cursor: 'pointer' }}>Sources</summary>
            <ul style={{ margin: '4px 0 0', paddingLeft: 16 }}>
              {sources.map((s) => <li key={s.url}><a href={s.url} target="_blank" rel="noreferrer" style={{ color: theme.info }}>{s.citation}</a></li>)}
              {notes.map((n) => <li key={n}>{n}</li>)}
            </ul>
            <p style={{ margin: '4px 0 0' }}>{vehicles.notes}</p>
          </details>
        </div>
      )}
      <div style={grid2}>
        <NumberField id="craft-dry" label="Dry mass" unit="kg" value={values.dryMassKg} onChange={(x) => onChange('dryMassKg', x)} invalid={invalid.dryMassKg} />
        <NumberField id="craft-prop" label="Propellant" unit="kg" value={values.propellantKg} onChange={(x) => onChange('propellantKg', x)} invalid={invalid.propellantKg} />
        <NumberField id="craft-thrust" label="Thrust" unit="N" value={values.thrustN} onChange={(x) => onChange('thrustN', x)} invalid={invalid.thrustN} hint="0 = no engine" />
        <NumberField id="craft-isp" label="Specific impulse" unit="s" value={values.ispS} onChange={(x) => onChange('ispS', x)} invalid={invalid.ispS} />
      </div>
      {stages}
      {p && (
        <div data-testid="performance" style={{ borderTop: `1px solid ${theme.border}`, paddingTop: 8 }}>
          <Facts label={staged ? 'What the whole vehicle can do' : 'What it can do'}>
            <Fact label="Delta-v" testId="performance-delta-v" value={formatSpeed(p.deltaVMPerS)} tone={needMPerS === null ? undefined : short ? 'danger' : 'ok'} />
            {needMPerS !== null && <Fact label="This transfer needs" value={formatSpeed(needMPerS)} />}
            <Fact label="Longest burn" value={p.burnTimeS === null ? 'no engine' : formatSpan(p.burnTimeS)} />
            <Fact label="Thrust to weight" value={p.thrustToWeight >= 0.001 || p.thrustToWeight === 0 ? Number(p.thrustToWeight.toPrecision(3)).toString() : p.thrustToWeight.toExponential(1)} />
          </Facts>
          {short && (
            <div role="status" style={{ marginTop: 6, fontSize: 12, lineHeight: 1.45 }}>
              {p.propellantForRequiredKg === null
                ? staged ? 'Not enough for the transfer. Give a stage more propellant, or add another stage.'
                  : 'No amount of propellant gives this engine enough: choose a higher specific impulse, or add a stage.'
                : <>
                    <span style={{ display: 'block', marginBottom: 5 }}>Not enough for the transfer. {formatMass(p.propellantForRequiredKg)} of propellant would do, with {SPARE * 100}% to spare.</span>
                    <button type="button" style={btnStyle} onClick={() => onChange('propellantKg', String(Math.ceil(p.propellantForRequiredKg!)))}>Fill the tanks for it</button>
                  </>}
            </div>
          )}
        </div>
      )}
    </fieldset>
  );
};

const LABELS: Record<keyof PropulsionText, string> = { dryMassKg: 'Dry mass', propellantKg: 'Propellant', thrustN: 'Thrust', ispS: 'Specific impulse' };
