// Een oefening kiezen (zoeken, per categorie), of meteen een eigen oefening maken.

import { type FormEvent, type JSX, useMemo, useState } from "react";
import { fold, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { CATEGORIES, type Category, type Exercise, exerciseName, fail, KINDS, type Kind, send } from "./api";

export function ExercisePicker({
  exercises,
  onPick,
  onCreated,
  onClose,
}: {
  exercises: readonly Exercise[];
  onPick(e: Exercise): void;
  onCreated(e: Exercise): void;
  onClose(): void;
}): JSX.Element {
  const [q, setQ] = useState("");
  const [cat, setCat] = useState<Category | "">("");
  const [creating, setCreating] = useState(false);
  const [kind, setKind] = useState<Kind>("weight");
  const [busy, setBusy] = useState(false);
  const shown = useMemo(() => {
    const f = fold(q.trim());
    return exercises
      .filter((e) => (!cat || e.category === cat) && (!f || fold(`${e.name} ${e.name_en} ${e.aliases ?? ""}`).includes(f)))
      .slice(0, 200);
  }, [exercises, q, cat]);

  async function create(ev: FormEvent): Promise<void> {
    ev.preventDefault();
    if (!q.trim()) return;
    setBusy(true);
    try {
      const e = await send<Exercise>("POST", "/exercises", { name: q.trim(), category: cat || "overig", kind });
      onCreated(e);
      onPick(e);
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("workouts.picker.title")} onClose={onClose} size="m">
      <div className="wo-picker-filters">
        <input
          type="search"
          data-autofocus
          placeholder={t("workouts.picker.search")}
          aria-label={t("workouts.picker.search")}
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <select aria-label={t("workouts.exercise.category")} value={cat} onChange={(e) => setCat(e.target.value as Category | "")}>
          <option value="">{t("workouts.categories.all")}</option>
          {CATEGORIES.map((c) => (
            <option key={c} value={c}>
              {t(`workouts.categories.${c}`)}
            </option>
          ))}
        </select>
      </div>
      <ul className="wo-picker-list">
        {shown.map((e) => (
          <li key={e.id}>
            <button type="button" className="wo-picker-item" onClick={() => onPick(e)}>
              <span>{exerciseName(e)}</span>
              <span className="muted">{t(`workouts.categories.${e.category}`)}</span>
            </button>
          </li>
        ))}
      </ul>
      {shown.length === 0 && <p className="muted">{t("workouts.picker.none")}</p>}
      {creating ? (
        <form className="wo-picker-new" onSubmit={(e) => void create(e)}>
          <p className="muted">{t("workouts.picker.newHint", { name: q.trim() || "…" })}</p>
          <select aria-label={t("workouts.exercise.kind")} value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
            {KINDS.map((k) => (
              <option key={k} value={k}>
                {t(`workouts.kinds.${k}`)}
              </option>
            ))}
          </select>
          <Button type="submit" variant="primary" busy={busy} disabled={!q.trim()}>
            {t("workouts.picker.create")}
          </Button>
        </form>
      ) : (
        <Button variant="link" onClick={() => setCreating(true)}>
          {t("workouts.picker.new")}
        </Button>
      )}
    </Dialog>
  );
}
