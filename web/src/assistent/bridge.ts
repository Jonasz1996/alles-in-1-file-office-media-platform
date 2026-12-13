// De brug tussen het gesprek van de assistent (Assistent.tsx) en Jarvis (plugin jarvis,
// web/src/jarvis/): Jarvis stelt een gesproken vraag via de assistent en hoort het antwoord terwijl
// het binnenkomt, om het voor te lezen. Een klein bestand zonder afhankelijkheden, zodat de chunk
// van Jarvis het gesprek niet hoeft te laden.

export type Stem = "nl" | "en";

export interface BridgeMsg {
  id: string;
  role: "user" | "assistant" | "tool";
  content: string;
  state?: string;
  tool_name?: string;
}

export type BridgeEvent =
  /** Een nieuwe ronde van het model begint (na een tool begint de tekst opnieuw) */
  | { type: "round" }
  /** De zichtbare tekst van deze ronde tot nu toe */
  | { type: "delta"; text: string }
  /** Het model vraagt een wijziging: de bevestiging staat in het paneel */
  | { type: "confirm"; title: string; lines: string[] }
  /** De bevestiging is beantwoord (klik of stem) */
  | { type: "confirmed"; ok: boolean }
  /** Het gesprek is klaar (fout: de tekst van de fout) */
  | { type: "end"; error: string | null }
  /** De berichten veranderden */
  | { type: "msgs" };

export interface Assist {
  /** Een vraag stellen; false als de assistent bezig is of de vraag leeg is. Met `stem` antwoordt
   * het model kort en in spreektaal (het wordt voorgelezen). */
  ask(text: string, opts?: { stem?: Stem }): Promise<boolean>;
  stop(): void;
  /** Een open bevestiging beantwoorden */
  confirm(ok: boolean): void;
  /** Het paneel openen */
  open(): void;
  busy(): boolean;
  msgs(): readonly BridgeMsg[];
  reset(): void;
}

let current: Assist | null = null;
const listeners = new Set<(ev: BridgeEvent) => void>();
const changes = new Set<() => void>();

export function register(a: Assist): () => void {
  current = a;
  for (const l of changes) l();
  return () => {
    if (current === a) current = null;
    for (const l of changes) l();
  };
}

/** De assistent, als die er is (de plugin aan, niet op /tv). */
export function assist(): Assist | null {
  return current;
}

/** Een seintje als de assistent er komt of weggaat. */
export function onAssist(fn: () => void): () => void {
  changes.add(fn);
  return () => changes.delete(fn);
}

export function emit(ev: BridgeEvent): void {
  for (const l of [...listeners]) {
    try {
      l(ev);
    } catch {
      // Een luisteraar die faalt, mag het gesprek niet stoppen
    }
  }
}

export function listen(fn: (ev: BridgeEvent) => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
