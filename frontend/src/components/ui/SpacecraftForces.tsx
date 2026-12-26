import React, { useState } from 'react';
import type { SpacecraftForcesDto, SpacecraftForcesUpdateDto } from '../../api/types';
import { plainName } from '../../sim/spaceflight/format';
import type { Result } from '../../sim/spaceflight/useSpaceflight';
import { ErrorText } from './flightUi';
import { noteTextStyle } from './styles';
import { theme } from './theme';

interface SpacecraftForcesProps {
  /** What is switched on and on which bodies it is known; null while it is being asked. */
  forces: SpacecraftForcesDto | null;
  bodyName: (id: string) => string;
  onChange: (patch: SpacecraftForcesUpdateDto) => Promise<Result<SpacecraftForcesDto>>;
  disabled: boolean;
}

const words = (names: string[]): string => (names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`);

/** What acts on spacecraft besides the gravity of points: off until somebody asks for it, and part of the universe. */
export const SpacecraftForces: React.FC<SpacecraftForcesProps> = ({ forces, bodyName, onChange, disabled }) => {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!forces) return null;
  const change = async (patch: SpacecraftForcesUpdateDto) => {
    setBusy(true);
    setError(null);
    const result = await onChange(patch);
    setBusy(false);
    if (!result.ok) setError(result.error);
  };
  const known = (ids: string[]) => words(ids.map((id) => plainName(bodyName(id))));
  const choices = [
    { key: 'oblateness', label: 'Flattened planets', where: forces.flattenedBodyIds, none: 'No planet of known shape is here.',
      text: 'The bulge at the equator slowly turns the plane of an orbit and its long axis, and makes the height swing by some kilometres each revolution.' },
    { key: 'drag', label: 'Air resistance', where: forces.airBodyIds, none: 'It is known for Earth only, and Earth is not here.',
      text: 'Slows whatever flies below 1,000 km, so low orbits sink. The air is the US Standard Atmosphere 1976; the real one thickens and thins with the Sun.' },
  ] as const;
  const on = choices.filter((c) => forces[c.key]);
  return (
    <details>
      <summary style={{ cursor: 'pointer', fontSize: 12, color: theme.textMuted }}>
        Finer forces: <span data-testid="forces-summary" style={{ color: theme.text }}>{on.length ? on.map((c) => c.label.toLowerCase()).join(', ') : 'none'}</span>
      </summary>
      <fieldset disabled={disabled || busy} style={{ border: 0, margin: '8px 0 0', padding: 0, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 10 }}>
        <legend className="sr-only">Finer forces on spacecraft</legend>
        {choices.map(({ key, label, where, none, text }) => (
          <div key={key} style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '2px 8px', alignItems: 'start' }}>
            <input id={`force-${key}`} type="checkbox" checked={forces[key]} disabled={where.length === 0 && !forces[key]} aria-describedby={`force-${key}-note`}
              onChange={(e) => void change({ [key]: e.target.checked })} style={{ marginTop: 2 }} />
            <label htmlFor={`force-${key}`} style={{ fontSize: 12.5, fontWeight: 600 }}>{label}</label>
            <p id={`force-${key}-note`} style={{ ...noteTextStyle, gridColumn: 2, margin: 0, fontSize: 11 }}>{text} {where.length ? `Here: ${known([...where])}.` : none}</p>
          </div>
        ))}
        <p style={{ ...noteTextStyle, margin: 0, fontSize: 11 }}>They act on spacecraft only, also while a flight is being designed. Plans made before a change have to be made again.</p>
      </fieldset>
      <ErrorText>{error}</ErrorText>
    </details>
  );
};
