// Twee kleine grafieken voor Workouts (staven per week, een lijn door de tijd), met de waarden
// ook als tabel voor een schermlezer.

import type { JSX } from "react";

export interface BarRow {
  key: string;
  label: string;
  value: number;
  text: string;
}

export function BarChart({ title, rows }: { title: string; rows: readonly BarRow[] }): JSX.Element {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <section className="wo-card">
      <h2>{title}</h2>
      <div className="wo-bars" aria-hidden="true">
        {rows.map((r) => (
          <div key={r.key} className="wo-bar" title={`${r.label}: ${r.text}`}>
            <span className="wo-bar-fill" style={{ height: `${(r.value / max) * 100}%` }} />
            <span className="wo-bar-label">{r.label}</span>
          </div>
        ))}
      </div>
      <table className="sr-only">
        <caption>{title}</caption>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <th scope="row">{r.label}</th>
              <td>{r.text}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export interface LinePoint {
  /** ms sinds 1970 */
  x: number;
  y: number;
  label: string;
  text: string;
}

export function LineChart({ title, points }: { title: string; points: readonly LinePoint[] }): JSX.Element | null {
  if (points.length === 0) return null;
  const W = 600;
  const H = 180;
  const P = 8;
  const xs = points.map((p) => p.x);
  const ys = points.map((p) => p.y);
  const x0 = Math.min(...xs);
  const x1 = Math.max(...xs);
  const lo = Math.min(...ys);
  const hi = Math.max(...ys);
  const pad = (hi - lo || Math.max(1, hi * 0.05)) * 0.1;
  const y0 = lo - pad;
  const y1 = hi + pad;
  const px = (x: number) => (x1 === x0 ? W / 2 : P + ((x - x0) / (x1 - x0)) * (W - 2 * P));
  const py = (y: number) => H - P - ((y - y0) / (y1 - y0)) * (H - 2 * P);
  const line = points.map((p) => `${px(p.x).toFixed(1)},${py(p.y).toFixed(1)}`).join(" ");
  return (
    <section className="wo-card">
      <h2>{title}</h2>
      <div className="wo-line-wrap">
        <span className="wo-line-axis muted" aria-hidden="true">
          <span>{points.reduce((a, b) => (b.y > a.y ? b : a)).text}</span>
          <span>{points.reduce((a, b) => (b.y < a.y ? b : a)).text}</span>
        </span>
        <svg className="wo-line" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
          <polyline points={line} />
          {points.map((p) => (
            <circle key={`${p.x}-${p.y}`} cx={px(p.x)} cy={py(p.y)} r={3}>
              <title>{`${p.label}: ${p.text}`}</title>
            </circle>
          ))}
        </svg>
      </div>
      <table className="sr-only">
        <caption>{title}</caption>
        <tbody>
          {points.map((p) => (
            <tr key={`${p.x}-${p.y}`}>
              <th scope="row">{p.label}</th>
              <td>{p.text}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
