// Korte ids voor het model (Jonas 8-12, docs/assistent.md): een uuid kost een taalmodel zo'n
// twintig tokens, "n12" er twee, en het model schrijft een kort id ook foutloos over. Alles wat
// naar het model gaat (de pagina, de antwoorden van tools) krijgt n1, n2, ... in plaats van de
// uuids; wat het model vraagt, krijgt de uuids terug voor de aanvraag gebeurt. Per gesprek
// bewaard (store.ts), zodat n3 later in het gesprek nog hetzelfde is.

/** Een uuid (een heel argument) */
export const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const UUID_G = /\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/gi;
const REF = /^n\d+$/;
const REF_G = /\bn\d+\b/g;
/** Zoveel onthouden we hoogstens (de oudste vallen weg) */
const MAX_REFS = 4000;

/** Argumenten die een id zijn (of een pagina, die ook een id mag zijn) */
export function isIdArg(key: string): boolean {
  return key === "id" || key === "in" || key === "pagina" || key.endsWith("_id");
}

export class Refs {
  private byId = new Map<string, string>();
  private byRef = new Map<string, string>();
  private next = 1;

  constructor(pairs: readonly (readonly [string, string])[] = []) {
    for (const [ref, id] of pairs) {
      const n = Number(ref.slice(1));
      if (!REF.test(ref) || typeof id !== "string") continue;
      this.byId.set(id.toLowerCase(), ref);
      this.byRef.set(ref, id.toLowerCase());
      this.next = Math.max(this.next, n + 1);
    }
  }

  /** Het korte id van een uuid (nieuw als het er nog geen had). */
  ref(id: string): string {
    const key = id.toLowerCase();
    let r = this.byId.get(key);
    if (!r) {
      r = `n${this.next++}`;
      this.byId.set(key, r);
      this.byRef.set(r, key);
      if (this.byId.size > MAX_REFS) {
        const [oldId, oldRef] = this.byId.entries().next().value as [string, string];
        this.byId.delete(oldId);
        this.byRef.delete(oldRef);
      }
    }
    return r;
  }

  /** Elk uuid in een tekst → zijn korte id. */
  short(text: string): string {
    return text.replace(UUID_G, (m) => this.ref(m));
  }

  /** Een kort id → het uuid (null als we het niet kennen). */
  id(ref: string): string | null {
    return this.byRef.get(ref.trim()) ?? null;
  }

  /** Een kort id of een uuid in een argument → het uuid; een pad met korte ids erin
   * (/map/n3) → met de uuids. Wat we niet kennen, blijft staan (de tool meldt het dan). */
  long(v: unknown): unknown {
    if (typeof v !== "string") return v;
    const s = v.trim();
    if (REF.test(s)) return this.byRef.get(s) ?? s;
    if (s.startsWith("/")) return s.replace(REF_G, (m) => this.byRef.get(m) ?? m);
    return v;
  }

  /** De argumenten van een tool met de uuids terug (alleen wat een id is). */
  args(a: Record<string, unknown>): Record<string, unknown> {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(a ?? {})) out[k] = isIdArg(k) ? this.long(v) : v;
    return out;
  }

  /** Voor het bewaren: [kort, uuid] */
  pairs(): [string, string][] {
    return [...this.byRef.entries()];
  }

  get size(): number {
    return this.byRef.size;
  }
}
