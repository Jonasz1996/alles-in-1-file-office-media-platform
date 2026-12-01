// De bridge van de editors met ?host=parent (WordCraft, GridCraft, DeckCraft, PdfCraft): hetzelfde
// protocol als FilmCraft (tools/video/bridge.ts), met hun eigen voorvoegsel. Zonder DOM, te testen.
//
// - <p>:ready → het bestand uit Bestanden (?ids=) sturen: <p>:open {name, bytes}.
// - <p>:save {name, saveAs, bytes} → naar Bestanden. Het bestand dat we openden (of dat de editor
//   met Opslaan als als het zijne aannam) wordt overschreven met een nieuwe versie; al de rest
//   (exports, kopieën) komt als nieuw bestand naast wat je opende, of in je hoofdmap.
// - <p>:dirty → waarschuwen voor je de pagina verlaat. <p>:failed → de fout tonen.

import { type Doc, type SaveDeps, safeName } from "../video/bridge";

export type CraftMessage =
  | { kind: "ready" }
  | { kind: "save"; name: string; saveAs: boolean; bytes: ArrayBuffer }
  | { kind: "dirty"; dirty: boolean }
  | { kind: "failed"; error: string };

export function parseCraft(prefix: string, data: unknown): CraftMessage | null {
  if (!data || typeof data !== "object") return null;
  const m = data as Record<string, unknown>;
  if (typeof m.type !== "string" || !m.type.startsWith(`${prefix}:`)) return null;
  switch (m.type.slice(prefix.length + 1)) {
    case "ready":
      return { kind: "ready" };
    case "save":
      if (typeof m.name !== "string" || !m.name || !(m.bytes instanceof ArrayBuffer)) return null;
      return { kind: "save", name: safeName(m.name), saveAs: m.saveAs === true, bytes: m.bytes };
    case "dirty":
      return { kind: "dirty", dirty: m.dirty === true };
    case "failed":
      return { kind: "failed", error: typeof m.error === "string" ? m.error : "" };
    default:
      return null;
  }
}

/** Waar opgeslagen wordt: het eigen bestand (doc) en de map voor nieuwe bestanden. */
export class CraftTarget {
  constructor(
    public folder: string,
    public doc: Doc | null = null,
  ) {}

  async save(msg: { name: string; saveAs: boolean; bytes: ArrayBuffer }, deps: SaveDeps): Promise<Doc> {
    const body = new Blob([msg.bytes]);
    // Alleen stil overschrijven onder de naam die we stuurden of die de editor als de zijne nam
    if (this.doc && !msg.saveAs && msg.name === this.doc.name) {
      const etag = await deps.overwrite(this.doc, body);
      this.doc = { ...this.doc, etag };
      return this.doc;
    }
    const made = await deps.create(this.folder, msg.name, body);
    // Opslaan als (alleen in het eigen formaat; exports komen met saveAs false): voortaan dit bestand
    if (msg.saveAs) this.doc = made;
    return made;
  }
}
