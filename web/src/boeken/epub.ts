// Boeken: een EPUB lezen in de browser (deel 2, 13-12; Reader.tsx). Hier alleen het rekenwerk
// zonder DOM (epub.test.ts): de zip openen, het pakket (OPF) met de spine en de metadata, de
// inhoudsopgave (EPUB 3 nav of EPUB 2 NCX), paden oplossen, CSS herschrijven en hoe ver je bent.
// Wat er van het boek op het scherm komt, maakt Reader.tsx veilig (geen scripts, alleen eigen
// bestanden uit de zip).

import { readZip } from "../tools/lib/zip";

/** Een hoofdstuk in leesvolgorde: het pad in de zip en hoe groot het is (voor het percentage). */
export interface Chapter {
  path: string;
  size: number;
}

export interface TocItem {
  label: string;
  /** Het hoofdstuk (index in de spine) */
  chapter: number;
  /** Een anker in dat hoofdstuk, of "" */
  hash: string;
  depth: number;
}

export interface EpubBook {
  title: string;
  author: string;
  language: string;
  spine: Chapter[];
  toc: TocItem[];
  files: Map<string, Uint8Array>;
}

/** Hooguit zoveel uitgepakt (een e-book met plaatjes is zelden meer dan 50 MB). */
export const MAX_UNPACKED = 300 * 1024 * 1024;

const dec = new TextDecoder();

const ENTITIES: Readonly<Record<string, string>> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " " };

/** &amp;, &#233; en &#xE9; als tekst (de rest blijft staan). */
export function entities(s: string): string {
  return s.replace(/&(#x[0-9a-f]+|#[0-9]+|[a-z]+);/gi, (all, code: string) => {
    if (code[0] === "#") {
      const n = code[1] === "x" || code[1] === "X" ? Number.parseInt(code.slice(2), 16) : Number.parseInt(code.slice(1), 10);
      return Number.isFinite(n) && n > 0 && n <= 0x10ffff ? String.fromCodePoint(n) : all;
    }
    return ENTITIES[code.toLowerCase()] ?? all;
  });
}

/** Tekst zonder tags, met de spaties samengevoegd. */
export function plainText(html: string): string {
  return entities(html.replace(/<[^>]*>/g, " ")).replace(/\s+/g, " ").trim();
}

/** De waarde van een attribuut in een tag (in welke volgorde ook), of null. */
export function attr(tag: string, name: string): string | null {
  const m = new RegExp(`\\s${name.replace(":", "\\:")}\\s*=\\s*(?:"([^"]*)"|'([^']*)')`, "i").exec(tag);
  return m ? entities(m[1] ?? m[2] ?? "") : null;
}

export function dirOf(path: string): string {
  const i = path.lastIndexOf("/");
  return i < 0 ? "" : path.slice(0, i + 1);
}

/** Een adres zonder #anker en ?vraag, en het anker apart. */
export function splitHref(href: string): { path: string; hash: string } {
  const i = href.indexOf("#");
  const path = (i < 0 ? href : href.slice(0, i)).split("?")[0];
  return { path, hash: i < 0 ? "" : href.slice(i + 1) };
}

function decodeSegment(s: string): string {
  try {
    return decodeURIComponent(s);
  } catch {
    return s;
  }
}

/** Een adres uit het boek (relatief aan base, de map van het bestand) als pad in de zip; null
 * voor iets buiten het boek (http:, mailto:, data:, …) of buiten de zip (te veel ..). */
export function resolvePath(base: string, href: string): string | null {
  const { path } = splitHref(href.trim());
  if (!path) return null;
  if (/^[a-z][a-z0-9+.-]*:/i.test(path) || path.startsWith("//")) return null;
  const parts = (path.startsWith("/") ? path.slice(1) : base + path).split("/");
  const out: string[] = [];
  for (const part of parts) {
    if (part === "" || part === ".") continue;
    if (part === "..") {
      if (!out.length) return null;
      out.pop();
    } else out.push(decodeSegment(part));
  }
  return out.join("/");
}

const MIME: Readonly<Record<string, string>> = {
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  png: "image/png",
  gif: "image/gif",
  webp: "image/webp",
  svg: "image/svg+xml",
  avif: "image/avif",
  css: "text/css",
  xhtml: "application/xhtml+xml",
  html: "text/html",
  htm: "text/html",
  mp3: "audio/mpeg",
  m4a: "audio/mp4",
  mp4: "video/mp4",
};

export function mimeOf(path: string): string {
  const ext = path.slice(path.lastIndexOf(".") + 1).toLowerCase();
  return MIME[ext] ?? "application/octet-stream";
}

/** Een plaatje (of geluid of film) dat in een hoofdstuk mag staan. */
export function isMedia(path: string): boolean {
  return /^(image|audio|video)\//.test(mimeOf(path));
}

function text(files: Map<string, Uint8Array>, path: string): string | null {
  const f = files.get(path);
  return f ? dec.decode(f) : null;
}

/** De inhoudsopgave van EPUB 3 (<nav epub:type="toc">), met de diepte van de lijsten. */
export function navToc(html: string): { href: string; label: string; depth: number }[] {
  const nav = /<nav\b[^>]*\btype\s*=\s*["'][^"']*\btoc\b[^"']*["'][^>]*>([\s\S]*?)<\/nav>/i.exec(html);
  if (!nav) return [];
  const out: { href: string; label: string; depth: number }[] = [];
  let depth = 0;
  const token = /<(\/?)ol\b[^>]*>|<a\b([^>]*)>([\s\S]*?)<\/a>/gi;
  for (let m = token.exec(nav[1]); m; m = token.exec(nav[1])) {
    if (m[2] === undefined) {
      depth += m[1] ? -1 : 1;
      continue;
    }
    const href = attr(`<a ${m[2]}>`, "href");
    const label = plainText(m[3]);
    if (href && label) out.push({ href, label, depth: Math.max(0, depth - 1) });
  }
  return out;
}

/** De inhoudsopgave van EPUB 2 (toc.ncx): navPoint met navLabel en content src. */
export function ncxToc(xml: string): { href: string; label: string; depth: number }[] {
  const out: { href: string; label: string; depth: number }[] = [];
  let depth = 0;
  const token = /<(\/?)navPoint\b[^>]*>|<text\b[^>]*>([\s\S]*?)<\/text>|<content\b([^>]*)\/?>/gi;
  let label = "";
  for (let m = token.exec(xml); m; m = token.exec(xml)) {
    if (m[0].toLowerCase().startsWith("<navpoint") || m[0].toLowerCase().startsWith("</navpoint")) {
      depth += m[1] ? -1 : 1;
      label = m[1] ? "" : label;
    } else if (m[2] !== undefined) {
      label = plainText(m[2]);
    } else if (m[3] !== undefined) {
      const href = attr(`<content ${m[3]}>`, "src");
      if (href && label) out.push({ href, label, depth: Math.max(0, depth - 1) });
      label = "";
    }
  }
  return out;
}

/** Het pakket uit de zip: metadata, de spine (alleen wat je leest) en de inhoudsopgave. */
export function parsePackage(files: Map<string, Uint8Array>): EpubBook {
  const container = text(files, "META-INF/container.xml") ?? "";
  const rootfile = /<rootfile\b[^>]*>/i.exec(container)?.[0] ?? "";
  const opfPath = attr(rootfile, "full-path") ?? [...files.keys()].find((n) => n.toLowerCase().endsWith(".opf")) ?? "";
  const opf = text(files, opfPath);
  if (opf === null) throw new Error("geen EPUB (geen pakket)");
  const base = dirOf(opfPath);
  const manifest = new Map<string, { path: string; type: string; props: string }>();
  for (const item of opf.match(/<(?:opf:)?item\b[^>]*>/gi) ?? []) {
    const id = attr(item, "id");
    const href = attr(item, "href");
    const path = href === null ? null : resolvePath(base, href);
    if (id && path) manifest.set(id, { path, type: attr(item, "media-type") ?? "", props: attr(item, "properties") ?? "" });
  }
  const spine: Chapter[] = [];
  for (const ref of opf.match(/<(?:opf:)?itemref\b[^>]*>/gi) ?? []) {
    const item = manifest.get(attr(ref, "idref") ?? "");
    if (!item || !files.has(item.path) || !/x?html/i.test(item.type || mimeOf(item.path))) continue;
    if (spine.some((c) => c.path === item.path)) continue;
    spine.push({ path: item.path, size: Math.max(1, files.get(item.path)?.length ?? 1) });
  }
  if (!spine.length) throw new Error("geen EPUB (lege spine)");
  const meta = (tag: string) => plainText(new RegExp(`<dc:${tag}\\b[^>]*>([\\s\\S]*?)</dc:${tag}>`, "i").exec(opf)?.[1] ?? "");

  // De inhoudsopgave: eerst nav (EPUB 3), anders de NCX uit de spine (EPUB 2)
  let raw: { href: string; label: string; depth: number }[] = [];
  let tocBase = base;
  const nav = [...manifest.values()].find((m) => /\bnav\b/.test(m.props));
  if (nav) {
    raw = navToc(text(files, nav.path) ?? "");
    tocBase = dirOf(nav.path);
  }
  if (!raw.length) {
    const spineTag = /<(?:opf:)?spine\b[^>]*>/i.exec(opf)?.[0] ?? "";
    const ncx = manifest.get(attr(spineTag, "toc") ?? "") ?? [...manifest.values()].find((m) => m.type === "application/x-dtbncx+xml");
    if (ncx) {
      raw = ncxToc(text(files, ncx.path) ?? "");
      tocBase = dirOf(ncx.path);
    }
  }
  const toc: TocItem[] = [];
  for (const r of raw) {
    const path = resolvePath(tocBase, r.href);
    const chapter = path === null ? -1 : spine.findIndex((c) => c.path === path);
    if (chapter >= 0) toc.push({ label: r.label.slice(0, 200), chapter, hash: splitHref(r.href).hash, depth: Math.min(r.depth, 4) });
  }
  return { title: meta("title"), author: meta("creator"), language: meta("language"), spine, toc, files };
}

/** Een EPUB openen (de zip uitpakken, dan het pakket lezen). */
export async function openEpub(bytes: Uint8Array): Promise<EpubBook> {
  return parsePackage(await readZip(bytes, MAX_UNPACKED));
}

/** Hoe ver je bent (0-100), gewogen naar de grootte van de hoofdstukken. */
export function percentOf(spine: readonly Chapter[], chapter: number, fraction: number): number {
  const total = spine.reduce((n, c) => n + c.size, 0);
  if (!total || chapter < 0) return 0;
  const i = Math.min(chapter, spine.length - 1);
  const before = spine.slice(0, i).reduce((n, c) => n + c.size, 0);
  const f = Math.max(0, Math.min(1, fraction));
  return Math.round(((before + f * spine[i].size) / total) * 1000) / 10;
}

/** De CSS van het boek, veilig: url() naar een bestand uit de zip (via urlFor, anders weg),
 * zonder @import (mag niet in een opgebouwd stylesheet) en zonder @font-face (de CSP van de app
 * laat lettertypen uit een blob niet toe). */
export function rewriteCss(css: string, base: string, urlFor: (path: string) => string | null): string {
  return css
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/@import[^;]*;/gi, "")
    .replace(/@font-face\s*\{[^}]*\}/gi, "")
    .replace(/url\(\s*(['"]?)([^'")]*)\1\s*\)/gi, (all, _q: string, href: string) => {
      if (/^data:image\//i.test(href.trim())) return all;
      const path = resolvePath(base, href);
      const url = path === null || !isMedia(path) ? null : urlFor(path);
      return url ? `url("${url}")` : "none";
    });
}

/** De bestanden die een stylesheet met @import binnenhaalt, in volgorde (als pad in de zip). */
export function cssImports(css: string, base: string): string[] {
  const out: string[] = [];
  const re = /@import\s+(?:url\(\s*)?(['"]?)([^'")\s;]+)\1\s*\)?[^;]*;/gi;
  for (const m of css.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(re)) {
    const path = resolvePath(base, m[2]);
    if (path !== null && !out.includes(path)) out.push(path);
  }
  return out;
}

/** CSS uit het boek met wat het met @import binnenhaalt ervoor (hooguit 4 diep, elk bestand één
 * keer), alles herschreven met rewriteCss. read geeft de tekst van een bestand uit de zip. */
export function bookCss(
  css: string,
  base: string,
  read: (path: string) => string | null,
  urlFor: (path: string) => string | null,
  seen: Set<string> = new Set(),
  depth = 0,
): string {
  const parts: string[] = [];
  if (depth < 4) {
    for (const path of cssImports(css, base)) {
      if (seen.has(path)) continue;
      seen.add(path);
      const inner = read(path);
      if (inner !== null) parts.push(bookCss(inner, dirOf(path), read, urlFor, seen, depth + 1));
    }
  }
  parts.push(rewriteCss(css, base, urlFor));
  return parts.join("\n");
}

/** Event-attributen (onclick=…) al uit de tekst van een hoofdstuk, vóór DOMParser: Chrome meldt
 * ze anders bij het parsen als CSP-overtreding (uitgevoerd worden ze nooit, en epubDom.ts laat
 * ze hoe dan ook weg). Alleen binnen tags; een tag met ">" in een waarde blijft zoals hij is. */
export function stripHandlers(text: string): string {
  return text.replace(/<[A-Za-z][^<>]*>/g, (tag) => tag.replace(/\s+on[a-z0-9_.:-]*\s*=\s*("[^"]*"|'[^']*'|[^\s"'>]+)/gi, ""));
}
