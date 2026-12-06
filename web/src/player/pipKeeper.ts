// Beeld-in-beeld over pagina's heen (bug 14, 6/12): ging je naar een andere tab van de app
// (Bestanden, Foto's …), dan verdween de speler en daarmee het beeld-in-beeld. Nu neemt de keeper
// de video over als de speler weggaat terwijl hij in beeld-in-beeld speelt: het element verhuist
// (in dezelfde taak, dus het blijft spelen) naar een onzichtbare houder in <body>, de stream (de
// Controller) blijft open. Sluit je het beeld-in-beeld, of start er een nieuwe speler, dan gaat
// alles dicht.

export interface Kept {
  video: HTMLVideoElement;
  /** De stream sluiten (Controller.close en wat er nog bij hoort) */
  close(): void;
}

let kept: Kept | null = null;
let holder: HTMLDivElement | null = null;

function host(doc: Document): HTMLDivElement {
  if (holder && holder.isConnected) return holder;
  holder = doc.createElement("div");
  holder.setAttribute("aria-hidden", "true");
  holder.dataset.pipKeeper = "";
  holder.style.cssText = "position:fixed;width:1px;height:1px;left:-10px;top:-10px;overflow:hidden;pointer-events:none";
  doc.body.appendChild(holder);
  return holder;
}

/** Speelt deze video in beeld-in-beeld? */
export function inPip(video: HTMLVideoElement | null, doc: Document = document): video is HTMLVideoElement {
  return !!video && (doc as Document & { pictureInPictureElement?: Element | null }).pictureInPictureElement === video;
}

/** De speler gaat weg: de video in beeld-in-beeld overnemen. Geeft false als er niets te bewaren is. */
export function keep(video: HTMLVideoElement | null, doc: Document = document): boolean {
  if (!inPip(video, doc)) return false;
  release();
  host(doc).appendChild(video);
  const entry: Kept = { video, close: () => {} };
  kept = entry;
  video.addEventListener("leavepictureinpicture", () => {
    if (kept === entry) release();
  }, { once: true });
  return true;
}

/** De Controller van de bewaarde video (komt na keep: de cleanup van de speler). */
export function adopt(video: HTMLVideoElement, close: () => void): boolean {
  if (!kept || kept.video !== video) return false;
  kept.close = close;
  return true;
}

/** Alles dicht: beeld-in-beeld gesloten, of een nieuwe speler begint. */
export function release(): void {
  const k = kept;
  kept = null;
  if (!k) return;
  try {
    k.video.pause();
  } catch {
    // al weg
  }
  k.close();
  k.video.remove();
}

/** Voor de tests. */
export function keptVideo(): HTMLVideoElement | null {
  return kept?.video ?? null;
}
