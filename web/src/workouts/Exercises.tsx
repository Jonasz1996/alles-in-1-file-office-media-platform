// Oefeningen: de lijst (standaard en eigen, zoeken per categorie), een eigen oefening maken of
// wijzigen, en de voortgang van één oefening (grafiek, records, geschiedenis).

import { type FormEvent, type JSX, useEffect, useMemo, useState } from "react";
import { errorText, fmt, fold, t } from "../i18n";
import { Link } from "../links";
import { navigate } from "../router";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import {
  CATEGORIES,
  type Category,
  EQUIPMENT,
  type Equipment,
  type Exercise,
  exerciseName,
  fail,
  get,
  KINDS,
  type Kind,
  type Muscle,
  MUSCLES,
  type Progress,
  send,
} from "./api";
import { LineChart } from "./charts";

export function ExercisesView({ exercises, onChanged }: { exercises: readonly Exercise[]; onChanged(): void }): JSX.Element {
  const [q, setQ] = useState("");
  const [cat, setCat] = useState<Category | "">("");
  const [muscle, setMuscle] = useState<Muscle | "">("");
  const [editing, setEditing] = useState<Exercise | "new" | null>(null);
  const shown = useMemo(() => {
    const f = fold(q.trim());
    return exercises.filter(
      (e) =>
        (!cat || e.category === cat) &&
        (!muscle || e.muscles.includes(muscle) || e.muscles2.includes(muscle)) &&
        (!f || fold(`${e.name} ${e.name_en} ${e.aliases}`).includes(f)),
    );
  }, [exercises, q, cat, muscle]);

  return (
    <div className="wo-stack">
      <div className="wo-picker-filters">
        <input type="search" placeholder={t("workouts.picker.search")} aria-label={t("workouts.picker.search")} value={q} onChange={(e) => setQ(e.target.value)} />
        <select aria-label={t("workouts.exercise.category")} value={cat} onChange={(e) => setCat(e.target.value as Category | "")}>
          <option value="">{t("workouts.categories.all")}</option>
          {CATEGORIES.map((c) => (
            <option key={c} value={c}>
              {t(`workouts.categories.${c}`)}
            </option>
          ))}
        </select>
        <select aria-label={t("workouts.muscles.label")} value={muscle} onChange={(e) => setMuscle(e.target.value as Muscle | "")}>
          <option value="">{t("workouts.muscles.all")}</option>
          {MUSCLES.map((m) => (
            <option key={m} value={m}>
              {t(`workouts.muscles.${m}`)}
            </option>
          ))}
        </select>
        <Button variant="primary" onClick={() => setEditing("new")}>
          {t("workouts.exercise.new")}
        </Button>
      </div>
      {CATEGORIES.filter((c) => shown.some((e) => e.category === c)).map((c) => (
        <section key={c} className="wo-card">
          <h2>{t(`workouts.categories.${c}`)}</h2>
          <ul className="wo-list">
            {shown
              .filter((e) => e.category === c)
              .map((e) => (
                <li key={e.id} className="wo-row wo-row-inline">
                  <Link to={`/sport/workouts/oefening/${e.id}`} className="wo-row-title">
                    {exerciseName(e)}
                  </Link>
                  <span className="muted">
                    {[
                      e.muscles.map((m) => t(`workouts.muscles.${m}`)).join(", "),
                      e.equipment && t(`workouts.equipment.${e.equipment}`),
                      t(`workouts.kinds.${e.kind}`),
                      e.own && t("workouts.exercise.own"),
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                  {e.own && (
                    <Button variant="link" onClick={() => setEditing(e)}>
                      {t("workouts.edit")}
                    </Button>
                  )}
                </li>
              ))}
          </ul>
        </section>
      ))}
      {shown.length === 0 && <p className="muted">{t("workouts.picker.none")}</p>}
      {editing && (
        <ExerciseDialog
          exercise={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            onChanged();
          }}
        />
      )}
    </div>
  );
}

function ExerciseDialog({ exercise, onClose, onSaved }: { exercise: Exercise | null; onClose(): void; onSaved(): void }): JSX.Element {
  const [name, setName] = useState(exercise?.name ?? "");
  const [category, setCategory] = useState<Category>(exercise?.category ?? "overig");
  const [equipment, setEquipment] = useState<Equipment>(exercise?.equipment ?? "");
  const [kind, setKind] = useState<Kind>(exercise?.kind ?? "weight");
  const [notes, setNotes] = useState(exercise?.notes ?? "");
  const [aliases, setAliases] = useState(exercise?.aliases ?? "");
  const [role, setRole] = useState<Record<string, "" | "1" | "2">>(() => {
    const out: Record<string, "" | "1" | "2"> = {};
    for (const m of exercise?.muscles ?? []) out[m] = "1";
    for (const m of exercise?.muscles2 ?? []) out[m] = "2";
    return out;
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent): Promise<void> {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body = {
      name: name.trim(),
      category,
      equipment,
      kind,
      notes,
      aliases: aliases.trim(),
      muscles: MUSCLES.filter((m) => role[m] === "1"),
      muscles2: MUSCLES.filter((m) => role[m] === "2"),
    };
    try {
      if (exercise) await send("PATCH", `/exercises/${exercise.id}`, body);
      else await send("POST", "/exercises", body);
      onSaved();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  async function remove(): Promise<void> {
    if (!exercise) return;
    if (!(await confirm({ title: t("workouts.exercise.deleteTitle"), confirm: t("workouts.delete"), danger: true }))) return;
    try {
      await send("DELETE", `/exercises/${exercise.id}`);
      onSaved();
    } catch (err) {
      setError(errorText(err));
    }
  }

  return (
    <Dialog title={exercise ? t("workouts.exercise.edit") : t("workouts.exercise.new")} onClose={onClose} size="s">
      <form className="wo-form" onSubmit={(e) => void submit(e)}>
        <Field label={t("workouts.exercise.name")} error={error}>
          {(c) => <input {...c} required data-autofocus maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label={t("workouts.exercise.category")}>
          {(c) => (
            <select {...c} value={category} onChange={(e) => setCategory(e.target.value as Category)}>
              {CATEGORIES.map((x) => (
                <option key={x} value={x}>
                  {t(`workouts.categories.${x}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("workouts.exercise.equipment")}>
          {(c) => (
            <select {...c} value={equipment} onChange={(e) => setEquipment(e.target.value as Equipment)}>
              {EQUIPMENT.map((x) => (
                <option key={x} value={x}>
                  {x ? t(`workouts.equipment.${x}`) : "–"}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("workouts.exercise.kind")}>
          {(c) => (
            <select {...c} value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
              {KINDS.map((x) => (
                <option key={x} value={x}>
                  {t(`workouts.kinds.${x}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("workouts.exercise.aliases")} hint={t("workouts.exercise.aliasesHint")}>
          {(c) => <input {...c} maxLength={300} value={aliases} onChange={(e) => setAliases(e.target.value)} />}
        </Field>
        <fieldset className="wo-muscle-pick">
          <legend>{t("workouts.muscles.label")}</legend>
          {MUSCLES.map((m) => (
            <label key={m}>
              <span>{t(`workouts.muscles.${m}`)}</span>
              <select value={role[m] ?? ""} onChange={(e) => setRole({ ...role, [m]: e.target.value as "" | "1" | "2" })}>
                <option value="">–</option>
                <option value="1">{t("workouts.muscles.primary")}</option>
                <option value="2">{t("workouts.muscles.secondary")}</option>
              </select>
            </label>
          ))}
        </fieldset>
        <Field label={t("workouts.exercise.notes")}>{(c) => <textarea {...c} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />}</Field>
        <div className="wo-actions">
          {exercise && (
            <Button variant="danger" onClick={() => void remove()}>
              {t("workouts.delete")}
            </Button>
          )}
          <Button onClick={onClose}>{t("workouts.cancel")}</Button>
          <Button type="submit" variant="primary" busy={busy}>
            {t("workouts.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function ProgressView({ id }: { id: string }): JSX.Element {
  const [p, setP] = useState<Progress | null>(null);
  useEffect(() => {
    get<Progress>(`/exercises/${id}/progress`).then(setP, (e) => {
      fail(e);
      navigate("/sport/workouts/oefeningen", { replace: true });
    });
  }, [id]);
  if (!p) return <Spinner />;
  const kind = p.exercise.kind;
  const kg = (v: number) => t("workouts.units.kg", { v: fmt.number(v) });
  const metric = (x: Progress["points"][number]): number | null =>
    kind === "weight" ? (x.best_e1rm ?? x.best_weight) : kind === "reps" ? x.max_reps : kind === "time" ? x.seconds : x.distance;
  const show = (v: number) =>
    kind === "weight"
      ? kg(v)
      : kind === "time"
        ? t("workouts.units.s", { v })
        : kind === "distance"
          ? t("workouts.units.m", { v: fmt.number(v) })
          : String(v);
  const points = p.points
    .map((x) => ({ x: new Date(x.at).getTime(), y: metric(x), label: fmt.date(x.at), session: x }))
    .filter((x): x is typeof x & { y: number } => x.y !== null)
    .map((x) => ({ x: x.x, y: x.y, label: x.label, text: show(x.y) }));
  const rec = p.records;
  return (
    <div className="wo-stack">
      <h2 className="wo-title">{exerciseName(p.exercise)}</h2>
      {p.exercise.notes && <p className="muted">{p.exercise.notes}</p>}
      {p.points.length === 0 ? (
        <p className="muted">{t("workouts.progress.empty")}</p>
      ) : (
        <>
          <dl className="wo-stats">
            {rec.best_weight && (
              <div>
                <dt>{t("workouts.progress.bestWeight")}</dt>
                <dd>{kg(rec.best_weight.value)}</dd>
              </div>
            )}
            {rec.best_e1rm && (
              <div>
                <dt>{t("workouts.progress.e1rm")}</dt>
                <dd>{kg(rec.best_e1rm.value)}</dd>
              </div>
            )}
            {rec.volume && (
              <div>
                <dt>{t("workouts.progress.volume")}</dt>
                <dd>{kg(rec.volume.value)}</dd>
              </div>
            )}
            {rec.max_reps && (
              <div>
                <dt>{t("workouts.progress.maxReps")}</dt>
                <dd>{rec.max_reps.value}</dd>
              </div>
            )}
          </dl>
          <LineChart title={t(kind === "weight" ? "workouts.progress.chartWeight" : "workouts.progress.chart")} points={points} />
          <section className="wo-card">
            <h2>{t("workouts.progress.history")}</h2>
            <table className="wo-sets">
              <thead>
                <tr>
                  <th scope="col">{t("workouts.progress.date")}</th>
                  <th scope="col">{t("workouts.progress.sets")}</th>
                  {kind === "weight" && <th scope="col">{t("workouts.progress.bestWeight")}</th>}
                  {kind === "weight" && <th scope="col">{t("workouts.progress.e1rm")}</th>}
                  {kind === "weight" && <th scope="col">{t("workouts.progress.volume")}</th>}
                  {kind !== "weight" && <th scope="col">{t("workouts.progress.result")}</th>}
                </tr>
              </thead>
              <tbody>
                {[...p.points].reverse().map((x) => (
                  <tr key={x.session_id}>
                    <td>
                      <Link to={`/sport/workouts/training/${x.session_id}`}>{fmt.date(x.at)}</Link>
                    </td>
                    <td>{x.sets}</td>
                    {kind === "weight" && <td>{x.best_weight ? kg(x.best_weight) : "–"}</td>}
                    {kind === "weight" && <td>{x.best_e1rm ? kg(x.best_e1rm) : "–"}</td>}
                    {kind === "weight" && <td>{kg(x.volume)}</td>}
                    {kind !== "weight" && <td>{metric(x) !== null ? show(metric(x) as number) : "–"}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}
    </div>
  );
}
