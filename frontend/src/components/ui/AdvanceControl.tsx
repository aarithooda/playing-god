import React, { useEffect, useRef, useState } from 'react';
import type { Calendar } from '../../sim/calendar';
import { formatSpan, parseNumber } from '../../sim/spaceflight/format';
import { Icon } from './Icon';
import { NumberField, SelectField } from './flightUi';
import { btnStyle, labelStyle, inputStyle, noteTextStyle, primaryBtnStyle } from './styles';
import { theme } from './theme';

/** Something that will happen at a known time (a burn, an arrival): offered as a place to advance to. */
export interface TimeTarget {
  key: string;
  /** What is there, as in "advance to {label}". */
  label: string;
  timeS: number;
}

const UNITS = [
  { value: '60', label: 'minutes' }, { value: '3600', label: 'hours' }, { value: '86400', label: 'days' }, { value: '31557600', label: 'years' },
] as const;

/** "Advance to…": runs the simulation to a chosen time (an upcoming event, a date, a duration from now) and stops exactly there. */
export const AdvanceControl: React.FC<{
  nowS: number | null;
  disabled: boolean;
  calendar?: Calendar | null;
  targets?: readonly TimeTarget[];
  onRunTo: (targetS: number, label: string) => void;
}> = ({ nowS, disabled, calendar, targets = [], onRunTo }) => {
  const [open, setOpen] = useState(false);
  const [amount, setAmount] = useState('30');
  const [unit, setUnit] = useState<string>('86400');
  const [date, setDate] = useState('');
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return undefined;
    const outside = (e: PointerEvent) => { if (!root.current?.contains(e.target as Node)) setOpen(false); };
    const escape = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.stopPropagation();
      setOpen(false);
      trigger.current?.focus();
    };
    window.addEventListener('pointerdown', outside, true);
    window.addEventListener('keydown', escape, true);
    return () => {
      window.removeEventListener('pointerdown', outside, true);
      window.removeEventListener('keydown', escape, true);
    };
  }, [open]);

  if (nowS === null) return null;
  const upcoming = targets.filter((t) => t.timeS > nowS).sort((a, b) => a.timeS - b.timeS).slice(0, 5);
  const n = parseNumber(amount);
  const go = (targetS: number, label: string) => {
    setOpen(false);
    onRunTo(targetS, label);
  };
  const dateS = date === '' ? null : calendar?.parse(date) ?? null;
  const dateProblem = date !== '' && (dateS === null ? 'Not a date.' : dateS <= nowS ? 'That date has passed: simulated time only runs forward.' : null);

  return (
    <div ref={root} style={{ position: 'relative' }}>
      <button ref={trigger} type="button" className="pg-icon-btn" aria-label="Advance to a time" aria-expanded={open} aria-haspopup="dialog"
        title="Advance to an event, a date or a time from now, and stop there" disabled={disabled} onClick={() => setOpen((o) => !o)}>
        <Icon name="advance" />
      </button>
      {open && (
        <div role="dialog" aria-label="Advance to a time" className="pg-popover">
          {upcoming.length > 0 && (
            <ul aria-label="Upcoming events" style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 4 }}>
              {upcoming.map((t) => (
                <li key={t.key}>
                  <button type="button" onClick={() => go(t.timeS, t.label)}
                    style={{ ...btnStyle, width: '100%', display: 'flex', justifyContent: 'space-between', gap: 12, textAlign: 'left' }}>
                    <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{t.label.charAt(0).toUpperCase() + t.label.slice(1)}</span>
                    <span style={{ color: theme.textMuted, whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>in {formatSpan(t.timeS - nowS)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <form aria-label="Advance by a duration" noValidate style={{ display: 'grid', gridTemplateColumns: '1fr 1fr auto', gap: 8, alignItems: 'end' }}
            onSubmit={(e) => { e.preventDefault(); if (n !== null && n > 0) go(nowS + n * Number(unit), `${n} ${UNITS.find((u) => u.value === unit)!.label} on`); }}>
            <NumberField id="adv-amount" label="Time from now" value={amount} onChange={setAmount} invalid={n === null || n <= 0} />
            <SelectField id="adv-unit" label="Unit" value={unit} onChange={setUnit} options={UNITS} />
            <button type="submit" style={primaryBtnStyle} disabled={n === null || n <= 0}>Advance</button>
          </form>
          {calendar && (
            <form aria-label="Advance to a date" noValidate style={{ display: 'grid', gridTemplateColumns: '1fr auto', gap: 8, alignItems: 'end' }}
              onSubmit={(e) => { e.preventDefault(); if (dateS !== null && dateS > nowS) go(dateS, calendar.date(dateS)!); }}>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
                <label htmlFor="adv-date" style={labelStyle}>Date</label>
                <input id="adv-date" type="date" value={date} min={calendar.iso(nowS) ?? undefined} onChange={(e) => setDate(e.target.value)} style={inputStyle} />
              </div>
              <button type="submit" style={btnStyle} disabled={dateS === null || dateS <= nowS}>Advance</button>
            </form>
          )}
          {dateProblem && <p role="status" style={{ ...noteTextStyle, color: theme.warn }}>{dateProblem}</p>}
          <p style={noteTextStyle}>Every burn, encounter and collision on the way happens. Pause stops it at any moment.</p>
        </div>
      )}
    </div>
  );
};
