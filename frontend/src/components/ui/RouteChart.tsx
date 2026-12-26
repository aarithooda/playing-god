import React, { useEffect, useMemo, useRef, useState } from 'react';
import type { DirectRouteDto, FlybyRouteDto, FlybyRoutesDto } from '../../api/types';
import { plainName } from '../../sim/spaceflight/format';
import { drawRoute } from '../../sim/spaceflight/routes';
import { theme } from './theme';

const HEIGHT = 300;

/**
 * The way a route takes, seen from above: the orbits of the bodies it touches as thin rings, the flight as the one bright line. Where the bodies
 * are drawn is where they are when the spacecraft gets there, not where they are now.
 */
export const RouteChart: React.FC<{
  survey: FlybyRoutesDto; route: FlybyRouteDto | DirectRouteDto; bodyName: (id: string) => string; when: (t: number) => string;
}> = ({ survey, route, bodyName, when }) => {
  const root = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(480);
  useEffect(() => {
    const el = root.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => setWidth(Math.max(260, Math.round(el.clientWidth))));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const drawing = useMemo(() => drawRoute(survey, route, width, HEIGHT), [survey, route, width]);
  const flyby = 'viaBodyId' in route ? route : null;
  const at = { origin: route.departureS, via: flyby?.flybyS ?? 0, destination: route.arrivalS };
  const title = flyby
    ? `From ${bodyName(survey.originBodyId)} on ${when(at.origin)} past ${bodyName(flyby.viaBodyId)} on ${when(at.via)} to ${bodyName(survey.destinationBodyId)} on ${when(at.destination)}`
    : `Directly from ${bodyName(survey.originBodyId)} on ${when(at.origin)} to ${bodyName(survey.destinationBodyId)} on ${when(at.destination)}`;
  return (
    <div ref={root}>
      <svg role="img" aria-label={title} data-testid="route-chart" width={width} height={HEIGHT} style={{ display: 'block', overflow: 'visible' }}>
        <g fill="none" stroke={theme.textFaint} strokeWidth={1}>
          {drawing.orbits.map((o) => <path key={o.bodyId} d={o.path} />)}
        </g>
        <circle cx={drawing.centre[0]} cy={drawing.centre[1]} r={3} fill={theme.textMuted}><title>{bodyName(survey.primaryBodyId)}</title></circle>
        {drawing.arcs.map((arc, i) => (
          <g key={i}>
            <path d={arc.path} fill="none" stroke={theme.accent} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
            <path d="M-4 -4 3 0 -4 4" transform={`translate(${arc.arrow.at.join(' ')}) rotate(${arc.arrow.angle.toFixed(1)})`} fill="none" stroke={theme.accent} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          </g>
        ))}
        <g fontSize={11} fill={theme.text} style={{ paintOrder: 'stroke' }} stroke="var(--ink-deep)" strokeWidth={3} strokeLinejoin="round">
          {drawing.marks.map((m) => <circle key={m.kind} cx={m.at[0]} cy={m.at[1]} r={4.5} strokeWidth={2} />)}
          {drawing.marks.map((m) => (
            <text key={m.kind} x={m.label.x} y={m.label.y} dy="0.35em" textAnchor={m.label.anchor}>
              {plainName(bodyName(m.bodyId))}<tspan fill={theme.textMuted} dx={5}>{when(at[m.kind])}</tspan>
            </text>
          ))}
        </g>
      </svg>
    </div>
  );
};
