// Budget, tabblad Rapporten: vermogen per maand, inkomsten en uitgaven per maand, en uitgaven en
// inkomsten per categorie, over een periode. Eigen SVG en HTML (geen bibliotheek): dunne staven
// met een afgeronde kop, een haarlijnraster, een tooltip bij aanwijzen of focus, een legenda bij
// twee reeksen en elke grafiek ook als tabel.

import { type JSX, type RefObject, useEffect, useLayoutEffect, useRef, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import type { BookData } from "./BudgetPage";
import { addMonths, bookUrl, get, money, monthLabel, type Report, thisMonth } from "./api";

const PERIODS = ["6", "12", "24", "jaar", "vorigjaar"] as const;
type Period = (typeof PERIODS)[number];
const PERIOD_LABEL = { "6": "months6", "12": "months12", "24": "months24", jaar: "thisYear", vorigjaar: "lastYear" } as const;
const TOP = 10;

function range(p: Period): [string, string] {
  const now = thisMonth();
  const year = Number(now.slice(0, 4));
  if (p === "jaar") return [`${year}-01`, now];
  if (p === "vorigjaar") return [`${year - 1}-01`, `${year - 1}-12`];
  return [addMonths(now, 1 - Number(p)), now];
}

export function Reports({ data }: { data: BookData }): JSX.Element {
  const { book } = data;
  const cur = book.currency;
  const [period, setPeriod] = useState<Period>("12");
  const [report, setReport] = useState<Report | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const [from, to] = range(period);
    setLoading(true);
    get<Report>(bookUrl(book.id, `/reports?${new URLSearchParams({ from, to })}`))
      .then(setReport, (e) => toast(errorText(e), { kind: "error" }))
      .finally(() => setLoading(false));
  }, [book.id, period]);

  if (!report) return <Spinner />;
  const nw = report.net_worth;
  const first = nw[0]?.total ?? 0;
  const last = nw[nw.length - 1]?.total ?? 0;
  const income = report.cash_flow.reduce((s, r) => s + r.income, 0);
  const expense = report.cash_flow.reduce((s, r) => s + r.expense, 0);
  const net = income - expense;
  return (
    <section className={`budget-reports${loading ? " busy" : ""}`} aria-busy={loading || undefined}>
      <div className="budget-toolbar">
        <label>
          {t("budget.reports.period")}{" "}
          <select value={period} onChange={(e) => setPeriod(e.target.value as Period)}>
            {PERIODS.map((p) => (
              <option key={p} value={p}>
                {t(`budget.reports.${PERIOD_LABEL[p]}`)}
              </option>
            ))}
          </select>
        </label>
        <span className="muted">
          {monthLabel(report.from)} – {monthLabel(report.to)}
        </span>
      </div>
      <div className="budget-tiles">
        <div className="budget-tile">
          <span>{t("budget.reports.netWorth")}</span>
          <strong>{money(last, cur)}</strong>
          <small className="muted">{t("budget.reports.netWorthChange", { amount: money(last - first, cur, "exceptZero") })}</small>
        </div>
        <div className="budget-tile">
          <span>{t("budget.reports.income")}</span>
          <strong>{money(income, cur)}</strong>
        </div>
        <div className="budget-tile">
          <span>{t("budget.reports.expense")}</span>
          <strong>{money(expense, cur)}</strong>
        </div>
        <div className="budget-tile">
          <span>{t("budget.reports.net")}</span>
          <strong>{money(net, cur)}</strong>
          {income > 0 && <small className="muted">{t("budget.reports.savingsRate", { pct: fmt.percent(net / income) })}</small>}
        </div>
      </div>

      <h3>{t("budget.reports.netWorth")}</h3>
      <Columns
        title={t("budget.reports.netWorth")}
        months={nw.map((r) => r.month)}
        series={[{ name: t("budget.reports.netWorth"), slot: 1, values: nw.map((r) => r.total) }]}
        extra={(i) => [
          [t("budget.reports.assets"), money(nw[i].assets, cur)],
          [t("budget.reports.debts"), money(nw[i].debts, cur)],
        ]}
        currency={cur}
        labelLast
      />

      <h3>{t("budget.reports.cashFlow")}</h3>
      <Columns
        title={t("budget.reports.cashFlow")}
        months={report.cash_flow.map((r) => r.month)}
        series={[
          { name: t("budget.reports.income"), slot: 1, values: report.cash_flow.map((r) => r.income) },
          { name: t("budget.reports.expense"), slot: 2, values: report.cash_flow.map((r) => r.expense) },
        ]}
        extra={(i) => [[t("budget.reports.net"), money(report.cash_flow[i].income - report.cash_flow[i].expense, cur)]]}
        currency={cur}
      />

      <div className="budget-two">
        <div>
          <h3>{t("budget.reports.spending")}</h3>
          <BarList rows={report.spending.map((r) => ({ name: r.name, sub: r.group, value: -r.amount }))} currency={cur} />
        </div>
        <div>
          <h3>{t("budget.reports.incomeBy")}</h3>
          <BarList rows={report.income.map((r) => ({ name: r.name, sub: r.group, value: r.amount }))} currency={cur} />
        </div>
      </div>
    </section>
  );
}

// --- staven per maand ----------------------------------------------------------------------

function useWidth(): [RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth);
    if (typeof ResizeObserver === "undefined") return;
    let frame = 0;
    const ro = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => setWidth((old) => (Math.abs(el.clientWidth - old) <= 2 && old > 0 ? old : el.clientWidth)));
    });
    ro.observe(el);
    return () => {
      cancelAnimationFrame(frame);
      ro.disconnect();
    };
  }, []);
  return [ref, width];
}

/** Ronde stappen voor de y-as, van min tot max (0 zit er altijd in). */
export function ticks(min: number, max: number, count = 4): number[] {
  const lo = Math.min(0, min);
  const hi = Math.max(0, max);
  const span = hi - lo || 1;
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const out: number[] = [];
  for (let v = Math.floor(lo / step) * step; v <= hi + step * 0.001; v += step) out.push(Math.round(v));
  if (out[out.length - 1] < hi) out.push(out[out.length - 1] + step);
  return out;
}

/** Een staaf van y0 (de basislijn) tot y1, met een afgeronde kop en recht aan de basislijn. */
export function barPath(x: number, w: number, y0: number, y1: number): string {
  const h = Math.abs(y1 - y0);
  if (h < 0.5) return "";
  const r = Math.min(4, w / 2, h);
  const up = y1 < y0;
  const e = up ? y1 + r : y1 - r;
  return `M${x} ${y0}V${e}Q${x} ${y1} ${x + r} ${y1}H${x + w - r}Q${x + w} ${y1} ${x + w} ${e}V${y0}Z`;
}

interface Series {
  name: string;
  slot: 1 | 2;
  values: number[];
}

function short(cents: number): string {
  const v = cents / 100;
  return Math.abs(v) >= 10_000 ? fmt.number(v, { notation: "compact", maximumFractionDigits: 1 }) : fmt.number(Math.round(v));
}

function Columns({
  title,
  months,
  series,
  extra,
  currency,
  labelLast = false,
}: {
  title: string;
  months: string[];
  series: Series[];
  extra?(i: number): [string, string][];
  currency: string;
  labelLast?: boolean;
}): JSX.Element {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const height = 220;
  const all = series.flatMap((s) => s.values);
  if (months.length === 0 || all.every((v) => v === 0)) return <p className="muted">{t("budget.reports.empty")}</p>;
  const tk = ticks(Math.min(...all), Math.max(...all));
  const lo = tk[0];
  const hi = tk[tk.length - 1];
  const left = 48;
  const top = 16;
  const bottom = 24;
  const plotW = Math.max(0, width - left - 8);
  const plotH = height - top - bottom;
  const y = (v: number) => top + plotH - ((v - lo) / (hi - lo || 1)) * plotH;
  const band = plotW / months.length;
  const n = series.length;
  const barW = Math.max(2, Math.min(24, (band * 0.7 - 2 * (n - 1)) / n));
  const groupW = n * barW + 2 * (n - 1);
  const x0 = (i: number) => left + i * band + (band - groupW) / 2;
  const every = Math.max(1, Math.ceil(months.length / Math.max(1, Math.floor(plotW / 70))));
  const lastI = months.length - 1;
  return (
    <figure className="budget-chart">
      {n > 1 && (
        <ul className="budget-legend">
          {series.map((s) => (
            <li key={s.name}>
              <span className={`budget-swatch s${s.slot}`} aria-hidden="true" />
              {s.name}
            </li>
          ))}
        </ul>
      )}
      <div ref={ref} className="budget-plot" onMouseLeave={() => setHover(null)}>
        {width > 0 && (
          <svg width={width} height={height} role="img" aria-label={title}>
            {tk.map((v) => (
              <g key={v}>
                <line x1={left} x2={width - 8} y1={y(v)} y2={y(v)} className={v === 0 ? "budget-axis" : "budget-gridline"} />
                <text x={left - 6} y={y(v)} dy="0.32em" textAnchor="end" className="budget-ticktext">
                  {short(v)}
                </text>
              </g>
            ))}
            {months.map((m, i) => (
              <g key={m}>
                {series.map((s, j) => (
                  <path key={s.name} d={barPath(x0(i) + j * (barW + 2), barW, y(0), y(s.values[i]))} className={`budget-bar s${s.slot}`} />
                ))}
                {i % every === 0 && (
                  <text x={left + i * band + band / 2} y={height - 6} textAnchor="middle" className="budget-ticktext">
                    {monthLabel(m, "short")}
                  </text>
                )}
                {/* Het aanwijsvlak: de hele band, ook met het toetsenbord */}
                <rect
                  x={left + i * band}
                  y={top}
                  width={band}
                  height={plotH}
                  className="budget-hit"
                  tabIndex={0}
                  aria-label={`${monthLabel(m)}: ${series.map((s) => `${s.name} ${money(s.values[i], currency)}`).join(", ")}`}
                  onMouseEnter={() => setHover(i)}
                  onFocus={() => setHover(i)}
                  onBlur={() => setHover(null)}
                />
              </g>
            ))}
            {labelLast && n === 1 && (
              <text
                x={x0(lastI) + barW / 2}
                y={series[0].values[lastI] >= 0 ? y(series[0].values[lastI]) - 4 : y(series[0].values[lastI]) + 12}
                textAnchor="middle"
                className="budget-valuetext"
              >
                {short(series[0].values[lastI])}
              </text>
            )}
          </svg>
        )}
        {hover !== null && width > 0 && (
          <div
            className="budget-tip"
            role="presentation"
            style={{
              left: left + hover * band + band / 2,
              transform: left + hover * band > width * 0.6 ? "translateX(calc(-100% - 12px))" : "translateX(12px)",
            }}
          >
            <strong>{monthLabel(months[hover])}</strong>
            {series.map((s) => (
              <span key={s.name} className="budget-tip-row">
                <span className={`budget-swatch s${s.slot}`} aria-hidden="true" />
                {s.name} <b>{money(s.values[hover], currency)}</b>
              </span>
            ))}
            {extra?.(hover).map(([k, v]) => (
              <span key={k} className="budget-tip-row">
                {k} <b>{v}</b>
              </span>
            ))}
          </div>
        )}
      </div>
      <details className="budget-astable">
        <summary>{t("budget.reports.table")}</summary>
        <table className="budget-table">
          <thead>
            <tr>
              <th scope="col">{t("budget.reports.month")}</th>
              {series.map((s) => (
                <th key={s.name} scope="col" className="num">
                  {s.name}
                </th>
              ))}
              {extra &&
                extra(0).map(([k]) => (
                  <th key={k} scope="col" className="num">
                    {k}
                  </th>
                ))}
            </tr>
          </thead>
          <tbody>
            {months.map((m, i) => (
              <tr key={m}>
                <th scope="row">{monthLabel(m)}</th>
                {series.map((s) => (
                  <td key={s.name} className="num">
                    {money(s.values[i], currency)}
                  </td>
                ))}
                {extra?.(i).map(([k, v]) => (
                  <td key={k} className="num">
                    {v}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}

// --- liggende staven per categorie ---------------------------------------------------------

function BarList({ rows, currency }: { rows: { name: string; sub: string; value: number }[]; currency: string }): JSX.Element {
  if (rows.length === 0) return <p className="muted">{t("budget.reports.empty")}</p>;
  const sorted = [...rows].sort((a, b) => b.value - a.value);
  const shown = sorted.slice(0, TOP);
  const rest = sorted.slice(TOP);
  if (rest.length) shown.push({ name: t("budget.reports.rest", { n: rest.length }), sub: "", value: rest.reduce((s, r) => s + r.value, 0) });
  const max = Math.max(1, ...shown.map((r) => r.value));
  return (
    <ul className="budget-bars">
      {shown.map((r) => (
        <li key={`${r.sub}/${r.name}`} title={r.sub ? `${r.sub} · ${r.name}` : r.name}>
          <span className="budget-bars-name">{r.name}</span>
          <span className="budget-bars-track">
            <span className="budget-bars-bar s1" style={{ width: `${(Math.max(0, r.value) / max) * 100}%` }} />
          </span>
          <span className="num">{money(r.value, currency)}</span>
        </li>
      ))}
    </ul>
  );
}
