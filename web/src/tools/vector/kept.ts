// Tekenen (Tools): de vector-editor (VectorCraft, MIT/Apache-2.0, in het image onder
// /editors/vector/) in een iframe op dezelfde origin. Die heeft geen berichten zoals de
// video-editor, maar `window.vectorcraft`: met captureDownloads(true) blijft wat je opslaat of
// exporteert in de pagina (files(), readFile()), in plaats van een download. Deze pagina kijkt
// geregeld wat er nieuw of veranderd is, en zet dat in Bestanden. Hier zonder DOM, te testen.
//
// - Een naam die we al kennen (het bestand dat je opende, of wat al eens in Bestanden kwam):
//   overschrijven, de vorige inhoud wordt een versie.
// - Een nieuwe naam: een nieuw bestand naast wat je opende, anders in je hoofdmap.
// - Opnieuw opslaan onder dezelfde naam zet het bestand achteraan in files(); met dezelfde
//   grootte zie je dat alleen aan de inhoud: daarom van het nieuwste bestand ook een hash.
import type { Doc, SaveDeps } from "../video/bridge";

/** Wat de editor in de pagina houdt. */
export interface Kept {
  files(): { path: string; size: number }[];
  readFile(name: string): Promise<Uint8Array> | Uint8Array;
}

/** FNV-1a over de bytes: genoeg om een andere inhoud te zien, niet om iets te beveiligen. */
export function fnv(bytes: Uint8Array): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < bytes.length; i++) {
    h ^= bytes[i];
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}

export class KeptWatcher {
  private seen = new Map<string, { size: number; hash: number }>();
  private docs = new Map<string, Doc>();

  constructor(
    public folder: string,
    opened: Doc | null = null,
  ) {
    if (opened) this.docs.set(opened.name, opened);
  }

  /** Eén blik: wat nieuw of veranderd is, gaat naar Bestanden. Geeft de bestanden waar het in kwam. */
  async poll(kept: Kept, deps: SaveDeps): Promise<Doc[]> {
    const list = kept.files();
    const out: Doc[] = [];
    for (const [i, f] of list.entries()) {
      const prev = this.seen.get(f.path);
      const last = i === list.length - 1;
      if (prev && prev.size === f.size && !last) continue;
      const bytes = await kept.readFile(f.path);
      const hash = fnv(bytes);
      if (prev && prev.size === f.size && prev.hash === hash) continue;
      this.seen.set(f.path, { size: f.size, hash });
      out.push(await this.store(f.path, bytes, deps));
    }
    return out;
  }

  private async store(name: string, bytes: Uint8Array, deps: SaveDeps): Promise<Doc> {
    const body = new Blob([bytes.slice()]);
    const doc = this.docs.get(name);
    if (doc) {
      const etag = await deps.overwrite(doc, body);
      const next = { ...doc, etag };
      this.docs.set(name, next);
      return next;
    }
    const made = await deps.create(this.folder, name, body);
    this.docs.set(name, made);
    return made;
  }
}
