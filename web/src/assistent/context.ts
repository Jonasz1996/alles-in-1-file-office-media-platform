// Wat de gebruiker nu ziet, voor de assistent (docs/assistent.md): uit het adres en de DOM van de
// pagina, nooit een schermafbeelding. Wat het model krijgt: het pad, de titel, de open map en het
// open bestand, wat er geselecteerd is (namen) en de tekst van de pagina (ingekort).
//
// "Beeld meesturen" is een aparte, bewuste keuze van de gebruiker: het open bestand (de server
// maakt er een afbeelding van) of het huidige beeld van een video (canvas, alleen in de browser).

import { UUID } from "./tools";
import type { ChatImage, PageContext } from "./types";

const MAX_PAGE_TEXT = 8000;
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

function selectedNames(root: ParentNode): string[] {
  const names: string[] = [];
  for (const el of root.querySelectorAll<HTMLElement>('[aria-selected="true"]')) {
    if (el.closest(".assistent")) continue;
    // De naamkolom van de lijst van Bestanden, anders de eerste regel
    const cell = el.querySelector<HTMLElement>(".cell-name, .name, [data-name]");
    const name = (cell?.dataset.name ?? cell?.innerText ?? el.innerText ?? "").split("\n")[0].trim();
    if (name && !names.includes(name)) names.push(name.slice(0, 200));
    if (names.length >= MAX_SELECTION) break;
  }
  return names;
}

function selectedText(): string {
  const sel = window.getSelection?.();
  if (!sel || sel.isCollapsed) return "";
  const node = sel.anchorNode instanceof Element ? sel.anchorNode : sel.anchorNode?.parentElement;
  if (node?.closest(".assistent")) return "";
  return sel.toString().trim().slice(0, 4000);
}

/** Alles wat het model over de pagina krijgt. Zonder `page` alleen het adres. */
export function collectContext(page: boolean): PageContext {
  const { pathname, search } = window.location;
  const ctx: PageContext = { pad: pathname + search, ...fromLocation(pathname, search) };
  if (!page) return ctx;
  ctx.titel = document.title;
  const main = document.getElementById("inhoud") ?? document.querySelector("main") ?? document.body;
  const selectie = selectedNames(document);
  if (selectie.length) ctx.selectie = selectie;
  const marked = selectedText();
  if (marked) ctx.geselecteerde_tekst = marked;
  // Een open dialoog (de viewer, een eigenschappenvenster) staat boven de pagina: die eerst
  const dialog = [...document.querySelectorAll<HTMLDialogElement>("dialog[open]")].find(
    (d) => !d.closest(".assistent"),
  );
  const text = [dialog?.innerText ?? "", (main as HTMLElement).innerText ?? ""].filter(Boolean).join("\n");
  const tidy = tidyText(text);
  if (tidy) ctx.tekst = tidy;
  return ctx;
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
