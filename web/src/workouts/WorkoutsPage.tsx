// /sport/workouts (plugin workouts, docs/workouts.md): het tabblad Workouts in Sport, de
// vervanger van wger. /sport/workouts/:view?/:id?: overzicht, trainingen, training/<id>,
// schemas, schema/<id|nieuw>, oefeningen, oefening/<id>, kalender, statistieken,
// lichaam/<gewicht|maten|fotos> (gewicht = lichaam/gewicht). Eén chunk.

import { type JSX, useCallback, useEffect, useMemo, useState } from "react";
import { errorText, fmt, locale, t } from "../i18n";
import { Link } from "../links";
import { usePlugins } from "../plugins";
import { navigate, type RouteProps } from "../router";
import { SportTabs } from "../sport/SportTabs";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { type Exercise, fail, get, type Overview, type Routine, type SessionSummary, send } from "./api";
import { BarChart } from "./charts";
import { ExercisesView, ProgressView } from "./Exercises";
import { RoutineEditor, RoutinesView } from "./Routines";
import { SessionEditor, SessionRow, StartDialog, WgerDialog } from "./Session";
import { BodyView } from "./Body";
import { SettingsDialog } from "./Settings";
import { CalendarView, StatsView } from "./Stats";
import "./workouts.css";

const TABS = ["", "trainingen", "schemas", "oefeningen", "kalender", "statistieken", "lichaam"] as const;
const TAB_OF: Record<string, (typeof TABS)[number]> = {
  training: "trainingen",
  schema: "schemas",
  oefening: "oefeningen",
  gewicht: "lichaam",
};
const TAB_LABEL = {
  "": "overview",
  trainingen: "sessions",
  schemas: "routines",
  oefeningen: "exercises",
  kalender: "calendar",
  statistieken: "stats",
  lichaam: "body",
} as const;

export default function WorkoutsPage({ params }: RouteProps): JSX.Element {
  const plugins = usePlugins();
  const [exercises, setExercises] = useState<Exercise[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [wgerOpen, setWgerOpen] = useState(false);
  const [settings, setSettings] = useState(false);
  const [reload, setReload] = useState(0);
  const view = params.view ?? "";
  const tab = (TABS as readonly string[]).includes(view) ? (view as (typeof TABS)[number]) : (TAB_OF[view] ?? "");

  const loadExercises = useCallback(() => {
    get<Exercise[]>("/exercises").then(setExercises, (e) => setError(errorText(e)));
  }, []);
  useEffect(() => {
    if (plugins?.has("workouts")) loadExercises();
  }, [plugins, loadExercises]);
  // Alleen Voeding aan: dan is dat Sport
  useEffect(() => {
    if (plugins !== null && !plugins.has("workouts") && plugins.has("voeding")) navigate("/sport/voeding", { replace: true });
  }, [plugins]);
  const byId = useMemo(() => new Map((exercises ?? []).map((e) => [e.id, e])), [exercises]);

  if (plugins !== null && !plugins.has("workouts")) {
    if (plugins.has("voeding")) return <Spinner />;
    return (
      <main className="wide wo-page">
        <PageTitle>{t("workouts.title")}</PageTitle>
        <EmptyState icon="warning" title={t("workouts.off")} />
      </main>
    );
  }

  let body: JSX.Element;
  if (error) body = <p className="field-error">{error}</p>;
  else if (!exercises) body = <Spinner />;
  else if (view === "training" && params.id)
    body = <SessionEditor key={params.id} id={params.id} exercises={exercises} byId={byId} onExercisesChanged={loadExercises} />;
  else if (view === "schema" && params.id) body = <RoutineEditor key={params.id} id={params.id} exercises={exercises} byId={byId} />;
  else if (view === "oefening" && params.id) body = <ProgressView key={params.id} id={params.id} />;
  else if (tab === "trainingen") body = <SessionsView byId={byId} />;
  else if (tab === "schemas") body = <RoutinesView byId={byId} />;
  else if (tab === "oefeningen") body = <ExercisesView exercises={exercises} onChanged={loadExercises} />;
  else if (tab === "kalender") body = <CalendarView />;
  else if (tab === "statistieken") body = <StatsView byId={byId} />;
  else if (tab === "lichaam") body = <BodyView part={view === "gewicht" ? "gewicht" : params.id} />;
  else body = <OverviewView key={reload} byId={byId} />;

  return (
    <main className="wide wo-page">
      <PageTitle
        actions={
          <>
            <Button icon="settings" onClick={() => setSettings(true)}>
              {t("workouts.settings.button")}
            </Button>
            <Button onClick={() => setWgerOpen(true)}>{t("workouts.wger.button")}</Button>
            <Button variant="primary" onClick={() => setStarting(true)}>
              {t("workouts.start.button")}
            </Button>
          </>
        }
      >
        {t("workouts.title")}
      </PageTitle>
      <SportTabs current="workouts" />
      <Tabs
        label={t("workouts.title")}
        current={tab}
        tabs={TABS.map((x) => ({ id: x, label: t(`workouts.tabs.${TAB_LABEL[x]}`), href: x ? `/sport/workouts/${x}` : "/sport/workouts" }))}
      />
      {body}
      {starting && <StartDialog onClose={() => setStarting(false)} />}
      {settings && <SettingsDialog onClose={() => setSettings(false)} />}
      {wgerOpen && (
        <WgerDialog
          onClose={() => setWgerOpen(false)}
          onDone={() => {
            loadExercises();
            setReload((n) => n + 1);
          }}
        />
      )}
    </main>
  );
}

function OverviewView({ byId }: { byId: Map<string, Exercise> }): JSX.Element {
  const [ov, setOv] = useState<Overview | null>(null);
  const [recent, setRecent] = useState<SessionSummary[] | null>(null);
  const [routines, setRoutines] = useState<Routine[] | null>(null);
  useEffect(() => {
    get<Overview>("/overview").then(setOv, fail);
    get<{ items: SessionSummary[] }>("/sessions?limit=5").then((r) => setRecent(r.items), () => setRecent([]));
    get<Routine[]>("/routines").then(setRoutines, () => setRoutines([]));
  }, []);
  if (!ov || !recent || !routines) return <Spinner />;
  const weekLabel = (w: string) =>
    new Intl.DateTimeFormat(locale(), { day: "numeric", month: "numeric" }).format(new Date(`${w}T12:00:00`));

  async function startFrom(routine: Routine, day: string): Promise<void> {
    try {
      const s = await send<{ id: string }>("POST", "/sessions", { routine_id: routine.id, day });
      navigate(`/sport/workouts/training/${s.id}`);
    } catch (e) {
      fail(e);
    }
  }

  return (
    <div className="wo-stack">
      <dl className="wo-stats">
        <div>
          <dt>{t("workouts.overview.thisWeek")}</dt>
          <dd>{ov.this_week}</dd>
        </div>
        <div>
          <dt>{t("workouts.overview.total")}</dt>
          <dd>{ov.total_sessions}</dd>
        </div>
        <div>
          <dt>{t("workouts.overview.routines")}</dt>
          <dd>{ov.routines}</dd>
        </div>
        <div>
          <dt>{t("workouts.overview.weight")}</dt>
          <dd>{ov.last_weight ? t("workouts.units.kg", { v: fmt.number(ov.last_weight.weight) }) : "–"}</dd>
        </div>
      </dl>
      <BarChart
        title={t("workouts.overview.perWeek")}
        rows={ov.weeks.map((w) => ({
          key: w.week,
          label: weekLabel(w.week),
          value: w.sessions,
          text: `${t("workouts.sessions.count", { n: w.sessions })} · ${t("workouts.units.kg", { v: fmt.number(Math.round(w.volume)) })}`,
        }))}
      />
      {routines.some((r) => !r.archived) && (
        <section className="wo-card">
          <h2>{t("workouts.overview.startFrom")}</h2>
          <ul className="wo-quick">
            {routines
              .filter((r) => !r.archived)
              .flatMap((r) =>
                (r.days.length ? r.days : [""]).map((d) => (
                  <li key={`${r.id}-${d}`}>
                    <Button onClick={() => void startFrom(r, d)}>{d ? `${r.name} · ${d}` : r.name}</Button>
                  </li>
                )),
              )}
          </ul>
        </section>
      )}
      <section className="wo-card">
        <h2>{t("workouts.overview.recent")}</h2>
        {recent.length === 0 ? (
          <p className="muted">{t("workouts.sessions.empty")}</p>
        ) : (
          <ul className="wo-list">
            {recent.map((s) => (
              <SessionRow key={s.id} s={s} byId={byId} />
            ))}
          </ul>
        )}
        <Link to="/sport/workouts/trainingen">{t("workouts.overview.allSessions")}</Link>
      </section>
    </div>
  );
}

function SessionsView({ byId }: { byId: Map<string, Exercise> }): JSX.Element {
  const [items, setItems] = useState<SessionSummary[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(async (before: string | null) => {
    setBusy(true);
    try {
      const q = before ? `?before=${encodeURIComponent(before)}` : "";
      const page = await get<{ items: SessionSummary[]; cursor: string | null }>(`/sessions${q}`);
      setItems((cur) => (before ? [...(cur ?? []), ...page.items] : page.items));
      setCursor(page.cursor);
    } catch (e) {
      fail(e);
      setItems((cur) => cur ?? []);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    void load(null);
  }, [load]);
  if (!items) return <Spinner />;
  if (items.length === 0) return <EmptyState title={t("workouts.sessions.empty")}>{t("workouts.sessions.emptyBody")}</EmptyState>;
  return (
    <section className="wo-card">
      <ul className="wo-list">
        {items.map((s) => (
          <SessionRow key={s.id} s={s} byId={byId} />
        ))}
      </ul>
      {cursor && (
        <Button busy={busy} onClick={() => void load(cursor)}>
          {t("workouts.more")}
        </Button>
      )}
    </section>
  );
}
