// /thuis/<onderdeel>/:id? (plugins thuis-*, docs/thuis.md): de lijst links en één ding rechts,
// met zijn gegevens, wat de plugin uitrekent, de log, de herinneringen en de foto's/bestanden
// (een map in Bestanden). Eén pagina voor alle onderdelen; wat eigen is (verbruik van een
// voertuig, ingrediënten van een recept, overnemen uit LubeLogger/Plant-it/Homebox) staat in
// Extras.tsx. Recepten heeft er tabbladen bij: boodschappenlijst en weekmenu (Recipes.tsx).

import { type FormEvent, type JSX, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { errorText, fmt, locale, type MessageKey, t } from "../i18n";
import { Link } from "../links";
import { navigate, type RouteProps, useLocation } from "../router";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { toast } from "../ui/toast";
import {
  CHOICES,
  choiceLabel,
  dateText,
  dueText,
  type FieldDef,
  formData,
  formValues,
  type Item,
  label,
  logLabel,
  SECTIONS,
  type Section,
  show,
  thumbs,
  today,
  uploadTo,
} from "./api";
import { ImportButton, ItemExtra, ListExtra, ListLine } from "./Extras";
import { ReminderList } from "./Reminders";
import { usePlugins } from "../plugins";
import { exportPlants, GuidePicker, guideFields, PlantDiary, PlantOverview } from "./Planten";
import { GroceryList, MealPlan } from "./Recipes";
import "./thuis.css";

export default function ItemsPage({ params }: RouteProps): JSX.Element {
  const { path } = useLocation();
  const parts = path.split("/").filter(Boolean);
  const id = parts[1] as Section["id"];
  const section = SECTIONS[id] ?? SECTIONS.voertuigen;
  const shop = usePlugins()?.has("boodschappen") ?? false;
  const tab =
    id === "recepten" && (parts[2] === "boodschappen" || parts[2] === "menu")
      ? parts[2]
      : id === "planten" && (parts[2] === "dagboek" || parts[2] === "overzicht")
        ? parts[2]
        : id === "planten"
          ? "planten"
          : "recepten";

  return (
    <main className="thuis-page wide">
      {id === "recepten" && (
        <Tabs
          label={t("thuis.sections.recepten")}
          current={tab}
          tabs={(["recepten", "boodschappen", "menu"] as const).map((x) => ({
            id: x,
            label: t(`thuis.recipe.tabs.${x}`),
            // Met de plugin boodschappen: zijn eigen pagina (gedeelde lijsten per afdeling)
            href: x === "recepten" ? "/thuis/recepten" : x === "boodschappen" && shop ? "/boodschappen" : `/thuis/recepten/${x}`,
          }))}
        />
      )}
      {id === "planten" && (
        <Tabs
          label={t("thuis.sections.planten")}
          current={tab}
          tabs={(["planten", "dagboek", "overzicht"] as const).map((x) => ({
            id: x,
            label: t(x === "planten" ? "thuis.plant.tabPlants" : x === "dagboek" ? "thuis.plant.tabDiary" : "thuis.plant.tabOverview"),
            href: x === "planten" ? "/thuis/planten" : `/thuis/planten/${x}`,
          }))}
        />
      )}
      {tab === "dagboek" ? (
        <PlantDiary />
      ) : tab === "overzicht" ? (
        <PlantOverview />
      ) : tab === "boodschappen" ? (
        <GroceryList />
      ) : tab === "menu" ? (
        <MealPlan />
      ) : (
        <Items key={section.id} section={section} current={params.id ?? null} />
      )}
    </main>
  );
}

function Items({ section, current }: { section: Section; current: string | null }): JSX.Element {
  const [items, setItems] = useState<Item[] | null>(null);
  const [archive, setArchive] = useState(false);
  const [query, setQuery] = useState("");
  const [cat, setCat] = useState("");
  const [tag, setTag] = useState("");
  const [place, setPlace] = useState("");
  const [state, setState] = useState("");
  const [adding, setAdding] = useState(false);
  const base = `/thuis/${section.id}`;

  const load = useCallback(() => {
    api.request<{ items: Item[] }>("GET", `${section.api}?archief=${archive ? 1 : 0}`).then(
      (r) => setItems(r.items),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, [section.api, archive]);
  useEffect(load, [load]);

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (items ?? []).filter(
      (i) =>
        (!q || `${i.title} ${Object.values(i.data).join(" ")}`.toLowerCase().includes(q)) &&
        (!cat || (cat === "-" ? !i.data.categorie : i.data.categorie === cat)) &&
        (!tag || ((i.data.labels as string[] | undefined) ?? []).includes(tag)) &&
        (!place || (place === "-" ? !i.data.locatie : i.data.locatie === place)) &&
        (!state || (i.data.status ?? "levend") === state),
    );
  }, [items, query, cat, tag, place, state]);
  // Planten: filteren op locatie en status
  const plantFacets = useMemo(() => {
    if (section.kind !== "plant") return null;
    const places = new Set<string>();
    const states = new Set<string>();
    for (const i of items ?? []) {
      if (i.data.locatie) places.add(String(i.data.locatie));
      states.add(String(i.data.status ?? "levend"));
    }
    return { places: [...places].sort((a, b) => a.localeCompare(b)), states: CHOICES.status.filter((x) => states.has(x)) };
  }, [items, section.kind]);
  // Recepten (zoals Nextcloud Cookbook): filteren op categorie en label
  const facets = useMemo(() => {
    if (section.kind !== "recipe") return null;
    const cats = new Set<string>();
    const tags = new Set<string>();
    for (const i of items ?? []) {
      if (i.data.categorie) cats.add(String(i.data.categorie));
      for (const x of (i.data.labels as string[] | undefined) ?? []) tags.add(x);
    }
    const sort = (a: string, b: string) => a.localeCompare(b);
    return { cats: [...cats].sort(sort), tags: [...tags].sort(sort) };
  }, [items, section.kind]);

  const addLabel = t(`thuis.add.${section.kind}` as MessageKey);
  return (
    <>
      <PageTitle
        actions={
          <>
            <Button variant="primary" icon="star" onClick={() => setAdding(true)}>
              {addLabel}
            </Button>{" "}
            <ImportButton section={section} onDone={load} currentId={current} />
            {section.kind === "plant" && (
              <>
                {" "}
                <Button variant="ghost" icon="download" onClick={() => void exportPlants()}>
                  {t("thuis.plant.export")}
                </Button>
              </>
            )}
          </>
        }
      >
        {t(`thuis.sections.${section.id}`)}
      </PageTitle>
      <ListExtra section={section} items={items} onChanged={load} />
      {adding && (
        <ItemForm
          section={section}
          item={null}
          onDone={(saved) => {
            setAdding(false);
            if (saved) {
              load();
              navigate(`${base}/${saved.id}`);
            }
          }}
        />
      )}
      {items === null && <Spinner />}
      {items?.length === 0 && !adding && !archive && (
        <EmptyState icon="list" title={t(`thuis.sections.${section.id}`)} action={<Button onClick={() => setAdding(true)}>{addLabel}</Button>}>
          {t(`thuis.empty.${section.kind}` as MessageKey)}
        </EmptyState>
      )}
      {items && (items.length > 0 || archive) && (
        <div className="thuis-box">
          <nav className="thuis-side" aria-label={t(`thuis.sections.${section.id}`)}>
            <input type="search" placeholder={t("thuis.search")} aria-label={t("thuis.search")} value={query} onChange={(e) => setQuery(e.target.value)} />
            {facets && (facets.cats.length > 0 || facets.tags.length > 0) && (
              <div className="thuis-facets">
                <select aria-label={t("thuis.recipe.category")} value={cat} onChange={(e) => setCat(e.target.value)}>
                  <option value="">{t("thuis.recipe.allCategories")}</option>
                  {facets.cats.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                  <option value="-">{t("thuis.recipe.noCategory")}</option>
                </select>
                {facets.tags.length > 0 && (
                  <select aria-label={t("thuis.recipe.label")} value={tag} onChange={(e) => setTag(e.target.value)}>
                    <option value="">{t("thuis.recipe.allLabels")}</option>
                    {facets.tags.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                )}
              </div>
            )}
            {plantFacets && (plantFacets.places.length > 0 || plantFacets.states.length > 1) && (
              <div className="thuis-facets">
                {plantFacets.places.length > 0 && (
                  <select aria-label={t("thuis.f.locatie")} value={place} onChange={(e) => setPlace(e.target.value)}>
                    <option value="">{t("thuis.plant.allPlaces")}</option>
                    {plantFacets.places.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                    <option value="-">{t("thuis.plant.noPlace")}</option>
                  </select>
                )}
                {plantFacets.states.length > 1 && (
                  <select aria-label={t("thuis.f.status")} value={state} onChange={(e) => setState(e.target.value)}>
                    <option value="">{t("thuis.plant.allStates")}</option>
                    {plantFacets.states.map((c) => (
                      <option key={c} value={c}>
                        {choiceLabel("status", c)}
                      </option>
                    ))}
                  </select>
                )}
              </div>
            )}
            <label className="thuis-check">
              <input type="checkbox" checked={archive} onChange={(e) => setArchive(e.target.checked)} /> {t("thuis.showArchive")}
            </label>
            <ul>
              {shown.map((i) => (
                <li key={i.id}>
                  <Link to={`${base}/${i.id}`} className={i.id === current ? "current" : undefined}>
                    <span className="thuis-name">{i.title}</span>
                    <span className="muted thuis-sub">
                      <ListLine section={section} item={i} />
                      {i.next && (
                        <span className={i.next.days_left < 0 ? "thuis-late" : i.next.days_left <= 7 ? "thuis-soon" : undefined}>
                          {" "}
                          · {i.next.title}: {dueText(i.next)}
                        </span>
                      )}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
          <section className="thuis-main">
            {current ? <Detail key={current} section={section} id={current} onChanged={load} /> : <p className="muted">{t("thuis.pick")}</p>}
          </section>
        </div>
      )}
    </>
  );
}

function Detail({ section, id, onChanged }: { section: Section; id: string; onChanged: () => void }): JSX.Element {
  const [item, setItem] = useState<Item | null | "gone">(null);
  const [editing, setEditing] = useState(false);
  const url = `${section.api}/${id}`;
  const load = useCallback(() => {
    api.request<Item>("GET", url).then(setItem, () => setItem("gone"));
  }, [url]);
  useEffect(load, [load]);
  const changed = useCallback(() => {
    load();
    onChanged();
  }, [load, onChanged]);

  if (item === null) return <Spinner />;
  if (item === "gone") return <p className="muted">{t("thuis.notFound")}</p>;

  async function remove() {
    if (item === null || item === "gone") return;
    const ok = await confirm({ title: t("thuis.remove"), message: t("thuis.removeText", { name: item.title }), confirm: t("thuis.remove"), danger: true });
    if (!ok) return;
    try {
      await api.request("DELETE", url);
      onChanged();
      navigate(`/thuis/${section.id}`);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }
  async function archive() {
    if (item === null || item === "gone") return;
    await api.request("PATCH", url, { archived: !item.archived }).catch((e) => toast(errorText(e), { kind: "error" }));
    changed();
  }

  return (
    <article className="thuis-detail">
      <header className="thuis-head">
        <h2>
          {item.title} {item.archived && <span className="muted">({t("thuis.archived")})</span>}
        </h2>
        <span>
          <Button onClick={() => setEditing(true)}>{t("thuis.edit")}</Button>{" "}
          <Button variant="ghost" onClick={() => void archive()}>
            {item.archived ? t("thuis.fromArchive") : t("thuis.toArchive")}
          </Button>{" "}
          <Button variant="danger" onClick={() => void remove()}>
            {t("thuis.remove")}
          </Button>
        </span>
      </header>
      {editing ? (
        <ItemForm
          section={section}
          item={item}
          onDone={(saved) => {
            setEditing(false);
            if (saved) changed();
          }}
        />
      ) : (
        <dl className="thuis-fields">
          {section.fields
            .filter((d) => show(d, item.data[d.key]) !== "")
            .map((d) => (
              <div key={d.key} className={d.wide ? "wide" : undefined}>
                <dt>{label(d.key)}</dt>
                <dd>{d.type === "url" ? <a href={String(item.data[d.key])} target="_blank" rel="noreferrer noopener">{String(item.data[d.key])}</a> : show(d, item.data[d.key])}</dd>
              </div>
            ))}
        </dl>
      )}
      <ItemExtra section={section} item={item} onChanged={changed} />
      <h3>{t("thuis.reminders.title")}</h3>
      <ReminderList items={item.reminders ?? []} onChanged={changed} itemId={item.id} />
      {Object.keys(section.logs).length > 0 && <LogPanel section={section} item={item} onChanged={changed} />}
      {section.files && <FilesPanel section={section} item={item} onChanged={changed} />}
    </article>
  );
}

export function FieldInput({ def, value, onChange, id, ...aria }: { def: FieldDef; value: string | boolean; onChange: (v: string | boolean) => void; id: string }): JSX.Element {
  if (def.type === "bool") return <input id={id} {...aria} type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} />;
  if (def.type === "long" || def.type === "list") return <textarea id={id} {...aria} rows={def.type === "list" ? 5 : 4} value={String(value)} onChange={(e) => onChange(e.target.value)} />;
  if (def.type === "choice" && def.choices) {
    return (
      <select id={id} {...aria} value={String(value)} onChange={(e) => onChange(e.target.value)}>
        <option value="">—</option>
        {(CHOICES[def.choices] ?? []).map((c) => (
          <option key={c} value={c}>
            {choiceLabel(def.choices!, c)}
          </option>
        ))}
        {value !== "" && !(CHOICES[def.choices] ?? []).includes(String(value)) && <option value={String(value)}>{String(value)}</option>}
      </select>
    );
  }
  const type = def.type === "number" ? "number" : def.type === "date" ? "date" : def.type === "url" ? "url" : "text";
  return <input id={id} {...aria} type={type} step={def.type === "number" ? "any" : undefined} value={String(value)} onChange={(e) => onChange(e.target.value)} />;
}

function ItemForm({ section, item, onDone }: { section: Section; item: Item | null; onDone: (saved: Item | null) => void }): JSX.Element {
  const [title, setTitle] = useState(item?.title ?? "");
  const [values, setValues] = useState(() => formValues(section.fields, item?.data ?? {}));
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const body = { title, data: formData(section.fields, values) };
      const saved = item
        ? await api.request<Item>("PATCH", `${section.api}/${item.id}`, body)
        : await api.request<Item>("POST", section.api, { ...body, kind: section.kind });
      onDone(saved);
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="thuis-form" onSubmit={(e) => void submit(e)}>
      <Field label={t("thuis.name")}>{(p) => <input {...p} required maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)} data-autofocus />}</Field>
      {section.kind === "plant" && (
        <GuidePicker
          onPick={(s) => {
            const extra = guideFields(s);
            setValues((old) => {
              const next = { ...old };
              for (const [k, v] of Object.entries(extra)) if (next[k] === "" || next[k] === undefined || (k === "winterrust" && !item)) next[k] = v;
              if (!next.soort) next.soort = locale() === "en" ? s.en : s.nl;
              return next;
            });
            if (!title.trim()) setTitle(locale() === "en" ? s.en : s.nl);
          }}
        />
      )}
      <div className="thuis-grid">
        {section.fields.map((d) => (
          <div key={d.key} className={d.wide ? "wide" : undefined}>
            <Field label={label(d.key)}>{(p) => <FieldInput def={d} {...p} value={values[d.key] ?? ""} onChange={(v) => setValues((old) => ({ ...old, [d.key]: v }))} />}</Field>
          </div>
        ))}
      </div>
      <div className="thuis-actions">
        <Button type="submit" variant="primary" busy={busy}>
          {t("thuis.save")}
        </Button>{" "}
        <Button onClick={() => onDone(null)}>{t("thuis.cancel")}</Button>
      </div>
    </form>
  );
}

function LogPanel({ section, item, onChanged }: { section: Section; item: Item; onChanged: () => void }): JSX.Element {
  const kinds = Object.keys(section.logs);
  const [kind, setKind] = useState(kinds[0]);
  const [at, setAt] = useState(today());
  const defs = section.logs[kind] ?? [];
  const [values, setValues] = useState(() => formValues(defs, {}));
  const [busy, setBusy] = useState(false);
  useEffect(() => setValues(formValues(section.logs[kind] ?? [], {})), [kind, section.logs]);
  const logs = (item.logs ?? []).filter((x) => x.kind !== "stand");
  // Een regel aanpassen (datum en notitie), zoals in Plant-it
  const [editId, setEditId] = useState<string | null>(null);
  const [editAt, setEditAt] = useState("");
  const [editNote, setEditNote] = useState("");
  async function saveEdit(logId: string) {
    try {
      await api.request("PATCH", `${section.api}/${item.id}/log/${logId}`, { at: editAt, data: { notitie: editNote } });
      setEditId(null);
      onChanged();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const data = Object.fromEntries(Object.entries(formData(defs, values)).filter(([, v]) => v !== null && v !== ""));
      await api.request("POST", `${section.api}/${item.id}/log`, { kind, at, data });
      setValues(formValues(defs, {}));
      onChanged();
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }
  async function remove(logId: string) {
    await api.request("DELETE", `${section.api}/${item.id}/log/${logId}`).catch((e) => toast(errorText(e), { kind: "error" }));
    onChanged();
  }
  return (
    <>
      <h3>{t("thuis.log")}</h3>
      <form className="thuis-form thuis-logform" onSubmit={(e) => void submit(e)}>
        <div className="thuis-grid">
          <Field label={t("thuis.kind")}>
            {(p) => (
              <select {...p} value={kind} onChange={(e) => setKind(e.target.value)}>
                {kinds.map((k) => (
                  <option key={k} value={k}>
                    {logLabel(k)}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label={t("thuis.date")}>{(p) => <input {...p} type="date" required value={at} onChange={(e) => setAt(e.target.value)} />}</Field>
          {defs.map((d) => (
            <Field key={d.key} label={label(d.key)}>
              {(p) => <FieldInput def={d} {...p} value={values[d.key] ?? ""} onChange={(v) => setValues((old) => ({ ...old, [d.key]: v }))} />}
            </Field>
          ))}
        </div>
        <Button type="submit" busy={busy}>
          {t("thuis.addLog")}
        </Button>
      </form>
      {logs.length === 0 ? (
        <p className="muted">{t("thuis.noLog")}</p>
      ) : (
        <div className="thuis-table-wrap">
          <table className="thuis-table">
            <thead>
              <tr>
                <th>{t("thuis.date")}</th>
                <th>{t("thuis.kind")}</th>
                <th>{t("thuis.details")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {logs.slice(0, 300).map((x) =>
                editId === x.id ? (
                  <tr key={x.id}>
                    <td>
                      <input type="date" aria-label={t("thuis.date")} value={editAt} onChange={(e) => setEditAt(e.target.value)} />
                    </td>
                    <td>{logLabel(x.kind)}</td>
                    <td>
                      <input aria-label={label("notitie")} value={editNote} onChange={(e) => setEditNote(e.target.value)} />
                    </td>
                    <td>
                      <Button onClick={() => void saveEdit(x.id)}>{t("thuis.plant.saveLog")}</Button>{" "}
                      <Button variant="ghost" onClick={() => setEditId(null)}>
                        {t("thuis.cancel")}
                      </Button>
                    </td>
                  </tr>
                ) : (
                <tr key={x.id}>
                  <td>{dateText(x.at)}</td>
                  <td>{logLabel(x.kind)}</td>
                  <td>
                    {Object.entries(x.data)
                      .filter(([k]) => k !== "node")
                      .map(([k, v]) => `${label(k)}: ${typeof v === "boolean" ? (v ? "✓" : "✗") : typeof v === "number" ? fmt.number(v) : v}`)
                      .join(" · ")}
                  </td>
                  <td>
                    {section.kind === "plant" && (
                      <Button
                        variant="ghost"
                        aria-label={t("thuis.plant.editLog")}
                        title={t("thuis.plant.editLog")}
                        onClick={() => {
                          setEditId(x.id);
                          setEditAt(x.at.slice(0, 10));
                          setEditNote(String(x.data.notitie ?? ""));
                        }}
                      >
                        ✎
                      </Button>
                    )}
                    <Button variant="ghost" aria-label={t("thuis.logRemove")} title={t("thuis.logRemove")} onClick={() => void remove(x.id)}>
                      ✕
                    </Button>
                  </td>
                </tr>
                ),
              )}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function FilesPanel({ section, item, onChanged }: { section: Section; item: Item; onChanged: () => void }): JSX.Element {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [urls, setUrls] = useState<Record<string, string | null>>({});
  const files = item.files ?? [];
  useEffect(() => {
    const images = files.filter((f) => (f.mime ?? "").startsWith("image/")).map((f) => f.id);
    thumbs(images).then(setUrls, () => setUrls({}));
  }, [files]);

  async function upload(list: FileList | null) {
    if (!list?.length) return;
    setBusy(true);
    try {
      const { folder_id } = await api.request<{ folder_id: string }>("POST", `${section.api}/${item.id}/map`);
      const n = await uploadTo(folder_id, Array.from(list));
      toast(t("thuis.uploaded", { n }));
      if (section.kind === "plant") await api.request("POST", `${section.api}/${item.id}/log`, { kind: "foto", data: { aantal: n } }).catch(() => undefined);
      onChanged();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }
  async function setPhoto(fileId: string) {
    await api.request("PATCH", `${section.api}/${item.id}`, { data: { foto: fileId } }).catch((e) => toast(errorText(e), { kind: "error" }));
    onChanged();
  }
  return (
    <>
      <h3>{t("thuis.files")}</h3>
      <div className="thuis-actions">
        <input ref={input} type="file" multiple hidden onChange={(e) => void upload(e.target.files)} />
        <Button icon="upload" busy={busy} onClick={() => input.current?.click()}>
          {t("thuis.upload")}
        </Button>{" "}
        {item.folder_id && (
          <Link to={`/map/${item.folder_id}`} className="btn ghost">
            {t("thuis.openFolder")}
          </Link>
        )}
      </div>
      {files.length === 0 ? (
        <p className="muted">{t("thuis.noFiles")}</p>
      ) : (
        <ul className="thuis-files">
          {files.map((f) => (
            <li key={f.id} className={item.data.foto === f.id ? "current" : undefined}>
              <a href={`/map/${item.folder_id}`} title={f.name}>
                {urls[f.id] ? <img src={urls[f.id]!} alt={f.name} loading="lazy" /> : <span className="thuis-file">{f.name}</span>}
              </a>
              {(f.mime ?? "").startsWith("image/") && (section.kind === "plant" || section.kind === "thing" || section.kind === "recipe" || section.kind === "vehicle") && (
                <Button variant="link" onClick={() => void setPhoto(f.id)}>
                  {t("thuis.setPhoto")}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
