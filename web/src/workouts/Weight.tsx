// Lichaamsgewicht: een gewicht per dag, een lijn door de tijd en importeren uit een csv (ook de
// export van wger: Gewicht → Exporteren).

import { type FormEvent, type JSX, useCallback, useEffect, useRef, useState } from "react";
import { fmt, t } from "../i18n";
import { Button, IconButton } from "../ui/Button";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { fail, get, send, type Weight } from "./api";
import { LineChart } from "./charts";
import { shown, stored, useProfile } from "./meer";
import { weightText } from "./Session";

function today(): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function WeightView(): JSX.Element {
  const [rows, setRows] = useState<Weight[] | null>(null);
  const [day, setDay] = useState(today());
  const [weight, setWeight] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const profile = useProfile();
  const load = useCallback(() => {
    get<Weight[]>("/weight").then(setRows, fail);
  }, []);
  useEffect(load, [load]);

  async function add(e: FormEvent): Promise<void> {
    e.preventDefault();
    const w = stored(Number(weight.replace(",", ".")), profile.unit) ?? Number.NaN;
    if (!Number.isFinite(w) || w <= 0) return;
    setBusy(true);
    try {
      await send("PUT", "/weight", { day, weight: w, note });
      setWeight("");
      setNote("");
      load();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function importCsv(f: File): Promise<void> {
    try {
      const r = await send<{ added: number; updated: number; skipped: number }>("POST", "/weight/import", { text: await f.text() });
      toast(t("workouts.weight.imported", { added: r.added, updated: r.updated, skipped: r.skipped }));
      load();
    } catch (err) {
      fail(err);
    }
  }

  if (!rows) return <Spinner />;
  const kg = (v: number) => weightText(v, profile.unit);
  const first = rows[0];
  const last = rows[rows.length - 1];
  return (
    <div className="wo-stack">
      <form className="wo-card wo-grid" onSubmit={(e) => void add(e)}>
        <Field label={t("workouts.weight.day")}>{(c) => <input {...c} type="date" required value={day} onChange={(e) => setDay(e.target.value)} />}</Field>
        <Field label={`${t("workouts.weight.weight")} (${profile.unit})`}>
          {(c) => <input {...c} inputMode="decimal" required data-autofocus value={weight} onChange={(e) => setWeight(e.target.value)} />}
        </Field>
        <Field label={t("workouts.weight.note")}>{(c) => <input {...c} maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
        <div className="wo-actions wo-actions-start">
          <Button type="submit" variant="primary" busy={busy}>
            {t("workouts.weight.add")}
          </Button>
          <Button icon="upload" onClick={() => file.current?.click()}>
            {t("workouts.weight.import")}
          </Button>
        </div>
        <input
          ref={file}
          type="file"
          accept=".csv,text/csv,text/plain"
          hidden
          onChange={(e) => {
            const f = e.currentTarget.files?.[0];
            e.currentTarget.value = "";
            if (f) void importCsv(f);
          }}
        />
      </form>
      {rows.length === 0 ? (
        <p className="muted">{t("workouts.weight.empty")}</p>
      ) : (
        <>
          {first && last && first !== last && (
            <p className="muted">
              {t("workouts.weight.change", {
                v: `${last.weight - first.weight >= 0 ? "+" : ""}${fmt.number(shown(Math.round((last.weight - first.weight) * 10) / 10, profile.unit) ?? 0)}`,
                unit: profile.unit,
                since: fmt.date(`${first.day}T12:00:00`),
              })}
            </p>
          )}
          <LineChart
            title={t("workouts.weight.chart")}
            points={rows.map((w) => ({ x: new Date(`${w.day}T12:00:00`).getTime(), y: shown(w.weight, profile.unit) ?? 0, label: fmt.date(`${w.day}T12:00:00`), text: kg(w.weight) }))}
          />
          <section className="wo-card">
            <ul className="wo-list">
              {[...rows].reverse().map((w) => (
                <li key={w.day} className="wo-row wo-row-inline">
                  <span className="wo-row-title">{kg(w.weight)}</span>
                  <span className="muted">
                    {fmt.date(`${w.day}T12:00:00`)}
                    {w.note && ` · ${w.note}`}
                  </span>
                  <IconButton
                    icon="trash"
                    label={t("workouts.weight.remove", { day: fmt.date(`${w.day}T12:00:00`) })}
                    onClick={() => {
                      send("DELETE", `/weight/${w.day}`).then(load, fail);
                    }}
                  />
                </li>
              ))}
            </ul>
          </section>
        </>
      )}
    </div>
  );
}
