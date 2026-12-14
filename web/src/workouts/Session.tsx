// Een training: de lijst-regel, starten (leeg of vanuit een dag van een schema), bijhouden (sets
// per oefening, met wat je vorige keer deed; slaat vanzelf op) en overnemen uit wger.

import { type FormEvent, type JSX, useCallback, useEffect, useRef, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { navigate } from "../router";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  type Exercise,
  exerciseName,
  fail,
  flatten,
  fromLocalInput,
  get,
  groupSets,
  IMPRESSION,
  type NewRecord,
  type Routine,
  type SessionDetail,
  type SessionSummary,
  send,
  toLocalInput,
  volume,
  type WgerResult,
  type WSet,
} from "./api";
import { PlateDialog, RestTimer } from "./GymTools";
import { type Profile, shown, stored, useProfile } from "./meer";
import { ExercisePicker } from "./Picker";

const SAVE_MS = 1500;

export function SessionRow({ s, byId }: { s: SessionSummary; byId: Map<string, Exercise> }): JSX.Element {
  const names = s.exercise_ids.slice(0, 4).map((id) => exerciseName(byId.get(id)));
  const more = s.exercise_ids.length - names.length;
  const title = s.name || s.routine_name || t("workouts.session.untitled");
  return (
    <li className="wo-row">
      <Link to={`/sport/workouts/training/${s.id}`} className="wo-row-title">
        {s.day ? `${title} · ${s.day}` : title}
      </Link>
      <span className="muted">
        {fmt.dateTime(s.started_at)} · {t("workouts.sets.count", { n: s.sets })}
        {s.volume > 0 && ` · ${t("workouts.units.kg", { v: fmt.number(Math.round(s.volume)) })}`}
        {s.impression ? ` · ${t(`workouts.impression.${IMPRESSION[s.impression as 1 | 2 | 3]}`)}` : ""}
      </span>
      {names.length > 0 && (
        <span className="wo-row-sub">
          {names.join(", ")}
          {more > 0 && ` ${t("workouts.andMore", { n: more })}`}
        </span>
      )}
    </li>
  );
}

export function StartDialog({ onClose }: { onClose(): void }): JSX.Element {
  const [routines, setRoutines] = useState<Routine[] | null>(null);
  const [routine, setRoutine] = useState("");
  const [day, setDay] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    get<Routine[]>("/routines").then((r) => setRoutines(r.filter((x) => !x.archived)), fail);
  }, []);
  const current = routines?.find((r) => r.id === routine);

  async function start(e: FormEvent): Promise<void> {
    e.preventDefault();
    setBusy(true);
    try {
      const s = await send<{ id: string }>("POST", "/sessions", routine ? { routine_id: routine, day } : {});
      onClose();
      navigate(`/sport/workouts/training/${s.id}`);
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("workouts.start.title")} onClose={onClose} size="s">
      {!routines ? (
        <Spinner />
      ) : (
        <form className="wo-form" onSubmit={(e) => void start(e)}>
          <Field label={t("workouts.start.routine")}>
            {(c) => (
              <select
                {...c}
                data-autofocus
                value={routine}
                onChange={(e) => {
                  setRoutine(e.target.value);
                  setDay(routines.find((r) => r.id === e.target.value)?.days[0] ?? "");
                }}
              >
                <option value="">{t("workouts.start.empty")}</option>
                {routines.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          {current && current.days.length > 1 && (
            <Field label={t("workouts.start.day")}>
              {(c) => (
                <select {...c} value={day} onChange={(e) => setDay(e.target.value)}>
                  {current.days.map((d) => (
                    <option key={d} value={d}>
                      {d || t("workouts.routine.noDay")}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          )}
          <div className="wo-actions">
            <Button onClick={onClose}>{t("workouts.cancel")}</Button>
            <Button type="submit" variant="primary" busy={busy}>
              {t("workouts.start.go")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

export function WgerDialog({ onClose, onDone }: { onClose(): void; onDone(): void }): JSX.Element {
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<WgerResult | null>(null);

  async function run(e: FormEvent): Promise<void> {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setResult(await send<WgerResult>("POST", "/overnemen/wger", { url: url.trim(), key: key.trim() }));
      setKey("");
      onDone();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("workouts.wger.title")} onClose={onClose} size="m">
      {result ? (
        <div className="wo-form">
          <p role="status">{t("workouts.wger.done")}</p>
          <table className="wo-compare">
            <thead>
              <tr>
                <th scope="col">{t("workouts.wger.what")}</th>
                <th scope="col">{t("workouts.wger.inWger")}</th>
                <th scope="col">{t("workouts.wger.here")}</th>
              </tr>
            </thead>
            <tbody>
              {(
                [
                  ["routines", result.routines],
                  ["sessions", result.sessions],
                  ["sets", result.sets],
                  ["weights", result.weights],
                  ["measures", result.measures],
                  ["photos", result.photos],
                ] as const
              ).map(([k, n]) => (
                <tr key={k}>
                  <th scope="row">{t(`workouts.wger.kind.${k}`)}</th>
                  <td>{result.source?.[k] ?? "–"}</td>
                  <td>{n}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">{t("workouts.wger.exercises", { n: result.exercises })}</p>
          <p className="muted">{t("workouts.wger.compareHint")}</p>
          {result.no_routines && <p className="muted">{t("workouts.wger.noRoutines")}</p>}
          {result.skipped > 0 && <p className="muted">{t("workouts.wger.skipped", { n: result.skipped })}</p>}
          <div className="wo-actions">
            <Button variant="primary" onClick={onClose}>
              {t("workouts.close")}
            </Button>
          </div>
        </div>
      ) : (
        <form className="wo-form" onSubmit={(e) => void run(e)}>
          <p className="muted">{t("workouts.wger.intro")}</p>
          <Field label={t("workouts.wger.url")} hint={t("workouts.wger.urlHint")}>
            {(c) => <input {...c} type="url" required data-autofocus value={url} onChange={(e) => setUrl(e.target.value)} placeholder={t("workouts.wger.urlPlaceholder")} />}
          </Field>
          <Field label={t("workouts.wger.key")} hint={t("workouts.wger.keyHint")} error={error}>
            {(c) => <input {...c} type="password" required autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />}
          </Field>
          <div className="wo-actions">
            <Button onClick={onClose}>{t("workouts.cancel")}</Button>
            <Button type="submit" variant="primary" busy={busy}>
              {t("workouts.wger.go")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

function num(v: string): number | null {
  if (v.trim() === "") return null;
  const n = Number(v.replace(",", "."));
  return Number.isFinite(n) && n >= 0 ? n : null;
}

function setText(s: WSet, kind: Exercise["kind"] | undefined, unit: Profile["unit"]): string {
  if (kind === "time") return t("workouts.units.s", { v: s.seconds ?? 0 });
  if (kind === "distance") return t("workouts.units.m", { v: fmt.number(s.distance ?? 0) });
  if (s.weight) return `${s.reps ?? 0} × ${fmt.number(shown(s.weight, unit) ?? 0)}`;
  return `${s.reps ?? 0}`;
}

/** Een gewicht in kg (zoals bewaard) als tekst in de eenheid van het profiel. */
export function weightText(kg: number, unit: Profile["unit"]): string {
  return t(unit === "lb" ? "workouts.units.lb" : "workouts.units.kg", { v: fmt.number(Math.round((shown(kg, unit) ?? 0) * 10) / 10) });
}

interface Form {
  name: string;
  day: string;
  started: string;
  ended: string;
  notes: string;
  impression: number | null;
  sets: WSet[];
}

export function SessionEditor({
  id,
  exercises,
  byId,
  onExercisesChanged,
}: {
  id: string;
  exercises: readonly Exercise[];
  byId: Map<string, Exercise>;
  onExercisesChanged(): void;
}): JSX.Element {
  const [detail, setDetail] = useState<SessionDetail | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [state, setState] = useState<"saved" | "dirty" | "saving">("saved");
  const [picking, setPicking] = useState(false);
  const profile = useProfile();
  const [rest, setRest] = useState<{ until: number; total: number } | null>(null);
  const [plates, setPlates] = useState<{ weight: number | null } | null>(null);
  const [gym, setGym] = useState(false);
  const [focus, setFocus] = useState(0);
  const stopRest = useCallback(() => setRest(null), []);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latest = useRef<Form | null>(null);

  useEffect(() => {
    get<SessionDetail>(`/sessions/${id}`).then(
      (d) => {
        setDetail(d);
        setForm({
          name: d.name,
          day: d.day,
          started: toLocalInput(d.started_at),
          ended: d.ended_at ? toLocalInput(d.ended_at) : "",
          notes: d.notes,
          impression: d.impression,
          sets: d.sets,
        });
      },
      fail,
    );
  }, [id]);

  async function save(f: Form): Promise<SessionDetail | null> {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    setState("saving");
    try {
      const out = await send<SessionDetail>("PUT", `/sessions/${id}`, {
        name: f.name,
        day: f.day,
        started_at: fromLocalInput(f.started) ?? detail?.started_at,
        ended_at: fromLocalInput(f.ended),
        notes: f.notes,
        impression: f.impression,
        sets: flatten(f.sets),
      });
      setState(latest.current === f ? "saved" : "dirty");
      return out;
    } catch (e) {
      fail(e);
      setState("dirty");
      return null;
    }
  }

  // Bij weggaan wat nog niet opgeslagen is toch bewaren
  useEffect(
    () => () => {
      if (timer.current && latest.current) {
        clearTimeout(timer.current);
        void save(latest.current);
      }
    },
    // biome-ignore lint/correctness/useExhaustiveDependencies: alleen bij weggaan
    [],
  );

  function change(patch: Partial<Form> | ((cur: Form) => Partial<Form>)): void {
    setForm((cur) => {
      if (!cur) return cur;
      const next = { ...cur, ...(typeof patch === "function" ? patch(cur) : patch) };
      latest.current = next;
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => void save(next), SAVE_MS);
      return next;
    });
    setState("dirty");
  }

  function setSet(index: number, patch: Partial<WSet>): void {
    if (!form) return;
    change({ sets: form.sets.map((s, i) => (i === index ? { ...s, ...patch } : s)) });
  }

  function planOf(exerciseId: string) {
    return detail?.plan?.find((p) => p.exercise_id === exerciseId);
  }

  /** Een set afvinken: de rust start, en in de gym-modus gaat het naar de volgende oefening
   * (bij een superset om de beurt). */
  function markDone(index: number, done: boolean): void {
    if (!form) return;
    const set = form.sets[index];
    if (!set) return;
    const secs = planOf(set.exercise_id)?.rest_s ?? profile.rest_s;
    setSet(index, done ? { done, rest_s: secs } : { done });
    if (!done) return;
    if (secs > 0) setRest({ until: Date.now() + secs * 1000, total: secs });
    if (!gym) return;
    const after = form.sets.map((s, i) => (i === index ? { ...s, done } : s));
    const groups = groupSets(after);
    const at = groups.findIndex((g) => g.exercise_id === set.exercise_id);
    const open = (g: (typeof groups)[number]) => g.rows.some((r) => !r.set.done);
    const letter = planOf(set.exercise_id)?.superset;
    for (let k = 1; k <= groups.length; k++) {
      const g = groups[(at + k) % groups.length];
      if (g && letter && planOf(g.exercise_id)?.superset === letter && open(g)) {
        setFocus((at + k) % groups.length);
        return;
      }
    }
    const cur = groups[at];
    if (cur && open(cur)) return;
    const next = groups.findIndex((g, i) => i > at && open(g));
    const any = next >= 0 ? next : groups.findIndex(open);
    if (any >= 0) setFocus(any);
  }

  function addSet(exerciseId: string): void {
    if (!form) return;
    const mine = form.sets.filter((s) => s.exercise_id === exerciseId);
    const last = mine[mine.length - 1];
    const fresh: WSet = {
      exercise_id: exerciseId,
      reps: last?.reps ?? null,
      weight: last?.weight ?? null,
      seconds: last?.seconds ?? null,
      distance: last?.distance ?? null,
      rir: null,
      done: false,
      note: "",
    };
    const at = form.sets.lastIndexOf(last as WSet);
    const sets = [...form.sets];
    sets.splice(at < 0 ? sets.length : at + 1, 0, fresh);
    change({ sets });
  }

  async function addExercise(e: Exercise): Promise<void> {
    setPicking(false);
    if (!form) return;
    let prev = detail?.previous[e.id];
    if (!prev && detail) {
      // Wat je de vorige keer deed, ook voor een oefening die er nog niet in stond
      try {
        prev = await get<WSet[]>(`/exercises/${e.id}/last?before=${encodeURIComponent(detail.started_at)}`);
        const found = prev;
        setDetail((d) => (d ? { ...d, previous: { ...d.previous, [e.id]: found } } : d));
      } catch {
        prev = undefined;
      }
    }
    const base = prev?.length ? prev : [null, null, null];
    const sets = base.map(
      (p): WSet => ({
        exercise_id: e.id,
        reps: p?.reps ?? null,
        weight: p?.weight ?? null,
        seconds: p?.seconds ?? null,
        distance: p?.distance ?? null,
        rir: null,
        done: false,
        note: "",
      }),
    );
    change((cur) => ({ sets: [...cur.sets, ...sets] }));
  }

  async function finish(): Promise<void> {
    if (!form) return;
    const f = { ...form, ended: form.ended || toLocalInput(new Date().toISOString()) };
    latest.current = f;
    setForm(f);
    const out = await save(f);
    if (!out) return;
    for (const r of out.records ?? []) toast(recordText(r, byId, profile.unit));
    navigate("/sport/workouts");
  }

  async function remove(): Promise<void> {
    const ok = await confirm({ title: t("workouts.session.deleteTitle"), confirm: t("workouts.delete"), danger: true });
    if (!ok) return;
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    latest.current = null;
    try {
      await send("DELETE", `/sessions/${id}`);
      navigate("/sport/workouts/trainingen");
    } catch (e) {
      fail(e);
    }
  }

  if (!form || !detail) return <Spinner />;
  const groups = groupSets(form.sets);
  const shownGroups = gym ? groups.filter((_, i) => i === Math.min(focus, groups.length - 1)) : groups;
  const unitLabel = `${t("workouts.sets.weight")} (${profile.unit})`;
  return (
    <div className="wo-stack">
      <section className="wo-card wo-session-head">
        <div className="wo-grid">
          <Field label={t("workouts.session.name")}>
            {(c) => (
              <input {...c} value={form.name} placeholder={detail.routine_name ?? ""} onChange={(e) => change({ name: e.target.value })} />
            )}
          </Field>
          <Field label={t("workouts.session.start")}>
            {(c) => <input {...c} type="datetime-local" value={form.started} onChange={(e) => change({ started: e.target.value })} />}
          </Field>
          <Field label={t("workouts.session.end")}>
            {(c) => <input {...c} type="datetime-local" value={form.ended} onChange={(e) => change({ ended: e.target.value })} />}
          </Field>
          <Field label={t("workouts.session.impression")}>
            {(c) => (
              <select {...c} value={form.impression ?? ""} onChange={(e) => change({ impression: e.target.value ? Number(e.target.value) : null })}>
                <option value="">–</option>
                <option value="1">{t("workouts.impression.hard")}</option>
                <option value="2">{t("workouts.impression.normal")}</option>
                <option value="3">{t("workouts.impression.good")}</option>
              </select>
            )}
          </Field>
        </div>
        <p className="muted" role="status">
          {detail.routine_name && `${detail.routine_name}${form.day ? ` · ${form.day}` : ""} · `}
          {weightText(Math.round(volume(form.sets)), profile.unit)} ·{" "}
          {state === "saved" ? t("workouts.saved") : state === "saving" ? t("workouts.saving") : t("workouts.unsaved")}
        </p>
        <div className="wo-actions wo-actions-start">
          <Button variant={gym ? "primary" : undefined} aria-pressed={gym} onClick={() => setGym(!gym)}>
            {t("workouts.gym.mode")}
          </Button>
          <Button onClick={() => setPlates({ weight: null })}>{t("workouts.gym.plates")}</Button>
        </div>
      </section>

      {gym && groups.length > 1 && (
        <nav className="wo-gym-nav" aria-label={t("workouts.gym.mode")}>
          <Button disabled={focus <= 0} onClick={() => setFocus(Math.max(0, focus - 1))}>
            {t("workouts.gym.prev")}
          </Button>
          <span>{t("workouts.gym.of", { n: Math.min(focus, groups.length - 1) + 1, total: groups.length })}</span>
          <Button disabled={focus >= groups.length - 1} onClick={() => setFocus(Math.min(groups.length - 1, focus + 1))}>
            {t("workouts.gym.next")}
          </Button>
        </nav>
      )}

      {shownGroups.map((g) => {
        const ex = byId.get(g.exercise_id);
        const kind = ex?.kind ?? "weight";
        const prev = detail.previous[g.exercise_id];
        const plan = planOf(g.exercise_id);
        return (
          <section key={g.exercise_id} className={`wo-card wo-exercise${gym ? " wo-gym" : ""}`}>
            <h2>
              <Link to={`/sport/workouts/oefening/${g.exercise_id}`}>{exerciseName(ex)}</Link>
              {plan?.superset && <span className="wo-chip">{t("workouts.routine.supersetN", { s: plan.superset })}</span>}
            </h2>
            {plan && (
              <p className="muted">
                {t("workouts.session.planned", { sets: plan.sets, reps: plan.reps || "–" })}
                {plan.rir !== null && ` · ${t("workouts.session.plannedRir", { rir: fmt.number(plan.rir) })}`}
                {plan.note && ` · ${plan.note}`}
              </p>
            )}
            {prev?.length ? (
              <p className="muted wo-prev">{t("workouts.session.previous", { sets: prev.map((p) => setText(p, kind, profile.unit)).join(", ") })}</p>
            ) : null}
            <table className="wo-sets">
              <thead>
                <tr>
                  <th scope="col">{t("workouts.sets.set")}</th>
                  {kind === "weight" && <th scope="col">{unitLabel}</th>}
                  {(kind === "weight" || kind === "reps") && <th scope="col">{t("workouts.sets.reps")}</th>}
                  {kind === "time" && <th scope="col">{t("workouts.sets.seconds")}</th>}
                  {kind === "distance" && <th scope="col">{t("workouts.sets.distance")}</th>}
                  <th scope="col">{t("workouts.sets.rir")}</th>
                  <th scope="col">{t("workouts.sets.done")}</th>
                  <th scope="col">
                    <span className="sr-only">{t("workouts.delete")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {g.rows.map(({ set, index }, n) => (
                  <tr key={index} className={set.done ? "wo-done" : undefined}>
                    <td>{n + 1}</td>
                    {kind === "weight" && (
                      <td>
                        <WeightInput
                          label={t("workouts.sets.weightOf", { n: n + 1 })}
                          kg={set.weight}
                          unit={profile.unit}
                          onChange={(kg) => setSet(index, { weight: kg })}
                        />
                      </td>
                    )}
                    {(kind === "weight" || kind === "reps") && (
                      <td>
                        <input
                          inputMode="numeric"
                          aria-label={t("workouts.sets.repsOf", { n: n + 1 })}
                          value={set.reps ?? ""}
                          onChange={(e) => {
                            const v = num(e.target.value);
                            setSet(index, { reps: v === null ? null : Math.round(v) });
                          }}
                        />
                      </td>
                    )}
                    {kind === "time" && (
                      <td>
                        <input
                          inputMode="numeric"
                          aria-label={t("workouts.sets.secondsOf", { n: n + 1 })}
                          value={set.seconds ?? ""}
                          onChange={(e) => {
                            const v = num(e.target.value);
                            setSet(index, { seconds: v === null ? null : Math.round(v) });
                          }}
                        />
                      </td>
                    )}
                    {kind === "distance" && (
                      <td>
                        <input
                          inputMode="decimal"
                          aria-label={t("workouts.sets.distanceOf", { n: n + 1 })}
                          value={set.distance ?? ""}
                          onChange={(e) => setSet(index, { distance: num(e.target.value) })}
                        />
                      </td>
                    )}
                    <td>
                      <input
                        inputMode="decimal"
                        className="wo-narrow"
                        aria-label={t("workouts.sets.rirOf", { n: n + 1 })}
                        value={set.rir ?? ""}
                        onChange={(e) => setSet(index, { rir: num(e.target.value) })}
                      />
                    </td>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={t("workouts.sets.doneOf", { n: n + 1 })}
                        checked={set.done}
                        onChange={(e) => markDone(index, e.target.checked)}
                      />
                    </td>
                    <td className="wo-row-buttons">
                      {kind === "weight" && (
                        <IconButton
                          icon="toolbox"
                          label={t("workouts.gym.platesOf", { n: n + 1 })}
                          onClick={() => setPlates({ weight: shown(set.weight, profile.unit) })}
                        />
                      )}
                      <IconButton
                        icon="trash"
                        label={t("workouts.sets.remove", { n: n + 1 })}
                        onClick={() => change({ sets: form.sets.filter((_, i) => i !== index) })}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Button variant="link" onClick={() => addSet(g.exercise_id)}>
              {t("workouts.sets.add")}
            </Button>
          </section>
        );
      })}
      {groups.length === 0 && <p className="muted">{t("workouts.session.noSets")}</p>}

      <div className="wo-actions wo-actions-start">
        <Button onClick={() => setPicking(true)}>{t("workouts.session.addExercise")}</Button>
      </div>
      <section className="wo-card">
        <Field label={t("workouts.session.notes")}>
          {(c) => <textarea {...c} rows={3} value={form.notes} onChange={(e) => change({ notes: e.target.value })} />}
        </Field>
      </section>
      <div className="wo-actions">
        <Button variant="danger" onClick={() => void remove()}>
          {t("workouts.delete")}
        </Button>
        <Button busy={state === "saving"} onClick={() => void save(form)}>
          {t("workouts.save")}
        </Button>
        <Button variant="primary" onClick={() => void finish()}>
          {t("workouts.session.finish")}
        </Button>
      </div>
      {rest && <RestTimer until={rest.until} total={rest.total} sound={profile.sound} onChange={(until) => setRest({ ...rest, until })} onDone={stopRest} />}
      {plates && <PlateDialog weight={plates.weight} profile={profile} onClose={() => setPlates(null)} />}
      {picking && (
        <ExercisePicker
          exercises={exercises}
          onPick={(e) => void addExercise(e)}
          onCreated={onExercisesChanged}
          onClose={() => setPicking(false)}
        />
      )}
    </div>
  );
}

/** Een gewicht typen in de eenheid van het profiel; bewaard in kg. Wat je typt blijft staan
 * (ook "82," of een lb-waarde die in kg niet rond is). */
function WeightInput({ label, kg, unit, onChange }: { label: string; kg: number | null; unit: Profile["unit"]; onChange(kg: number | null): void }): JSX.Element {
  const [text, setText] = useState(() => (kg === null ? "" : String(shown(kg, unit))));
  const last = useRef(kg);
  useEffect(() => {
    if (kg !== last.current) {
      last.current = kg;
      setText(kg === null ? "" : String(shown(kg, unit)));
    }
  }, [kg, unit]);
  return (
    <input
      inputMode="decimal"
      aria-label={label}
      value={text}
      onChange={(e) => {
        setText(e.target.value);
        const v = stored(num(e.target.value), unit);
        last.current = v;
        onChange(v);
      }}
    />
  );
}

function recordText(r: NewRecord, byId: Map<string, Exercise>, unit: Profile["unit"]): string {
  const name = exerciseName(byId.get(r.exercise_id));
  const v = r.kind === "max_reps" ? fmt.number(r.value) : weightText(r.value, unit);
  return t(`workouts.records.new.${r.kind}`, { name, v });
}
