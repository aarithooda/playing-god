import React, { useEffect, useMemo, useRef, useState } from 'react';
import type { TransferWindowsDto } from '../../api/types';
import type { Calendar } from '../../sim/calendar';
import { formatSpan, formatSpeed } from '../../sim/spaceflight/format';
import {
  dateTicks, dayTicks, levels, METRICS, minimumOf, paint, ramp, transferAt, type ChosenTransfer, type Metric,
} from '../../sim/spaceflight/porkchop';
import { useTheme } from '../../sim/useTheme';
import { theme } from './theme';

const DAY = 86400;
const HEIGHT = 292;
const MARGIN = { left: 46, right: 12, top: 10, bottom: 38 };

interface PorkchopChartProps {
  survey: TransferWindowsDto;
  metric: Metric;
  calendar: Calendar | null;
  nowS: number;
  chosen: ChosenTransfer | null;
  onChoose: (row: number, column: number) => void;
  onChooseOpportunity: (index: number) => void;
}

/**
 * The launch-window chart: departure across, flight time up, colour for the cost. The bands meet along contour lines, so the "pork chops"
 * around each window can be read as on a printed plot. Hover reads any transfer, a click or the arrow keys choose one.
 */
export const PorkchopChart: React.FC<PorkchopChartProps> = ({ survey, metric, calendar, nowS, chosen, onChoose, onChooseOpportunity }) => {
  const root = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [width, setWidth] = useState(480);
  const [hover, setHover] = useState<{ row: number; column: number } | null>(null);
  const light = useTheme().theme === 'light';
  const colours = ramp(light);
  const m = METRICS[metric];
  const table = m.table(survey);
  const limits = useMemo(() => {
    const least = minimumOf(table);
    return least === null ? [] : levels(least * m.scale, metric === 'c3');
  }, [table, m.scale, metric]);

  useEffect(() => {
    const el = root.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => setWidth(Math.max(260, Math.round(el.clientWidth))));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const w = width - MARGIN.left - MARGIN.right, h = HEIGHT - MARGIN.top - MARGIN.bottom;
  const { departuresS, flightTimesS } = survey;
  const t0 = departuresS[0]!, t1 = departuresS[departuresS.length - 1]!, f0 = flightTimesS[0]!, f1 = flightTimesS[flightTimesS.length - 1]!;
  const x = (t: number) => (w * (t - t0)) / (t1 - t0);
  const y = (f: number) => h * (1 - (f - f0) / (f1 - f0));

  useEffect(() => {
    const el = canvas.current;
    const ctx = limits.length ? el?.getContext?.('2d') : null;
    if (!el || !ctx) return;
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    el.width = Math.round(w * ratio);
    el.height = Math.round(h * ratio);
    ctx.putImageData(new ImageData(new Uint8ClampedArray(paint(table, limits, m.scale, colours, el.width, el.height)), el.width, el.height), 0, 0);
  }, [table, limits, m.scale, colours, w, h]);

  const xTicks = (calendar && dateTicks(t0, t1, Math.max(3, Math.floor(w / 78)), calendar)) || dayTicks(t0 - survey.analysedAtS, t1 - survey.analysedAtS, Math.max(3, Math.floor(w / 70))).map((t) => ({ ...t, value: t.value + survey.analysedAtS }));
  const dated = calendar !== null && xTicks.some((t) => /[A-Z]|^\d{4}$/.test(t.label));
  const yTicks = dayTicks(f0, f1, 5);

  const cellAt = (e: React.PointerEvent | React.MouseEvent) => {
    const box = e.currentTarget.getBoundingClientRect();
    const column = Math.round(((e.clientX - box.left) / box.width) * (departuresS.length - 1));
    const row = Math.round((1 - (e.clientY - box.top) / box.height) * (flightTimesS.length - 1));
    return { row: Math.min(flightTimesS.length - 1, Math.max(0, row)), column: Math.min(departuresS.length - 1, Math.max(0, column)) };
  };
  const nearest = (values: readonly number[], v: number) => values.reduce((best, value, k) => (Math.abs(value - v) < Math.abs(values[best]! - v) ? k : best), 0);
  const onKeyDown = (e: React.KeyboardEvent) => {
    const move = ({ ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [1, 0], ArrowDown: [-1, 0] } as Record<string, [number, number]>)[e.key];
    if (!move) return;
    e.preventDefault();
    e.stopPropagation(); // the arrows also move the camera
    const row = chosen ? nearest(flightTimesS, chosen.arrivalS - chosen.departureS) : 0, column = chosen ? nearest(departuresS, chosen.departureS) : 0;
    onChoose(Math.min(flightTimesS.length - 1, Math.max(0, row + move[0])), Math.min(departuresS.length - 1, Math.max(0, column + move[1])));
  };

  const read = hover ? transferAt(survey, hover.row, hover.column) : null;
  const when = (t: number) => calendar?.date(t) ?? `day ${Math.round((t - survey.analysedAtS) / DAY)}`;
  const past = Math.min(w, Math.max(0, x(nowS)));

  return (
    <div>
      <div ref={root} style={{ position: 'relative', height: HEIGHT }}>
        <canvas ref={canvas} aria-hidden="true" style={{ position: 'absolute', left: MARGIN.left, top: MARGIN.top, width: w, height: h, borderRadius: 3 }} />
        <svg width={width} height={HEIGHT} style={{ position: 'absolute', inset: 0, overflow: 'visible' }} aria-hidden="true">
          <g transform={`translate(${MARGIN.left} ${MARGIN.top})`} fontSize={10.5} fill={theme.textMuted}>
            {xTicks.map((t) => (
              <g key={t.value} transform={`translate(${x(t.value)} ${h})`}>
                <line y2={4} stroke={theme.borderStrong} />
                <text y={16} textAnchor={x(t.value) > w - 22 ? 'end' : x(t.value) < 14 ? 'start' : 'middle'}>{t.label}</text>
              </g>
            ))}
            {yTicks.map((t) => (
              <g key={t.value} transform={`translate(0 ${y(t.value)})`}>
                <line x1={-4} stroke={theme.borderStrong} />
                <text x={-7} dy="0.35em" textAnchor="end">{t.label}</text>
              </g>
            ))}
            <text x={w / 2} y={h + 32} textAnchor="middle">{dated ? 'Departure' : 'Departure (days from now)'}</text>
            <text transform={`translate(${-36} ${h / 2}) rotate(-90)`} textAnchor="middle">Flight time (days)</text>
            {past > 0 && (
              <g>
                <rect width={past} height={h} fill={theme.surface} opacity={0.72} />
                <line x1={past} x2={past} y2={h} stroke={theme.text} strokeWidth={1} strokeDasharray="3 3" />
                {past > 34 && <text x={past - 5} y={12} textAnchor="end" fill={theme.text}>Now</text>}
              </g>
            )}
            {chosen && chosen.departureS >= t0 && chosen.departureS <= t1 && (
              <g transform={`translate(${x(chosen.departureS)} ${y(chosen.arrivalS - chosen.departureS)})`}>
                <circle r={9} fill="none" stroke={theme.surface} strokeWidth={5} />
                <circle r={9} fill="none" stroke={theme.accent} strokeWidth={2.4} />
                {chosen.opportunity === null && <circle r={2.2} fill={theme.accent} stroke={theme.surface} strokeWidth={1} />}
              </g>
            )}
            {hover && read && (
              <g stroke={theme.text} strokeWidth={0.8} opacity={0.75}>
                <line x1={x(read.departureS)} x2={x(read.departureS)} y2={h} />
                <line x2={w} y1={y(read.arrivalS - read.departureS)} y2={y(read.arrivalS - read.departureS)} />
              </g>
            )}
          </g>
        </svg>
        <div
          role="group" tabIndex={0} data-testid="porkchop"
          aria-label={`${m.label} by departure and flight time. Arrow keys move the chosen transfer.`}
          onPointerMove={(e) => setHover(cellAt(e))} onPointerLeave={() => setHover(null)}
          onClick={(e) => { const c = cellAt(e); onChoose(c.row, c.column); }} onKeyDown={onKeyDown}
          style={{ position: 'absolute', left: MARGIN.left, top: MARGIN.top, width: w, height: h, cursor: 'crosshair', touchAction: 'none' }}
        />
        {survey.opportunities.map((o, i) => (
          o.departureS >= t0 && o.departureS <= t1 && o.flightTimeS >= f0 && o.flightTimeS <= f1 ? (
            <button key={i} type="button" className="pg-window-mark" data-chosen={chosen?.opportunity === i} aria-label={`Window ${i + 1}: leave ${when(o.departureS)}, ${formatSpeed(o.totalDeltaVMPerS)}`}
              onClick={() => onChooseOpportunity(i)} style={{ left: MARGIN.left + x(o.departureS), top: MARGIN.top + y(o.flightTimeS) }}>
              {i + 1}
            </button>
          ) : null
        ))}
        {hover && read && (
          <div role="tooltip" data-testid="porkchop-tooltip" style={{
            position: 'absolute', pointerEvents: 'none', zIndex: 2, padding: '7px 9px', borderRadius: 8, background: theme.surface, border: `1px solid ${theme.borderStrong}`,
            boxShadow: theme.shadowSmall, fontSize: 11, lineHeight: 1.5, whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums',
            ...(x(read.departureS) > w / 2 ? { right: width - MARGIN.left - x(read.departureS) + 12 } : { left: MARGIN.left + x(read.departureS) + 12 }),
            ...(y(read.arrivalS - read.departureS) > h / 2 ? { bottom: HEIGHT - MARGIN.top - y(read.arrivalS - read.departureS) + 12 } : { top: MARGIN.top + y(read.arrivalS - read.departureS) + 12 }),
          }}>
            <strong style={{ fontWeight: 600, fontSize: 12.5 }}>{metric === 'c3' ? `${(read.c3M2PerS2 / 1e6).toFixed(2)} km²/s²` : formatSpeed(metric === 'arrival' ? read.arrivalExcessSpeedMPerS : read.totalDeltaVMPerS)}</strong>
            <div style={{ color: theme.textMuted }}>Leave {when(read.departureS)}, arrive {when(read.arrivalS)}</div>
            <div style={{ color: theme.textMuted }}>{formatSpan(read.arrivalS - read.departureS)} in flight</div>
          </div>
        )}
      </div>
      <div style={{ display: 'flex', ...(w < 340 ? { flexDirection: 'column', alignItems: 'stretch', gap: 6 } : { alignItems: 'flex-start', gap: 10 }), marginLeft: MARGIN.left, marginRight: MARGIN.right }} aria-hidden="true">
        <span style={{ fontSize: 10.5, color: theme.textMuted, whiteSpace: 'nowrap', lineHeight: '10px' }}>{m.label}, {m.unit}</span>
        <div style={{ flex: 1, display: 'flex' }}>
          {limits.length > 0 && colours.map((c, k) => (
            <div key={c} style={{ flex: 1, position: 'relative', height: 26 }}>
              <div style={{ height: 9, background: c }} />
              {k < limits.length && <span style={{ position: 'absolute', right: 0, top: 11, transform: 'translateX(50%)', fontSize: 10, color: theme.textMuted, fontVariantNumeric: 'tabular-nums' }}>{limits[k]}</span>}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
