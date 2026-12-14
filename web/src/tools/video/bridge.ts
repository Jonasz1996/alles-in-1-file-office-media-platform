// Video monteren (Tools): de video-editor in de browser (FilmCraft, MIT/Apache-2.0, in het image
// onder /editors/video/, api/app/main.py) in een iframe op dezelfde origin, met ?host=parent.
// De editor en deze pagina praten met postMessage; hier staat wat er met die berichten gebeurt,
// zonder DOM, zodat het te testen is (VideoEditor.tsx tekent het).
//
// - filmcraft:ready → het bestand uit Bestanden (?ids=) sturen: filmcraft:open {name, bytes}.
// - filmcraft:save {name, saveAs, bytes} → naar Bestanden. Het project (.fcproj) dat we openden
//   of dat de editor als het zijne aannam (saveAs), wordt overschreven (een nieuwe versie, met
//   If-Match); al de rest (Save As, exports als mp4, een kopie) komt als nieuw bestand in de map
//   van wat je opende, anders in je hoofdmap (bij een bezette naam: "naam (2)").
// - filmcraft:dirty → waarschuwen voor je de pagina verlaat.
// Niets gaat naar buiten: de editor draait helemaal in de browser.

/** Groter stuurt de pagina niet als bericht (de editor weigert open-berichten boven 512 MiB):
 * dan gaat het als bestand, zoals een bestand van je pc (hostless.injectFile; de browser houdt
 * een grote Blob op schijf, niet in het geheugen). */
export const MAX_OPEN_BYTES = 512 * 1024 * 1024;

/** Zo groot mag een bestand uit Bestanden in een editor hooguit (als bestand, zie hierboven). */
export const MAX_FILE_BYTES = 4 * 1024 * 1024 * 1024;

export const EDITOR_URL = "/editors/video/?host=parent";

/** Een project van de editor (opent als project; de rest wordt geïmporteerd). */
export const PROJECT_FILE = /\.fcproj$/i;

/** Wat de editor stuurt (alleen deze soorten; de rest negeren we). */
export type EditorMessage =
  | { type: "filmcraft:ready"; version?: string; appVersion?: string }
  | { type: "filmcraft:save"; name: string; saveAs: boolean; bytes: ArrayBuffer }
  | { type: "filmcraft:dirty"; dirty: boolean }
  | { type: "filmcraft:failed"; error: string };

/** Een bericht van de editor, of null als het dat niet is. */
export function parseMessage(data: unknown): EditorMessage | null {
  if (!data || typeof data !== "object") return null;
  const m = data as Record<string, unknown>;
  switch (m.type) {
    case "filmcraft:ready":
      return { type: m.type, version: str(m.version), appVersion: str(m.appVersion) };
    case "filmcraft:save":
      if (typeof m.name !== "string" || !m.name || !(m.bytes instanceof ArrayBuffer)) return null;
      return { type: m.type, name: safeName(m.name), saveAs: m.saveAs === true, bytes: m.bytes };
    case "filmcraft:dirty":
      return { type: m.type, dirty: m.dirty === true };
    case "filmcraft:failed":
      return { type: m.type, error: str(m.error) ?? "" };
    default:
      return null;
  }
}

function str(v: unknown): string | undefined {
  return typeof v === "string" ? v : undefined;
}

/** Een bestandsnaam zonder map en zonder tekens die Bestanden niet wil. */
export function safeName(name: string): string {
  const base = name.split(/[\\/]/).pop() ?? "";
  const clean = base.replace(/[\u0000-\u001f]/g, "").trim().slice(0, 255);
  return clean && clean !== "." && clean !== ".." ? clean : "video";
}

/** Een bestand in Bestanden. */
export interface Doc {
  id: string;
  name: string;
  etag?: string;
}

export interface SaveDeps {
  /** Overschrijven (PUT /files/{id}/content, If-Match: etag); geeft de nieuwe etag */
  overwrite(doc: Doc, body: Blob): Promise<string | undefined>;
  /** Een nieuw bestand in map folder (bij een bezette naam een andere naam); geeft het bestand */
  create(folder: string, name: string, body: Blob): Promise<Doc>;
}

/** Waar opgeslagen wordt: het project (doc) en de map voor nieuwe bestanden. */
export class SaveTarget {
  constructor(
    public folder: string,
    public doc: Doc | null = null,
  ) {}

  /** Slaat één filmcraft:save op; geeft het bestand waar het in kwam. */
  async save(msg: { name: string; saveAs: boolean; bytes: ArrayBuffer }, deps: SaveDeps): Promise<Doc> {
    const body = new Blob([msg.bytes]);
    if (this.doc && !msg.saveAs && msg.name === this.doc.name) {
      const etag = await deps.overwrite(this.doc, body);
      this.doc = { ...this.doc, etag };
      return this.doc;
    }
    const made = await deps.create(this.folder, msg.name, body);
    if (msg.saveAs && PROJECT_FILE.test(made.name)) this.doc = made;
    return made;
  }
}
