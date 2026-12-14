// Schema's (in wger "routines"): een lijst, en een schema bewerken: oefeningen per dag met de
// geplande sets, herhalingen, het gewicht en de rust.

import { type JSX, useEffect, useState } from "react";
import { Dialog } from "../ui/Dialog";
import { fmt, locale, t } from "../i18n";
import { Link } from "../links";
import { navigate } from "../router";
import { Button, IconButton } from "../ui/Button";
import { confirm, prompt } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { download, type Exercise, exerciseName, fail, get, type Progression, type Routine, type RoutineItem, send } from "./api";
import type { Template } from "./meer";
import { ExercisePicker } from "./Picker";

export function RoutinesView({ byId }: { byId: Map<string, Exercise> }): JSX.Element {
  const [routines, setRoutines] = useState<Routine[] | null>(null);
  const [templates, setTemplates] = useState(false);
  useEffect(() => {
    get<Routine[]>("/routines").then(setRoutines, fail);
  }, []);
  if (!routines) return <Spinner />;
  const add = (
    <>
      <Button variant="primary" onClick={() => navigate("/sport/workouts/schema/nieuw")}>
        {t("workouts.routine.new")}
      </Button>
      <Button onClick={() => setTemplates(true)}>{t("workouts.templates.button")}</Button>
    </>
  );
  const dialog = templates && <TemplateDialog byId={byId} onClose={() => setTemplates(false)} />;
  if (routines.length === 0) {
    return (
      <>
        <EmptyState title={t("workouts.routine.empty")} action={add}>
          {t("workouts.routine.emptyBody")}
        </EmptyState>
        {dialog}
      </>
    );
  }
  return (
    <div className="wo-stack">
      {dialog}
      <div className="wo-actions wo-actions-start">{add}</div>
      <ul className="wo-cards">
        {routines.map((r) => (
          <li key={r.id} className={`wo-card${r.archived ? " wo-archived" : ""}`}>
            <h2>
              <Link to={`/sport/workouts/schema/${r.id}`}>{r.name}</Link>
            </h2>
            {r.archived && <p className="muted">{t("workouts.routine.archived")}</p>}
            {r.description && <p className="muted">{r.description}</p>}
            {(r.days.length ? r.days : [""]).map((d) => {
              const items = r.items.filter((i) => i.day === d);
              return (
                <p key={d} className="wo-row-sub">
                  {d && <strong>{d}: </strong>}
                  {items.map((i) => exerciseName(byId.get(i.exercise_id))).join(", ") || "–"}
                </p>
              );
            })}
          </li>
        ))}
      </ul>
    </div>
  );
}

function TemplateDialog({ byId, onClose }: { byId: Map<string, Exercise>; onClose(): void }): JSX.Element {
  const [list, setList] = useState<Template[] | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  useEffect(() => {
    get<Template[]>("/templates").then(setList, fail);
  }, []);
  const en = locale().startsWith("en");

  async function take(n: number): Promise<void> {
    setBusy(n);
    try {
      const r = await send<Routine>("POST", `/templates/${n}`);
      onClose();
      navigate(`/sport/workouts/schema/${r.id}`);
    } catch (e) {
      fail(e);
      setBusy(null);
    }
  }

  return (
    <Dialog title={t("workouts.templates.title")} onClose={onClose} size="m">
      {!list ? (
        <Spinner />
      ) : (
        <ul className="wo-cards">
          {list.map((x) => (
            <li key={x.n} className="wo-card">
              <h2>{en && x.name_en ? x.name_en : x.name}</h2>
              <p className="muted">{x.about}</p>
              {x.days.map((d) => (
                <p key={d} className="wo-row-sub">
                  <strong>{d}: </strong>
                  {x.items
                    .filter((i) => i.day === d)
                    .map((i) => `${exerciseName(byId.get(i.exercise_id))} ${i.sets}×${i.reps}`)
                    .join(", ")}
                </p>
              ))}
              <Button variant="primary" busy={busy === x.n} onClick={() => void take(x.n)}>
                {t("workouts.templates.use")}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Dialog>
  );
}

const PROGRESSIONS = ["", "linear:1.25", "linear:2.5", "linear:5", "double:2.5", "double:5"] as const;

function progValue(p: Progression | null | undefined): string {
  if (!p || p.mode === "week") return "";
  return `${p.mode}:${p.weight_step ?? 2.5}`;
}

function progOf(v: string): Progression | null {
  if (!v) return null;
  const [mode, step] = v.split(":");
  return { mode: mode as Progression["mode"], weight_step: Number(step) };
}

const WEEKDAYS = [0, 1, 2, 3, 4, 5, 6] as const;

function weekdayName(n: number): string {
  // 5 januari 2026 is een maandag
  return new Intl.DateTimeFormat(locale(), { weekday: "short" }).format(new Date(2026, 0, 5 + n));
}

const EMPTY: Routine = { id: "", name: "", description: "", archived: false, days: [""], items: [], start: null, end: null, schedule: {} };

export function RoutineEditor({
  id,
  exercises,
  byId,
}: {
  id: string;
  exercises: readonly Exercise[];
  byId: Map<string, Exercise>;
}): JSX.Element {
  const isNew = id === "nieuw";
  const [r, setR] = useState<Routine | null>(isNew ? EMPTY : null);
  const [days, setDays] = useState<string[]>(isNew ? [t("workouts.routine.dayN", { n: 1 })] : []);
  const [pickFor, setPickFor] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (isNew) return;
    get<Routine>(`/routines/${id}`).then((x) => {
      setR(x);
      setDays(x.days.length ? x.days : [""]);
    }, fail);
  }, [id, isNew]);

  if (!r) return <Spinner />;
  const items = r.items;
  const setItems = (next: RoutineItem[]) => setR({ ...r, items: next });
  const patch = (item: RoutineItem, p: Partial<RoutineItem>) => setItems(items.map((i) => (i === item ? { ...i, ...p } : i)));

  function move(item: RoutineItem, delta: number): void {
    const same = items.filter((i) => i.day === item.day);
    const at = same.indexOf(item);
    const other = same[at + delta];
    if (!other) return;
    const a = items.indexOf(item);
    const b = items.indexOf(other);
    const next = [...items];
    next[a] = other;
    next[b] = item;
    setItems(next);
  }

  async function renameDay(day: string): Promise<void> {
    const name = await prompt({ title: t("workouts.routine.renameDay"), label: t("workouts.routine.dayName"), initial: day, confirm: t("workouts.save") });
    if (name === null || !r) return;
    const v = name.trim();
    setDays(days.map((d) => (d === day ? v : d)));
    const schedule = { ...(r.schedule ?? {}) };
    if (day in schedule) {
      schedule[v] = schedule[day] ?? [];
      delete schedule[day];
    }
    setR({ ...r, schedule, items: r.items.map((i) => (i.day === day ? { ...i, day: v } : i)) });
  }

  function removeDay(day: string): void {
    if (!r) return;
    setDays(days.filter((d) => d !== day));
    setR({ ...r, items: r.items.filter((i) => i.day !== day) });
  }

  async function save(): Promise<void> {
    if (!r) return;
    if (!r.name.trim()) {
      fail(new Error(t("workouts.routine.needName")));
      return;
    }
    setBusy(true);
    // De items in de volgorde van de dagen
    const ordered = days.flatMap((d) => items.filter((i) => i.day === d));
    const body = {
      name: r.name,
      description: r.description,
      archived: r.archived,
      items: ordered,
      start: r.start || null,
      end: r.end || null,
      schedule: r.schedule ?? {},
    };
    try {
      const out = isNew ? await send<Routine>("POST", "/routines", body) : await send<Routine>("PUT", `/routines/${id}`, body);
      navigate(`/sport/workouts/schema/${out.id}`, { replace: true });
      setR(out);
      setDays(out.days.length ? out.days : [""]);
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }

  async function remove(): Promise<void> {
    if (!(await confirm({ title: t("workouts.routine.deleteTitle"), message: t("workouts.routine.deleteBody"), confirm: t("workouts.delete"), danger: true })))
      return;
    try {
      await send("DELETE", `/routines/${id}`);
      navigate("/sport/workouts/schemas");
    } catch (e) {
      fail(e);
    }
  }

  async function copy(): Promise<void> {
    try {
      const c = await send<Routine>("POST", `/routines/${id}/copy`);
      navigate(`/sport/workouts/schema/${c.id}`);
    } catch (e) {
      fail(e);
    }
  }

  function toggleWeekday(day: string, wd: number): void {
    if (!r) return;
    const cur = r.schedule?.[day] ?? [];
    const next = cur.includes(wd) ? cur.filter((x) => x !== wd) : [...cur, wd].sort();
    setR({ ...r, schedule: { ...(r.schedule ?? {}), [day]: next } });
  }

  async function start(day: string): Promise<void> {
    try {
      const s = await send<{ id: string }>("POST", "/sessions", { routine_id: id, day });
      navigate(`/sport/workouts/training/${s.id}`);
    } catch (e) {
      fail(e);
    }
  }

  return (
    <div className="wo-stack">
      <section className="wo-card wo-grid">
        <Field label={t("workouts.routine.name")}>
          {(c) => <input {...c} data-autofocus value={r.name} onChange={(e) => setR({ ...r, name: e.target.value })} />}
        </Field>
        <Field label={t("workouts.routine.description")}>
          {(c) => <input {...c} value={r.description} onChange={(e) => setR({ ...r, description: e.target.value })} />}
        </Field>
        <Field label={t("workouts.routine.start")}>
          {(c) => <input {...c} type="date" value={r.start ?? ""} onChange={(e) => setR({ ...r, start: e.target.value || null })} />}
        </Field>
        <Field label={t("workouts.routine.end")}>
          {(c) => <input {...c} type="date" value={r.end ?? ""} onChange={(e) => setR({ ...r, end: e.target.value || null })} />}
        </Field>
        <label className="wo-check">
          <input type="checkbox" checked={r.archived} onChange={(e) => setR({ ...r, archived: e.target.checked })} />
          {t("workouts.routine.archive")}
        </label>
      </section>

      {days.map((day) => {
        const mine = items.filter((i) => i.day === day);
        return (
          <section key={day} className="wo-card">
            <div className="wo-day-head">
              <h2>{day || t("workouts.routine.noDay")}</h2>
              <Button variant="link" onClick={() => void renameDay(day)}>
                {t("workouts.routine.renameDay")}
              </Button>
              {days.length > 1 && (
                <Button variant="link" onClick={() => removeDay(day)}>
                  {t("workouts.routine.removeDay")}
                </Button>
              )}
              {!isNew && mine.length > 0 && <Button onClick={() => void start(day)}>{t("workouts.routine.startDay")}</Button>}
            </div>
            <fieldset className="wo-weekdays">
              <legend>{t("workouts.routine.weekdays")}</legend>
              {WEEKDAYS.map((wd) => (
                <label key={wd} className="wo-check">
                  <input type="checkbox" checked={(r.schedule?.[day] ?? []).includes(wd)} onChange={() => toggleWeekday(day, wd)} />
                  {weekdayName(wd)}
                </label>
              ))}
            </fieldset>
            {mine.length > 0 && (
              <table className="wo-sets">
                <thead>
                  <tr>
                    <th scope="col">{t("workouts.routine.exercise")}</th>
                    <th scope="col">{t("workouts.routine.sets")}</th>
                    <th scope="col">{t("workouts.routine.reps")}</th>
                    <th scope="col">{`${t("workouts.sets.weight")} (kg)`}</th>
                    <th scope="col">{t("workouts.routine.rest")}</th>
                    <th scope="col">{t("workouts.sets.rir")}</th>
                    <th scope="col">
                      <abbr title={t("workouts.routine.superset")}>{t("workouts.routine.supersetShort")}</abbr>
                    </th>
                    <th scope="col">{t("workouts.routine.progression")}</th>
                    <th scope="col">
                      <span className="sr-only">{t("workouts.routine.order")}</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {mine.map((item, n) => {
                    const name = exerciseName(byId.get(item.exercise_id));
                    return (
                      <tr key={`${item.exercise_id}-${items.indexOf(item)}`}>
                        <td>
                          <Link to={`/sport/workouts/oefening/${item.exercise_id}`}>{name}</Link>
                          {item.note && <div className="muted">{item.note}</div>}
                        </td>
                        <td>
                          <input
                            inputMode="numeric"
                            className="wo-narrow"
                            aria-label={t("workouts.routine.setsOf", { name })}
                            value={item.sets}
                            onChange={(e) => patch(item, { sets: Math.max(1, Math.min(20, Number(e.target.value) || 1)) })}
                          />
                        </td>
                        <td>
                          <input
                            className="wo-narrow"
                            aria-label={t("workouts.routine.repsOf", { name })}
                            placeholder="8-12"
                            value={item.reps}
                            maxLength={20}
                            onChange={(e) => patch(item, { reps: e.target.value })}
                          />
                        </td>
                        <td>
                          <input
                            inputMode="decimal"
                            className="wo-narrow"
                            aria-label={t("workouts.routine.weightOf", { name })}
                            value={item.weight ?? ""}
                            onChange={(e) => {
                              const v = Number(e.target.value.replace(",", "."));
                              patch(item, { weight: e.target.value.trim() && Number.isFinite(v) ? v : null });
                            }}
                          />
                        </td>
                        <td>
                          <input
                            inputMode="numeric"
                            className="wo-narrow"
                            aria-label={t("workouts.routine.restOf", { name })}
                            placeholder="90"
                            value={item.rest_s ?? ""}
                            onChange={(e) => {
                              const v = Number(e.target.value);
                              patch(item, { rest_s: e.target.value.trim() && Number.isFinite(v) ? Math.round(v) : null });
                            }}
                          />
                        </td>
                        <td>
                          <input
                            inputMode="decimal"
                            className="wo-narrow"
                            aria-label={t("workouts.routine.rirOf", { name })}
                            value={item.rir ?? ""}
                            onChange={(e) => {
                              const v = Number(e.target.value.replace(",", "."));
                              patch(item, { rir: e.target.value.trim() && Number.isFinite(v) ? Math.max(0, Math.min(10, v)) : null });
                            }}
                          />
                        </td>
                        <td>
                          <input
                            className="wo-narrow"
                            aria-label={t("workouts.routine.supersetOf", { name })}
                            maxLength={2}
                            value={item.superset ?? ""}
                            onChange={(e) => patch(item, { superset: e.target.value.toUpperCase() })}
                          />
                        </td>
                        <td>
                          <select
                            aria-label={t("workouts.routine.progressionOf", { name })}
                            value={progValue(item.progression)}
                            onChange={(e) => patch(item, { progression: progOf(e.target.value) })}
                          >
                            {PROGRESSIONS.map((v) => (
                              <option key={v} value={v}>
                                {v ? t(`workouts.routine.prog.${v.split(":")[0] as "linear" | "double"}`, { step: v.split(":")[1] ?? "" }) : t("workouts.routine.prog.none")}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td className="wo-row-buttons">
                          <IconButton icon="chevron-up" label={t("workouts.routine.up")} disabled={n === 0} onClick={() => move(item, -1)} />
                          <IconButton
                            icon="chevron-down"
                            label={t("workouts.routine.down")}
                            disabled={n === mine.length - 1}
                            onClick={() => move(item, 1)}
                          />
                          <IconButton icon="trash" label={t("workouts.routine.removeExercise", { name })} onClick={() => setItems(items.filter((i) => i !== item))} />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
            <Button variant="link" onClick={() => setPickFor(day)}>
              {t("workouts.session.addExercise")}
            </Button>
          </section>
        );
      })}
      <div className="wo-actions wo-actions-start">
        <Button
          onClick={() => {
            let n = days.length + 1;
            while (days.includes(t("workouts.routine.dayN", { n }))) n++;
            setDays([...days, t("workouts.routine.dayN", { n })]);
          }}
        >
          {t("workouts.routine.addDay")}
        </Button>
      </div>
      <div className="wo-actions">
        {!isNew && (
          <>
            <Button variant="danger" onClick={() => void remove()}>
              {t("workouts.delete")}
            </Button>
            <Button onClick={() => void copy()}>{t("workouts.routine.copy")}</Button>
            <Button onClick={() => void download(`/routines/${id}/ical`, `${r.name || "schema"}.ics`).catch(fail)}>{t("workouts.routine.ical")}</Button>
            <Button onClick={() => window.print()}>{t("workouts.routine.print")}</Button>
          </>
        )}
        <Button variant="primary" busy={busy} onClick={() => void save()}>
          {t("workouts.save")}
        </Button>
      </div>
      <p className="muted">{t("workouts.routine.count", { n: items.length, sets: fmt.number(items.reduce((s, i) => s + i.sets, 0)) })}</p>
      {pickFor !== null && (
        <ExercisePicker
          exercises={exercises}
          onPick={(e) => {
            setItems([...items, { day: pickFor, exercise_id: e.id, sets: 3, reps: e.kind === "time" || e.kind === "distance" ? "" : "10", weight: null, rest_s: 90, note: "" }]);
            setPickFor(null);
          }}
          onCreated={() => {}}
          onClose={() => setPickFor(null)}
        />
      )}
    </div>
  );
}
