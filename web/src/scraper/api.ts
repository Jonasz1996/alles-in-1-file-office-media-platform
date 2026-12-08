// De webscraper (plugin webscraper, docs/webscraper.md): types en kleine hulpjes, los te testen.

import { api } from "../api";
import { type MessageKey, t } from "../i18n";

export const API = "/api/v1/webscraper";

export interface FieldSpec {
  name: string;
  selector: string;
  /** text, html, href, src of de naam van een ander attribuut */
  attr: string;
  regex: string;
  all: boolean;
  key: boolean;
}

export interface Header {
  name: string;
  value: string;
}

export interface Job {
  id: string;
  name: string;
  urls: string[];
  /** sitemap: regels zoals WebScraper.io, de selectors staan in fields (sitemap.ts) */
  source: "html" | "json" | "sitemap";
  method: "GET" | "POST";
  body: string;
  item: string;
  /** Bij een sitemap: de selectors van WebScraper.io (SitemapSelector) */
  fields: FieldSpec[];
  next: string;
  max_pages: number;
  detail_field: string;
  detail_fields: FieldSpec[];
  delay_ms: number;
  interval_min: number | null;
  notify: "none" | "new" | "all";
  webhook: string;
  keep: number;
  paused: boolean;
  feed: boolean;
  created_at: string;
  updated_at: string;
  next_run_at: string | null;
  running: boolean;
  last_run_at: string | null;
  last_ok_at: string | null;
  last_status: string | null;
  last_error: string | null;
  last_new: number;
  seen_at: string | null;
  items: number;
  unseen: number;
  /** Alleen bij één opdracht (GET /jobs/{id}) */
  headers?: Header[];
}

export type Value = string | string[];
export type Values = Record<string, Value>;

export interface Item {
  id: string;
  data: Values;
  detail: Values;
  prev: Values | null;
  url: string;
  first_seen: string;
  last_seen: string;
  changed_at: string | null;
  new: boolean;
  gone: boolean;
}

export interface Run {
  id: string;
  started_at: string;
  finished_at: string | null;
  status: string;
  manual: boolean;
  pages: number;
  found: number;
  new: number;
  changed: number;
  gone: number;
  error: string | null;
}

export interface Suggestion {
  selector: string;
  count: number;
  sample: string;
}

export interface Preview {
  error: string | null;
  kind: "html" | "json" | null;
  title: string;
  items: Values[];
  count: number;
  found: number;
  next_url: string | null;
  suggestions: { items: Suggestion[]; fields: FieldSpec[] } | null;
  detail: Values | null;
}

/** De keuzes bij "Ophalen" (minuten); null = alleen met de hand. */
export const INTERVALS = [15, 30, 60, 180, 360, 720, 1440, 10080];
/** De keuzes bij "Bewaren" (items). */
export const KEEPS = [100, 500, 1000, 5000, 20000];
export const ATTRS = ["text", "html", "href", "src"] as const;

export function intervalLabel(minutes: number | null): string {
  if (!minutes) return t("webscraper.when.manual");
  return INTERVALS.includes(minutes) ? t(`webscraper.when.m${minutes}` as MessageKey) : t("webscraper.when.custom", { n: minutes });
}

const ERRORS = ["unreachable", "too_big", "private", "kind", "not_json", "empty", "full", "detail", "internal", "stopped", "no_table"];

/** De tekst bij een foutcode van een run ("status_404" → "De website antwoordt met fout 404"). */
export function errorLabel(code: string): string {
  const status = /status_(\d+)$/.exec(code);
  if (code.startsWith("webhook_")) return status ? `${t("webscraper.err.webhook")} (${status[1]})` : t("webscraper.err.webhook");
  if (status) return t("webscraper.err.status", { code: status[1] });
  return ERRORS.includes(code) ? t(`webscraper.err.${code}` as MessageKey) : t("webscraper.err.unknown");
}

const STATUSES = ["running", "ok", "partial", "failed", "empty"];
export function statusLabel(status: string): string {
  return STATUSES.includes(status) ? t(`webscraper.status.${status}` as MessageKey) : status;
}

/** Alleen http(s) als link (geen javascript:). */
export function safeUrl(value: string): string | null {
  return /^https?:\/\//i.test(value) ? value : null;
}

/** Een adres kort: de host en het begin van het pad. */
export function shortUrl(value: string, max = 48): string {
  let text = value;
  try {
    const u = new URL(value);
    text = u.host + (u.pathname === "/" ? "" : u.pathname) + u.search;
  } catch {
    /* geen geldig adres: zoals het is */
  }
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

/** Een waarde als tekst (een lijst met komma's). */
export function show(value: Value | undefined | null): string {
  if (Array.isArray(value)) return value.join(", ");
  return value ?? "";
}

export function headersText(headers: Header[] | undefined): string {
  return (headers ?? []).map((h) => `${h.name}: ${h.value}`).join("\n");
}

/** De adressen uit het tekstvak: één per regel, zonder lege regels. */
export function urlLines(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

export function blankField(name = ""): FieldSpec {
  return { name, selector: "", attr: "text", regex: "", all: false, key: false };
}

/** Velden zonder naam tellen niet mee (een lege regel onderaan). */
export function namedFields(fields: FieldSpec[]): FieldSpec[] {
  return fields.filter((f) => f.name.trim()).map((f) => ({ ...f, name: f.name.trim() }));
}

/** Een bestand van de server bewaren (met het token, dus niet met een gewone link). */
export async function download(path: string, name: string, init?: RequestInit): Promise<void> {
  const res = await api.rawRequest(path, init);
  saveBlob(await res.blob(), name);
}

/** Een bestand uit de browser bewaren (zoals een download). */
export function saveBlob(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Kopiëren, ook op http (daar is er geen navigator.clipboard): dan via een tijdelijk tekstveld. */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* de oude manier proberen */
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.className = "scraper-offscreen";
  document.body.append(area);
  area.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  area.remove();
  return ok;
}

/** De bestandsnaam zoals de server hem maakt (letters, cijfers, - en _). */
export function fileName(name: string, ext: string): string {
  const base = name.replace(/[^\p{L}\p{N}_-]+/gu, "-").replace(/^-+|-+$/g, "");
  return `${base.slice(0, 60) || "webscraper"}.${ext}`;
}
