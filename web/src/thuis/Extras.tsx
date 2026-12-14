// Wat elk onderdeel van Thuis eigen heeft (ItemsPage.tsx): de regel onder de naam in de lijst,
// een blok boven de lijst (totalen), een blok bij één ding (verbruik, ingrediënten, …) en het
// overnemen uit LubeLogger, Plant-it of Homebox.

import { type FormEvent, type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { errorText, t } from "../i18n";
import { FolderPicker } from "../FolderPicker";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";
import { dateText, type Item, money, type Section } from "./api";
import { PlantCare } from "./Planten";
import { RecipeExtra } from "./Recipes";

const n = (v: unknown) => (typeof v === "number" ? v : Number(v));

export function ListLine({ section, item }: { section: Section; item: Item }): JSX.Element | null {
  const d = item.data;
  const s = item.summary;
  switch (section.kind) {
    case "vehicle":
      return <>{[d.nummerplaat, s.km ? `${n(s.km).toLocaleString()} km` : null, s.usage_avg ? `${s.usage_avg} l/100 km` : null].filter(Boolean).join(" · ")}</>;
    case "plant":
      return <>{[d.locatie, s.last_water ? t("thuis.plant.lastWater", { date: dateText(String(s.last_water)) }) : t("thuis.plant.neverWater")].filter(Boolean).join(" · ")}</>;
    case "thing":
      return <>{[d.categorie, d.locatie].filter(Boolean).join(" · ")}</>;
    case "chore":
      return <>{[d.ruimte, s.last ? t("thuis.chore.last", { date: dateText(String(s.last)) }) : t("thuis.chore.never")].filter(Boolean).join(" · ")}</>;
    case "cost":
      return <>{[d.categorie, s.month ? t("thuis.cost.perMonth", { amount: money(s.month) }) : null].filter(Boolean).join(" · ")}</>;
    case "recipe":
      return <>{[d.categorie, s.minutes ? t("thuis.recipe.minutes", { n: n(s.minutes) }) : null, d.favoriet ? "★" : null].filter(Boolean).join(" · ")}</>;
    case "document":
      return <>{[d.categorie, d.persoon].filter(Boolean).join(" · ")}</>;
    default:
      return null;
  }
}

interface Totals {
  value?: number;
  count?: number;
  month?: number;
  year?: number;
  categories?: { name: string; value?: number; month?: number }[];
}

export function ListExtra({ section, items, onChanged }: { section: Section; items: Item[] | null; onChanged: () => void }): JSX.Element | null {
  const [totals, setTotals] = useState<Totals | null>(null);
  useEffect(() => {
    if (section.kind !== "thing" && section.kind !== "cost") return;
    api.request<Totals>("GET", `${section.api}/totaal`).then(setTotals, () => setTotals(null));
  }, [section, items]);
  if (section.kind === "thing" && totals?.count) {
    return <p className="thuis-banner">{t("thuis.thing.total", { value: money(totals.value), n: totals.count })}</p>;
  }
  if (section.kind === "cost" && totals?.month) {
    return (
      <div className="thuis-banner">
        <strong>{t("thuis.cost.total", { month: money(totals.month), year: money(totals.year) })}</strong>
        <ul className="thuis-bars">
          {(totals.categories ?? []).map((c) => (
            <li key={c.name}>
              <span>{c.name}</span>
              <span className="thuis-bar" style={{ width: `${Math.max(4, ((c.month ?? 0) / (totals.month || 1)) * 100)}%` }} />
              <span>{money(c.month)}</span>
            </li>
          ))}
        </ul>
      </div>
    );
  }
  if (section.kind === "plant" && items) {
    return <PlantBulk section={section} items={items} onChanged={onChanged} />;
  }
  return null;
}

/** Planten die water of bemesting nodig hebben: aanvinken en in één keer loggen. */
function PlantBulk({ section, items, onChanged }: { section: Section; items: Item[]; onChanged: () => void }): JSX.Element | null {
  const [kind, setKind] = useState<"water" | "bemest">("water");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const dueOf = (k: string) => items.filter((i) => !i.archived && i.next?.key === k && i.next.days_left <= 0);
  const water = dueOf("water");
  const bemest = dueOf("bemest");
  if (!water.length && !bemest.length) return null;
  const current = kind === "bemest" && bemest.length ? "bemest" : water.length ? "water" : "bemest";
  const due = current === "water" ? water : bemest;
  async function go() {
    const picked = [...selected].filter((id) => due.some((i) => i.id === id));
    const ids = picked.length ? picked : due.map((i) => i.id);
    await api.request("POST", `${section.api}/water`, { ids, kind: current }).catch((e) => toast(errorText(e), { kind: "error" }));
    setSelected(new Set());
    onChanged();
  }
  return (
    <div className="thuis-banner">
      {water.length > 0 && bemest.length > 0 && (
        <span className="thuis-actions">
          <Button variant={current === "water" ? "primary" : "ghost"} onClick={() => setKind("water")}>
            💧 {t("thuis.plant.dueWater")} ({water.length})
          </Button>
          <Button variant={current === "bemest" ? "primary" : "ghost"} onClick={() => setKind("bemest")}>
            🌱 {t("thuis.plant.dueBemest")} ({bemest.length})
          </Button>
        </span>
      )}
      <span>
        {current === "water" ? "💧" : "🌱"}{" "}
        {due.map((i) => (
          <label key={i.id} className="thuis-check">
            <input
              type="checkbox"
              checked={selected.has(i.id)}
              onChange={(e) => {
                const next = new Set(selected);
                if (e.target.checked) next.add(i.id);
                else next.delete(i.id);
                setSelected(next);
              }}
            />{" "}
            {i.title}
          </label>
        ))}
      </span>{" "}
      <Button onClick={() => void go()}>{current === "water" ? t("thuis.plant.waterAll") : t("thuis.plant.bemestAll")}</Button>
    </div>
  );
}

interface VehicleStats {
  years: { year: number; fuel: number; other: number; liters: number }[];
  fuel_prices: { at: string; price: number }[];
}

export function ItemExtra({ section, item, onChanged }: { section: Section; item: Item; onChanged: () => void }): JSX.Element | null {
  const s = item.summary;
  const [stats, setStats] = useState<VehicleStats | null>(null);
  useEffect(() => {
    if (section.kind !== "vehicle") return;
    api.request<VehicleStats>("GET", `${section.api}/${item.id}/statistiek`).then(setStats, () => setStats(null));
  }, [section, item]);
  if (section.kind === "vehicle") {
    const max = Math.max(1, ...(stats?.years ?? []).map((y) => y.fuel + y.other));
    return (
      <div className="thuis-stats">
        <div className="thuis-tiles">
          <Tile label={t("thuis.vehicle.km")} value={s.km ? `${n(s.km).toLocaleString()} km` : "—"} />
          <Tile label={t("thuis.vehicle.usage")} value={s.usage_avg ? t("thuis.vehicle.usageValue", { avg: String(s.usage_avg), last: String(s.usage_last) }) : "—"} />
          <Tile label={t("thuis.vehicle.cost")} value={t("thuis.vehicle.costValue", { total: money(s.total_cost), fuel: money(s.fuel_cost), other: money(s.other_cost) })} />
          <Tile label={t("thuis.vehicle.perKm")} value={s.per_km ? money(s.per_km) : "—"} />
          <Tile label={t("thuis.vehicle.pricePerLiter")} value={s.price_per_liter ? money(s.price_per_liter) : "—"} />
        </div>
        {stats && stats.years.length > 0 && (
          <>
            <h3>{t("thuis.vehicle.years")}</h3>
            <ul className="thuis-bars">
              {stats.years.map((y) => (
                <li key={y.year}>
                  <span>{y.year}</span>
                  <span className="thuis-bar-pair" style={{ width: `${((y.fuel + y.other) / max) * 100}%` }}>
                    <span className="thuis-bar" style={{ flex: y.fuel || 0.0001 }} title={`${t("thuis.vehicle.fuel")}: ${money(y.fuel)}`} />
                    <span className="thuis-bar alt" style={{ flex: y.other || 0.0001 }} title={`${t("thuis.vehicle.rest")}: ${money(y.other)}`} />
                  </span>
                  <span>{money(y.fuel + y.other)}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    );
  }
  if (section.kind === "plant") {
    async function log(kind: string) {
      await api.request("POST", `${section.api}/${item.id}/log`, { kind }).catch((e) => toast(errorText(e), { kind: "error" }));
      onChanged();
    }
    return (
      <>
        <div className="thuis-actions">
          <Button variant="primary" onClick={() => void log("water")}>
            <span aria-hidden="true">💧</span> {t("thuis.plant.water")}
          </Button>{" "}
          <Button onClick={() => void log("bemest")}>
            <span aria-hidden="true">🌱</span> {t("thuis.plant.bemest")}
          </Button>{" "}
          <Button onClick={() => void log("sproei")}>
            <span aria-hidden="true">💦</span> {t("thuis.plant.sproei")}
          </Button>
        </div>
        <PlantCare item={item} />
      </>
    );
  }
  if (section.kind === "thing" && s.warranty) {
    return <p className={`thuis-state ${String(s.warranty)}`}>{t(`thuis.thing.warranty.${s.warranty as "ok" | "soon" | "expired"}`, { date: dateText(String(item.data.garantie_tot)) })}</p>;
  }
  if (section.kind === "document" && s.state) {
    return <p className={`thuis-state ${String(s.state)}`}>{t(`thuis.document.state.${s.state as "ok" | "soon" | "expired"}`, { date: dateText(String(item.data.vervalt)) })}</p>;
  }
  if (section.kind === "chore") {
    return (
      <div className="thuis-actions">
        <Button
          variant="primary"
          onClick={() =>
            void api
              .request("POST", `${section.api}/${item.id}/log`, { kind: "gedaan" })
              .then(onChanged, (e) => toast(errorText(e), { kind: "error" }))
          }
        >
          ✓ {t("thuis.chore.done")}
        </Button>
      </div>
    );
  }
  if (section.kind === "cost" && s.next_payment) {
    return <p className="thuis-state ok">{t("thuis.cost.next", { date: dateText(String(s.next_payment)) })}</p>;
  }
  if (section.kind === "recipe") return <RecipeExtra item={item} onChanged={onChanged} />;
  return null;
}

function Tile({ label, value }: { label: string; value: string }): JSX.Element {
  return (
    <div className="thuis-tile">
      <span className="muted">{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

// --- overnemen ------------------------------------------------------------------------------

/** De recepten als zip (met het token: een gewone link heeft dat niet). */
async function exportZip(base: string): Promise<void> {
  try {
    const res = await api.rawRequest(`${base}/export`);
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = "recepten.zip";
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  } catch (e) {
    toast(errorText(e), { kind: "error" });
  }
}

export function ImportButton({ section, onDone, currentId }: { section: Section; onDone: () => void; currentId: string | null }): JSX.Element | null {
  const [open, setOpen] = useState(false);
  if (!["vehicle", "plant", "thing", "recipe"].includes(section.kind)) return null;
  return (
    <>
      <Button icon="download" onClick={() => setOpen(true)}>
        {section.kind === "recipe" ? t("thuis.recipe.importButton") : t("thuis.import")}
      </Button>
      {section.kind === "recipe" && (
        <>
          {" "}
          <Button variant="ghost" onClick={() => void exportZip(section.api)}>
            {t("thuis.recipe.export")}
          </Button>
        </>
      )}
      {open && (
        <ImportDialog
          section={section}
          currentId={currentId}
          onClose={(done) => {
            setOpen(false);
            if (done) onDone();
          }}
        />
      )}
    </>
  );
}

function readFile(file: File): Promise<string> {
  return file.text();
}

function statsText(r: Record<string, unknown>): string {
  return Object.entries(r)
    .map(([k, v]) => `${k}: ${String(v)}`)
    .join(", ");
}

function ImportDialog({ section, currentId, onClose }: { section: Section; currentId: string | null; onClose: (done: boolean) => void }): JSX.Element {
  const user = useCurrentUser();
  const admin = user?.role === "admin";
  const [url, setUrl] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [key, setKey] = useState("");
  const [photos, setPhotos] = useState(true);
  const [csvKind, setCsvKind] = useState("auto");
  const [order, setOrder] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [folder, setFolder] = useState<{ id: string; name: string } | null>(null);
  const [picking, setPicking] = useState(false);

  async function run(work: () => Promise<Record<string, unknown>>) {
    setBusy(true);
    try {
      const r = await work();
      toast(t("thuis.imported", { text: statsText(r) }));
      onClose(true);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }
  const api_ = (path: string, body: unknown) => api.request<Record<string, unknown>>("POST", `${section.api}${path}`, body);

  function submitApi(e: FormEvent) {
    e.preventDefault();
    if (section.kind === "vehicle") void run(() => api_("/import/lubelogger", { url, username, password, api_key: key }));
    else if (section.kind === "plant") void run(() => api_("/import/plantit", { url, api_key: key, photos }));
    else if (section.kind === "recipe") void run(() => api_("/import/url", { url }));
  }
  function submitNextcloud(e: FormEvent) {
    e.preventDefault();
    void run(() => api_("/import/nextcloud", { url, username, password, photos }));
  }
  function submitFolder(e: FormEvent) {
    e.preventDefault();
    if (folder) void run(() => api_("/import/cookbook", { folder_id: folder.id, photos }));
  }
  function submitCsv(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    void run(async () => {
      const text = await readFile(file);
      if (section.kind === "vehicle") return api_(`/${currentId}/import/csv`, { text, kind: csvKind, order });
      if (section.kind === "plant") return api_("/import/csv", { text });
      return api_("/import/csv", { text });
    });
  }

  const title =
    section.kind === "vehicle" ? t("thuis.vehicle.importTitle") : section.kind === "plant" ? t("thuis.plant.importTitle") : section.kind === "thing" ? t("thuis.thing.importTitle") : t("thuis.recipe.importButton");
  return (
    <Dialog title={title} onClose={() => onClose(false)}>
      {section.kind === "recipe" && (
        <>
          <form className="thuis-form" onSubmit={submitApi}>
            <h3>{t("thuis.recipe.fromUrl")}</h3>
            <Field label={t("thuis.recipe.url")}>{(p) => <input {...p} type="url" required value={url} onChange={(e) => setUrl(e.target.value)} data-autofocus />}</Field>
            <Button type="submit" variant="primary" busy={busy}>
              {t("thuis.import")}
            </Button>
          </form>
          <form className="thuis-form" onSubmit={submitFolder}>
            <h3>{t("thuis.recipe.cookbookFolder")}</h3>
            <p className="muted">{t("thuis.recipe.cookbookFolderHelp")}</p>
            <div>
              <Button onClick={() => setPicking(true)}>{folder ? folder.name : t("thuis.recipe.pickFolder")}</Button>
            </div>
            <label className="thuis-check">
              <input type="checkbox" checked={photos} onChange={(e) => setPhotos(e.target.checked)} /> {t("thuis.recipe.withPhotos")}
            </label>
            <Button type="submit" busy={busy} disabled={!folder}>
              {t("thuis.import")}
            </Button>
          </form>
          {picking && (
            <FolderPicker
              title={t("thuis.recipe.pickFolder")}
              action={t("thuis.recipe.pickHere")}
              startId={null}
              onPick={(id, node) => {
                setFolder({ id, name: node.name });
                setPicking(false);
              }}
              onClose={() => setPicking(false)}
            />
          )}
          <form className="thuis-form" onSubmit={submitNextcloud}>
            <h3>{t("thuis.recipe.cookbookApi")}</h3>
            {!admin && <p className="muted">{t("thuis.vehicle.adminOnly")}</p>}
            <Field label={t("thuis.recipe.nextcloudUrl")}>{(p) => <input {...p} type="url" required value={url} onChange={(e) => setUrl(e.target.value)} disabled={!admin} />}</Field>
            <Field label={t("thuis.vehicle.username")}>{(p) => <input {...p} required value={username} autoComplete="off" onChange={(e) => setUsername(e.target.value)} disabled={!admin} />}</Field>
            <Field label={t("thuis.recipe.appPassword")}>
              {(p) => <input {...p} type="password" required autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} disabled={!admin} />}
            </Field>
            <Button type="submit" busy={busy} disabled={!admin}>
              {t("thuis.import")}
            </Button>
          </form>
        </>
      )}
      {(section.kind === "vehicle" || section.kind === "plant") && (
        <form className="thuis-form" onSubmit={submitApi}>
          <h3>{section.kind === "vehicle" ? t("thuis.vehicle.importApi") : t("thuis.plant.importApi")}</h3>
          {!admin && <p className="muted">{t("thuis.vehicle.adminOnly")}</p>}
          <Field label={section.kind === "vehicle" ? t("thuis.vehicle.url") : t("thuis.plant.url")}>
            {(p) => <input {...p} type="url" required value={url} onChange={(e) => setUrl(e.target.value)} disabled={!admin} />}
          </Field>
          {section.kind === "vehicle" && (
            <>
              <Field label={t("thuis.vehicle.username")}>{(p) => <input {...p} value={username} autoComplete="off" onChange={(e) => setUsername(e.target.value)} disabled={!admin} />}</Field>
              <Field label={t("thuis.vehicle.password")}>{(p) => <input {...p} type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} disabled={!admin} />}</Field>
            </>
          )}
          <Field label={section.kind === "vehicle" ? t("thuis.vehicle.apiKey") : t("thuis.plant.apiKey")}>
            {(p) => <input {...p} type="password" autoComplete="off" required={section.kind === "plant"} value={key} onChange={(e) => setKey(e.target.value)} disabled={!admin} />}
          </Field>
          {section.kind === "plant" && (
            <label className="thuis-check">
              <input type="checkbox" checked={photos} onChange={(e) => setPhotos(e.target.checked)} /> {t("thuis.plant.photos")}
            </label>
          )}
          <Button type="submit" variant="primary" busy={busy} disabled={!admin}>
            {t("thuis.import")}
          </Button>
        </form>
      )}
      {(section.kind === "plant" || section.kind === "thing" || (section.kind === "vehicle" && currentId)) && (
        <form className="thuis-form" onSubmit={submitCsv}>
          <h3>{section.kind === "vehicle" ? t("thuis.vehicle.importCsv") : section.kind === "plant" ? t("thuis.plant.importCsv") : t("thuis.thing.importText")}</h3>
          <Field label={t("thuis.vehicle.file")}>{(p) => <input {...p} type="file" accept=".csv,text/csv" required onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}</Field>
          {section.kind === "vehicle" && (
            <>
              <Field label={t("thuis.vehicle.csvKind")}>
                {(p) => (
                  <select {...p} value={csvKind} onChange={(e) => setCsvKind(e.target.value)}>
                    <option value="auto">{t("thuis.vehicle.csvAuto")}</option>
                    {["tank", "onderhoud", "herstelling", "upgrade", "kost", "km"].map((k) => (
                      <option key={k} value={k}>
                        {t(`thuis.logs.${k as "tank"}`)}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
              <Field label={t("thuis.vehicle.order")}>
                {(p) => (
                  <select {...p} value={order} onChange={(e) => setOrder(e.target.value)}>
                    <option value="">{t("thuis.vehicle.orderAuto")}</option>
                    <option value="dmy">31/12/2026</option>
                    <option value="mdy">12/31/2026</option>
                  </select>
                )}
              </Field>
            </>
          )}
          <Button type="submit" busy={busy}>
            {t("thuis.import")}
          </Button>
        </form>
      )}
    </Dialog>
  );
}
