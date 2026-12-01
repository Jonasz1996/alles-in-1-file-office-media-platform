// De Media Session (backlog 7): titel, hoes en knoppen stonden er al (Player.tsx). Wat ontbrak:
// de stand (positie, duur, snelheid) en of er gespeeld wordt. Zonder die stand toont Android in de
// melding en op het vergrendelscherm geen tijdbalk en kan je er niet in zoeken; zonder
// playbackState toont hij soms "spelen" terwijl de video gepauzeerd is.

export interface PositionState {
  duration: number;
  position: number;
  playbackRate: number;
}

/** De stand voor setPositionState, of null als die (nog) niet geldig is. */
export function positionState(duration: number, position: number, rate: number): PositionState | null {
  if (!Number.isFinite(duration) || duration <= 0) return null;
  if (!Number.isFinite(position)) return null;
  const playbackRate = Number.isFinite(rate) && rate > 0 ? rate : 1;
  // setPositionState gooit een fout als position > duration (bv. net na het einde)
  return { duration, position: Math.min(Math.max(0, position), duration), playbackRate };
}

type Session = Pick<MediaSession, "playbackState"> & { setPositionState?(s?: PositionState): void };

/** Zet de stand; een oude browser of een ongeldige stand: niets. */
export function publishState(ms: Session | undefined, paused: boolean, state: PositionState | null): void {
  if (!ms) return;
  try {
    ms.playbackState = paused ? "paused" : "playing";
  } catch {
    // niets
  }
  if (!state || typeof ms.setPositionState !== "function") return;
  try {
    ms.setPositionState(state);
  } catch {
    // ongeldige stand volgens de browser
  }
}
