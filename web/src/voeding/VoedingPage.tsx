// /sport/voeding (plugin voeding, docs/voeding.md): het tabblad Voeding in Sport, het
// voedingsdeel van wger. /sport/voeding/:view?: dagboek (standaard), plannen, middelen,
// overzicht. Eén chunk.

import { type FormEvent, type JSX, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { errorText, fmt, fold, t } from "../i18n";
import { usePlugins } from "../plugins";
import type { RouteProps } from "../router";
import { SportTabs } from "../sport/SportTabs";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { BarChart } from "../workouts/charts";
import {
  amount,
  type Diary,
  type Entry,
  type Found,
  fail,
  GOALS,
  type Goals,
  get,
  isoDay,
  type Item,
  type Overview,
  type Plan,
  send,
  shiftDay,
  type Totals,
  type WgerResult,
} from "./api";
import "../workouts/workouts.css";
import "./voeding.css";

const TABS = ["", "plannen", "middelen", "overzicht"] as const;
const TAB_LABEL = { "": "diary", plannen: "plans", middelen: "items", overzicht: "overview" } as const;
const MEALS = ["breakfast", "lunch", "dinner", "snack"] as const;

export default function VoedingPage({ params }: RouteProps): JSX.Element {
  const plugins = usePlugins();
  const [wger, setWger] = useState(false);
  const [reload, setReload] = useState(0);
  const view = params.view ?? "";
  const tab = (TABS as readonly string[]).includes(view) ? (view as (typeof TABS)[number]) : "";
  if (plugins !== null && !plugins.has("voeding")) {
    return (
      <main className="wide wo-page">
        <PageTitle>{t("voeding.title")}</PageTitle>
        <EmptyState icon="warning" title={t("voeding.off")} />
      </main>
    );
  }
  let body: JSX.Element;
  if (tab === "plannen") body = <PlansView key={reload} />;
  else if (tab === "middelen") body = <ItemsView key={reload} />;
  else if (tab === "overzicht") body = <OverviewView key={reload} />;
  else body = <DiaryView key={reload} />;
  return (
    <main className="wide wo-page vo-page">
      <PageTitle actions={<Button onClick={() => setWger(true)}>{t("voeding.wger.button")}</Button>}>{t("voeding.title")}</PageTitle>
      <SportTabs current="nutrition" />
      <Tabs
        label={t("shell.nav.sportNutrition")}
        current={tab}
        tabs={TABS.map((x) => ({ id: x, label: t(`voeding.tabs.${TAB_LABEL[x]}`), href: x ? `/sport/voeding/${x}` : "/sport/voeding" }))}
      />
      {body}
      {wger && <WgerDialog onClose={() => setWger(false)} onDone={() => setReload((n) => n + 1)} />}
    </main>
  );
}

function n1(v: number): string {
  return fmt.number(Math.round(v * 10) / 10);
}

function Macros({ totals }: { totals: Totals }): JSX.Element {
  return (
    <span className="muted">
      {t("voeding.macros", { kcal: fmt.number(Math.round(totals.kcal)), p: n1(totals.protein), c: n1(totals.carbs), f: n1(totals.fat) })}
    </span>
  );
}

function GoalBars({ totals, goals }: { totals: Totals; goals: Goals | null }): JSX.Element {
  return (
    <ul className="vo-goals">
      {GOALS.map((k) => {
        const goal = goals?.[k] ?? null;
        const v = totals[k] ?? 0;
        const pct = goal ? Math.min(100, (v / goal) * 100) : 0;
        const over = goal !== null && v > goal * 1.05;
        return (
          <li key={k}>
            <span>{t(`voeding.n.${k}`)}</span>
            <span className={`wo-hbar${over ? " vo-over" : ""}`} aria-hidden="true">
              <span style={{ width: `${goal ? pct : 0}%` }} />
            </span>
            <span className="muted">
              {goal ? t("voeding.ofGoal", { v: n1(v), goal: n1(goal), unit: k === "kcal" ? "kcal" : "g" }) : `${n1(v)} ${k === "kcal" ? "kcal" : "g"}`}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function DiaryView(): JSX.Element {
  const [day, setDay] = useState(() => isoDay(new Date()));
  const [d, setD] = useState<Diary | null>(null);
  const [adding, setAdding] = useState<string | null>(null);
  const load = useCallback(() => {
    get<Diary>(`/dagboek?day=${day}`).then(setD, fail);
  }, [day]);
  useEffect(load, [load]);

  async function logMeal(mealId: string): Promise<void> {
    try {
      await send("POST", "/dagboek/maaltijd", { day, meal_id: mealId });
      load();
    } catch (e) {
      fail(e);
    }
  }

  const groups = useMemo(() => {
    const out = new Map<string, Entry[]>();
    for (const e of d?.entries ?? []) {
      const k = e.meal || "";
      out.set(k, [...(out.get(k) ?? []), e]);
    }
    return [...out.entries()];
  }, [d]);

  return (
    <div className="wo-stack">
      <div className="wo-day-head">
        <Button onClick={() => setDay(shiftDay(day, -1))}>{t("voeding.diary.prev")}</Button>
        <input type="date" aria-label={t("voeding.diary.day")} value={day} onChange={(e) => e.target.value && setDay(e.target.value)} />
        <Button onClick={() => setDay(shiftDay(day, 1))}>{t("voeding.diary.next")}</Button>
        <Button variant="primary" onClick={() => setAdding("")}>
          {t("voeding.diary.add")}
        </Button>
      </div>
      {!d ? (
        <Spinner />
      ) : (
        <>
          <section className="wo-card">
            <h2>{t("voeding.diary.totals")}</h2>
            <GoalBars totals={d.totals} goals={d.goals} />
            {!d.goals && <p className="muted">{t("voeding.diary.noGoals")}</p>}
          </section>
          {d.plan && !d.plan.only_log && d.plan.meals.length > 0 && (
            <section className="wo-card">
              <h2>{t("voeding.diary.planned", { plan: d.plan.name })}</h2>
              <ul className="wo-list">
                {d.plan.meals.map((m) => (
                  <li key={m.id} className="wo-row wo-row-inline">
                    <span className="wo-row-title">
                      {m.time && `${m.time} · `}
                      {m.name}
                    </span>
                    <Macros totals={m.totals} />
                    <Button onClick={() => void logMeal(m.id)}>{t("voeding.diary.ate")}</Button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {groups.length === 0 && <p className="muted">{t("voeding.diary.empty")}</p>}
          {groups.map(([meal, rows]) => (
            <section key={meal} className="wo-card">
              <div className="wo-day-head">
                <h2>{meal || t("voeding.diary.noMeal")}</h2>
                <Macros
                  totals={rows.reduce(
                    (acc, e) => {
                      for (const k of Object.keys(acc) as (keyof Totals)[]) acc[k] += e.totals[k] ?? 0;
                      return acc;
                    },
                    { kcal: 0, protein: 0, carbs: 0, sugar: 0, fat: 0, sat_fat: 0, fiber: 0, salt: 0 } as Totals,
                  )}
                />
                <Button variant="link" onClick={() => setAdding(meal)}>
                  {t("voeding.diary.addHere")}
                </Button>
              </div>
              <ul className="wo-list">
                {rows.map((e) => (
                  <EntryRow key={e.id} e={e} onChanged={load} />
                ))}
              </ul>
            </section>
          ))}
        </>
      )}
      {adding !== null && (
        <AddDialog
          day={day}
          meal={adding}
          meals={d?.plan?.meals.map((m) => m.name) ?? []}
          onClose={() => setAdding(null)}
          onDone={() => {
            setAdding(null);
            load();
          }}
        />
      )}
    </div>
  );
}

function EntryRow({ e, onChanged }: { e: Entry; onChanged(): void }): JSX.Element {
  const [grams, setGrams] = useState(String(e.grams));
  async function saveGrams(): Promise<void> {
    const g = Number(grams.replace(",", "."));
    if (!Number.isFinite(g) || g <= 0 || g === e.grams) return;
    send("PATCH", `/dagboek/${e.id}`, { grams: g }).then(onChanged, fail);
  }
  return (
    <li className="wo-row wo-row-inline">
      <span className="wo-row-title">
        {e.time && <span className="muted">{e.time} </span>}
        {e.item.name}
        {e.item.brand && <span className="muted"> · {e.item.brand}</span>}
      </span>
      <label className="vo-grams">
        <input inputMode="decimal" className="wo-narrow" value={grams} onChange={(x) => setGrams(x.target.value)} onBlur={() => void saveGrams()} />
        <span className="sr-only">{t("voeding.gramsOf", { name: e.item.name })}</span> {t("voeding.g")}
      </label>
      <Macros totals={e.totals} />
      <IconButton icon="trash" label={t("voeding.diary.remove", { name: e.item.name })} onClick={() => send("DELETE", `/dagboek/${e.id}`).then(onChanged, fail)} />
    </li>
  );
}

type Source = "mine" | "off" | "barcode" | "new";

/** Een voedingsmiddel kiezen: uit je lijst, Open Food Facts, met de streepjescode of nieuw. */
function ItemPicker({ onPick }: { onPick(item: Item): void }): JSX.Element {
  const [src, setSrc] = useState<Source>("mine");
  const [q, setQ] = useState("");
  const [mine, setMine] = useState<Item[] | null>(null);
  const [found, setFound] = useState<Found[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    get<Item[]>("/items?limit=1000").then(setMine, fail);
  }, []);
  const hits = useMemo(() => {
    const f = fold(q.trim());
    return (mine ?? []).filter((i) => !f || fold(`${i.name} ${i.brand} ${i.barcode}`).includes(f)).slice(0, 50);
  }, [mine, q]);

  async function searchOff(e: FormEvent): Promise<void> {
    e.preventDefault();
    if (q.trim().length < 2) return;
    setBusy(true);
    setError(null);
    try {
      setFound(await get<Found[]>(`/zoeken?q=${encodeURIComponent(q.trim())}`));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function keep(f: Found): Promise<void> {
    try {
      onPick(await send<Item>("POST", "/items", { ...f, favorite: false }));
    } catch (e) {
      fail(e);
    }
  }

  async function byCode(code: string): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      onPick(await get<Item>(`/barcode/${encodeURIComponent(code)}`));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="wo-stack">
      <Tabs
        label={t("voeding.pick.title")}
        current={src}
        onSelect={(x) => setSrc(x as Source)}
        tabs={(["mine", "off", "barcode", "new"] as const).map((x) => ({ id: x, label: t(`voeding.pick.${x}`) }))}
      />
      {(src === "mine" || src === "off") && (
        <form className="wo-picker-filters" onSubmit={(e) => void (src === "off" ? searchOff(e) : e.preventDefault())}>
          <input type="search" data-autofocus aria-label={t("voeding.pick.search")} placeholder={t("voeding.pick.search")} value={q} onChange={(e) => setQ(e.target.value)} />
          {src === "off" && (
            <Button type="submit" busy={busy}>
              {t("voeding.pick.go")}
            </Button>
          )}
        </form>
      )}
      {error && <p className="field-error">{error}</p>}
      {src === "mine" &&
        (!mine ? (
          <Spinner />
        ) : hits.length === 0 ? (
          <p className="muted">{t("voeding.pick.noneMine")}</p>
        ) : (
          <ul className="wo-list vo-pick">
            {hits.map((i) => (
              <li key={i.id}>
                <button type="button" className="vo-pick-row" onClick={() => onPick(i)}>
                  <span>
                    {i.favorite && "★ "}
                    {i.name}
                    {i.brand && <span className="muted"> · {i.brand}</span>}
                  </span>
                  <Macros totals={amount(i, 100)} />
                </button>
              </li>
            ))}
          </ul>
        ))}
      {src === "off" && found && (
        <ul className="wo-list vo-pick">
          {found.length === 0 && <li className="muted">{t("voeding.pick.noneOff")}</li>}
          {found.map((f) => (
            <li key={`${f.barcode}-${f.name}`}>
              <button type="button" className="vo-pick-row" onClick={() => void keep(f)}>
                <span>
                  {f.name}
                  {f.brand && <span className="muted"> · {f.brand}</span>}
                </span>
                <Macros totals={amount(f, 100)} />
              </button>
            </li>
          ))}
        </ul>
      )}
      {src === "off" && <p className="muted">{t("voeding.pick.offHint")}</p>}
      {src === "barcode" && <BarcodeInput busy={busy} onCode={(c) => void byCode(c)} />}
      {src === "new" && <ItemForm item={null} onSaved={onPick} />}
    </div>
  );
}

interface Detector {
  detect(source: HTMLVideoElement): Promise<{ rawValue: string }[]>;
}

function BarcodeInput({ busy, onCode }: { busy: boolean; onCode(code: string): void }): JSX.Element {
  const [code, setCode] = useState("");
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const video = useRef<HTMLVideoElement>(null);
  const Ctor = (window as unknown as { BarcodeDetector?: new (o: { formats: string[] }) => Detector }).BarcodeDetector;

  useEffect(() => {
    if (!scanning || !Ctor) return;
    let stream: MediaStream | null = null;
    let stop = false;
    const detector = new Ctor({ formats: ["ean_13", "ean_8", "upc_a", "upc_e"] });
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
        const v = video.current;
        if (!v) return;
        v.srcObject = stream;
        await v.play();
        while (!stop) {
          const hits = await detector.detect(v).catch(() => []);
          const first = hits[0]?.rawValue;
          if (first && /^[0-9]{6,14}$/.test(first)) {
            setScanning(false);
            onCode(first);
            return;
          }
          await new Promise((r) => setTimeout(r, 250));
        }
      } catch {
        setError(t("voeding.barcode.noCamera"));
        setScanning(false);
      }
    })();
    return () => {
      stop = true;
      for (const tr of stream?.getTracks() ?? []) tr.stop();
    };
  }, [scanning, Ctor, onCode]);

  return (
    <div className="wo-stack">
      {Ctor ? (
        <Button variant="primary" icon="camera" onClick={() => setScanning(!scanning)}>
          {scanning ? t("voeding.barcode.stop") : t("voeding.barcode.scan")}
        </Button>
      ) : (
        <p className="muted">{t("voeding.barcode.unsupported")}</p>
      )}
      {scanning && <video ref={video} className="vo-video" muted playsInline />}
      {error && <p className="field-error">{error}</p>}
      <form
        className="wo-picker-filters"
        onSubmit={(e) => {
          e.preventDefault();
          if (/^[0-9]{6,14}$/.test(code.trim())) onCode(code.trim());
        }}
      >
        <input inputMode="numeric" aria-label={t("voeding.barcode.code")} placeholder={t("voeding.barcode.code")} value={code} onChange={(e) => setCode(e.target.value)} />
        <Button type="submit" busy={busy}>
          {t("voeding.pick.go")}
        </Button>
      </form>
    </div>
  );
}

function AddDialog({ day, meal, meals, onClose, onDone }: { day: string; meal: string; meals: string[]; onClose(): void; onDone(): void }): JSX.Element {
  const [item, setItem] = useState<Item | null>(null);
  const [qty, setQty] = useState("100");
  const [portion, setPortion] = useState(false);
  // Zonder maaltijd: die van het uur (ontbijt tot half elf, middag tot drie, avond tot negen)
  const [m, setM] = useState(() => {
    if (meal) return meal;
    const h = new Date().getHours() + new Date().getMinutes() / 60;
    const k = h < 10.5 ? "breakfast" : h < 15 ? "lunch" : h >= 17 && h < 21 ? "dinner" : "snack";
    return t(`voeding.meals.${k}`);
  });
  const [time, setTime] = useState(() => new Date().toTimeString().slice(0, 5));
  const [busy, setBusy] = useState(false);
  const options = [...new Set([...meals, ...MEALS.map((x) => t(`voeding.meals.${x}`))])];
  const q = Number(qty.replace(",", "."));
  const grams = item && portion && item.unit_g ? q * item.unit_g : q;

  async function save(e: FormEvent): Promise<void> {
    e.preventDefault();
    if (!item || !Number.isFinite(grams) || grams <= 0) return;
    setBusy(true);
    try {
      await send("POST", "/dagboek", { day, time, meal: m, item_id: item.id, grams: Math.round(grams * 10) / 10, note: "" });
      onDone();
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("voeding.diary.add")} onClose={onClose} size="m">
      {!item ? (
        <ItemPicker
          onPick={(i) => {
            setItem(i);
            if (i.unit_g) {
              setPortion(true);
              setQty("1");
            }
          }}
        />
      ) : (
        <form className="wo-form" onSubmit={(e) => void save(e)}>
          <p>
            <strong>{item.name}</strong>
            {item.brand && <span className="muted"> · {item.brand}</span>}
          </p>
          <div className="wo-grid">
            <Field label={portion ? t("voeding.add.portions", { unit: item.unit_name || t("voeding.add.portion") }) : t("voeding.add.grams")}>
              {(c) => <input {...c} data-autofocus inputMode="decimal" required value={qty} onChange={(e) => setQty(e.target.value)} />}
            </Field>
            {item.unit_g && (
              <label className="wo-check">
                <input
                  type="checkbox"
                  checked={portion}
                  onChange={(e) => {
                    setPortion(e.target.checked);
                    setQty(e.target.checked ? "1" : String(item.unit_g));
                  }}
                />
                {t("voeding.add.usePortion", { g: fmt.number(item.unit_g) })}
              </label>
            )}
            <Field label={t("voeding.add.meal")}>
              {(c) => (
                <>
                  <input {...c} list="vo-meals" value={m} maxLength={60} onChange={(e) => setM(e.target.value)} />
                  <datalist id="vo-meals">
                    {options.map((o) => (
                      <option key={o} value={o} />
                    ))}
                  </datalist>
                </>
              )}
            </Field>
            <Field label={t("voeding.add.time")}>{(c) => <input {...c} type="time" value={time} onChange={(e) => setTime(e.target.value)} />}</Field>
          </div>
          {Number.isFinite(grams) && grams > 0 && (
            <p>
              {t("voeding.add.gramsTotal", { g: n1(grams) })} · <Macros totals={amount(item, grams)} />
            </p>
          )}
          <div className="wo-actions">
            <Button onClick={() => setItem(null)}>{t("voeding.add.another")}</Button>
            <Button type="submit" variant="primary" busy={busy}>
              {t("voeding.add.save")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

const FIELDS = [
  ["kcal", "kcal"],
  ["protein", "g"],
  ["carbs", "g"],
  ["sugar", "g"],
  ["fat", "g"],
  ["sat_fat", "g"],
  ["fiber", "g"],
  ["salt", "g"],
] as const;

function ItemForm({ item, onSaved }: { item: Item | null; onSaved(i: Item): void }): JSX.Element {
  const [f, setF] = useState<Record<string, string>>(() => {
    const out: Record<string, string> = {
      name: item?.name ?? "",
      brand: item?.brand ?? "",
      barcode: item?.barcode ?? "",
      unit_name: item?.unit_name ?? "",
      unit_g: item?.unit_g ? String(item.unit_g) : "",
    };
    for (const [k] of FIELDS) out[k] = item && item[k] !== null ? String(item[k]) : "";
    return out;
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const num = (v: string | undefined) => {
    if (!v?.trim()) return null;
    const x = Number(v.replace(",", "."));
    return Number.isFinite(x) && x >= 0 ? x : null;
  };

  async function save(e: FormEvent): Promise<void> {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body: Record<string, unknown> = {
      name: f.name?.trim(),
      brand: f.brand?.trim() ?? "",
      barcode: f.barcode?.trim() ?? "",
      unit_name: f.unit_name?.trim() ?? "",
      unit_g: num(f.unit_g) || null,
    };
    for (const [k] of FIELDS) body[k] = ["kcal", "protein", "carbs", "fat"].includes(k) ? (num(f[k]) ?? 0) : num(f[k]);
    try {
      onSaved(item ? await send<Item>("PATCH", `/items/${item.id}`, body) : await send<Item>("POST", "/items", body));
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  const input = (k: string, label: string, mode: "text" | "decimal" | "numeric" = "decimal", required = false) => (
    <Field key={k} label={label}>
      {(c) => <input {...c} inputMode={mode} required={required} value={f[k] ?? ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} />}
    </Field>
  );
  return (
    <form className="wo-form" onSubmit={(e) => void save(e)}>
      <div className="wo-grid">
        {input("name", t("voeding.item.name"), "text", true)}
        {input("brand", t("voeding.item.brand"), "text")}
        {input("barcode", t("voeding.item.barcode"), "numeric")}
      </div>
      <h3>{t("voeding.item.per100")}</h3>
      <div className="wo-grid">{FIELDS.map(([k, u]) => input(k, `${t(`voeding.n.${k}`)} (${u})`, "decimal", k === "kcal"))}</div>
      <div className="wo-grid">
        {input("unit_name", t("voeding.item.unitName"), "text")}
        {input("unit_g", t("voeding.item.unitG"))}
      </div>
      {error && <p className="field-error">{error}</p>}
      <div className="wo-actions">
        <Button type="submit" variant="primary" busy={busy}>
          {t("voeding.save")}
        </Button>
      </div>
    </form>
  );
}

function ItemsView(): JSX.Element {
  const [items, setItems] = useState<Item[] | null>(null);
  const [q, setQ] = useState("");
  const [editing, setEditing] = useState<Item | "new" | null>(null);
  const load = useCallback(() => {
    get<Item[]>("/items?limit=5000").then(setItems, fail);
  }, []);
  useEffect(load, [load]);
  if (!items) return <Spinner />;
  const f = fold(q.trim());
  const shown = items.filter((i) => !f || fold(`${i.name} ${i.brand} ${i.barcode}`).includes(f));

  async function remove(i: Item): Promise<void> {
    try {
      await send("DELETE", `/items/${i.id}`);
      load();
    } catch (e) {
      const used = (e as { params?: { n?: number } }).params?.n;
      if (used && (await confirm({ title: t("voeding.item.inUseTitle", { name: i.name }), message: t("voeding.item.inUseBody", { n: used }), confirm: t("voeding.delete"), danger: true })))
        send("DELETE", `/items/${i.id}?force=true`).then(load, fail);
      else if (!used) fail(e);
    }
  }

  return (
    <div className="wo-stack">
      <div className="wo-picker-filters">
        <input type="search" aria-label={t("voeding.pick.search")} placeholder={t("voeding.pick.search")} value={q} onChange={(e) => setQ(e.target.value)} />
        <Button variant="primary" onClick={() => setEditing("new")}>
          {t("voeding.item.new")}
        </Button>
      </div>
      {shown.length === 0 ? (
        <p className="muted">{t("voeding.item.empty")}</p>
      ) : (
        <section className="wo-card">
          <ul className="wo-list">
            {shown.map((i) => (
              <li key={i.id} className="wo-row wo-row-inline">
                <IconButton
                  icon="star"
                  className={i.favorite ? "vo-fav" : undefined}
                  label={i.favorite ? t("voeding.item.unfav", { name: i.name }) : t("voeding.item.fav", { name: i.name })}
                  pressed={i.favorite}
                  onClick={() => send("PATCH", `/items/${i.id}`, { favorite: !i.favorite }).then(load, fail)}
                />
                <span className="wo-row-title">
                  {i.name}
                  {i.brand && <span className="muted"> · {i.brand}</span>}
                </span>
                <Macros totals={amount(i, 100)} />
                <span className="muted">{t(`voeding.source.${i.source}`)}</span>
                <Button variant="link" onClick={() => setEditing(i)}>
                  {t("voeding.edit")}
                </Button>
                <IconButton icon="trash" label={t("voeding.item.remove", { name: i.name })} onClick={() => void remove(i)} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {editing && (
        <Dialog title={editing === "new" ? t("voeding.item.new") : t("voeding.item.edit")} onClose={() => setEditing(null)} size="m">
          <ItemForm
            item={editing === "new" ? null : editing}
            onSaved={() => {
              setEditing(null);
              load();
            }}
          />
        </Dialog>
      )}
    </div>
  );
}

function PlansView(): JSX.Element {
  const [plans, setPlans] = useState<Plan[] | null>(null);
  const [editing, setEditing] = useState<Plan | "new" | null>(null);
  const load = useCallback(() => {
    get<Plan[]>("/plans").then(setPlans, fail);
  }, []);
  useEffect(load, [load]);
  if (!plans) return <Spinner />;
  return (
    <div className="wo-stack">
      <div className="wo-actions wo-actions-start">
        <Button variant="primary" onClick={() => setEditing("new")}>
          {t("voeding.plan.new")}
        </Button>
      </div>
      {plans.length === 0 && <p className="muted">{t("voeding.plan.empty")}</p>}
      <ul className="wo-cards">
        {plans.map((p) => (
          <li key={p.id} className="wo-card">
            <div className="wo-day-head">
              <h2>{p.name}</h2>
              <Button variant="link" onClick={() => setEditing(p)}>
                {t("voeding.edit")}
              </Button>
            </div>
            <p className="muted">
              {p.start ? t("voeding.plan.from", { day: fmt.date(`${p.start}T12:00:00`) }) : t("voeding.plan.always")}
              {p.end && ` · ${t("voeding.plan.until", { day: fmt.date(`${p.end}T12:00:00`) })}`}
              {p.only_log && ` · ${t("voeding.plan.onlyLog")}`}
            </p>
            <p>
              {GOALS.filter((k) => p.goals[k] !== null)
                .map((k) => `${t(`voeding.n.${k}`)} ${n1(p.goals[k] ?? 0)}${k === "kcal" ? "" : " g"}`)
                .join(" · ") || t("voeding.plan.noGoals")}
            </p>
            {p.meals.map((m) => (
              <p key={m.id} className="wo-row-sub">
                <strong>
                  {m.time && `${m.time} `}
                  {m.name}:{" "}
                </strong>
                {m.items.map((x) => `${x.item.name} ${n1(x.grams)} g`).join(", ") || "–"}
              </p>
            ))}
            {p.meals.length > 0 && <Macros totals={p.totals} />}
          </li>
        ))}
      </ul>
      {editing && (
        <PlanDialog
          plan={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            load();
          }}
        />
      )}
    </div>
  );
}

interface MealForm {
  name: string;
  time: string;
  items: { item: Item; grams: number }[];
}

function PlanDialog({ plan, onClose, onSaved }: { plan: Plan | null; onClose(): void; onSaved(): void }): JSX.Element {
  const [name, setName] = useState(plan?.name ?? "");
  const [goals, setGoals] = useState<Record<string, string>>(() => Object.fromEntries(GOALS.map((k) => [k, plan?.goals[k] != null ? String(plan.goals[k]) : ""])));
  const [onlyLog, setOnlyLog] = useState(plan?.only_log ?? false);
  const [start, setStart] = useState(plan?.start ?? "");
  const [end, setEnd] = useState(plan?.end ?? "");
  const [meals, setMeals] = useState<MealForm[]>(() => plan?.meals.map((m) => ({ name: m.name, time: m.time, items: m.items })) ?? []);
  const [pickFor, setPickFor] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const total = meals.flatMap((m) => m.items).reduce((s, x) => s + amount(x.item, x.grams).kcal, 0);

  async function save(e: FormEvent): Promise<void> {
    e.preventDefault();
    setBusy(true);
    const g = (k: string) => {
      const x = Number((goals[k] ?? "").replace(",", "."));
      return goals[k]?.trim() && Number.isFinite(x) ? x : null;
    };
    const body = {
      name: name.trim(),
      goal_kcal: g("kcal"),
      goal_protein: g("protein"),
      goal_carbs: g("carbs"),
      goal_fat: g("fat"),
      goal_fiber: g("fiber"),
      only_log: onlyLog,
      start: start || null,
      end: end || null,
      meals: meals.map((m) => ({ name: m.name, time: m.time, items: m.items.map((x) => ({ item_id: x.item.id, grams: x.grams })) })),
    };
    try {
      if (plan) await send("PUT", `/plans/${plan.id}`, body);
      else await send("POST", "/plans", body);
      onSaved();
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  }

  async function remove(): Promise<void> {
    if (!plan || !(await confirm({ title: t("voeding.plan.deleteTitle"), message: t("voeding.plan.deleteBody"), confirm: t("voeding.delete"), danger: true }))) return;
    send("DELETE", `/plans/${plan.id}`).then(onSaved, fail);
  }

  const setMeal = (i: number, p: Partial<MealForm>) => setMeals(meals.map((m, j) => (j === i ? { ...m, ...p } : m)));
  return (
    <Dialog title={plan ? t("voeding.plan.edit") : t("voeding.plan.new")} onClose={onClose} size="l">
      {pickFor !== null ? (
        <ItemPicker
          onPick={(item) => {
            const m = meals[pickFor];
            if (m) setMeal(pickFor, { items: [...m.items, { item, grams: item.unit_g ?? 100 }] });
            setPickFor(null);
          }}
        />
      ) : (
        <form className="wo-form" onSubmit={(e) => void save(e)}>
          <div className="wo-grid">
            <Field label={t("voeding.plan.name")}>{(c) => <input {...c} data-autofocus required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
            <Field label={t("voeding.plan.start")}>{(c) => <input {...c} type="date" value={start} onChange={(e) => setStart(e.target.value)} />}</Field>
            <Field label={t("voeding.plan.end")}>{(c) => <input {...c} type="date" value={end} onChange={(e) => setEnd(e.target.value)} />}</Field>
            <label className="wo-check">
              <input type="checkbox" checked={onlyLog} onChange={(e) => setOnlyLog(e.target.checked)} />
              {t("voeding.plan.onlyLog")}
            </label>
          </div>
          <h3>{t("voeding.plan.goals")}</h3>
          <div className="wo-grid">
            {GOALS.map((k) => (
              <Field key={k} label={`${t(`voeding.n.${k}`)} (${k === "kcal" ? "kcal" : "g"})`}>
                {(c) => <input {...c} inputMode="decimal" value={goals[k] ?? ""} onChange={(e) => setGoals({ ...goals, [k]: e.target.value })} />}
              </Field>
            ))}
          </div>
          <p className="muted">{t("voeding.plan.goalsHint")}</p>
          {!onlyLog && (
            <>
              <h3>{t("voeding.plan.meals")}</h3>
              {meals.map((m, i) => (
                <section key={i} className="wo-card">
                  <div className="wo-grid">
                    <Field label={t("voeding.add.meal")}>{(c) => <input {...c} maxLength={60} value={m.name} onChange={(e) => setMeal(i, { name: e.target.value })} />}</Field>
                    <Field label={t("voeding.add.time")}>{(c) => <input {...c} type="time" value={m.time} onChange={(e) => setMeal(i, { time: e.target.value })} />}</Field>
                  </div>
                  <ul className="wo-list">
                    {m.items.map((x, j) => (
                      <li key={`${x.item.id}-${j}`} className="wo-row wo-row-inline">
                        <span className="wo-row-title">{x.item.name}</span>
                        <label className="vo-grams">
                          <input
                            inputMode="decimal"
                            className="wo-narrow"
                            value={x.grams}
                            onChange={(e) => {
                              const g = Number(e.target.value.replace(",", "."));
                              setMeal(i, { items: m.items.map((y, k) => (k === j ? { ...y, grams: Number.isFinite(g) && g > 0 ? g : y.grams } : y)) });
                            }}
                          />
                          <span className="sr-only">{t("voeding.gramsOf", { name: x.item.name })}</span> {t("voeding.g")}
                        </label>
                        <Macros totals={amount(x.item, x.grams)} />
                        <IconButton icon="trash" label={t("voeding.diary.remove", { name: x.item.name })} onClick={() => setMeal(i, { items: m.items.filter((_, k) => k !== j) })} />
                      </li>
                    ))}
                  </ul>
                  <div className="wo-actions wo-actions-start">
                    <Button variant="link" onClick={() => setPickFor(i)}>
                      {t("voeding.plan.addItem")}
                    </Button>
                    <Button variant="link" onClick={() => setMeals(meals.filter((_, k) => k !== i))}>
                      {t("voeding.plan.removeMeal")}
                    </Button>
                  </div>
                </section>
              ))}
              <div className="wo-actions wo-actions-start">
                <Button onClick={() => setMeals([...meals, { name: t(`voeding.meals.${MEALS[Math.min(meals.length, 3)] ?? "snack"}`), time: "", items: [] }])}>
                  {t("voeding.plan.addMeal")}
                </Button>
              </div>
              {meals.length > 0 && <p className="muted">{t("voeding.plan.total", { kcal: fmt.number(Math.round(total)) })}</p>}
            </>
          )}
          <div className="wo-actions">
            {plan && (
              <Button variant="danger" onClick={() => void remove()}>
                {t("voeding.delete")}
              </Button>
            )}
            <Button onClick={onClose}>{t("voeding.cancel")}</Button>
            <Button type="submit" variant="primary" busy={busy}>
              {t("voeding.save")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

function OverviewView(): JSX.Element {
  const [days, setDays] = useState(30);
  const [ov, setOv] = useState<Overview | null>(null);
  useEffect(() => {
    get<Overview>(`/overzicht?days=${days}`).then(setOv, fail);
  }, [days]);
  if (!ov) return <Spinner />;
  const label = (d: string) => fmt.date(`${d}T12:00:00`);
  return (
    <div className="wo-stack">
      <div className="wo-day-head">
        <select aria-label={t("voeding.overview.period")} value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {[7, 30, 90, 365].map((n) => (
            <option key={n} value={n}>
              {t("voeding.overview.lastDays", { n })}
            </option>
          ))}
        </select>
      </div>
      {ov.days.length === 0 ? (
        <p className="muted">{t("voeding.overview.empty")}</p>
      ) : (
        <>
          {ov.average && (
            <section className="wo-card">
              <h2>{t("voeding.overview.average")}</h2>
              <GoalBars totals={ov.average} goals={ov.goals} />
            </section>
          )}
          <BarChart
            title={t("voeding.overview.kcal")}
            rows={ov.days.map((d) => ({ key: d.day, label: label(d.day), value: d.kcal, text: `${fmt.number(Math.round(d.kcal))} kcal` }))}
          />
        </>
      )}
    </div>
  );
}

function WgerDialog({ onClose, onDone }: { onClose(): void; onDone(): void }): JSX.Element {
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
    <Dialog title={t("voeding.wger.title")} onClose={onClose} size="m">
      {result ? (
        <div className="wo-form">
          <table className="wo-compare">
            <thead>
              <tr>
                <th scope="col">{t("voeding.wger.what")}</th>
                <th scope="col">{t("voeding.wger.inWger")}</th>
                <th scope="col">{t("voeding.wger.here")}</th>
              </tr>
            </thead>
            <tbody>
              {(
                [
                  ["plans", result.plans],
                  ["meals", result.meals],
                  ["log", result.log],
                ] as const
              ).map(([k, n]) => (
                <tr key={k}>
                  <th scope="row">{t(`voeding.wger.kind.${k}`)}</th>
                  <td>{result.source[k] ?? "–"}</td>
                  <td>{n}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">{t("voeding.wger.items", { n: result.items })}</p>
          {result.skipped > 0 && <p className="muted">{t("voeding.wger.skipped", { n: result.skipped })}</p>}
          <div className="wo-actions">
            <Button variant="primary" onClick={onClose}>
              {t("voeding.close")}
            </Button>
          </div>
        </div>
      ) : (
        <form className="wo-form" onSubmit={(e) => void run(e)}>
          <p className="muted">{t("voeding.wger.intro")}</p>
          <Field label={t("voeding.wger.url")}>
            {(c) => <input {...c} type="url" required data-autofocus value={url} onChange={(e) => setUrl(e.target.value)} placeholder={t("voeding.wger.urlPlaceholder")} />}
          </Field>
          <Field label={t("voeding.wger.key")} error={error}>
            {(c) => <input {...c} type="password" required autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />}
          </Field>
          <div className="wo-actions">
            <Button onClick={onClose}>{t("voeding.cancel")}</Button>
            <Button type="submit" variant="primary" busy={busy}>
              {t("voeding.wger.go")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}
