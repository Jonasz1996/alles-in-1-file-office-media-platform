// Afspeelsnelheid 0,5×–2× in het menu van de speler (backlog 8), zoals YouTube en Plex. De
// snelheid geldt voor deze speler; ze blijft bij een ander spoor of andere kwaliteit (de speler
// zet defaultPlaybackRate, die een nieuwe bron overleeft) en wordt na het laden opnieuw gezet.

export const SPEEDS: readonly number[] = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];

/** "1,25×" (nl) of "1.25×" (en). */
export function speedLabel(rate: number, locale: string): string {
  const n = new Intl.NumberFormat(locale, { maximumFractionDigits: 2 }).format(rate);
  return `${n}×`;
}

/** De volgende snelheid in de lijst (dir 1: sneller, -1: trager), aan de rand blijft hij staan. */
export function stepSpeed(rate: number, dir: 1 | -1): number {
  const i = SPEEDS.indexOf(validSpeed(rate));
  return SPEEDS[Math.max(0, Math.min(SPEEDS.length - 1, i + dir))];
}

/** Een geldige snelheid uit de lijst; anders 1. */
export function validSpeed(rate: unknown): number {
  return typeof rate === "number" && SPEEDS.includes(rate) ? rate : 1;
}

/** Zet de snelheid op de video; true als er iets veranderde. */
export function applySpeed(v: Pick<HTMLMediaElement, "playbackRate" | "defaultPlaybackRate">, rate: number): boolean {
  let changed = false;
  try {
    if (v.defaultPlaybackRate !== rate) {
      v.defaultPlaybackRate = rate;
      changed = true;
    }
    if (v.playbackRate !== rate) {
      v.playbackRate = rate;
      changed = true;
    }
  } catch {
    // NotSupportedError: deze browser kent die snelheid niet
  }
  return changed;
}
