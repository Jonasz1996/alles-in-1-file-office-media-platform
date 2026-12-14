// Weer in Thuis (plugin weer, §5 van de specificatie): de adviezen op het overzicht van Thuis en
// graaddagen/zonuren naast het verbruik. Een eigen chunk, alleen als de plugin weer aan staat; leest
// alleen de weer-cache van de server (GET /api/v1/weer/thuis).
import { type JSX, useEffect, useState } from "react";
import { t } from "../i18n";
import { Link } from "../links";
import { type Advice, getThuis, type History, num } from "./api";

export function WeerAdvice(): JSX.Element | null {
  const [items, setItems] = useState<Advice[]>([]);
  useEffect(() => {
    getThuis(1).then((r) => setItems(r.advice), () => setItems([]));
  }, []);
  if (items.length === 0) return null;
  return (
    <section className="thuis-weer">
      <h2>
        <Link to="/weer">{t("weer.title")}</Link>
      </h2>
      <ul>
        {items.map((a) => (
          <li key={a.soort}>
            <Link to={a.link}>{a.text}</Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function WeerHistory({ days }: { days: number }): JSX.Element | null {
  const [rows, setRows] = useState<History[]>([]);
  useEffect(() => {
    getThuis(Math.min(800, Math.max(1, days))).then((r) => setRows(r.history), () => setRows([]));
  }, [days]);
  if (rows.length === 0) return null;
  const hdd = rows.reduce((s, r) => s + (r.hdd ?? 0), 0);
  const sun = rows.reduce((s, r) => s + (r.sun_h ?? 0), 0);
  const max = Math.max(1, ...rows.map((r) => r.hdd ?? 0));
  return (
    <section className="thuis-weer">
      <h2>{t("weer.history.title")}</h2>
      <p className="muted">{t("weer.history.total", { hdd: num(hdd, 1), sun: num(sun, 1) })}</p>
      <svg viewBox={`0 0 ${rows.length * 10} 60`} className="thuis-weer-bars" role="img" aria-label={t("weer.history.hdd")}>
        {rows.map((r, i) => {
          const h = ((r.hdd ?? 0) / max) * 56;
          return (
            <rect key={r.date} x={i * 10 + 1} y={60 - h} width={8} height={h} fill="#2f7de1">
              <title>{`${r.date}: ${num(r.hdd, 1)} ${t("weer.history.hdd")}, ${num(r.sun_h, 1)} ${t("weer.history.sun")}`}</title>
            </rect>
          );
        })}
      </svg>
    </section>
  );
}
