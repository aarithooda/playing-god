import React from 'react';
import type { Calendar } from '../../sim/calendar';
import { formatCountdown } from '../../sim/spaceflight/format';
import type { MissionStop } from '../../sim/spaceflight/timeline';
import { theme } from './theme';

/** A mission shorter than this has the time of day at its stops: they can be hours apart. */
const SHORT_MISSION_S = 30 * 86400;

/** The course of a mission in time: what has happened, what comes next, and when (calendar dates where the universe has them). */
export const MissionTimeline: React.FC<{ stops: readonly MissionStop[]; nowS: number; calendar?: Calendar | null }> = ({ stops, nowS, calendar }) => {
  const short = stops.length > 0 && stops[stops.length - 1]!.timeS - stops[0]!.timeS < SHORT_MISSION_S;
  const when = short ? calendar?.dateTime : calendar?.date;
  return (
    <ol aria-label="Timeline" data-testid="mission-timeline" className="pg-timeline">
      {stops.map((s) => (
        <li key={s.key} data-state={s.state} aria-current={s.state === 'next' ? 'step' : undefined}>
          <span className="pg-timeline__label">{s.label}{s.state === 'done' && <span className="sr-only"> (done)</span>}</span>
          <span className="pg-timeline__time" title={calendar?.dateTime(s.timeS) ?? undefined}>
            {when?.(s.timeS) ?? (s.state === 'done' ? 'done' : formatCountdown(s.timeS, nowS))}
            {calendar && s.state === 'next' && <span style={{ color: theme.textMuted, ...(short ? { display: 'block' } : {}) }}>{short ? '' : ' · '}{formatCountdown(s.timeS, nowS)}</span>}
          </span>
        </li>
      ))}
    </ol>
  );
};
