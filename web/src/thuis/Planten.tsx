// Thuis → Planten (plugin thuis-planten, docs/thuis.md): wat Planten meer heeft dan Plant-it.
// Het dagboek van alle planten (filteren op plant, soort en periode), het overzicht (tellingen),
// de plantengids (ingebouwd, vult lege velden in), de verzorgingskaart van één plant met tip en
// groei, en de CSV-export.

import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, locale, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  CHOICES,
  choiceLabel,
  dateText,
  type Item,
  label,
  type LogEntry,
  logLabel,
  SECTIONS,
} from "./api";

const P = "/api/v1/thuis/planten";

export interface GuideSpecies {
  id: string;
  latijn: string;
  nl: string;
  en: string;
  familie: string;
  water: number;
  bemest: number;
  licht: string;
  vochtigheid: number;
  temp_min: number;
  temp_max: number;
  giftig: string;
  winterrust: boolean;
  tip_nl: string;
  tip_en: string;
  synoniemen: string[];
}

/** De velden van een plant die de gids invult (zoals plantgids.Soort.fields in de API). */
export function guideFields(s: GuideSpecies): Record<string, string | boolean> {
  return {
    latijn: s.latijn,
    familie: s.familie,
    geslacht: s.latijn.split(" ")[0],
    synoniemen: s.synoniemen.join("\n"),
    water_dagen: String(s.water),
    bemest_dagen: String(s.bemest),
    licht: s.licht,
    vochtigheid: String(s.vochtigheid),
    temp_min: String(s.temp_min),
    temp_max: String(s.temp_max),
    giftig: s.giftig,
    winterrust: s.winterrust,
  };
}

const nameOf = (s: GuideSpecies) => (locale() === "en" ? s.en : s.nl);

/** Zoeken in de plantengids; "Gebruiken" vult de lege velden van het formulier. */
export function GuidePicker({
  onPick,
}: {
  onPick: (s: GuideSpecies) => void;
}): JSX.Element {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<GuideSpecies[] | null>(null);
  useEffect(() => {
    if (q.trim().length < 2) {
      setItems(null);
      return;
    }
    const timer = setTimeout(() => {
      api
        .request<{
          items: GuideSpecies[];
        }>("GET", `${P}/gids?q=${encodeURIComponent(q.trim())}`)
        .then(
          (r) => setItems(r.items.slice(0, 8)),
          () => setItems([]),
        );
    }, 250);
    return () => clearTimeout(timer);
  }, [q]);
  return (
    <div className="thuis-guide">
      <Field label={t("thuis.plant.guide")}>
        {(p) => (
          <input
            {...p}
            type="search"
            placeholder={t("thuis.plant.guideSearch")}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        )}
      </Field>
      {items?.length === 0 && (
        <p className="muted">{t("thuis.plant.guideNone")}</p>
      )}
      {items && items.length > 0 && (
        <ul className="thuis-list">
          {items.map((s) => (
            <li key={s.id}>
              <span className="thuis-grow">
                <strong>{nameOf(s)}</strong>{" "}
                <em className="muted">{s.latijn}</em>
                <span className="muted">
                  {" "}
                  · 💧 {s.water} · {choiceLabel("licht", s.licht)}
                  {s.giftig === "ja"
                    ? ` · ⚠ ${t("thuis.plant.toxicWarn")}`
                    : ""}
                </span>
              </span>
              <Button
                onClick={() => {
                  onPick(s);
                  setQ("");
                  toast(t("thuis.plant.guideFilled", { name: nameOf(s) }));
                }}
              >
                {t("thuis.plant.guideUse")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      <p className="muted thuis-small">{t("thuis.plant.guideHint")}</p>
    </div>
  );
}

/** De verzorging van één plant: licht, vochtigheid, temperatuur, giftig, de tip en de groei. */
export function PlantCare({ item }: { item: Item }): JSX.Element | null {
  const d = item.data;
  const s = item.summary as {
    tip?: { nl: string; en: string };
    growth?: { at: string; cm: number }[];
  };
  const bits: string[] = [];
  if (d.licht)
    bits.push(
      `☀ ${(CHOICES.licht ?? []).includes(String(d.licht)) ? choiceLabel("licht", String(d.licht)) : String(d.licht)}`,
    );
  if (d.vochtigheid) bits.push(`💦 ${String(d.vochtigheid)}%`);
  if (d.temp_min !== undefined || d.temp_max !== undefined)
    bits.push(`🌡 ${d.temp_min ?? "?"}–${d.temp_max ?? "?"} °C`);
  if (d.ph_min !== undefined || d.ph_max !== undefined)
    bits.push(`pH ${d.ph_min ?? "?"}–${d.ph_max ?? "?"}`);
  const growth = s.growth ?? [];
  const max = Math.max(1, ...growth.map((g) => g.cm));
  if (
    !bits.length &&
    !s.tip &&
    d.giftig !== "ja" &&
    d.giftig !== "licht" &&
    growth.length === 0
  )
    return null;
  return (
    <div className="thuis-care">
      {bits.length > 0 && (
        <p className="thuis-banner">
          <strong>{t("thuis.plant.care")}:</strong> {bits.join(" · ")}
        </p>
      )}
      {(d.giftig === "ja" || d.giftig === "licht") && (
        <p className="thuis-state expired">
          ⚠{" "}
          {d.giftig === "ja"
            ? t("thuis.plant.toxicWarn")
            : `${t("thuis.plant.toxicWarn")} (${choiceLabel("giftig", "licht")})`}
        </p>
      )}
      {s.tip && (
        <p className="thuis-state ok">
          💡 {t("thuis.plant.tip")}: {locale() === "en" ? s.tip.en : s.tip.nl}
        </p>
      )}
      {growth.length > 0 && (
        <>
          <h3>{t("thuis.plant.growth")}</h3>
          <div
            className="thuis-chart thuis-chart-small"
            role="img"
            aria-label={growth
              .map((g) => `${dateText(g.at)}: ${t("thuis.plant.cm", { n: fmt.number(g.cm) })}`)
              .join(", ")}
          >
            {growth.map((g) => (
              <span
                key={g.at + g.cm}
                className="thuis-col"
                style={{ height: `${(g.cm / max) * 100}%` }}
                title={`${dateText(g.at)}: ${t("thuis.plant.cm", { n: fmt.number(g.cm) })}`}
              />
            ))}
          </div>
          <p className="muted thuis-small">
            {t("thuis.plant.growthRange", {
              from: fmt.number(growth[0].cm),
              to: fmt.number(growth[growth.length - 1].cm),
            })}
          </p>
        </>
      )}
    </div>
  );
}

type DiaryEntry = LogEntry & { plant: string };

/** Het dagboek van alle planten, zoals de gebeurtenissenlijst van Plant-it. */
export function PlantDiary(): JSX.Element {
  const [plants, setPlants] = useState<Item[]>([]);
  const [plant, setPlant] = useState("");
  const [kind, setKind] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [items, setItems] = useState<DiaryEntry[] | null>(null);
  useEffect(() => {
    api.request<{ items: Item[] }>("GET", P).then(
      (r) => setPlants(r.items),
      () => setPlants([]),
    );
  }, []);
  useEffect(() => {
    const q = new URLSearchParams();
    if (plant) q.set("plant", plant);
    if (kind) q.set("soort", kind);
    if (from) q.set("van", from);
    if (to) q.set("tot", to);
    setItems(null);
    api.request<{ items: DiaryEntry[] }>("GET", `${P}/dagboek?${q}`).then(
      (r) => setItems(r.items),
      (e) => {
        toast(errorText(e), { kind: "error" });
        setItems([]);
      },
    );
  }, [plant, kind, from, to]);
  const kinds = Object.keys(SECTIONS.planten.logs).concat("foto");
  return (
    <section className="thuis-detail">
      <div className="thuis-grid thuis-filters">
        <Field label={t("thuis.plant.plant")}>
          {(p) => (
            <select
              {...p}
              value={plant}
              onChange={(e) => setPlant(e.target.value)}
            >
              <option value="">{t("thuis.plant.allPlants")}</option>
              {plants.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.title}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("thuis.kind")}>
          {(p) => (
            <select
              {...p}
              value={kind}
              onChange={(e) => setKind(e.target.value)}
            >
              <option value="">{t("thuis.plant.allKinds")}</option>
              {kinds.map((k) => (
                <option key={k} value={k}>
                  {logLabel(k)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("thuis.plant.from")}>
          {(p) => (
            <input
              {...p}
              type="date"
              value={from}
              onChange={(e) => setFrom(e.target.value)}
            />
          )}
        </Field>
        <Field label={t("thuis.plant.to")}>
          {(p) => (
            <input
              {...p}
              type="date"
              value={to}
              onChange={(e) => setTo(e.target.value)}
            />
          )}
        </Field>
      </div>
      {items === null ? (
        <Spinner />
      ) : items.length === 0 ? (
        <p className="muted">{t("thuis.plant.noDiary")}</p>
      ) : (
        <div className="thuis-table-wrap">
          <table className="thuis-table">
            <thead>
              <tr>
                <th>{t("thuis.date")}</th>
                <th>{t("thuis.plant.plant")}</th>
                <th>{t("thuis.kind")}</th>
                <th>{t("thuis.details")}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((x) => (
                <tr key={x.id}>
                  <td>{dateText(x.at)}</td>
                  <td>
                    <Link to={`/thuis/planten/${x.item_id}`}>{x.plant}</Link>
                  </td>
                  <td>{logLabel(x.kind)}</td>
                  <td>
                    {Object.entries(x.data)
                      .filter(([k]) => k !== "node")
                      .map(
                        ([k, v]) =>
                          `${label(k)}: ${typeof v === "number" ? fmt.number(v) : String(v)}`,
                      )
                      .join(" · ")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

interface Overview {
  plants: number;
  active: number;
  states: Record<string, number>;
  places: Record<string, number>;
  species: number;
  toxic: number;
  logs: Record<string, number>;
  logs_30d: Record<string, number>;
  photos: number;
  total_logs: number;
}

/** Tellingen over alle planten (zoals de statistiek van Plant-it, en meer). */
export function PlantOverview(): JSX.Element {
  const [o, setO] = useState<Overview | null>(null);
  useEffect(() => {
    api
      .request<Overview>("GET", `${P}/overzicht`)
      .then(setO, (e) => toast(errorText(e), { kind: "error" }));
  }, []);
  if (!o) return <Spinner />;
  if (!o.plants)
    return (
      <EmptyState icon="list" title={t("thuis.sections.planten")}>
        {t("thuis.empty.plant")}
      </EmptyState>
    );
  const kinds = Object.keys(o.logs)
    .filter((k) => k !== "foto")
    .sort((a, b) => (o.logs[b] ?? 0) - (o.logs[a] ?? 0));
  const maxKind = Math.max(1, ...kinds.map((k) => o.logs[k] ?? 0));
  const maxPlace = Math.max(1, ...Object.values(o.places));
  const stateName = (s: string) =>
    (CHOICES.status ?? []).includes(s)
      ? choiceLabel("status", s)
      : s === "archief"
        ? t("thuis.archived")
        : s;
  return (
    <section className="thuis-detail">
      <div className="thuis-tiles">
        <Tile
          label={t("thuis.plant.statPlants")}
          value={`${o.active} / ${o.plants}`}
        />
        <Tile label={t("thuis.plant.statSpecies")} value={String(o.species)} />
        <Tile label={t("thuis.plant.statLogs")} value={String(o.total_logs)} />
        <Tile label={t("thuis.plant.statPhotos")} value={String(o.photos)} />
        <Tile label={t("thuis.plant.statToxic")} value={String(o.toxic)} />
      </div>
      <h3>{t("thuis.plant.perState")}</h3>
      <p>
        {Object.entries(o.states)
          .map(([k, v]) => `${stateName(k)}: ${v}`)
          .join(" · ")}
      </p>
      {Object.keys(o.places).length > 0 && (
        <>
          <h3>{t("thuis.plant.perPlace")}</h3>
          <ul className="thuis-bars">
            {Object.entries(o.places).map(([k, v]) => (
              <li key={k}>
                <span>{k === "-" ? t("thuis.plant.noPlace") : k}</span>
                <span
                  className="thuis-bar"
                  style={{ width: `${Math.max(4, (v / maxPlace) * 100)}%` }}
                />
                <span>{v}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {kinds.length > 0 && (
        <>
          <h3>{t("thuis.plant.perKind")}</h3>
          <ul className="thuis-bars">
            {kinds.map((k) => (
              <li key={k}>
                <span>{logLabel(k)}</span>
                <span
                  className="thuis-bar"
                  style={{
                    width: `${Math.max(4, ((o.logs[k] ?? 0) / maxKind) * 100)}%`,
                  }}
                />
                <span>
                  {o.logs_30d[k] ?? 0} / {o.logs[k]}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function Tile({
  label: l,
  value,
}: {
  label: string;
  value: string;
}): JSX.Element {
  return (
    <div className="thuis-tile">
      <span className="muted">{l}</span>
      <strong>{value}</strong>
    </div>
  );
}

/** Alle planten als CSV (met het token: een gewone link heeft dat niet). */
export async function exportPlants(): Promise<void> {
  try {
    const res = await api.rawRequest(`${P}/export.csv`);
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = "planten.csv";
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  } catch (e) {
    toast(errorText(e), { kind: "error" });
  }
}
