// De grafieken van Inzichten, eigen SVG en HTML (geen bibliotheek): getal, lijn/vlak, staven
// (staand of liggend), donut en tabel. Elke grafiek heeft een hover-laag, een legenda vanaf twee
// reeksen en een tabel voor een schermlezer. Kleur volgt de reeks (op naam), nooit de rang.

import { type JSX, type ReactNode, useLayoutEffect, useMemo, useRef, useState } from "react";
import { t } from "../i18n";
import type { BucketUnit, Chart, Point, Result, Unit } from "./api";
import { short, timeLabel, value } from "./format";

const SLOTS = 8;
const DONUT_MAX = 7;

/** Een klik op een waarde (staaf, taartstuk, rij): filteren op die waarde. */
export type Pick = (key: string) => void;

// --- Hulpjes -----------------------------------------------------------------------------

function useWidth(): [React.RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth);
    if (typeof ResizeObserver === "undefined") return;
    // Bug 17: één keer per beeld, en kleine verschillen (afronding) niet: anders kon de grafiek
    // blijven schokken tussen twee breedtes
    let frame = 0;
    const ro = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => setWidth((old) => steadyWidth(old, el.clientWidth)));
    });
    ro.observe(el);
    return () => {
      cancelAnimationFrame(frame);
      ro.disconnect();
    };
  }, []);
  return [ref, width];
}

/** De nieuwe breedte, of de oude bij een verschil van hooguit 2 px. */
export function steadyWidth(old: number, now: number): number {
  return Math.abs(now - old) <= 2 && old > 0 ? old : now;
}

/** Een mooie bovengrens en stappen voor de y-as. */
export function niceTicks(max: number, count = 4): number[] {
  if (!(max > 0)) return [0, 1];
  const raw = max / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const ticks: number[] = [];
  for (let v = 0; v <= max + step * 0.001; v += step) ticks.push(v);
  if (ticks[ticks.length - 1] < max) ticks.push(ticks[ticks.length - 1] + step);
  return ticks;
}

/** De reeksen op naam gesorteerd, met een vaste kleur per naam. */
export function seriesOf(rows: readonly Point[]): string[] {
  const names = [...new Set(rows.map((r) => r.series ?? ""))];
  return names.sort((a, b) => a.localeCompare(b));
}

export function color(index: number): string {
  return `var(--ins-${(index % SLOTS) + 1})`;
}

const VALUES = new Set([
  "image", "video", "audio", "document", "pdf", "spreadsheet", "presentation", "folder", "run", "ride", "walk",
  "hike", "swim", "ski", "row", "queued", "running", "done", "failed", "downloading", "movie", "episode", "track",
  // 7-12: delen, gebruikers, grootteklassen en bibliotheken
  "link", "person", "group", "read", "write", "upload", "protected", "open", "never", "expired", "expires", "admin",
  "user", "guest", "active", "disabled", "limited", "unlimited", "lt1mb", "lt100mb", "lt1gb", "gte1gb", "movies",
  "shows", "music", "videos",
]);

/** Een waarde van een indeling als tekst: bekende codes (soort, sport, stand) vertaald. */
export function keyText(key: string): string {
  if (key === "") return t("insights.blank");
  return VALUES.has(key) ? t(`insights.values.${key}` as "insights.values.image") : key;
}

function Legend({ names }: { names: readonly string[] }): JSX.Element | null {
  if (names.length < 2) return null;
  return (
    <ul className="ins-legend">
      {names.map((n, i) => (
        <li key={n}>
          <span className="ins-swatch" style={{ background: color(i) }} aria-hidden="true" />
          {keyText(n)}
        </li>
      ))}
    </ul>
  );
}

function Tip({ x, y, w, children }: { x: number; y: number; w: number; children: ReactNode }): JSX.Element {
  // Naast de lijn, en links ervan als de lijn rechts staat (dan valt hij niet buiten de tegel)
  const left = x > w * 0.6;
  return (
    <div
      className="ins-tip"
      style={{ left: left ? x - 10 : x + 10, top: y, transform: left ? "translateX(-100%)" : undefined }}
      role="presentation"
    >
      {children}
    </div>
  );
}

// --- Getal ---------------------------------------------------------------------------------

export function Kpi({ result }: { result: Result }): JSX.Element {
  const total = result.total ?? 0;
  let delta: ReactNode = null;
  if (result.previous != null) {
    const diff = total - result.previous;
    const pct = result.previous ? (diff / Math.abs(result.previous)) * 100 : null;
    const sign = diff > 0 ? "▲" : diff < 0 ? "▼" : "■";
    const text = pct == null ? value(Math.abs(diff), result.unit) : `${Math.abs(pct).toFixed(pct && Math.abs(pct) < 10 ? 1 : 0)}%`;
    delta = (
      <span className="ins-delta">
        <span aria-hidden="true">{sign} </span>
        {t("insights.vsPrevious", { v: `${diff < 0 ? "−" : diff > 0 ? "+" : ""}${text}` })}
      </span>
    );
  }
  return (
    <div className="ins-kpi">
      <span className="ins-kpi-value">{value(total, result.unit)}</span>
      {delta}
    </div>
  );
}

// --- Lijn en vlak --------------------------------------------------------------------------

const PAD = { r: 12, t: 8, b: 24 };
const LEGEND_H = 36;

/** Ruimte links voor de langste waarde op de y-as. */
function leftPad(ticks: readonly number[], unit: Unit): number {
  return 10 + 6.5 * Math.max(...ticks.map((v) => short(v, unit).length));
}

interface Grid {
  keys: string[];
  names: string[];
  values: Map<string, Map<string, number>>; // reeks → sleutel → waarde
  max: number;
}

function grid(result: Result, stacked: boolean): Grid {
  const keys = [...new Set(result.rows.map((r) => r.key))].sort();
  const names = seriesOf(result.rows);
  const values = new Map<string, Map<string, number>>(names.map((n) => [n, new Map()]));
  for (const r of result.rows) values.get(r.series ?? "")?.set(r.key, r.value);
  let max = 0;
  for (const k of keys) {
    if (stacked) max = Math.max(max, names.reduce((s, n) => s + (values.get(n)?.get(k) ?? 0), 0));
    else for (const n of names) max = Math.max(max, values.get(n)?.get(k) ?? 0);
  }
  return { keys, names, values, max };
}

function Axis({ ticks, unit, w, l, y }: { ticks: number[]; unit: Unit; w: number; l: number; y(v: number): number }): JSX.Element {
  return (
    <g className="ins-axis">
      {ticks.map((v) => (
        <g key={v}>
          <line x1={l} x2={w - PAD.r} y1={y(v)} y2={y(v)} className={v === 0 ? "ins-base" : "ins-gridline"} />
          <text x={l - 6} y={y(v)} dy="0.32em" textAnchor="end">
            {short(v, unit)}
          </text>
        </g>
      ))}
    </g>
  );
}

function XLabels({ keys, bucket, x, h }: { keys: string[]; bucket: BucketUnit | null; x(i: number): number; h: number }): JSX.Element {
  const every = Math.max(1, Math.ceil(keys.length / 6));
  return (
    <g className="ins-axis">
      {keys.map((k, i) =>
        i % every === 0 ? (
          <text key={k} x={x(i)} y={h - 6} textAnchor="middle">
            {timeLabel(k, bucket)}
          </text>
        ) : null,
      )}
    </g>
  );
}

export function TimeChart({ result, area, height }: { result: Result; area: boolean; height: number }): JSX.Element {
  const [ref, w] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const g = useMemo(() => grid(result, false), [result]);
  const ticks = niceTicks(g.max);
  const top = ticks[ticks.length - 1] || 1;
  const L = leftPad(ticks, result.unit);
  const h = Math.max(80, height - (g.names.length > 1 ? LEGEND_H : 0));
  const inner = Math.max(1, w - L - PAD.r);
  const x = (i: number) => L + (g.keys.length < 2 ? inner / 2 : (i / (g.keys.length - 1)) * inner);
  const y = (v: number) => PAD.t + (1 - v / top) * (h - PAD.t - PAD.b);
  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - box.left;
    const i = g.keys.length < 2 ? 0 : Math.round(((px - L) / inner) * (g.keys.length - 1));
    setHover(Math.min(g.keys.length - 1, Math.max(0, i)));
  };
  return (
    <div className="ins-plot" ref={ref}>
      {w > 0 && (
        <svg width={w} height={h} onPointerMove={onMove} onPointerLeave={() => setHover(null)} aria-hidden="true">
          <Axis ticks={ticks} unit={result.unit} w={w} l={L} y={y} />
          <XLabels keys={g.keys} bucket={result.bucket} x={x} h={h} />
          {g.names.map((n, si) => {
            const pts = g.keys
              .map((k, i) => [i, g.values.get(n)?.get(k)] as const)
              .filter((p): p is readonly [number, number] => p[1] !== undefined);
            if (!pts.length) return null;
            const line = pts.map(([i, v], j) => `${j ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
            const fill = `${line}L${x(pts[pts.length - 1][0]).toFixed(1)},${y(0)}L${x(pts[0][0]).toFixed(1)},${y(0)}Z`;
            return (
              <g key={n} style={{ color: color(si) }}>
                {area && <path d={fill} className="ins-area" />}
                <path d={line} className="ins-line" />
                {pts.length === 1 && <circle cx={x(pts[0][0])} cy={y(pts[0][1])} r={4} className="ins-dot" />}
              </g>
            );
          })}
          {hover != null && g.keys[hover] !== undefined && (
            <g>
              <line x1={x(hover)} x2={x(hover)} y1={PAD.t} y2={h - PAD.b} className="ins-cross" />
              {g.names.map((n, si) => {
                const v = g.values.get(n)?.get(g.keys[hover]);
                return v === undefined ? null : (
                  <circle key={n} cx={x(hover)} cy={y(v)} r={4} className="ins-dot" style={{ color: color(si) }} />
                );
              })}
            </g>
          )}
        </svg>
      )}
      {hover != null && g.keys[hover] !== undefined && (
        <Tip x={x(hover)} y={PAD.t} w={w}>
          <strong>{timeLabel(g.keys[hover], result.bucket, true)}</strong>
          {g.names.map((n, si) => {
            const v = g.values.get(n)?.get(g.keys[hover]);
            return v === undefined ? null : (
              <span key={n} className="ins-tip-row">
                {g.names.length > 1 && <span className="ins-swatch" style={{ background: color(si) }} />}
                {g.names.length > 1 && <span>{keyText(n)}</span>}
                <b>{value(v, result.unit)}</b>
              </span>
            );
          })}
        </Tip>
      )}
      <Legend names={g.names} />
      <SrTable result={result} />
    </div>
  );
}

// --- Staven --------------------------------------------------------------------------------

/** Staande staven per tijd (gestapeld per reeks) of per waarde van een indeling. */
export function ColumnChart({ result, height, onPick }: { result: Result; height: number; onPick?: Pick }): JSX.Element {
  const [ref, w] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const timed = result.bucket != null;
  const g = useMemo(() => grid(result, true), [result]);
  const keys = timed ? g.keys : result.rows.map((r) => r.key);
  const ticks = niceTicks(g.max);
  const top = ticks[ticks.length - 1] || 1;
  const L = leftPad(ticks, result.unit);
  const h = Math.max(80, height - (g.names.length > 1 ? LEGEND_H : 0));
  const inner = Math.max(1, w - L - PAD.r);
  const band = inner / Math.max(1, keys.length);
  const bar = Math.max(2, Math.min(48, band - 2));
  const x = (i: number) => L + band * i + band / 2;
  const y = (v: number) => PAD.t + (1 - v / top) * (h - PAD.t - PAD.b);
  return (
    <div className="ins-plot" ref={ref}>
      {w > 0 && (
        <svg width={w} height={h} aria-hidden="true" onPointerLeave={() => setHover(null)}>
          <Axis ticks={ticks} unit={result.unit} w={w} l={L} y={y} />
          {timed ? (
            <XLabels keys={keys} bucket={result.bucket} x={x} h={h} />
          ) : (
            <g className="ins-axis">
              {keys.map((k, i) =>
                i % Math.max(1, Math.ceil(keys.length / 8)) === 0 ? (
                  <text key={k} x={x(i)} y={h - 6} textAnchor="middle">
                    {keyText(k).slice(0, Math.max(4, Math.floor(band / 7)))}
                  </text>
                ) : null,
              )}
            </g>
          )}
          {keys.map((k, i) => {
            let base = 0;
            return (
              <g
                key={k}
                onPointerEnter={() => setHover(i)}
                onClick={!timed && onPick ? () => onPick(k) : undefined}
                className={!timed && onPick ? "ins-pickable" : undefined}
              >
                <rect x={x(i) - band / 2} y={PAD.t} width={band} height={h - PAD.t - PAD.b} fill="transparent" />
                {g.names.map((n, si) => {
                  const v = g.values.get(n)?.get(k) ?? 0;
                  if (v <= 0) return null;
                  const y0 = y(base);
                  base += v;
                  const y1 = y(base);
                  return (
                    <rect
                      key={n}
                      x={x(i) - bar / 2}
                      y={y1}
                      width={bar}
                      height={Math.max(1, y0 - y1 - (g.names.length > 1 ? 2 : 0))}
                      rx={Math.min(4, bar / 2)}
                      fill={color(si)}
                    />
                  );
                })}
              </g>
            );
          })}
        </svg>
      )}
      {hover != null && keys[hover] !== undefined && (
        <Tip x={x(hover)} y={PAD.t} w={w}>
          <strong>{timed ? timeLabel(keys[hover], result.bucket, true) : keyText(keys[hover])}</strong>
          {g.names.map((n, si) => {
            const v = g.values.get(n)?.get(keys[hover]);
            return v === undefined ? null : (
              <span key={n} className="ins-tip-row">
                {g.names.length > 1 && <span className="ins-swatch" style={{ background: color(si) }} />}
                {g.names.length > 1 && <span>{keyText(n)}</span>}
                <b>{value(v, result.unit)}</b>
              </span>
            );
          })}
        </Tip>
      )}
      <Legend names={g.names} />
      <SrTable result={result} />
    </div>
  );
}

/** Liggende staven (een ranglijst): HTML, met de naam en de waarde als tekst. */
export function BarList({ result, onPick }: { result: Result; onPick?: Pick }): JSX.Element {
  const max = Math.max(...result.rows.map((r) => r.value), 0) || 1;
  return (
    <ol className="ins-barlist">
      {result.rows.map((r) => {
        const body = (
          <>
            <span className="ins-barlist-name">{keyText(r.key)}</span>
            <span className="ins-barlist-track" aria-hidden="true">
              <span className="ins-barlist-fill" style={{ width: `${(r.value / max) * 100}%` }} />
            </span>
            <span className="ins-barlist-value">{value(r.value, result.unit)}</span>
          </>
        );
        return (
          <li key={r.key}>
            {onPick ? (
              <button type="button" className="ins-barlist-row" onClick={() => onPick(r.key)}>
                {body}
              </button>
            ) : (
              <div className="ins-barlist-row">{body}</div>
            )}
          </li>
        );
      })}
    </ol>
  );
}

// --- Donut ---------------------------------------------------------------------------------

export function Donut({ result, onPick }: { result: Result; onPick?: Pick }): JSX.Element {
  const [hover, setHover] = useState<string | null>(null);
  const rows = [...result.rows].sort((a, b) => b.value - a.value);
  const shown = rows.slice(0, DONUT_MAX);
  const rest = rows.slice(DONUT_MAX).reduce((s, r) => s + r.value, 0);
  const names = seriesOf(shown.map((r) => ({ ...r, series: r.key })));
  const slices = shown.map((r) => ({ key: r.key, value: r.value, ci: names.indexOf(r.key) }));
  if (rest > 0) slices.push({ key: "…", value: rest, ci: SLOTS - 1 });
  const total = slices.reduce((s, r) => s + r.value, 0) || 1;
  const R = 50;
  const r0 = 32;
  let a = -Math.PI / 2;
  const arcs = slices.map((s) => {
    const span = (s.value / total) * Math.PI * 2;
    const gap = slices.length > 1 ? 0.02 : 0;
    const a0 = a + gap / 2;
    const a1 = a + Math.max(span - gap / 2, gap / 2 + 0.001);
    a += span;
    const large = a1 - a0 > Math.PI ? 1 : 0;
    const p = (rad: number, ang: number) => `${(60 + rad * Math.cos(ang)).toFixed(2)},${(60 + rad * Math.sin(ang)).toFixed(2)}`;
    const d =
      slices.length === 1
        ? `M60,${60 - R}A${R},${R} 0 1 1 59.99,${60 - R}L59.99,${60 - r0}A${r0},${r0} 0 1 0 60,${60 - r0}Z`
        : `M${p(R, a0)}A${R},${R} 0 ${large} 1 ${p(R, a1)}L${p(r0, a1)}A${r0},${r0} 0 ${large} 0 ${p(r0, a0)}Z`;
    return { ...s, d };
  });
  const focus = arcs.find((s) => s.key === hover);
  return (
    <div className="ins-donut">
      <svg viewBox="0 0 120 120" aria-hidden="true">
        {arcs.map((s) => (
          <path
            key={s.key}
            d={s.d}
            fill={color(s.ci)}
            className={onPick && s.key !== "…" ? "ins-pickable" : undefined}
            opacity={hover && hover !== s.key ? 0.45 : 1}
            onPointerEnter={() => setHover(s.key)}
            onPointerLeave={() => setHover(null)}
            onClick={onPick && s.key !== "…" ? () => onPick(s.key) : undefined}
          />
        ))}
        <text x="60" y="60" textAnchor="middle" dy="0.35em" className="ins-donut-center">
          {focus ? `${Math.round((focus.value / total) * 100)}%` : value(total, result.unit)}
        </text>
      </svg>
      <ul className="ins-legend ins-legend-col">
        {arcs.map((s) => (
          <li key={s.key} onPointerEnter={() => setHover(s.key)} onPointerLeave={() => setHover(null)}>
            <span className="ins-swatch" style={{ background: color(s.ci) }} aria-hidden="true" />
            <span className="ins-legend-name">{keyText(s.key)}</span>
            <span className="ins-legend-value">
              {value(s.value, result.unit)} · {Math.round((s.value / total) * 100)}%
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

// --- Tabel ---------------------------------------------------------------------------------

export function DataTable({ result, onPick, caption }: { result: Result; onPick?: Pick; caption?: string }): JSX.Element {
  const timed = result.bucket != null;
  const names = seriesOf(result.rows);
  const keys = timed ? [...new Set(result.rows.map((r) => r.key))].sort() : result.rows.map((r) => r.key);
  const at = new Map(result.rows.map((r) => [`${r.key}\u0000${r.series ?? ""}`, r.value]));
  return (
    <table className="ins-table">
      {caption && <caption className="sr-only">{caption}</caption>}
      {names.length > 1 && (
        <thead>
          <tr>
            <th />
            {names.map((n) => (
              <th key={n} scope="col">
                {keyText(n)}
              </th>
            ))}
          </tr>
        </thead>
      )}
      <tbody>
        {keys.map((k) => (
          <tr key={k}>
            <th scope="row">
              {onPick && !timed ? (
                <button type="button" className="link" onClick={() => onPick(k)}>
                  {keyText(k)}
                </button>
              ) : timed ? (
                timeLabel(k, result.bucket, true)
              ) : (
                keyText(k)
              )}
            </th>
            {names.map((n) => {
              const v = at.get(`${k}\u0000${n}`);
              return <td key={n}>{v === undefined ? "–" : value(v, result.unit)}</td>;
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function SrTable({ result }: { result: Result }): JSX.Element {
  return (
    <div className="sr-only">
      <DataTable result={result} />
    </div>
  );
}

// --- Kiezen --------------------------------------------------------------------------------

export function ChartView({
  chart,
  result,
  height,
  onPick,
}: {
  chart: Chart;
  result: Result;
  height: number;
  onPick?: Pick;
}): JSX.Element {
  if (chart === "kpi" || (!result.rows.length && result.total != null && chart !== "table")) {
    if (chart !== "kpi" && !result.total) return <p className="ins-nodata">{t("insights.noData")}</p>;
    return <Kpi result={result} />;
  }
  if (!result.rows.length) return <p className="ins-nodata">{t("insights.noData")}</p>;
  const timed = result.bucket != null;
  switch (chart) {
    case "line":
    case "area":
      return timed ? <TimeChart result={result} area={chart === "area"} height={height} /> : <BarList result={result} onPick={onPick} />;
    case "bar":
      return <ColumnChart result={result} height={height} onPick={onPick} />;
    case "hbar":
      return timed ? <ColumnChart result={result} height={height} /> : <BarList result={result} onPick={onPick} />;
    case "donut":
      return timed ? <ColumnChart result={result} height={height} /> : <Donut result={result} onPick={onPick} />;
    default:
      return <DataTable result={result} onPick={timed ? undefined : onPick} />;
  }
}
