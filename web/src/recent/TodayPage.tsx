// /vandaag (BACKLOG punt 46): wat er vandaag is, op één pagina: de afspraken en taken van vandaag
// (en taken die te laat zijn), de laatste bestanden en nieuwe opmerkingen. Elk blok laadt los;
// een fout in één blok laat de rest staan. Als je wilt, is dit de eerste pagina na het inloggen
// (startPage, in deze browser).

import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { type AgendaEvent, overdue, setTaskDone, showBirthdays, type Task, tasks } from "../agenda/api";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { type Notice, list as notices, noticeText } from "../notify/api";
import { usePlugins } from "../plugins";
import type { RouteProps } from "../router";
import { parentHref } from "../search/hits";
import { Thumb } from "../Thumb";
import { Icon, type IconName } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { recent, type RecentPage } from "./api";
import "./recent.css";

type Loaded<T> = { data: T } | { error: string } | null;

function useLoad<T>(load: () => Promise<T>): Loaded<T> {
  const [state, setState] = useState<Loaded<T>>(null);
  useEffect(() => {
    let live = true;
    load()
      .then((data) => live && setState({ data }))
      .catch((e) => live && setState({ error: errorText(e) }));
    return () => {
      live = false;
    };
    // één keer bij het openen: load is elke render een nieuwe functie
  }, []);
  return state;
}

/** De grenzen van vandaag in de tijdzone van de browser, als ISO. */
/** Verjaardagen (00:00 UTC) alleen als ze vandaag in deze tijdzone vallen (BACKLOG punt 51). */
export function todaysEvents(list: readonly AgendaEvent[], now: Date = new Date()): AgendaEvent[] {
  const pad = (n: number) => String(n).padStart(2, "0");
  const today = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  return list.filter((e) => e.component !== "BDAY" || e.starts_at.startsWith(today));
}

export function todayRange(now: Date = new Date()): { start: string; end: string } {
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const end = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  return { start: start.toISOString(), end: end.toISOString() };
}

/** Taken voor vandaag: open, met vandaag als datum of te laat. */
export function todaysTasks(list: readonly Task[], now: Date = new Date()): Task[] {
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  return list.filter((task) => !task.done && task.due !== null && (task.due.slice(0, 10) <= today || overdue(task, now)));
}

/** Nieuwe opmerkingen: ongelezen meldingen van de soort comment, de nieuwste eerst. */
export function newComments(list: readonly Notice[], max = 5): Notice[] {
  return list.filter((n) => n.kind === "comment" && !n.read).slice(0, max);
}

function Block<T>({
  id,
  title,
  state,
  more,
  children,
}: {
  id: string;
  title: string;
  state: Loaded<T>;
  more: { to: string; label: string };
  children: (data: T) => JSX.Element;
}): JSX.Element {
  return (
    <section aria-labelledby={id} className="today-block">
      <h2 id={id}>{title}</h2>
      {state === null && <Spinner />}
      {state && "error" in state && <p role="alert">{state.error}</p>}
      {state && "data" in state && children(state.data)}
      <p>
        <Link to={more.to}>{more.label}</Link>
      </p>
    </section>
  );
}

/** De taken van vandaag, af te vinken (BACKLOG punt 48). Een afgevinkte taak blijft doorgestreept
staan tot je de pagina opnieuw opent, zodat je je vergissing nog kunt terugdraaien. */
function TodayTasks({ list }: { list: readonly Task[] }): JSX.Element {
  const [items, setItems] = useState<Task[]>(() => [...list]);
  const [busy, setBusy] = useState<string | null>(null);

  async function toggle(task: Task, done: boolean) {
    setBusy(task.id);
    setItems((l) => l.map((x) => (x.id === task.id ? { ...x, done } : x)));
    try {
      const saved = await setTaskDone(task, done);
      setItems((l) => l.map((x) => (x.id === task.id ? saved : x)));
      toast(done ? t("recent.start.taskDone", { name: task.summary }) : t("recent.start.taskOpen", { name: task.summary }));
    } catch (e) {
      setItems((l) => l.map((x) => (x.id === task.id ? task : x)));
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(null);
    }
  }

  return (
    <ul>
      {items.map((task) => (
        <li key={task.id} data-done={task.done || undefined}>
          <label className="check">
            <input type="checkbox" checked={task.done} disabled={busy === task.id} onChange={(e) => void toggle(task, e.target.checked)} />
            <span className={task.done ? "muted agenda-task-done" : undefined}>{task.summary || t("recent.start.untitled")}</span>
          </label>
          {overdue(task) && <span className="field-error"> · {t("recent.start.late")}</span>}
        </li>
      ))}
    </ul>
  );
}

/** Een lege lijst: een icoon, een zin en eventueel een knop om iets te doen (UX 1-12). */
function Empty({ icon, text, to, action }: { icon: IconName; text: string; to?: string; action?: string }): JSX.Element {
  return (
    <div className="today-empty">
      <span className="today-empty-icon" aria-hidden="true">
        <Icon name={icon} size={24} />
      </span>
      <p>{text}</p>
      {to && action && (
        <Link to={to} className="btn">
          {action}
        </Link>
      )}
    </div>
  );
}

export default function TodayPage(_: RouteProps): JSX.Element {
  const events = useLoad(() => {
    const { start, end } = todayRange();
    const params = new URLSearchParams({ start, end });
    if (showBirthdays()) params.set("birthdays", "true");
    return api.request<AgendaEvent[]>("GET", `/api/v1/agenda/events?${params}`).then(todaysEvents);
  });
  const todo = useLoad(() => tasks().then((list) => todaysTasks(list)));
  const files = useLoad<RecentPage>(() => recent(8));
  const comments = useLoad(() => notices().then((n) => newComments(n.items)));
  // Afspraken en taken alleen als de plugin "agenda" aan staat (nog onbekend telt als aan)
  const plugins = usePlugins();
  const agendaOn = plugins === null || plugins.has("agenda");

  return (
    <main className="wide recent-page today-page">
      <PageTitle>{t("recent.start.title")}</PageTitle>
      <p className="muted">{fmt.date(new Date().toISOString(), "long")}</p>
      <div className="today-grid">
        {agendaOn && (
          <>
            <Block id="today-events" title={t("recent.start.events")} state={events} more={{ to: "/agenda", label: t("recent.start.toAgenda") }}>
              {(list) =>
                list.length === 0 ? (
                  <Empty icon="history" text={t("recent.start.noEvents")} to="/agenda" action={t("recent.start.addEvent")} />
                ) : (
                  <ul>
                    {list.map((e) => (
                      <li key={`${e.id}-${e.starts_at}`}>
                        <span className="muted recent-meta">{e.all_day ? t("recent.start.allDay") : fmt.time(e.starts_at)}</span>{" "}
                        {e.component === "BDAY"
                          ? e.age
                            ? t("recent.start.birthdayAge", { name: e.summary ?? "", age: e.age })
                            : t("recent.start.birthday", { name: e.summary ?? "" })
                          : e.summary || t("recent.start.untitled")}
                      </li>
                    ))}
                  </ul>
                )
              }
            </Block>
            <Block id="today-tasks" title={t("recent.start.tasks")} state={todo} more={{ to: "/agenda", label: t("recent.start.toTasks") }}>
              {(list) =>
                list.length === 0 ? (
                  <Empty icon="check" text={t("recent.start.noTasks")} to="/agenda" action={t("recent.start.addTask")} />
                ) : (
                  <TodayTasks list={list} />
                )
              }
            </Block>
          </>
        )}
        <Block id="today-files" title={t("recent.start.files")} state={files} more={{ to: "/recent", label: t("recent.start.toRecent") }}>
          {(page) =>
            page.results.length === 0 ? (
              <Empty icon="folder" text={t("recent.empty")} to="/" action={t("recent.start.toFiles")} />
            ) : (
              <ul>
                {page.results.map((hit) => (
                  <li key={hit.node.id}>
                    <Thumb node={hit.node} />
                    <Link to={parentHref(hit)} className="recent-name">
                      {hit.node.name}
                    </Link>{" "}
                    <span className="muted recent-meta">{fmt.dateTime(hit.node.modified_at)}</span>
                  </li>
                ))}
              </ul>
            )
          }
        </Block>
        <Block id="today-comments" title={t("recent.start.comments")} state={comments} more={{ to: "/activiteit", label: t("recent.start.toActivity") }}>
          {(list) =>
            list.length === 0 ? (
              <Empty icon="comment" text={t("recent.start.noComments")} />
            ) : (
              <ul>
                {list.map((n) => (
                  <li key={n.id}>{n.link ? <Link to={n.link}>{noticeText(n)}</Link> : noticeText(n)}</li>
                ))}
              </ul>
            )
          }
        </Block>
      </div>
      {/* De instelling "Vandaag als eerste pagina" staat sinds 1-12 bij Account → Taal en weergave */}
      <p className="muted small">
        <Link to="/account#account-look">{t("recent.start.firstWhere")}</Link>
      </p>
    </main>
  );
}
