// Volledig scherm op een gsm draait naar liggend (backlog 6), zoals YouTube: een liggende video
// vult dan het hele scherm zonder dat de kijker de gsm moet draaien terwijl de draaivergrendeling
// aan staat. Alleen op een aanraakscherm en alleen als de video breder is dan hoog. lock() werkt
// enkel in volledig scherm en niet overal (Safari op iOS kent het niet): een weigering is geen fout.

export interface OrientationEnv {
  /** screen.orientation; null als de browser het niet kent */
  orientation: { lock?(o: "landscape"): Promise<void>; unlock?(): void } | null;
  /** (pointer: coarse): een aanraakscherm (gsm, tablet) */
  touch(): boolean;
}

/** Moet volledig scherm naar liggend draaien? */
export function wantsLandscape(env: OrientationEnv, picture: { width: number; height: number } | null): boolean {
  if (!env.orientation?.lock || !env.touch()) return false;
  return !!picture && picture.width > picture.height;
}

/** Bij het in- of uitgaan van volledig scherm; geeft terug of er nu een slot is. */
export async function followFullscreen(
  env: OrientationEnv,
  full: boolean,
  picture: { width: number; height: number } | null,
  locked: boolean,
): Promise<boolean> {
  const o = env.orientation;
  if (full) {
    if (!wantsLandscape(env, picture)) return false;
    try {
      await o?.lock?.("landscape");
      return true;
    } catch {
      return false;
    }
  }
  if (locked) {
    try {
      o?.unlock?.();
    } catch {
      // niets
    }
  }
  return false;
}

export function browserOrientationEnv(): OrientationEnv {
  const o = (screen as Screen & { orientation?: OrientationEnv["orientation"] }).orientation ?? null;
  return {
    orientation: o,
    touch: () => typeof matchMedia === "function" && matchMedia("(pointer: coarse)").matches,
  };
}
