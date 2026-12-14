// Wat de gebruiker nu ziet, voor de assistent (docs/assistent.md): uit het adres, de gegevens die
// de pagina van de server laadde (capture.ts) en de DOM, nooit een schermafbeelding (Jonas 8-12:
// "via de API"). Wat het model krijgt: het onderdeel en het adres, het tabblad, de open map en
// het open bestand, een open venster, wat er geselecteerd is (met ids), de geselecteerde tekst,
// de gegevens van de pagina, de tekst van de pagina en de lijst met onderdelen (pages.ts).
// De ids worden kort (n1, n2, ...; refs.ts) voor het naar het model gaat.
//
// "Beeld meesturen" is een aparte, bewuste keuze van de gebruiker: het open bestand (de server
// maakt er een afbeelding van) of het huidige beeld van een video (canvas, alleen in de browser).

import { describeData } from "./capture";
import { exists, names, type Page, pageAt } from "./pages";
import { UUID } from "./refs";
import type { ChatImage, PageContext } from "./types";

const MAX_PAGE_TEXT = 8000;
const MAX_PAGE_DATA = 16000;
const MAX_SELECTION = 50;
const FRAME_PX = 1280;

/** De open map en het open bestand uit het adres (routes.tsx en links.ts). */
export function fromLocation(pathname: string, search: string): Pick<PageContext, "map_id" | "bestand_id"> {
  const out: Pick<PageContext, "map_id" | "bestand_id"> = {};
  const map = /^\/map\/([^/?#]+)/.exec(pathname)?.[1];
  if (map && UUID.test(map)) out.map_id = map.toLowerCase();
  const file =
    new URLSearchParams(search).get("bestand") ??
    /^\/(?:media\/item|kijken|bewerken)\/([^/?#]+)/.exec(pathname)?.[1] ??
    null;
  if (file && UUID.test(file)) out.bestand_id = file.toLowerCase();
  return out;
}

/** Lege regels en spaties samenvoegen, en inkorten. */
export function tidyText(text: string, max = MAX_PAGE_TEXT): string {
  const lines = text
    .split("\n")
    .map((l) => l.replace(/\s+/g, " ").trim())
    .filter(Boolean);
  const out: string[] = [];
  for (const l of lines) if (out[out.length - 1] !== l) out.push(l);
  const s = out.join("\n");
  return s.length > max ? `${s.slice(0, max)}…` : s;
}

function firstLine(el: Element | null | undefined): string {
  return ((el as HTMLElement | null)?.innerText ?? el?.textContent ?? "").split("\n")[0].trim();
}

/** Wat er geselecteerd is (rijen en tegels met aria-selected), met hun id (data-id). Geen
 * tabbladen en geen keuzes in een lijst die openklapt: die zijn geen selectie. */
export function selection(root: ParentNode): { naam: string; id?: string }[] {
  const out: { naam: string; id?: string }[] = [];
  for (const el of root.querySelectorAll<HTMLElement>('[aria-selected="true"]')) {
    if (el.closest(".assistent") || /^(tab|option|treeitem)$/.test(el.getAttribute("role") ?? "")) continue;
    // De naamkolom van de lijst van Bestanden, anders de eerste regel
    const cell = el.querySelector<HTMLElement>(".cell-name .name, .name, [data-name]");
    const naam = (cell?.dataset.name ?? firstLine(cell) ?? "") || el.getAttribute("aria-label") || firstLine(el);
    if (!naam) continue;
    const raw = el.closest<HTMLElement>("[data-id]")?.dataset.id;
    const item: { naam: string; id?: string } = { naam: naam.slice(0, 200) };
    if (raw && UUID.test(raw)) item.id = raw.toLowerCase();
    if (!out.some((x) => x.naam === item.naam && x.id === item.id)) out.push(item);
    if (out.length >= MAX_SELECTION) break;
  }
  return out;
}

/** De tabbladen die nu gekozen zijn (van buiten naar binnen): een tablist, of tabbladen die links
 * zijn (ui/Tabs.tsx met href: aria-current). */
export function activeTabs(root: ParentNode): string {
  const tabs = [...root.querySelectorAll<HTMLElement>('[role="tab"][aria-selected="true"], .tabs [aria-current="page"]')]
    .filter((el) => !el.closest(".assistent"))
    .map((el) => firstLine(el))
    .filter(Boolean);
  return [...new Set(tabs)].slice(0, 3).join(" › ");
}

function selectedText(): string {
  const sel = window.getSelection?.();
  if (!sel || sel.isCollapsed) return "";
  const node = sel.anchorNode instanceof Element ? sel.anchorNode : sel.anchorNode?.parentElement;
  if (node?.closest(".assistent")) return "";
  return sel.toString().trim().slice(0, 4000);
}

/** Een open dialoog (de viewer, een eigenschappenvenster) die niet van de assistent is. */
function openDialog(): HTMLElement | null {
  return (
    [...document.querySelectorAll<HTMLElement>("dialog[open], [role='dialog'][aria-modal='true']")].find(
      (d) => !d.closest(".assistent") && !d.classList.contains("assistent-panel"),
    ) ?? null
  );
}

function dialogTitle(d: HTMLElement): string {
  const labelled = d.getAttribute("aria-labelledby");
  const byId = labelled ? document.getElementById(labelled) : null;
  return (firstLine(byId) || d.getAttribute("aria-label") || firstLine(d.querySelector("h1, h2, h3"))).slice(0, 200);
}

export type Role = "admin" | "user" | "guest";

/** Alles wat het model over de pagina krijgt (met de echte ids; refs.ts maakt ze kort). Zonder
 * `page` (Pagina meesturen uit) alleen het adres, het onderdeel en de lijst met onderdelen. */
export function collectContext(page: boolean, pages: readonly Page[] = [], role: Role = "user"): PageContext {
  const { pathname, search } = window.location;
  const here = pageAt(pages, pathname);
  const ctx: PageContext = { pad: pathname + search, ...fromLocation(pathname, search) };
  if (here) {
    ctx.onderdeel = here.name;
    if (here.app) ctx.app = here.app;
  }
  if (pages.length) ctx.onderdelen = names(pages);
  if (!exists(pathname, role)) ctx.bestaat_niet = true;
  if (!page) {
    ctx.uit = true;
    return ctx;
  }
  ctx.titel = document.title;
  const main = (document.getElementById("inhoud") ?? document.querySelector("main") ?? document.body) as HTMLElement;
  const dialog = openDialog();
  const tab = activeTabs(main);
  if (tab) ctx.tabblad = tab;
  if (dialog) {
    const title = dialogTitle(dialog);
    if (title) ctx.venster = title;
  }
  const selectie = selection(dialog ?? main);
  if (!selectie.length && dialog) selectie.push(...selection(main));
  if (selectie.length) ctx.selectie = selectie;
  const marked = selectedText();
  if (marked) ctx.geselecteerde_tekst = marked;
  const data = describeData(pathname, MAX_PAGE_DATA);
  if (data) ctx.gegevens = data;
  // Een open dialoog staat boven de pagina: die eerst
  const text = [dialog?.innerText ?? "", main.innerText ?? ""].filter(Boolean).join("\n");
  const tidy = tidyText(text);
  if (tidy) ctx.tekst = tidy;
  return ctx;
}

/** Wat huidige_pagina het model geeft: dezelfde dingen als in de systeemprompt (app/assistent.py,
 * page_lines), in hoogstens max tekens; de gegevens krijgen de meeste plaats. */
export function pageReport(ctx: PageContext, max: number): string {
  const head: string[] = [];
  let first = `Onderdeel: ${ctx.onderdeel ?? "onbekend"} (adres ${ctx.pad})`;
  if (ctx.tabblad) first += `, tabblad: ${ctx.tabblad}`;
  head.push(first);
  if (ctx.bestaat_niet) head.push('Deze pagina bestaat niet: de gebruiker ziet "Pagina niet gevonden".');
  if (ctx.uit) {
    head.push(
      "Pagina meesturen staat uit: je ziet alleen het adres. Vraag de gebruiker om het aan te zetten in het paneel.",
    );
  }
  if (ctx.titel) head.push(`Titel: ${ctx.titel}`);
  if (ctx.map_id || ctx.map_naam) head.push(`Open map: ${[ctx.map_naam, ctx.map_id && `(${ctx.map_id})`].filter(Boolean).join(" ")}`);
  if (ctx.bestand_id || ctx.bestand_naam) {
    head.push(`Open bestand: ${[ctx.bestand_naam, ctx.bestand_id && `(${ctx.bestand_id})`].filter(Boolean).join(" ")}`);
  }
  if (ctx.venster) head.push(`Open venster: ${ctx.venster}`);
  if (ctx.selectie?.length) {
    head.push(`Geselecteerd (${ctx.selectie.length}): ${ctx.selectie.map((x) => (x.id ? `${x.naam} (${x.id})` : x.naam)).join(", ")}`);
  }
  if (ctx.geselecteerde_tekst) head.push(`Geselecteerde tekst:\n${ctx.geselecteerde_tekst}`);
  let out = head.join("\n");
  const data = ctx.gegevens ?? "";
  const text = ctx.tekst ?? "";
  const left = max - out.length - 80;
  const wantText = data ? Math.min(text.length, Math.max(0, left - Math.min(data.length, Math.floor(left * 0.65)))) : Math.min(text.length, left);
  const wantData = Math.min(data.length, Math.max(0, left - wantText));
  if (wantData > 0) out += `\nGegevens die de pagina laadde:\n${clipTo(data, wantData)}`;
  if (wantText > 0) out += `\nTekst op de pagina:\n${clipTo(text, wantText)}`;
  return out.length > max ? `${out.slice(0, max - 1)}…` : out;
}

function clipTo(s: string, n: number): string {
  return s.length > n ? `${s.slice(0, Math.max(0, n - 1))}…` : s;
}

/** De grootste video die nu zichtbaar is en een beeld heeft, of null. */
export function visibleVideo(): HTMLVideoElement | null {
  let best: HTMLVideoElement | null = null;
  let area = 0;
  for (const v of document.querySelectorAll("video")) {
    if (v.readyState < 2 || !v.videoWidth) continue;
    const r = v.getBoundingClientRect();
    const a = r.width * r.height;
    if (a > area) {
      area = a;
      best = v;
    }
  }
  return best;
}

/** Het huidige beeld van een video als JPEG (data-URL), of null als de browser het niet toelaat
 * (een video van een ander adres "besmet" het canvas). */
export function grabFrame(video: HTMLVideoElement): string | null {
  const scale = Math.min(1, FRAME_PX / Math.max(video.videoWidth, video.videoHeight));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  const g = canvas.getContext("2d");
  if (!g) return null;
  try {
    g.drawImage(video, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", 0.85);
  } catch {
    return null;
  }
}

/** Een afbeelding van je apparaat verkleinen tot hoogstens 1280 px (JPEG), voor het versturen. */
export async function shrinkImage(file: Blob): Promise<string> {
  const bitmap = await createImageBitmap(file);
  try {
    const scale = Math.min(1, FRAME_PX / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    canvas.getContext("2d")?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", 0.85);
  } finally {
    bitmap.close();
  }
}

/** Wat "Beeld meesturen" nu zou sturen: een beeld van de video, anders het open bestand. */
export function screenImage(ctx: PageContext, label: { video: string; file: string }): ChatImage | null {
  const video = visibleVideo();
  if (video) {
    const data = grabFrame(video);
    if (data) return { data, label: label.video };
  }
  if (ctx.bestand_id) return { file_id: ctx.bestand_id, label: ctx.bestand_naam ?? label.file };
  return null;
}
