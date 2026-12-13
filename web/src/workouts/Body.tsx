// Lichaam: gewicht (met BMI en energieverbruik), lichaamsmaten per soort (taille, borst, vetpercentage,
// ...) en voortgangsfoto's (in Bestanden, Sport/Voortgangsfoto's) met naast elkaar vergelijken.

import { type FormEvent, type JSX, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { fmt, t } from "../i18n";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm, prompt } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { fail, get, send, W, type Weight } from "./api";
import { LineChart } from "./charts";
import { bmi, bmr, type MeasureCat, type Photo, todayIso, useProfile } from "./meer";
import { WeightView } from "./Weight";

const PARTS = ["gewicht", "maten", "fotos"] as const;
type Part = (typeof PARTS)[number];

export function BodyView({ part }: { part: string | undefined }): JSX.Element {
  const cur: Part = (PARTS as readonly string[]).includes(part ?? "") ? (part as Part) : "gewicht";
  return (
    <div className="wo-stack">
      <Tabs
        label={t("workouts.tabs.body")}
        current={cur}
        tabs={PARTS.map((p) => ({ id: p, label: t(`workouts.body.${p}`), href: `/sport/workouts/lichaam/${p}` }))}
      />
      {cur === "gewicht" && (
        <>
          <EnergyCard />
          <WeightView />
        </>
      )}
      {cur === "maten" && <MeasuresView />}
      {cur === "fotos" && <PhotosView />}
    </div>
  );
}

function EnergyCard(): JSX.Element | null {
  const profile = useProfile();
  const [last, setLast] = useState<number | null>(null);
  useEffect(() => {
    get<Weight[]>("/weight").then((r) => setLast(r[r.length - 1]?.weight ?? null), () => setLast(null));
  }, []);
  if (!last || !profile.height_cm) return <p className="muted">{t("workouts.body.needProfile")}</p>;
  const b = bmi(last, profile.height_cm);
  const age = profile.birth_year ? new Date().getFullYear() - profile.birth_year : null;
  const base = age ? bmr(last, profile.height_cm, age, profile.sex) : null;
  const band = b < 18.5 ? "under" : b < 25 ? "normal" : b < 30 ? "over" : "obese";
  return (
    <dl className="wo-stats">
      <div>
        <dt>{t("workouts.body.bmi")}</dt>
        <dd>
          {fmt.number(b)} <span className="muted">{t(`workouts.body.band.${band}`)}</span>
        </dd>
      </div>
      {base && (
        <>
          <div>
            <dt>{t("workouts.body.bmr")}</dt>
            <dd>{t("workouts.body.kcal", { n: fmt.number(base) })}</dd>
          </div>
          <div>
            <dt>{t("workouts.body.tdee")}</dt>
            <dd>{t("workouts.body.kcal", { n: fmt.number(Math.round(base * profile.activity)) })}</dd>
          </div>
        </>
      )}
    </dl>
  );
}

function MeasuresView(): JSX.Element {
  const [cats, setCats] = useState<MeasureCat[] | null>(null);
  const [cat, setCat] = useState("");
  const [day, setDay] = useState(todayIso());
  const [value, setValue] = useState("");
  const load = useCallback(() => {
    get<MeasureCat[]>("/measures").then((r) => {
      setCats(r);
      setCat((c) => (c && r.some((x) => x.id === c) ? c : (r[0]?.id ?? "")));
    }, fail);
  }, []);
  useEffect(load, [load]);

  async function newCat(): Promise<void> {
    const name = await prompt({ title: t("workouts.measures.new"), label: t("workouts.measures.name"), confirm: t("workouts.save") });
    if (!name?.trim()) return;
    const unit = (await prompt({ title: t("workouts.measures.new"), label: t("workouts.measures.unit"), initial: "cm", confirm: t("workouts.save") })) ?? "";
    try {
      const c = await send<MeasureCat>("POST", "/measures", { name: name.trim(), unit: unit.trim() });
      setCat(c.id);
      load();
    } catch (e) {
      fail(e);
    }
  }

  async function add(e: FormEvent): Promise<void> {
    e.preventDefault();
    const v = Number(value.replace(",", "."));
    if (!cat || !Number.isFinite(v)) return;
    try {
      await send("PUT", `/measures/${cat}/values`, { day, value: v, note: "" });
      setValue("");
      load();
    } catch (err) {
      fail(err);
    }
  }

  async function removeCat(c: MeasureCat): Promise<void> {
    if (!(await confirm({ title: t("workouts.measures.deleteTitle", { name: c.name }), confirm: t("workouts.delete"), danger: true }))) return;
    send("DELETE", `/measures/${c.id}`).then(load, fail);
  }

  if (!cats) return <Spinner />;
  const current = cats.find((c) => c.id === cat);
  return (
    <div className="wo-stack">
      {cats.length === 0 ? (
        <p className="muted">{t("workouts.measures.empty")}</p>
      ) : (
        <form className="wo-card wo-grid" onSubmit={(e) => void add(e)}>
          <Field label={t("workouts.measures.kind")}>
            {(c) => (
              <select {...c} value={cat} onChange={(e) => setCat(e.target.value)}>
                {cats.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.unit ? `${x.name} (${x.unit})` : x.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label={t("workouts.weight.day")}>{(c) => <input {...c} type="date" required value={day} onChange={(e) => setDay(e.target.value)} />}</Field>
          <Field label={t("workouts.measures.value")}>{(c) => <input {...c} inputMode="decimal" required value={value} onChange={(e) => setValue(e.target.value)} />}</Field>
          <div className="wo-actions wo-actions-start">
            <Button type="submit" variant="primary">
              {t("workouts.weight.add")}
            </Button>
          </div>
        </form>
      )}
      <div className="wo-actions wo-actions-start">
        <Button onClick={() => void newCat()}>{t("workouts.measures.new")}</Button>
      </div>
      {current && current.values.length > 0 && (
        <LineChart
          title={current.name}
          points={current.values.map((v) => ({
            x: new Date(`${v.day}T12:00:00`).getTime(),
            y: v.value,
            label: fmt.date(`${v.day}T12:00:00`),
            text: `${fmt.number(v.value)} ${current.unit}`,
          }))}
        />
      )}
      {cats.map((c) => (
        <section key={c.id} className="wo-card">
          <div className="wo-day-head">
            <h2>{c.unit ? `${c.name} (${c.unit})` : c.name}</h2>
            <Button variant="link" onClick={() => void removeCat(c)}>
              {t("workouts.delete")}
            </Button>
          </div>
          {c.values.length === 0 ? (
            <p className="muted">–</p>
          ) : (
            <ul className="wo-list">
              {[...c.values].reverse().map((v) => (
                <li key={v.day} className="wo-row wo-row-inline">
                  <span className="wo-row-title">
                    {fmt.number(v.value)} {c.unit}
                  </span>
                  <span className="muted">{fmt.date(`${v.day}T12:00:00`)}</span>
                  <IconButton
                    icon="trash"
                    label={t("workouts.weight.remove", { day: fmt.date(`${v.day}T12:00:00`) })}
                    onClick={() => {
                      send("DELETE", `/measures/${c.id}/values/${v.day}`).then(load, fail);
                    }}
                  />
                </li>
              ))}
            </ul>
          )}
        </section>
      ))}
    </div>
  );
}

function PhotosView(): JSX.Element {
  const [photos, setPhotos] = useState<Photo[] | null>(null);
  const [day, setDay] = useState(todayIso());
  const [busy, setBusy] = useState(false);
  const [pick, setPick] = useState<string[]>([]);
  const [compare, setCompare] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const load = useCallback(() => {
    get<Photo[]>("/photos").then(setPhotos, fail);
  }, []);
  useEffect(load, [load]);

  async function upload(files: FileList): Promise<void> {
    setBusy(true);
    try {
      for (const f of Array.from(files)) {
        const form = new FormData();
        form.append("file", f);
        form.append("day", day);
        await api.rawRequest(`${W}/photos`, { method: "POST", body: form });
      }
      load();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }

  if (!photos) return <Spinner />;
  const chosen = photos.filter((p) => pick.includes(p.id)).sort((a, b) => a.day.localeCompare(b.day));
  return (
    <div className="wo-stack">
      <div className="wo-card wo-grid">
        <Field label={t("workouts.weight.day")}>{(c) => <input {...c} type="date" value={day} onChange={(e) => setDay(e.target.value)} />}</Field>
        <div className="wo-actions wo-actions-start">
          <Button icon="upload" variant="primary" busy={busy} onClick={() => file.current?.click()}>
            {t("workouts.photos.add")}
          </Button>
          <Button disabled={pick.length !== 2} onClick={() => setCompare(true)}>
            {t("workouts.photos.compare")}
          </Button>
        </div>
        <input
          ref={file}
          type="file"
          accept="image/*"
          multiple
          hidden
          onChange={(e) => {
            const f = e.currentTarget.files;
            if (f?.length) void upload(f);
            e.currentTarget.value = "";
          }}
        />
      </div>
      <p className="muted">{t("workouts.photos.hint")}</p>
      {photos.length === 0 ? (
        <p className="muted">{t("workouts.photos.empty")}</p>
      ) : (
        <ul className="wo-photos">
          {photos.map((p) => (
            <li key={p.id} className={pick.includes(p.id) ? "wo-picked" : undefined}>
              <label>
                <input
                  type="checkbox"
                  checked={pick.includes(p.id)}
                  onChange={(e) => setPick(e.target.checked ? [...pick, p.id].slice(-2) : pick.filter((x) => x !== p.id))}
                />
                <span className="sr-only">{t("workouts.photos.pick", { day: fmt.date(`${p.day}T12:00:00`) })}</span>
                {p.thumb ? <img src={p.thumb} alt="" loading="lazy" /> : <span className="wo-photo-wait">{t("workouts.photos.processing")}</span>}
              </label>
              <span className="muted">
                {fmt.date(`${p.day}T12:00:00`)}
                {p.note && ` · ${p.note}`}
              </span>
              <IconButton
                icon="trash"
                label={t("workouts.photos.remove", { day: fmt.date(`${p.day}T12:00:00`) })}
                onClick={async () => {
                  if (await confirm({ title: t("workouts.photos.removeTitle"), message: t("workouts.photos.removeBody"), confirm: t("workouts.delete"), danger: true }))
                    send("DELETE", `/photos/${p.id}`).then(load, fail);
                }}
              />
            </li>
          ))}
        </ul>
      )}
      {compare && chosen.length === 2 && (
        <Dialog title={t("workouts.photos.compare")} onClose={() => setCompare(false)} size="l">
          <div className="wo-compare-photos">
            {chosen.map((p) => (
              <figure key={p.id}>
                {p.large ? <img src={p.large} alt={t("workouts.photos.of", { day: fmt.date(`${p.day}T12:00:00`) })} /> : null}
                <figcaption>{fmt.date(`${p.day}T12:00:00`)}</figcaption>
              </figure>
            ))}
          </div>
        </Dialog>
      )}
    </div>
  );
}
