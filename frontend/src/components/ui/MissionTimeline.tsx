import React from 'react';
import type { Calendar } from '../../sim/calendar';
import { formatCountdown } from '../../sim/spaceflight/format';
import type { MissionStop } from '../../sim/spaceflight/timeline';
import { theme } from './theme';

/** The course of a mission in time: what has happened, what comes next, and when (calendar dates where the universe has them). */
export const MissionTimeline: React.FC<{ stops: readonly MissionStop[]; nowS: number; calendar?: Calendar | null }> = ({ stops, nowS, calendar }) => (
  <ol aria-label="Timeline" data-testid="mission-timeline" className="pg-timeline">
    {stops.map((s) => (
      <li key={s.key} data-state={s.state} aria-current={s.state === 'next' ? 'step' : undefined}>
        <span className="pg-timeline__label">{s.label}{s.state === 'done' && <span className="sr-only"> (done)</span>}</span>
        <span className="pg-timeline__time" title={calendar?.dateTime(s.timeS) ?? undefined}>
          {calendar?.date(s.timeS) ?? (s.state === 'done' ? 'done' : formatCountdown(s.timeS, nowS))}
          {calendar && s.state === 'next' && <span style={{ color: theme.textMuted }}> · {formatCountdown(s.timeS, nowS)}</span>}
        </span>
      </li>
    ))}
  </ol>
);
