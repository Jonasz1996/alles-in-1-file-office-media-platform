// Snel scrapen (plugin webscraper, docs/webscraper.md): de types en hulpjes van Instant.tsx,
// los te testen. Zoals Instant Data Scraper: de server herkent de lijsten en tabellen, de
// browser houdt de rijen bij, gaat de volgende pagina's af en maakt de bestanden.

import type { FieldSpec, Value, Values } from "./api";

export interface InstantColumn {
  name: string;
  /** Binnen de rij (leeg: de rij zelf), of een pad bij JSON */
  selector: string;
  attr: string;
}

export interface InstantTable {
  selector: string;
  count: number;
  columns: number;
  kind: "list" | "table";
  sample: string;
}

export interface NextLink {
  selector: string;
  url: string;
  text: string;
}

export interface InstantResult {
  error: string | null;
  kind: "html" | "json";
  url: string;
  title: string;
  tables: InstantTable[];
  /** Welke tabel (-1: een eigen selector) */
  pick: number;
  item: string;
  columns: InstantColumn[];
  rows: Values[];
  found: number;
  next: NextLink | null;
  next_candidates: NextLink[];
}

/** Een kolom zoals je hem ziet. key = de naam van de server: zo heet hij in de rijen. */
export interface Col {
  key: string;
  label: string;
  selector: string;
  attr: string;
  hidden: boolean;
}

/** Zoals de server (scraper_instant.MAX_HTML). */
export const MAX_HTML = 6_000_000;
/** Zoveel rijen houdt de browser bij (daarna stopt het afgaan van de pagina's). */
export const MAX_ROWS = 50_000;
/** Zoveel rijen staan er op het scherm (de export bevat alles). */
export const SHOWN = 200;
export const MAX_PAGES = 1000;
/** Een opdracht gaat hoogstens zoveel pagina's af (zoals de server, scraper.MAX_PAGES). */
export const JOB_MAX_PAGES = 50;

export function colsOf(columns: InstantColumn[]): Col[] {
  return columns.map((c) => ({ key: c.name, label: c.name, selector: c.selector, attr: c.attr, hidden: false }));
}

export interface Named {
  key: string;
  name: string;
  selector: string;
  attr: string;
}

/** Een kolomnaam zoals de server hem aanneemt: niet leeg, geen _ vooraan, hoogstens 60 tekens. */
export function cleanName(label: string, fallback: string): string {
  // biome-ignore lint/suspicious/noControlCharactersInRegex: stuurtekens horen niet in een naam
  const name = label.replace(/[\u0000-\u001f]+/g, " ").replace(/\s+/g, " ").trim().replace(/^_+/, "");
  return (name || fallback).slice(0, 56);
}

/** De zichtbare kolommen, met een naam die niet leeg is en maar één keer voorkomt. */
export function visible(cols: Col[]): Named[] {
  const used = new Set<string>();
  const out: Named[] = [];
  for (const c of cols) {
    if (c.hidden) continue;
    const base = cleanName(c.label, c.key);
    let name = base;
    for (let i = 2; used.has(name.toLowerCase()); i++) name = `${base} ${i}`;
    used.add(name.toLowerCase());
    out.push({ key: c.key, name, selector: c.selector, attr: c.attr });
  }
  return out;
}

/** De kolommen zoals de server ze verwacht voor de volgende pagina: allemaal, met hun eigen naam. */
export function specOf(cols: Col[]): InstantColumn[] {
  return cols.map((c) => ({ name: c.key, selector: c.selector, attr: c.attr }));
}

/** Een waarde als tekst in een cel (een lijst met " | ", zoals de export van de server). */
export function cell(value: Value | undefined): string {
  if (Array.isArray(value)) return value.join(" | ");
  return value ?? "";
}

/** Om dubbele rijen te herkennen: alle kolommen, ook de weggehaalde. */
export function rowKey(row: Values, cols: Col[]): string {
  return JSON.stringify(cols.map((c) => row[c.key] ?? ""));
}

/** Voegt rijen toe; met dedupe zonder de rijen die er al zijn. Geeft de nieuwe rijen terug. */
export function addRows(seen: Set<string>, rows: Values[], cols: Col[], dedupe: boolean): Values[] {
  if (!dedupe) return rows;
  const out: Values[] = [];
  for (const row of rows) {
    const key = rowKey(row, cols);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(row);
  }
  return out;
}

const FORMULA = /^[=+\-@\t\r]/;
const NUMBER = /^[+-]?[\d\s.,]*\d[\d\s.,]*%?$/;

/** Een cel die met = + - @ begint, is in Excel een formule: een ' ervoor (behalve bij een getal). */
export function safeCell(text: string): string {
  return FORMULA.test(text) && !NUMBER.test(text) ? `'${text}` : text;
}

function csvCell(text: string): string {
  const s = safeCell(text);
  return /[";\n\r]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
}

/** CSV zoals Excel hem in België en Nederland opent: puntkomma's en een BOM. */
export function toCsv(cols: Named[], rows: Values[]): string {
  const lines = [cols.map((c) => csvCell(c.name)).join(";")];
  for (const row of rows) lines.push(cols.map((c) => csvCell(cell(row[c.key]))).join(";"));
  return `﻿${lines.join("\r\n")}\r\n`;
}

/** Tab-gescheiden, om te plakken in een rekenblad. */
export function toTsv(cols: Named[], rows: Values[]): string {
  const clean = (text: string) => text.replace(/[\t\r\n]+/g, " ");
  return [cols.map((c) => clean(c.name)), ...rows.map((row) => cols.map((c) => clean(cell(row[c.key]))))].map((r) => r.join("\t")).join("\n");
}

export function toJson(cols: Named[], rows: Values[]): string {
  return JSON.stringify(
    rows.map((row) => Object.fromEntries(cols.map((c) => [c.name, row[c.key] ?? ""]))),
    null,
    2,
  );
}

/** De cellen voor de Excel-export van de server (POST /xlsx). */
export function matrix(cols: Named[], rows: Values[]): string[][] {
  return rows.map((row) => cols.map((c) => cell(row[c.key])));
}

/** De velden van een opdracht; de eerste link is de sleutel (zoals de server het doet). */
export function fieldsOf(cols: Named[]): FieldSpec[] {
  let keyDone = false;
  return cols.map((c) => {
    const key = c.attr === "href" && !keyDone;
    keyDone ||= key;
    return { name: c.name, selector: c.selector, attr: c.attr, regex: "", all: false, key };
  });
}

/** Een willekeurige wachttijd tussen min en max seconden, in milliseconden. */
export function delayMs(min: number, max: number, random: () => number = Math.random): number {
  const lo = Math.max(0, Math.min(min, max));
  const hi = Math.max(lo, max);
  return Math.round((lo + (hi - lo) * random()) * 1000);
}

/** De host van een adres (of het adres zelf). */
export function hostOf(url: string): string {
  try {
    return new URL(url).host || url;
  } catch {
    return url;
  }
}

/** Het adres van een HTML-bestand, als het erin staat (canonical of og:url). */
export function pageUrlIn(html: string): string | null {
  const m =
    /<link\b[^>]*\brel=["']?canonical["']?[^>]*\bhref=["']([^"']+)["']/i.exec(html) ??
    /<link\b[^>]*\bhref=["']([^"']+)["'][^>]*\brel=["']?canonical/i.exec(html) ??
    /<meta\b[^>]*\bproperty=["']og:url["'][^>]*\bcontent=["']([^"']+)["']/i.exec(html);
  return m && /^https?:\/\//i.test(m[1]) ? m[1] : null;
}

/** De berichten tussen de bladwijzer (op de pagina die je scrapet) en Snel scrapen. */
export const HELLO = "webscraper-hello";
export const READY = "webscraper-ready";
export const PAGE = "webscraper-page";
export const WINDOW = "webscraper-snel";

export interface IncomingPage {
  url: string;
  title: string;
  html: string;
}

/** Een binnenkomende pagina van de bladwijzer, of null als het bericht er geen is. */
export function incoming(data: unknown): IncomingPage | null {
  if (typeof data !== "object" || data === null) return null;
  const d = data as Record<string, unknown>;
  if (d.type !== PAGE || typeof d.url !== "string" || typeof d.html !== "string") return null;
  if (!/^https?:\/\//i.test(d.url) || d.url.length > 2000) return null;
  return { url: d.url, title: typeof d.title === "string" ? d.title.slice(0, 300) : "", html: d.html };
}

/**
 * De bladwijzer: opent Snel scrapen op dit platform (in hetzelfde venster als de vorige keer)
 * en stuurt de pagina zoals je browser hem nu toont, ook wat er met JavaScript of na het
 * inloggen bij kwam. Hij zegt eerst "hallo" tot Snel scrapen klaar is (de pagina laadt nog),
 * en stuurt de pagina alleen naar het adres van dit platform.
 */
export function bookmarklet(origin: string): string {
  const code = `(()=>{const o=${JSON.stringify(origin)},m={type:"${PAGE}",url:location.href,title:document.title,html:document.documentElement.outerHTML};const w=window.open(o+"/webscraper/snel?van=bladwijzer","${WINDOW}");if(!w)return;let n=0;const s=()=>{try{w.postMessage({type:"${HELLO}"},o)}catch(e){}},f=e=>{if(e.source===w&&e.origin===o&&e.data&&e.data.type==="${READY}"){w.postMessage(m,o);end()}},t=setInterval(()=>{if(++n>300)end();else s()},400),end=()=>{clearInterval(t);removeEventListener("message",f)};addEventListener("message",f)})();`;
  return `javascript:${encodeURIComponent(code)}`;
}
