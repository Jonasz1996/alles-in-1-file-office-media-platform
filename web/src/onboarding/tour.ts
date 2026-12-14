// De rondleiding voor nieuwe gebruikers (UX 1-12, idee 6): open of dicht, en de voorbeeldmappen.
// Klein en zonder React: App.tsx (accountmenu) en Bestanden (het welkom in een lege hoofdmap)
// openen hem; de kaarten zelf (Tour.tsx) zijn een eigen chunk.

const listeners = new Set<() => void>();
let open = false;

export function subscribeTour(cb: () => void): () => void {
  listeners.add(cb);
  return () => {
    listeners.delete(cb);
  };
}

export function tourOpen(): boolean {
  return open;
}

function set(v: boolean): void {
  open = v;
  for (const l of listeners) l();
}

/** Opent de rondleiding (accountmenu, of de knop in een lege hoofdmap). */
export function openTour(): void {
  set(true);
}

export function closeTour(): void {
  set(false);
}

/** De kaarten, in volgorde (teksten: onboarding.steps.<id>). */
export const STEPS = ["welcome", "files", "search", "notify", "keys", "more"] as const;
export type Step = (typeof STEPS)[number];

/** De voorbeeldmappen voor een lege hoofdmap. */
export const SAMPLE_FOLDERS = ["Documenten", "Foto's", "Muziek", "Video's"] as const;

/** Maakt de voorbeeldmappen die er nog niet zijn; geeft de nieuwe terug. Een naam die al bestaat
 * (409 name_taken, bijvoorbeeld van een tweede tabblad) slaat hij over. */
export async function makeSampleFolders<T>(
  mkdir: (name: string) => Promise<T>,
  isTaken: (e: unknown) => boolean,
  names: readonly string[] = SAMPLE_FOLDERS,
): Promise<T[]> {
  const made: T[] = [];
  for (const name of names) {
    try {
      made.push(await mkdir(name));
    } catch (e) {
      if (!isTaken(e)) throw e;
    }
  }
  return made;
}
