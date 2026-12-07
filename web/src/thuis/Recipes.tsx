// Recepten (plugin thuis-recepten): de ingrediënten geschaald naar een aantal porties en op de
// boodschappenlijst zetten (RecipeExtra), de boodschappenlijst (GroceryList) en het weekmenu
// (MealPlan).

import { type FormEvent, type JSX, useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { dateText, type Item, thumbs } from "./api";

const REC = "/api/v1/thuis/recepten";
const SHOP = "/api/v1/thuis/boodschappen";
const MENU = "/api/v1/thuis/menu";

export function RecipeExtra({ item, onChanged }: { item: Item; onChanged: () => void }): JSX.Element {
  const base = Number(item.data.porties) || 0;
  const [porties, setPorties] = useState(base || 0);
  const [lines, setLines] = useState<string[]>((item.data.ingredienten as string[]) ?? []);
  const [pick, setPick] = useState<Set<number>>(new Set());
  useEffect(() => {
    if (!base || !porties || porties === base) {
      setLines((item.data.ingredienten as string[]) ?? []);
      return;
    }
    api.request<{ ingredienten: string[] }>("GET", `${REC}/${item.id}/geschaald?porties=${porties}`).then(
      (r) => setLines(r.ingredienten),
      () => undefined,
    );
  }, [porties, base, item]);
  async function toList() {
    try {
      const r = await api.request<{ added: number }>("POST", `${REC}/${item.id}/boodschappen`, {
        porties: porties || null,
        regels: pick.size ? [...pick] : null,
      });
      toast(t("thuis.recipe.added", { n: r.added }));
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }
  async function cooked() {
    await api.request("POST", `${REC}/${item.id}/log`, { kind: "gekookt" }).catch((e) => toast(errorText(e), { kind: "error" }));
    onChanged();
  }
  const steps = String(item.data.stappen ?? "")
    .split("\n")
    .filter((s) => s.trim());
  const photo = usePhoto(typeof item.data.foto === "string" ? item.data.foto : null);
  const minutes = Number(item.data.bereiding_min) || Number(item.data.totaal_min) || 0;
  return (
    <div className="thuis-recipe">
      {photo ? (
        <img className="thuis-recipe-photo" src={photo} alt="" loading="lazy" />
      ) : (
        typeof item.data.foto_url === "string" && <img className="thuis-recipe-photo" src={item.data.foto_url} alt="" referrerPolicy="no-referrer" loading="lazy" />
      )}
      <div className="thuis-actions thuis-noprint">
        <Button variant="ghost" icon="document" onClick={() => window.print()}>
          {t("thuis.recipe.print")}
        </Button>
        {minutes > 0 && <Timer minutes={minutes} />}
      </div>
      {lines.length > 0 && (
        <section>
          <h3>
            {t("thuis.recipe.ingredients")}{" "}
            {base > 0 && (
              <label className="thuis-inline">
                {t("thuis.recipe.servings")}{" "}
                <input type="number" min={1} max={500} value={porties} onChange={(e) => setPorties(Number(e.target.value) || base)} />
              </label>
            )}
          </h3>
          <ul className="thuis-ingredients">
            {lines.map((line, i) => (
              <li key={`${i}-${line}`}>
                <label>
                  <input
                    type="checkbox"
                    checked={pick.has(i)}
                    onChange={(e) => {
                      const next = new Set(pick);
                      if (e.target.checked) next.add(i);
                      else next.delete(i);
                      setPick(next);
                    }}
                  />{" "}
                  {line}
                </label>
              </li>
            ))}
          </ul>
          <Button icon="list" onClick={() => void toList()}>
            {t("thuis.recipe.toList")}
          </Button>{" "}
          <Button variant="ghost" onClick={() => void cooked()}>
            🍳 {t("thuis.recipe.cooked")}
          </Button>
        </section>
      )}
      {steps.length > 0 && (
        <section>
          <h3>{t("thuis.recipe.steps")}</h3>
          <ol className="thuis-steps">
            {steps.map((s, i) => (s.startsWith("## ") ? <h4 key={i}>{s.slice(3)}</h4> : <li key={i}>{s}</li>))}
          </ol>
        </section>
      )}
    </div>
  );
}

/** De foto van het recept (een bestand in zijn map), als kleine afbeelding. */
function usePhoto(fileId: string | null): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    setUrl(null);
    if (!fileId) return;
    let live = true;
    thumbs([fileId]).then(
      (r) => live && setUrl(r[fileId] ?? null),
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [fileId]);
  return url;
}

/** Een kookwekker voor de bereidingstijd (zoals de timer van Nextcloud Cookbook). */
function Timer({ minutes }: { minutes: number }): JSX.Element {
  const [end, setEnd] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (end === null) return;
    const id = window.setInterval(() => {
      const at = Date.now();
      setNow(at);
      if (at >= end) {
        window.clearInterval(id);
        setEnd(null);
        toast(t("thuis.recipe.timerDone"));
      }
    }, 1000);
    return () => window.clearInterval(id);
  }, [end]);
  if (end === null) {
    return (
      <Button variant="ghost" onClick={() => {
        setNow(Date.now());
        setEnd(Date.now() + minutes * 60_000);
      }}>
        ⏲ {t("thuis.recipe.timer", { n: minutes })}
      </Button>
    );
  }
  const left = Math.max(0, Math.round((end - now) / 1000));
  const mm = Math.floor(left / 60);
  const ss = String(left % 60).padStart(2, "0");
  return (
    <Button variant="ghost" onClick={() => setEnd(null)} aria-label={t("thuis.recipe.timerStop")}>
      ⏲ {mm}:{ss} · {t("thuis.recipe.timerStop")}
    </Button>
  );
}

export function GroceryList(): JSX.Element {
  const [items, setItems] = useState<Item[] | null>(null);
  const [text, setText] = useState("");
  const load = useCallback(() => {
    api.request<{ items: Item[] }>("GET", SHOP).then(
      (r) => setItems(r.items),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, []);
  useEffect(load, [load]);
  async function add(e: FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    await api.request("POST", `${SHOP}/snel`, { text }).catch((err) => toast(errorText(err), { kind: "error" }));
    setText("");
    load();
  }
  async function toggle(i: Item) {
    setItems((old) => old?.map((x) => (x.id === i.id ? { ...x, data: { ...x.data, gekocht: !x.data.gekocht } } : x)) ?? null);
    await api.request("PATCH", `${SHOP}/${i.id}`, { data: { gekocht: !i.data.gekocht } }).catch((err) => toast(errorText(err), { kind: "error" }));
  }
  async function clear() {
    await api.request("POST", `${SHOP}/opruimen`).catch((err) => toast(errorText(err), { kind: "error" }));
    load();
  }
  const sorted = useMemo(() => [...(items ?? [])].sort((a, b) => Number(!!a.data.gekocht) - Number(!!b.data.gekocht)), [items]);
  return (
    <>
      <PageTitle actions={<Button onClick={() => void clear()}>{t("thuis.recipe.clearBought")}</Button>}>{t("thuis.recipe.tabs.boodschappen")}</PageTitle>
      <form className="thuis-form" onSubmit={(e) => void add(e)}>
        <Field label={t("thuis.recipe.quickAdd")}>{(p) => <textarea {...p} rows={3} value={text} onChange={(e) => setText(e.target.value)} />}</Field>
        <Button type="submit" variant="primary">
          {t("thuis.add.grocery")}
        </Button>
      </form>
      {items === null && <Spinner />}
      {items?.length === 0 && <EmptyState icon="list" title={t("thuis.recipe.tabs.boodschappen")}>{t("thuis.recipe.emptyList")}</EmptyState>}
      <ul className="thuis-shopping">
        {sorted.map((i) => (
          <li key={i.id} className={i.data.gekocht ? "done" : undefined}>
            <label>
              <input type="checkbox" checked={!!i.data.gekocht} onChange={() => void toggle(i)} /> {i.data.hoeveelheid ? <strong>{String(i.data.hoeveelheid)} </strong> : null}
              {i.title}
              {i.data.recept ? <span className="muted"> · {String(i.data.recept)}</span> : null}
            </label>
          </li>
        ))}
      </ul>
    </>
  );
}

function monday(d: Date): Date {
  const x = new Date(d);
  x.setHours(12, 0, 0, 0);
  x.setDate(x.getDate() - ((x.getDay() + 6) % 7));
  return x;
}

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const MOMENTS = ["ontbijt", "middag", "avond"] as const;

export function MealPlan(): JSX.Element {
  const [start, setStart] = useState(() => monday(new Date()));
  const [meals, setMeals] = useState<Item[]>([]);
  const [recipes, setRecipes] = useState<Item[]>([]);
  const load = useCallback(() => {
    api.request<{ items: Item[] }>("GET", MENU).then((r) => setMeals(r.items), () => undefined);
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    api.request<{ items: Item[] }>("GET", REC).then((r) => setRecipes(r.items), () => undefined);
  }, []);
  const days = Array.from({ length: 7 }, (_, i) => {
    const d = new Date(start);
    d.setDate(d.getDate() + i);
    return d;
  });
  const at = (day: string, moment: string) => meals.find((m) => m.data.datum === day && (m.data.moment ?? "avond") === moment);

  async function set(day: string, moment: string, value: string) {
    const old = at(day, moment);
    const recipe = recipes.find((r) => r.id === value);
    try {
      if (!value) {
        if (old) await api.request("DELETE", `${MENU}/${old.id}`);
      } else {
        const body = { title: recipe ? recipe.title : value, data: { datum: day, moment, recept_id: recipe ? recipe.id : null } };
        if (old) await api.request("PATCH", `${MENU}/${old.id}`, body);
        else await api.request("POST", MENU, body);
      }
      load();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }
  function shift(weeks: number) {
    const d = new Date(start);
    d.setDate(d.getDate() + weeks * 7);
    setStart(d);
  }
  return (
    <>
      <PageTitle
        actions={
          <>
            <Button onClick={() => shift(-1)}>← {t("thuis.recipe.prev")}</Button> <Button onClick={() => shift(1)}>{t("thuis.recipe.next")} →</Button>
          </>
        }
      >
        {t("thuis.recipe.week", { date: dateText(iso(start)) })}
      </PageTitle>
      <div className="thuis-table-wrap">
        <table className="thuis-table thuis-menu">
          <thead>
            <tr>
              <th />
              {MOMENTS.map((m) => (
                <th key={m}>{t(`thuis.choices.moment.${m}`)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {days.map((d) => {
              const day = iso(d);
              return (
                <tr key={day}>
                  <th>{d.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "short" })}</th>
                  {MOMENTS.map((m) => {
                    const meal = at(day, m);
                    const rid = meal?.data.recept_id ? String(meal.data.recept_id) : "";
                    return (
                      <td key={m}>
                        <select aria-label={`${day} ${m}`} value={rid || (meal ? "__free" : "")} onChange={(e) => void set(day, m, e.target.value === "__free" ? meal?.title ?? "" : e.target.value)}>
                          <option value="">{t("thuis.recipe.noMeal")}</option>
                          {meal && !rid && <option value="__free">{meal.title}</option>}
                          {recipes.map((r) => (
                            <option key={r.id} value={r.id}>
                              {r.title}
                            </option>
                          ))}
                        </select>
                        {rid && (
                          <Link to={`/thuis/recepten/${rid}`} className="thuis-small">
                            ↗
                          </Link>
                        )}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
