import React, { useRef } from 'react';
import type { StageSpecDto, VehiclesDto } from '../../api/types';
import { formatMass, formatSpeed, parseNumber } from '../../sim/spaceflight/format';
import { type PropulsionText, vehicleText } from './PropulsionFields';
import { NumberField, SelectField, grid2 } from './flightUi';
import { btnStyle, inputStyle, labelStyle, noteTextStyle } from './styles';
import { theme } from './theme';

/** One stage as it is typed. */
export interface StageText extends PropulsionText { key: number; name: string; vehicleId: string }

/** As many as the backend takes. */
export const MAX_STAGES = 4;
const OWN: PropulsionText = { dryMassKg: '2000', propellantKg: '20000', thrustN: '100000', ispS: '450' };
const FIGURES = [['dryMassKg', 'Dry mass', 'kg'], ['propellantKg', 'Propellant', 'kg'], ['thrustN', 'Thrust', 'N'], ['ispS', 'Specific impulse', 's']] as const;

const positive = (text: string): number | null => {
  const n = parseNumber(text);
  return n !== null && n > 0 ? n : null;
};

/**
 * The stages to ask the backend for, in the order they burn, or null while one is incomplete. On the form they stand below the spacecraft
 * as they do in a vehicle, the last one at the bottom: that one burns first.
 */
export function stageRequest(stages: readonly StageText[]): StageSpecDto[] | null {
  const out: StageSpecDto[] = [];
  for (const s of [...stages].reverse()) {
    const [dryMassKg, propellantKg, thrustN, ispS] = [positive(s.dryMassKg), positive(s.propellantKg), positive(s.thrustN), positive(s.ispS)];
    if (s.name.trim() === '' || dryMassKg === null || propellantKg === null || thrustN === null || ispS === null) return null;
    out.push({ name: s.name.trim(), dryMassKg, propellantKg, thrustN, ispS });
  }
  return out;
}

interface StageFieldsProps {
  /** From the spacecraft down. */
  stages: readonly StageText[];
  onChange: (stages: StageText[]) => void;
  vehicles: VehiclesDto;
  /** What each part adds in the order they burn, the spacecraft last (the backend's; empty while it is being asked). */
  shares: readonly number[];
}

/** The stages below a new spacecraft. */
export const StageFields: React.FC<StageFieldsProps> = ({ stages, onChange, vehicles, shares }) => {
  const nextKey = useRef(1);
  const add = useRef<HTMLButtonElement>(null);
  const boosters = vehicles.entries.filter((v) => v.kind === 'upper-stage');
  const from = (id: string, key: number, count: number): StageText => {
    const vehicle = boosters.find((v) => v.id === id);
    return vehicle ? { key, vehicleId: id, name: shortName(vehicle.name), ...vehicleText(vehicle) } : { key, vehicleId: '', name: `Stage ${count}`, ...OWN };
  };
  const patch = (key: number, change: Partial<StageText>) => onChange(stages.map((s) => (s.key === key ? { ...s, ...change } : s)));
  return (
    <fieldset data-testid="stage-fields" style={{ border: 0, margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 8, minWidth: 0 }}>
      <legend style={{ ...labelStyle, padding: 0, marginBottom: 6 }}>Stages below it</legend>
      {stages.length === 0 && <p style={{ ...noteTextStyle, fontSize: 11 }}>None. A stage burns before the spacecraft&apos;s own engine and is dropped when it is empty.</p>}
      {stages.map((s, i) => {
        const id = `craft-stage-${s.key}`, share = shares.length === stages.length + 1 ? shares[stages.length - 1 - i] : undefined;
        const when = stages.length === 1 ? null : i === stages.length - 1 ? 'burns first' : i === 0 ? 'burns last of these' : null;
        return (
          <div key={s.key} role="group" aria-label={s.name || 'Stage'} data-testid="stage-field" style={{ padding: '8px 9px', borderRadius: 8, border: `1px solid ${theme.border}`, display: 'flex', flexDirection: 'column', gap: 7 }}>
            <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 8, fontSize: 12 }}>
              <span>
                <strong style={{ fontWeight: 600 }}>{s.name || 'Stage'}</strong>
                {when && <span style={{ color: theme.textMuted }}>, {when}</span>}
              </span>
              <span data-testid="stage-share" style={{ color: theme.textMuted, fontVariantNumeric: 'tabular-nums' }}>{share === undefined ? '' : `adds ${formatSpeed(share)}`}</span>
            </div>
            <div style={grid2}>
              {boosters.length > 0 && (
                <SelectField id={`${id}-vehicle`} label="Stage from" value={s.vehicleId} onChange={(v) => patch(s.key, from(v, s.key, stages.length))}
                  options={[{ value: '', label: 'My own figures' }, ...boosters.map((v) => ({ value: v.id, label: v.name }))]} />
              )}
              <div style={{ display: 'flex', flexDirection: 'column', gap: 3, minWidth: 0 }}>
                <label htmlFor={`${id}-name`} style={labelStyle}>Stage name</label>
                <input id={`${id}-name`} value={s.name} maxLength={40} autoComplete="off" aria-invalid={s.name.trim() === ''} onChange={(e) => patch(s.key, { name: e.target.value })} style={inputStyle} />
              </div>
            </div>
            <details open={s.vehicleId === '' ? true : undefined}>
              <summary style={{ ...noteTextStyle, fontSize: 11, cursor: 'pointer' }}>
                {FIGURES.every(([k]) => positive(s[k]) !== null)
                  ? `${formatMass(positive(s.propellantKg)!)} of propellant, ${formatMass(positive(s.dryMassKg)!)} empty`
                  : 'Every figure of a stage must be more than zero'}
              </summary>
              <div style={{ ...grid2, marginTop: 6 }}>
                {FIGURES.map(([k, label, unit]) => <NumberField key={k} id={`${id}-${k}`} label={`Stage ${label.toLowerCase()}`} unit={unit} value={s[k]} onChange={(x) => patch(s.key, { [k]: x })} invalid={positive(s[k]) === null} />)}
              </div>
            </details>
            <div>
              <button type="button" style={{ ...btnStyle, fontSize: 11, padding: '2px 8px' }} aria-label={`Remove ${s.name || 'this stage'}`}
                onClick={() => { onChange(stages.filter((x) => x.key !== s.key)); add.current?.focus(); }}>Remove</button>
            </div>
          </div>
        );
      })}
      {stages.length < MAX_STAGES && (
        <div>
          <button ref={add} type="button" style={btnStyle} onClick={() => onChange([...stages, from(boosters[0]?.id ?? '', nextKey.current++, stages.length + 1)])}>
            {stages.length === 0 ? 'Add a stage' : 'Add another stage below'}
          </button>
        </div>
      )}
    </fieldset>
  );
};

/** "S-IVB, third stage of the Saturn V" is "S-IVB" on board. */
const shortName = (name: string): string => name.split(',')[0]!.trim().slice(0, 40);
