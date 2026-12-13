// Statistieken (sets en volume per spier met een spierkaart, reeksen, totalen) en trofeeën; de
// kalender met trainingen, geplande dagen, gewicht en activiteiten van Sport.

import { type JSX, useEffect, useMemo, useState } from "react";
import { fmt, locale, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { Spinner } from "../ui/Spinner";
import { type Exercise, exerciseName, fail, get, type Muscle, MUSCLES } from "./api";
import type { CalDay, Stats, Trophy } from "./meer";
import { useProfile } from "./meer";
import { weightText } from "./Session";

// Een schematische spierkaart: per spier één of meer vormen, voor (x < 100) en achter (x > 100)
type Shape = { cx: number; cy: number; rx: number; ry: number };
const MAP: Record<Muscle, Shape[]> = {
  borst: [
    { cx: 42, cy: 52, rx: 9, ry: 7 },
    { cx: 58, cy: 52, rx: 9, ry: 7 },
  ],
  "voorste-schouder": [
    { cx: 30, cy: 46, rx: 5, ry: 5 },
    { cx: 70, cy: 46, rx: 5, ry: 5 },
  ],
  zijschouder: [
    { cx: 27, cy: 44, rx: 4, ry: 5 },
    { cx: 73, cy: 44, rx: 4, ry: 5 },
    { cx: 127, cy: 44, rx: 4, ry: 5 },
    { cx: 173, cy: 44, rx: 4, ry: 5 },
  ],
  "achterste-schouder": [
    { cx: 131, cy: 46, rx: 5, ry: 5 },
    { cx: 169, cy: 46, rx: 5, ry: 5 },
  ],
  biceps: [
    { cx: 25, cy: 64, rx: 4, ry: 8 },
    { cx: 75, cy: 64, rx: 4, ry: 8 },
  ],
  triceps: [
    { cx: 125, cy: 64, rx: 4, ry: 8 },
    { cx: 175, cy: 64, rx: 4, ry: 8 },
  ],
  onderarm: [
    { cx: 21, cy: 84, rx: 3.5, ry: 9 },
    { cx: 79, cy: 84, rx: 3.5, ry: 9 },
    { cx: 121, cy: 84, rx: 3.5, ry: 9 },
    { cx: 179, cy: 84, rx: 3.5, ry: 9 },
  ],
  buik: [{ cx: 50, cy: 74, rx: 7, ry: 12 }],
  "schuine-buik": [
    { cx: 39, cy: 76, rx: 4, ry: 9 },
    { cx: 61, cy: 76, rx: 4, ry: 9 },
  ],
  lats: [
    { cx: 139, cy: 62, rx: 7, ry: 11 },
    { cx: 161, cy: 62, rx: 7, ry: 11 },
  ],
  trapezius: [{ cx: 150, cy: 44, rx: 11, ry: 7 }],
  onderrug: [{ cx: 150, cy: 80, rx: 7, ry: 8 }],
  bilspieren: [
    { cx: 143, cy: 98, rx: 8, ry: 7 },
    { cx: 157, cy: 98, rx: 8, ry: 7 },
  ],
  quadriceps: [
    { cx: 43, cy: 118, rx: 6, ry: 15 },
    { cx: 57, cy: 118, rx: 6, ry: 15 },
  ],
  hamstrings: [
    { cx: 143, cy: 120, rx: 6, ry: 14 },
    { cx: 157, cy: 120, rx: 6, ry: 14 },
  ],
  kuiten: [
    { cx: 143, cy: 152, rx: 4.5, ry: 10 },
    { cx: 157, cy: 152, rx: 4.5, ry: 10 },
    { cx: 43, cy: 152, rx: 4, ry: 10 },
    { cx: 57, cy: 152, rx: 4, ry: 10 },
  ],
  adductoren: [
    { cx: 48, cy: 108, rx: 3, ry: 8 },
    { cx: 52, cy: 108, rx: 3, ry: 8 },
  ],
};

function Silhouette({ x }: { x: number }): JSX.Element {
  return (
    <g className="wo-body" transform={`translate(${x} 0)`}>
      <circle cx={50} cy={22} r={10} />
      <rect x={32} y={36} width={36} height={60} rx={12} />
      <rect x={18} y={40} width={12} height={58} rx={6} />
      <rect x={70} y={40} width={12} height={58} rx={6} />
      <rect x={36} y={92} width={13} height={74} rx={6} />
      <rect x={51} y={92} width={13} height={74} rx={6} />
    </g>
  );
}

export function MuscleMap({ sets }: { sets: Record<Muscle, { sets: number }> }): JSX.Element {
  const max = Math.max(1, ...MUSCLES.map((m) => sets[m]?.sets ?? 0));
  return (
    <svg className="wo-musclemap" viewBox="0 0 200 172" role="img" aria-label={t("workouts.stats.map")}>
      <Silhouette x={0} />
      <Silhouette x={100} />
      {MUSCLES.flatMap((m) =>
        MAP[m].map((s, i) => {
          const v = (sets[m]?.sets ?? 0) / max;
          return (
            <ellipse key={`${m}-${i}`} cx={s.cx} cy={s.cy} rx={s.rx} ry={s.ry} className="wo-muscle" style={{ opacity: v > 0 ? 0.25 + v * 0.75 : 0.08 }}>
              <title>{`${t(`workouts.muscles.${m}`)}: ${fmt.number(sets[m]?.sets ?? 0)}`}</title>
            </ellipse>
          );
        }),
      )}
      <text x={50} y={171} textAnchor="middle" className="wo-map-label">
        {t("workouts.stats.front")}
      </text>
      <text x={150} y={171} textAnchor="middle" className="wo-map-label">
        {t("workouts.stats.back")}
      </text>
    </svg>
  );
}

export function StatsView({ byId }: { byId: Map<string, Exercise> }): JSX.Element {
  const [weeks, setWeeks] = useState(4);
  const [stats, setStats] = useState<Stats | null>(null);
  const [trophies, setTrophies] = useState<Trophy[] | null>(null);
  const profile = useProfile();
  useEffect(() => {
    setStats(null);
    get<Stats>(`/stats?weeks=${weeks}`).then(setStats, fail);
  }, [weeks]);
  useEffect(() => {
    get<Trophy[]>("/trophies").then(setTrophies, fail);
  }, []);
  if (!stats) return <Spinner />;
  const max = Math.max(1, ...MUSCLES.map((m) => stats.muscles[m].sets));
  const earned = trophies?.filter((x) => x.earned) ?? [];
  const open = trophies?.filter((x) => !x.earned) ?? [];
  return (
    <div className="wo-stack">
      <dl className="wo-stats">
        <div>
          <dt>{t("workouts.stats.streak")}</dt>
          <dd>{t("workouts.stats.weeks", { n: stats.streak })}</dd>
        </div>
        <div>
          <dt>{t("workouts.stats.longest")}</dt>
          <dd>{t("workouts.stats.weeks", { n: stats.longest_streak })}</dd>
        </div>
        <div>
          <dt>{t("workouts.stats.lifted")}</dt>
          <dd>{weightText(stats.total_kg, profile.unit)}</dd>
        </div>
        <div>
          <dt>{t("workouts.stats.avgTime")}</dt>
          <dd>{stats.avg_minutes ? t("workouts.stats.minutes", { n: stats.avg_minutes }) : "–"}</dd>
        </div>
      </dl>
      <section className="wo-card">
        <div className="wo-day-head">
          <h2>{t("workouts.stats.perMuscle")}</h2>
          <select aria-label={t("workouts.stats.period")} value={weeks} onChange={(e) => setWeeks(Number(e.target.value))}>
            {[1, 4, 12, 26, 52].map((w) => (
              <option key={w} value={w}>
                {t("workouts.stats.lastWeeks", { n: w })}
              </option>
            ))}
          </select>
        </div>
        <p className="muted">{t("workouts.stats.sessionsIn", { n: stats.sessions })}</p>
        <div className="wo-muscles">
          <MuscleMap sets={stats.muscles} />
          <ul className="wo-hbars">
            {MUSCLES.map((m) => (
              <li key={m}>
                <span>{t(`workouts.muscles.${m}`)}</span>
                <span className="wo-hbar" aria-hidden="true">
                  <span style={{ width: `${(stats.muscles[m].sets / max) * 100}%` }} />
                </span>
                <span className="muted">{t("workouts.stats.sets", { n: fmt.number(stats.muscles[m].sets) })}</span>
              </li>
            ))}
          </ul>
        </div>
        <p className="muted">{t("workouts.stats.secondaryHint")}</p>
      </section>
      {stats.top.length > 0 && (
        <section className="wo-card">
          <h2>{t("workouts.stats.top")}</h2>
          <ol>
            {stats.top.map((x) => (
              <li key={x.exercise_id}>
                <Link to={`/sport/workouts/oefening/${x.exercise_id}`}>{exerciseName(byId.get(x.exercise_id))}</Link>{" "}
                <span className="muted">{t("workouts.sessions.count", { n: x.sessions })}</span>
              </li>
            ))}
          </ol>
        </section>
      )}
      <section className="wo-card">
        <h2>{t("workouts.trophies.title")}</h2>
        {!trophies ? (
          <Spinner />
        ) : (
          <ul className="wo-trophies">
            {[...earned, ...open].map((x) => (
              <li key={x.id} className={x.earned ? "wo-earned" : undefined}>
                <strong>{t(`workouts.trophies.items.${x.id.replace(".", "_") as "first"}`)}</strong>
                <span className="muted">
                  {x.earned ? t("workouts.trophies.earned", { day: fmt.date(x.earned) }) : t("workouts.trophies.progress", { pct: Math.round(x.progress * 100) })}
                </span>
                {!x.earned && (
                  <span className="wo-hbar" aria-hidden="true">
                    <span style={{ width: `${x.progress * 100}%` }} />
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function monthOf(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

export function CalendarView(): JSX.Element {
  const [month, setMonth] = useState(() => monthOf(new Date()));
  const [data, setData] = useState<Record<string, CalDay> | null>(null);
  const profile = useProfile();
  useEffect(() => {
    setData(null);
    get<{ days: Record<string, CalDay> }>(`/calendar?month=${month}`).then((r) => setData(r.days), fail);
  }, [month]);
  const [y, m] = month.split("-").map(Number) as [number, number];
  const cells = useMemo(() => {
    const first = new Date(y, m - 1, 1);
    const pad = (first.getDay() + 6) % 7;
    const days = new Date(y, m, 0).getDate();
    return [...Array<null>(pad).fill(null), ...Array.from({ length: days }, (_, i) => i + 1)];
  }, [y, m]);
  const title = new Intl.DateTimeFormat(locale(), { month: "long", year: "numeric" }).format(new Date(y, m - 1, 1));
  const heads = Array.from({ length: 7 }, (_, i) => new Intl.DateTimeFormat(locale(), { weekday: "short" }).format(new Date(2026, 0, 5 + i)));
  const shift = (n: number) => setMonth(monthOf(new Date(y, m - 1 + n, 1)));
  const today = new Date();
  const todayKey = `${monthOf(today)}-${String(today.getDate()).padStart(2, "0")}`;
  return (
    <div className="wo-stack">
      <div className="wo-day-head">
        <Button onClick={() => shift(-1)}>{t("workouts.calendar.prev")}</Button>
        <h2 className="wo-cal-title">{title}</h2>
        <Button onClick={() => shift(1)}>{t("workouts.calendar.next")}</Button>
        <Button variant="link" onClick={() => setMonth(monthOf(new Date()))}>
          {t("workouts.calendar.today")}
        </Button>
      </div>
      {!data ? (
        <Spinner />
      ) : (
        <div className="wo-cal" role="grid" aria-label={title}>
          {heads.map((h) => (
            <div key={h} className="wo-cal-head" role="columnheader">
              {h}
            </div>
          ))}
          {cells.map((d, i) => {
            if (d === null) return <div key={`p${i}`} className="wo-cal-pad" />;
            const key = `${month}-${String(d).padStart(2, "0")}`;
            const day = data[key];
            return (
              <div key={key} role="gridcell" className={`wo-cal-day${key === todayKey ? " wo-today" : ""}${day?.sessions.length ? " wo-trained" : ""}`}>
                <span className="wo-cal-n">{d}</span>
                {day?.sessions.map((s) => (
                  <Link key={s.id} to={`/sport/workouts/training/${s.id}`} className="wo-cal-item wo-cal-session">
                    {s.title || s.day || t("workouts.session.untitled")}
                  </Link>
                ))}
                {day?.planned
                  .filter((p) => !day.sessions.some((s) => s.day === p.day))
                  .map((p) => (
                    <span key={`${p.routine_id}-${p.day}`} className="wo-cal-item wo-cal-planned" title={t("workouts.calendar.planned")}>
                      {p.day || p.name}
                    </span>
                  ))}
                {day?.activities.map((a) => (
                  <Link key={a.id} to={`/sport/${a.id}`} className="wo-cal-item wo-cal-activity">
                    {a.name}
                  </Link>
                ))}
                {day?.weight != null && <span className="wo-cal-weight">{weightText(day.weight, profile.unit)}</span>}
              </div>
            );
          })}
        </div>
      )}
      <p className="muted wo-cal-legend">
        <span className="wo-cal-item wo-cal-session">{t("workouts.calendar.session")}</span>
        <span className="wo-cal-item wo-cal-planned">{t("workouts.calendar.planned")}</span>
        <span className="wo-cal-item wo-cal-activity">{t("workouts.calendar.activity")}</span>
      </p>
    </div>
  );
}
