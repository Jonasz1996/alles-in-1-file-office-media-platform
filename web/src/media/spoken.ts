// Gesproken woord (Boeken, 13-12): waar je bent in een luisterboek naar de server, als
// kijkvoortgang van Media (PUT /api/v1/media/progress/{node}), zoals de videospeler die meldt.
// Boeken leest die voortgang bij Luisteren (verder waar je was). De muziekspeler
// (music/player.ts) laadt dit pas bij het eerste luisterboek: zo blijft muziek zonder
// luisterboek even groot (budget muziek).

import { nextSeq } from "../player/progress";
import { putProgress } from "./api";
import { ORIGIN } from "./progressSync";

export interface SpokenProgress {
  position_ms: number;
  duration_ms: number;
  event: "tick" | "pause" | "end" | "stop";
  /** started_at van de sessie (PlayOut): zo weet de server welke weergave het is */
  started_at: string;
}

/** Eén melding; een fout laat de speler met rust (de volgende melding probeert opnieuw). */
export function sendSpoken(node: string, p: SpokenProgress, keepalive: boolean): void {
  void putProgress(node, { ...p, origin: ORIGIN, seq: nextSeq() }, { keepalive }).catch(() => undefined);
}
