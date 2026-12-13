// Thuis (plugins thuis-*, docs/thuis.md): de gedeelde types, de velden per soort en de adressen
// van de API. Elk onderdeel (voertuigen, planten, …) is een configuratie voor ItemsPage.tsx.

import { api } from "../api";
import { type MessageKey, t } from "../i18n";

export type FieldType = "text" | "long" | "number" | "date" | "bool" | "list" | "url" | "choice";

export interface FieldDef {
  key: string;
  type: FieldType;
  /** Keuzes (type choice): waarde → sleutel in thuis.choices.<choices> */
  choices?: string;
  /** Breed (een hele rij in het formulier) */
  wide?: boolean;
}

export interface Item {
  id: string;
  kind: string;
  title: string;
  data: Record<string, unknown>;
  folder_id: string | null;
  archived: boolean;
  source: string | null;
  created_at: string;
  updated_at: string;
  summary: Record<string, unknown>;
  next: Reminder | null;
  logs?: LogEntry[];
  reminders?: Reminder[];
  files?: FileRef[];
}

export interface LogEntry {
  id: string;
  item_id: string;
  kind: string;
  at: string;
  value: number | null;
  data: Record<string, unknown>;
  source: string | null;
}

export interface Reminder {
  id: string;
  item_id: string | null;
  plugin: string;
  key: string | null;
  title: string;
  due: string;
  every: number | null;
  unit: "day" | "week" | "month" | "year";
  lead_days: number;
  notes: string;
  active: boolean;
  done_at: string | null;
  days_left: number;
}

export interface FileRef {
  id: string;
  name: string;
  mime: string | null;
  size: number;
}

export interface Section {
  /** Het stuk van het adres: /thuis/<id> */
  id: "voertuigen" | "planten" | "inventaris" | "onderhoud" | "kosten" | "recepten" | "documenten";
  plugin: string;
  kind: string;
  api: string;
  fields: FieldDef[];
  /** Soorten van een log en hun velden */
  logs: Record<string, FieldDef[]>;
  /** Heeft foto's/bestanden (een map in Bestanden) */
  files: boolean;
}

const f = (key: string, type: FieldType = "text", extra: Partial<FieldDef> = {}): FieldDef => ({ key, type, ...extra });

export const SECTIONS: Record<Section["id"], Section> = {
  voertuigen: {
    id: "voertuigen",
    plugin: "thuis-voertuigen",
    kind: "vehicle",
    api: "/api/v1/thuis/voertuigen",
    files: true,
    fields: [
      f("merk"),
      f("model"),
      f("bouwjaar", "number"),
      f("nummerplaat"),
      f("brandstof", "choice", { choices: "brandstof" }),
      f("kleur"),
      f("vin"),
      f("km_start", "number"),
      f("aankoopdatum", "date"),
      f("aankoopprijs", "number"),
      f("keuring_tot", "date"),
      f("verzekeraar"),
      f("polis"),
      f("verzekering_tot", "date"),
      f("onderhoud_elke_maanden", "number"),
      f("onderhoud_elke_km", "number"),
      f("bandenmaat"),
      f("labels", "list"),
      f("notities", "long", { wide: true }),
    ],
    logs: {
      tank: [f("km", "number"), f("liters", "number"), f("prijs", "number"), f("vol", "bool"), f("station"), f("notities")],
      onderhoud: [f("omschrijving"), f("km", "number"), f("kost", "number"), f("garage"), f("notities")],
      herstelling: [f("omschrijving"), f("km", "number"), f("kost", "number"), f("garage"), f("notities")],
      upgrade: [f("omschrijving"), f("km", "number"), f("kost", "number"), f("notities")],
      kost: [f("omschrijving"), f("kost", "number"), f("notities")],
      km: [f("km", "number"), f("notities")],
    },
  },
  planten: {
    id: "planten",
    plugin: "thuis-planten",
    kind: "plant",
    api: "/api/v1/thuis/planten",
    files: true,
    fields: [
      f("soort"),
      f("latijn"),
      f("status", "choice", { choices: "status" }),
      f("locatie"),
      f("water_dagen", "number"),
      f("bemest_dagen", "number"),
      f("sproei_dagen", "number"),
      f("verpot_maanden", "number"),
      f("winterrust", "bool"),
      f("licht", "choice", { choices: "licht" }),
      f("vochtigheid", "number"),
      f("temp_min", "number"),
      f("temp_max", "number"),
      f("ph_min", "number"),
      f("ph_max", "number"),
      f("giftig", "choice", { choices: "giftig" }),
      f("familie"),
      f("geslacht"),
      f("pot"),
      f("aangekocht", "date"),
      f("einddatum", "date"),
      f("prijs", "number"),
      f("winkel"),
      f("synoniemen", "list"),
      f("labels", "list"),
      f("notities", "long", { wide: true }),
    ],
    logs: {
      water: [f("notitie")],
      bemest: [f("notitie")],
      sproei: [f("notitie")],
      verpot: [f("notitie")],
      verplant: [f("notitie")],
      snoei: [f("notitie")],
      behandel: [f("notitie")],
      biostimuleer: [f("notitie")],
      water_ververs: [f("notitie")],
      zaai: [f("notitie")],
      stek: [f("notitie")],
      meting: [f("hoogte", "number"), f("notitie")],
      observatie: [f("notitie", "long")],
      notitie: [f("notitie", "long")],
    },
  },
  inventaris: {
    id: "inventaris",
    plugin: "thuis-inventaris",
    kind: "thing",
    api: "/api/v1/thuis/inventaris",
    files: true,
    fields: [
      f("categorie"),
      f("locatie"),
      f("merk"),
      f("model"),
      f("serienummer"),
      f("aantal", "number"),
      f("aankoopdatum", "date"),
      f("prijs", "number"),
      f("winkel"),
      f("garantie_tot", "date"),
      f("waarde", "number"),
      f("url", "url"),
      f("labels", "list"),
      f("notities", "long", { wide: true }),
    ],
    logs: {
      onderhoud: [f("omschrijving"), f("kost", "number")],
      herstelling: [f("omschrijving"), f("kost", "number")],
      notitie: [f("notitie", "long")],
    },
  },
  onderhoud: {
    id: "onderhoud",
    plugin: "thuis-onderhoud",
    kind: "chore",
    api: "/api/v1/thuis/onderhoud",
    files: false,
    fields: [
      f("ruimte"),
      f("elke", "number"),
      f("eenheid", "choice", { choices: "eenheid" }),
      f("start", "date"),
      f("uitvoerder"),
      f("kost", "number"),
      f("labels", "list"),
      f("omschrijving", "long", { wide: true }),
    ],
    logs: { gedaan: [f("kost", "number"), f("notitie")] },
  },
  kosten: {
    id: "kosten",
    plugin: "thuis-kosten",
    kind: "cost",
    api: "/api/v1/thuis/kosten",
    files: false,
    fields: [
      f("aanbieder"),
      f("categorie"),
      f("bedrag", "number"),
      f("periode", "choice", { choices: "periode" }),
      f("volgende_betaling", "date"),
      f("herinner", "bool"),
      f("contract_einde", "date"),
      f("opzeg_dagen", "number"),
      f("betaalwijze"),
      f("klantnummer"),
      f("url", "url"),
      f("actief", "bool"),
      f("notities", "long", { wide: true }),
    ],
    logs: { betaald: [f("bedrag", "number"), f("notitie")], prijswijziging: [f("bedrag", "number"), f("notitie")] },
  },
  recepten: {
    id: "recepten",
    plugin: "thuis-recepten",
    kind: "recipe",
    api: "/api/v1/thuis/recepten",
    files: true,
    fields: [
      f("porties", "number"),
      f("voorbereiding_min", "number"),
      f("bereiding_min", "number"),
      f("totaal_min", "number"),
      f("categorie"),
      f("beoordeling", "number"),
      f("favoriet", "bool"),
      f("bron", "url"),
      f("foto_url", "url"),
      f("labels", "list"),
      f("ingredienten", "list", { wide: true }),
      f("stappen", "long", { wide: true }),
      f("gereedschap", "list", { wide: true }),
      f("voeding", "list", { wide: true }),
      f("notities", "long", { wide: true }),
    ],
    logs: { gekookt: [f("notitie")] },
  },
  documenten: {
    id: "documenten",
    plugin: "thuis-documenten",
    kind: "document",
    api: "/api/v1/thuis/documenten",
    files: true,
    fields: [
      f("categorie"),
      f("nummer"),
      f("uitgever"),
      f("persoon"),
      f("datum", "date"),
      f("vervalt", "date"),
      f("herinner_dagen", "number"),
      f("labels", "list"),
      f("notities", "long", { wide: true }),
    ],
    logs: {},
  },
};

export function label(key: string): string {
  return t(`thuis.f.${key}` as MessageKey);
}

export function choiceLabel(group: string, value: string): string {
  return t(`thuis.choices.${group}.${value}` as MessageKey);
}

export function logLabel(kind: string): string {
  return t(`thuis.logs.${kind}` as MessageKey);
}

/** De lijst van keuzes van een keuzeveld (de sleutels van het woordenboek). */
export const CHOICES: Record<string, string[]> = {
  brandstof: ["benzine", "diesel", "elektrisch", "hybride", "lpg", "cng"],
  eenheid: ["day", "week", "month", "year"],
  periode: ["week", "maand", "kwartaal", "halfjaar", "jaar"],
  moment: ["ontbijt", "middag", "avond"],
  soort_meter: ["stroom_afname", "stroom_injectie", "gas", "water", "vermogen", "teller"],
  licht: ["zon", "helder", "halfschaduw", "schaduw"],
  status: ["gekocht", "geplant", "levend", "geschonken", "dood"],
  giftig: ["ja", "licht", "nee"],
};

/** Een waarde om te tonen. */
export function show(def: FieldDef, value: unknown): string {
  if (value === null || value === undefined || value === "") return "";
  if (def.type === "bool") return value ? "✓" : "✗";
  if (def.type === "list") return (value as string[]).join(", ");
  // Een keuzeveld met een oude vrije tekst (bv. licht van vóór de keuzes): de tekst zelf
  if (def.type === "choice" && def.choices) return (CHOICES[def.choices] ?? []).includes(String(value)) ? choiceLabel(def.choices, String(value)) : String(value);
  if (def.type === "date") return dateText(String(value));
  return String(value);
}

export function dateText(iso: string): string {
  const d = new Date(`${iso.slice(0, 10)}T12:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

export function money(n: unknown): string {
  const v = Number(n);
  if (!Number.isFinite(v)) return "";
  return v.toLocaleString(undefined, { style: "currency", currency: "EUR" });
}

/** Het formulier → de velden voor de API (lege velden: null, zodat ze weggaan). */
export function formData(defs: FieldDef[], values: Record<string, string | boolean>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const d of defs) {
    const v = values[d.key];
    if (d.type === "bool") out[d.key] = !!v;
    else if (d.type === "list") out[d.key] = String(v ?? "").split("\n").map((s) => s.trim()).filter(Boolean);
    else out[d.key] = v === "" || v === undefined ? null : v;
  }
  return out;
}

export function formValues(defs: FieldDef[], data: Record<string, unknown>): Record<string, string | boolean> {
  const out: Record<string, string | boolean> = {};
  for (const d of defs) {
    const v = data[d.key];
    if (d.type === "bool") out[d.key] = v === undefined ? d.key === "actief" || d.key === "vol" : !!v;
    else if (d.type === "list") out[d.key] = Array.isArray(v) ? v.join("\n") : "";
    else out[d.key] = v === undefined || v === null ? "" : String(v);
  }
  return out;
}

export function dueText(r: Pick<Reminder, "days_left">): string {
  if (r.days_left === 0) return t("thuis.reminders.today");
  if (r.days_left < 0) return t("thuis.reminders.late", { n: -r.days_left });
  return t("thuis.reminders.inDays", { n: r.days_left });
}

export async function uploadTo(folderId: string, files: File[]): Promise<number> {
  let n = 0;
  for (const file of files) {
    await api.putBlob(`/api/v1/files/${folderId}/upload?name=${encodeURIComponent(file.name)}&mtime=${file.lastModified}`, file);
    n++;
  }
  return n;
}

export async function thumbs(ids: string[]): Promise<Record<string, string | null>> {
  if (!ids.length) return {};
  const r = await api.request<Record<string, { thumb: string | null; large: string | null }>>("POST", "/api/v1/previews", { node_ids: ids });
  return Object.fromEntries(Object.entries(r).map(([k, v]) => [k, v.thumb]));
}

export function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
