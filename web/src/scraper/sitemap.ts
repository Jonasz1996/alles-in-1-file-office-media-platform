// Regels-modus van de webscraper: sitemaps zoals WebScraper.io (app/scraper_sitemap.py). Types en
// hulpjes zonder React, los te testen. De selectors zijn die van WebScraper.io: een export uit de
// extensie gaat ongewijzigd heen en terug.

export const ROOT = "_root";

/** De soorten in de volgorde van de keuzelijst (de gewone eerst). */
export const TYPES = [
  "SelectorElement",
  "SelectorText",
  "SelectorLink",
  "SelectorImage",
  "SelectorTable",
  "SelectorElementAttribute",
  "SelectorHTML",
  "SelectorGroup",
  "SelectorPagination",
  "SelectorSitemapXmlLink",
  "SelectorElementClick",
  "SelectorElementScroll",
  "SelectorPopupLink",
] as const;
export type SelectorType = (typeof TYPES)[number];

const ELEMENTS: readonly string[] = ["SelectorElement", "SelectorElementScroll", "SelectorElementClick"];
const LINKS: readonly string[] = ["SelectorLink", "SelectorPopupLink"];
/** Zonder browser op de server: klikken en scrollen werken als een gewoon element, een popup volgt het adres. */
export const NO_BROWSER: readonly string[] = ["SelectorElementScroll", "SelectorElementClick", "SelectorPopupLink"];
/** paginationType: de gewone keuzes (een andere waarde uit WebScraper.io blijft bewaard). */
export const PAGINATION_TYPES = ["auto", "link", "attributeLink", "textLink", "scriptLink"] as const;
export const MAX_SELECTORS = 100;

export interface TableColumn {
  header: string;
  name: string;
  extract: boolean;
}

export interface SitemapSelector {
  id: string;
  type: string;
  parentSelectors: string[];
  selector: string;
  multiple: boolean;
  regex?: string;
  delay?: number;
  extractAttribute?: string;
  columns?: TableColumn[];
  tableDataRowSelector?: string;
  tableHeaderRowSelector?: string;
  paginationType?: string;
  sitemapXmlUrls?: string[];
  sitemapXmlUrlRegex?: string;
  sitemapXmlMinimumPriority?: number;
  key?: boolean;
  /** Wat WebScraper.io nog meer bewaart (clickElementSelector, clickType, …) */
  [other: string]: unknown;
}

export interface Sitemap {
  _id: string;
  startUrl: string[];
  selectors: SitemapSelector[];
}

export interface SitemapPreview {
  error: string | null;
  url: string;
  title: string;
  records: Record<string, string>[];
  count: number;
  columns: string[];
  counts: Record<string, number>;
  links: { url: string; selector: string }[];
  tables: Record<string, string[]>;
}

export const isElement = (type: string): boolean => ELEMENTS.includes(type);
export const isLink = (type: string): boolean => LINKS.includes(type);
export const isPagination = (type: string): boolean => type === "SelectorPagination";
export const isXml = (type: string): boolean => type === "SelectorSitemapXmlLink";
/** Kan kinderen hebben: een element (in de pagina), een link, paginering of sitemap.xml (een nieuwe pagina). */
export const canHaveChildren = (type: string): boolean => isElement(type) || isLink(type) || isPagination(type) || isXml(type);
/** Opent een nieuwe pagina (zijn kinderen werken daar). */
export const opensPages = (type: string): boolean => isLink(type) || isPagination(type) || isXml(type);

/** De kolommen die een selector maakt, zoals in WebScraper.io. */
export function columnsOf(sel: SitemapSelector): string[] {
  if (sel.type === "SelectorImage") return [`${sel.id}-src`];
  if (isLink(sel.type) || isXml(sel.type)) return [sel.id, `${sel.id}-href`];
  if (sel.type === "SelectorTable") return (sel.columns ?? []).filter((c) => c.extract !== false).map((c) => c.name);
  if (isElement(sel.type) || isPagination(sel.type)) return [];
  return [sel.id];
}

export function sitemapColumns(selectors: SitemapSelector[]): string[] {
  const out: string[] = [];
  for (const s of selectors) for (const c of columnsOf(s)) if (!out.includes(c)) out.push(c);
  return out;
}

/** Een nieuwe selector met de standaarden van WebScraper.io. */
export function newSelector(type: string, id: string, parent: string): SitemapSelector {
  // Een element staat meestal voor een lijst (elk product, elke rij): standaard "meerdere"
  const sel: SitemapSelector = { id, type, parentSelectors: [parent], selector: "", multiple: isElement(type) };
  return withType(sel, type);
}

/** Een andere soort: de sleutels die bij de nieuwe soort horen erbij, de rest blijft bewaard. */
export function withType(sel: SitemapSelector, type: string): SitemapSelector {
  const out: SitemapSelector = { ...sel, type };
  if ((type === "SelectorText" || type === "SelectorHTML") && out.regex === undefined) out.regex = "";
  if (type === "SelectorElementAttribute" && !out.extractAttribute) out.extractAttribute = "data-id";
  if (type === "SelectorTable") {
    out.columns ??= [];
    out.tableHeaderRowSelector ??= "thead tr";
    out.tableDataRowSelector ??= "tbody tr";
  }
  if (isPagination(type)) {
    out.paginationType ??= "auto";
    // Zoals WebScraper.io: de paginering is ook zijn eigen ouder (de volgende pagina's zoeken verder)
    if (!out.parentSelectors.includes(out.id)) out.parentSelectors = [...out.parentSelectors, out.id];
  }
  if (isXml(type)) {
    out.sitemapXmlUrls ??= [];
    out.sitemapXmlUrlRegex ??= "";
    out.sitemapXmlMinimumPriority ??= 0;
  }
  if (isElement(type) && sel.type !== type && !isElement(sel.type)) out.multiple = true;
  return out;
}

/** Een id die nog niet bestaat: naam, naam-2, naam-3, … */
export function uniqueId(base: string, selectors: SitemapSelector[], except?: SitemapSelector): string {
  const clean = base.replace(/^_+/, "").trim() || "selector";
  const taken = new Set(selectors.filter((s) => s !== except).map((s) => s.id.toLowerCase()));
  let id = clean;
  for (let n = 2; taken.has(id.toLowerCase()) || id === ROOT; n++) id = `${clean}-${n}`;
  return id;
}

/** Waarom deze id niet kan (een vertaalsleutel), of null. */
export function idProblem(id: string, selectors: SitemapSelector[], except?: SitemapSelector): "idEmpty" | "idUnderscore" | "idTaken" | null {
  const value = id.trim();
  if (!value) return "idEmpty";
  if (value.startsWith("_")) return "idUnderscore";
  if (selectors.some((s) => s !== except && s.id.toLowerCase() === value.toLowerCase())) return "idTaken";
  return null;
}

/** Een selector vervangen; een nieuwe id ook in de ouders van de andere. */
export function replaceSelector(selectors: SitemapSelector[], old: SitemapSelector, next: SitemapSelector): SitemapSelector[] {
  return selectors.map((s) => {
    if (s === old) return next;
    if (old.id === next.id || !s.parentSelectors.includes(old.id)) return s;
    return { ...s, parentSelectors: s.parentSelectors.map((p) => (p === old.id ? next.id : p)) };
  });
}

/** Weghalen, met alles eronder dat dan geen ouder meer heeft. */
export function removeSelector(selectors: SitemapSelector[], id: string): SitemapSelector[] {
  let out = selectors.filter((s) => s.id !== id).map((s) => ({ ...s, parentSelectors: s.parentSelectors.filter((p) => p !== id) }));
  for (;;) {
    const orphan = out.find((s) => s.parentSelectors.filter((p) => p !== s.id).length === 0);
    if (!orphan) return out;
    out = out.filter((s) => s !== orphan).map((s) => ({ ...s, parentSelectors: s.parentSelectors.filter((p) => p !== orphan.id) }));
  }
}

export interface Node {
  sel: SitemapSelector;
  depth: number;
  /** De andere ouders (de selector staat onder de eerste) */
  also: string[];
}

/** De boom om te tonen: elke selector één keer, onder zijn eerste ouder die bestaat (anders bovenaan),
 * in de volgorde van de lijst. */
export function tree(selectors: SitemapSelector[]): Node[] {
  const ids = new Set(selectors.map((s) => s.id));
  const home = (s: SitemapSelector) => s.parentSelectors.find((p) => p !== s.id && (p === ROOT || ids.has(p))) ?? ROOT;
  const out: Node[] = [];
  const placed = new Set<SitemapSelector>();
  const walk = (parent: string, depth: number) => {
    for (const s of selectors) {
      if (placed.has(s) || home(s) !== parent) continue;
      placed.add(s);
      out.push({ sel: s, depth, also: s.parentSelectors.filter((p) => p !== parent) });
      walk(s.id, depth + 1);
    }
  };
  walk(ROOT, 0);
  // Wat in een kring zit (zonder weg naar _root): onderaan, zodat het niet verdwijnt
  for (const s of selectors) if (!placed.has(s)) out.push({ sel: s, depth: 0, also: s.parentSelectors });
  return out;
}

/** De mogelijke ouders: _root, elke selector die kinderen kan hebben en niet onder deze hangt
 * (een kring binnen de pagina), en zichzelf bij een link of paginering (het oude recept). */
export function parentOptions(selectors: SitemapSelector[], sel: SitemapSelector): string[] {
  const below = new Set<string>();
  const walk = (id: string) => {
    for (const s of selectors) {
      if (s.parentSelectors.includes(id) && !below.has(s.id) && s.id !== sel.id) {
        below.add(s.id);
        walk(s.id);
      }
    }
  };
  walk(sel.id);
  const out = [ROOT];
  for (const s of selectors) {
    if (!canHaveChildren(s.type)) continue;
    if (s === sel || s.id === sel.id) {
      if (opensPages(sel.type)) out.push(sel.id);
    } else if (!(below.has(s.id) && isElement(s.type) && isElement(sel.type))) {
      out.push(s.id);
    }
  }
  return out;
}

/** De selectors die een pagina openen: de ouders waarmee je een gevonden pagina bekijkt. */
export function pageParents(selectors: SitemapSelector[]): string[] {
  return [ROOT, ...selectors.filter((s) => opensPages(s.type)).map((s) => s.id)];
}

/** Een sitemap van WebScraper.io (Export Sitemap), geplakt of uit een bestand; null als het er geen is. */
export function parseSitemap(text: string): Sitemap | null {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    return null;
  }
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const o = raw as Record<string, unknown>;
  const start = o.startUrl ?? o.startUrls;
  const urls = typeof start === "string" ? [start] : Array.isArray(start) ? start.filter((u): u is string => typeof u === "string") : null;
  if (!urls || !Array.isArray(o.selectors)) return null;
  const selectors = o.selectors.filter((s): s is SitemapSelector => !!s && typeof s === "object" && typeof (s as SitemapSelector).id === "string");
  const fixed = selectors.map((s) => ({
    ...s,
    type: typeof s.type === "string" ? s.type : "SelectorText",
    parentSelectors: Array.isArray(s.parentSelectors) ? s.parentSelectors.filter((p) => typeof p === "string") : [ROOT],
    selector: typeof s.selector === "string" ? s.selector : "",
    multiple: !!s.multiple,
  }));
  return { _id: typeof o._id === "string" ? o._id : "", startUrl: urls, selectors: fixed };
}

/** Een _id zoals WebScraper.io ze wil: kleine letters, cijfers, _ en -. */
export function slug(name: string): string {
  return (
    name
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 60) || "sitemap"
  );
}

export function toSitemap(name: string, urls: string[], selectors: SitemapSelector[]): Sitemap {
  return { _id: slug(name), startUrl: urls, selectors };
}

/** Kolommen voor een tabel-selector uit de koppen van de tabel (het voorbeeld): de naam is de kop
 * in kleine letters met streepjes, elk één keer, nooit met _ vooraan. */
export function columnsFrom(headers: string[]): TableColumn[] {
  const used = new Set<string>();
  return headers.map((header, i) => {
    const base =
      header
        .toLowerCase()
        .replace(/[^\p{L}\p{N}]+/gu, "-")
        .replace(/^-+|-+$/g, "")
        .slice(0, 60) || `kolom-${i + 1}`;
    let name = base;
    for (let n = 2; used.has(name); n++) name = `${base}-${n}`;
    used.add(name);
    return { header, name, extract: true };
  });
}
