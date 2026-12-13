// Boeken: een hoofdstuk van een EPUB veilig in de lezer zetten (Reader.tsx; deel 2, 13-12).
// Alles wordt opnieuw opgebouwd in het document van de lezer (een iframe zonder scripts), met
// alleen elementen en attributen die niets van buiten laden of uitvoeren: scripts, frames,
// formulieren, <style>/<link> en event-attributen gaan weg; plaatjes, geluid en film komen
// alleen uit het boek zelf (blob-adressen); een link wordt data-epub-href (een hoofdstuk) of
// data-epub-out (naar buiten), en de lezer vangt de klik op. De CSP van de app laat geen
// style-attribuut toe: dat komt via element.style (CSSOM), herschreven zoals de CSS van het boek.
// Het rekenwerk zonder DOM staat in epub.ts.

import { bookCss, dirOf, isMedia, resolvePath, rewriteCss, splitHref, stripHandlers } from "./epub";

const XHTML = "http://www.w3.org/1999/xhtml";
const SVG = "http://www.w3.org/2000/svg";
const XML = "http://www.w3.org/XML/1998/namespace";

/** Weg, met alles erin. */
const DROP: ReadonlySet<string> = new Set([
  "script",
  "noscript",
  "template",
  "iframe",
  "frame",
  "frameset",
  "object",
  "embed",
  "applet",
  "portal",
  "form",
  "input",
  "button",
  "select",
  "textarea",
  "option",
  "optgroup",
  "datalist",
  "output",
  "base",
  "meta",
  "link",
  "style",
  "title",
  "head",
  "animate",
  "animatemotion",
  "animatetransform",
  "set",
  "discard",
  "handler",
  "listener",
]);

/** Attributen die iets laden, uitvoeren of de lezer laten verlaten (en wat we zelf zetten). */
const DENY: ReadonlySet<string> = new Set([
  "srcset",
  "sizes",
  "action",
  "formaction",
  "ping",
  "target",
  "autoplay",
  "autofocus",
  "contenteditable",
  "background",
  "longdesc",
  "lowsrc",
  "dynsrc",
  "manifest",
  "codebase",
  "archive",
  "classid",
  "integrity",
  "nonce",
  "http-equiv",
  "is",
  "popover",
  "popovertarget",
  "srcdoc",
  "download",
  "data-epub-href",
  "data-epub-out",
]);

/** Zo diep gaat het opbouwen (een kapot of kwaadaardig boek met eindeloos nesten). */
const MAX_DEPTH = 256;

export interface ChapterCtx {
  /** Het pad van het hoofdstuk in de zip */
  path: string;
  /** Het blob-adres van een bestand uit het boek (plaatje, geluid, film), of null */
  urlFor: (path: string) => string | null;
  /** Het hoofdstuk (index in de spine) van een pad in de zip, of -1 */
  chapterOf: (path: string) => number;
  /** De title van een link naar buiten (die opent in een nieuw tabblad) */
  outTitle: string;
}

/** Een hoofdstuk lezen: als XHTML, en anders (een slordig bestand) als HTML. */
export function parseChapter(raw: string): Document {
  const text = stripHandlers(raw);
  const parser = new DOMParser();
  const xml = parser.parseFromString(text, "application/xhtml+xml");
  if (xml.documentElement && xml.getElementsByTagName("parsererror").length === 0) return xml;
  return parser.parseFromString(text, "text/html");
}

function bodyOf(parsed: Document): Element {
  return parsed.body ?? parsed.getElementsByTagNameNS(XHTML, "body")[0] ?? parsed.getElementsByTagName("body")[0] ?? parsed.documentElement;
}

/** Een plaatje (of geluid of film) uit het boek als blob-adres; een data:-plaatje mag blijven. */
function mediaUrl(value: string, ctx: ChapterCtx): string | null {
  const v = value.trim();
  if (/^data:image\/(png|jpe?g|gif|webp|avif|svg\+xml)[;,]/i.test(v)) return v;
  const path = resolvePath(dirOf(ctx.path), v);
  return path !== null && isMedia(path) ? ctx.urlFor(path) : null;
}

/** Een link: naar een hoofdstuk (data-epub-href="<index>#<anker>") of naar buiten
 * (data-epub-out, alleen http(s) en mailto); al de rest wordt gewone tekst. */
function setLink(el: Element, value: string, ctx: ChapterCtx): void {
  const v = value.trim();
  if (/^(https?:\/\/|mailto:)/i.test(v)) {
    el.setAttribute("data-epub-out", v);
    if (!el.hasAttribute("title")) el.setAttribute("title", ctx.outTitle);
  } else {
    const path = v.startsWith("#") ? ctx.path : resolvePath(dirOf(ctx.path), v);
    const chapter = path === null ? -1 : ctx.chapterOf(path);
    if (chapter < 0) return;
    el.setAttribute("data-epub-href", `${chapter}#${splitHref(v).hash}`);
  }
  // Een HTML-link zonder href kan geen focus krijgen; de lezer vangt de klik op
  if (el.namespaceURI === XHTML) el.setAttribute("href", "#");
}

function copy(el: Element, a: Attr, value: string): void {
  try {
    if (a.namespaceURI) el.setAttributeNS(a.namespaceURI, a.name, value);
    else el.setAttribute(a.name, value);
  } catch {
    // een naam die dit document niet aanneemt: weglaten
  }
}

function copyAttributes(src: Element, el: Element, ctx: ChapterCtx): void {
  const local = src.localName.toLowerCase();
  const svg = src.namespaceURI === SVG;
  let link: string | null = null;
  for (const a of Array.from(src.attributes)) {
    const name = a.name.toLowerCase();
    const plain = a.localName.toLowerCase();
    if (name.startsWith("on") || plain.startsWith("on") || name.startsWith("xmlns") || DENY.has(name) || DENY.has(plain)) continue;
    const value = a.value;
    if (plain === "style") {
      const style = (el as Partial<HTMLElement>).style;
      if (style) style.cssText = rewriteCss(value, dirOf(ctx.path), ctx.urlFor);
      continue;
    }
    if (plain === "href") {
      if (local === "a" || local === "area") link = value;
      else if (svg && (local === "image" || local === "feimage")) {
        const url = mediaUrl(value, ctx);
        if (url) copy(el, a, url);
      } else if (value.trim().startsWith("#")) copy(el, a, value.trim());
      continue;
    }
    if (plain === "src" || plain === "poster") {
      const ok = plain === "src" ? ["img", "audio", "video", "source"].includes(local) : local === "video";
      const url = ok ? mediaUrl(value, ctx) : null;
      if (url) el.setAttribute(plain, url);
      continue;
    }
    if (plain === "data" || plain === "formaction") continue;
    copy(el, a, value);
  }
  if (link !== null) setLink(el, link, ctx);
}

/** Een knoop uit het hoofdstuk als schone kopie in doc, of null (weglaten). */
function clean(node: Node, doc: Document, ctx: ChapterCtx, depth: number): Node | null {
  if (node.nodeType === Node.TEXT_NODE || node.nodeType === Node.CDATA_SECTION_NODE) return doc.createTextNode(node.nodeValue ?? "");
  if (node.nodeType !== Node.ELEMENT_NODE || depth > MAX_DEPTH) return null;
  const src = node as Element;
  if (DROP.has(src.localName.toLowerCase())) return null;
  let el: Element;
  try {
    el = doc.createElementNS(src.namespaceURI ?? XHTML, src.localName);
  } catch {
    return null;
  }
  copyAttributes(src, el, ctx);
  for (const child of Array.from(src.childNodes)) {
    const c = clean(child, doc, ctx, depth + 1);
    if (c) el.append(c);
  }
  return el;
}

const BODY_ATTRS = ["class", "dir", "lang"] as const;

/** Het hoofdstuk in doc (het document van de lezer): body krijgt de schone kopie, en de klassen,
 * taal en schrijfrichting van het hoofdstuk (CSS van het boek als body.calibre blijft werken). */
export function renderChapter(doc: Document, parsed: Document, ctx: ChapterCtx, language: string): void {
  const body = bodyOf(parsed);
  const frag = doc.createDocumentFragment();
  for (const child of Array.from(body.childNodes)) {
    const c = clean(child, doc, ctx, 0);
    if (c) frag.append(c);
  }
  doc.body.replaceChildren(frag);
  for (const name of BODY_ATTRS) {
    const v = body.getAttribute(name);
    if (v) doc.body.setAttribute(name, v);
    else doc.body.removeAttribute(name);
  }
  const root = parsed.documentElement;
  const lang = root?.getAttribute("lang") || root?.getAttributeNS(XML, "lang") || body.getAttribute("lang") || language;
  if (lang) doc.documentElement.setAttribute("lang", lang);
  else doc.documentElement.removeAttribute("lang");
  const dir = root?.getAttribute("dir");
  if (dir === "rtl" || dir === "ltr") doc.documentElement.setAttribute("dir", dir);
  else doc.documentElement.removeAttribute("dir");
}

/** De stylesheets van een hoofdstuk, in volgorde: een sleutel (voor de cache) en hoe je de
 * herschreven CSS krijgt. Een bestand (link) heeft zijn pad als sleutel, <style> het hoofdstuk. */
export function chapterSheets(
  parsed: Document,
  path: string,
  read: (path: string) => string | null,
  urlFor: (path: string) => string | null,
): { key: string; css: () => string }[] {
  const out: { key: string; css: () => string }[] = [];
  const base = dirOf(path);
  let inline = 0;
  for (const el of Array.from(parsed.querySelectorAll("link, style"))) {
    const local = el.localName.toLowerCase();
    if (local === "link") {
      if (!/\bstylesheet\b/i.test(el.getAttribute("rel") ?? "") || /\balternate\b/i.test(el.getAttribute("rel") ?? "")) continue;
      const href = el.getAttribute("href");
      const file = href === null ? null : resolvePath(base, href);
      if (file === null || out.some((s) => s.key === file)) continue;
      out.push({
        key: file,
        css: () => {
          const text = read(file);
          return text === null ? "" : bookCss(text, dirOf(file), read, urlFor, new Set([file]));
        },
      });
    } else if (local === "style") {
      const text = el.textContent ?? "";
      inline += 1;
      out.push({ key: `${path}#style-${inline}`, css: () => bookCss(text, base, read, urlFor) });
    }
  }
  return out;
}
