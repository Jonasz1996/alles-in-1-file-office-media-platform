// Favorieten en "Recent gebruikt" (tabbladbalk, testronde 8/12). Favorieten bewaart de server per
// gebruiker (GET/PUT /api/v1/menu, api/app/routers/menu.py): rechts in de balk, op een telefoon in
// de onderbalk, met een ster in de launcher. Recent gebruikt is per apparaat (localStorage, per
// gebruiker): de apps waar je het laatst was, voor de launcher.
import { useSyncExternalStore } from "react";
import { api } from "../api";

const URL = "/api/v1/menu";
export const MAX_FAVORITES = 6;
const MAX_RECENT = 8;
const EMPTY: readonly string[] = [];

let ids: readonly string[] | null = null;
let asked = false;
const listeners = new Set<() => void>();

function emit(): void {
  for (const l of [...listeners]) l();
}

function subscribe(cb: () => void): () => void {
  listeners.add(cb);
  return () => {
    listeners.delete(cb);
  };
}

function current(): readonly string[] | null {
  if (!asked && api.loggedIn) {
    asked = true;
    // Een oude server zonder /menu of een netwerkfout: geen favorieten, de rest werkt
    api.request<{ favorites: string[] }>("GET", URL).then(
      (r) => {
        // Video werd Films en Series (Jonas 8-12): een vastgepinde Video blijft als Films
        ids = r.favorites.map((id) => (id === "video" ? "films" : id));
        emit();
      },
      () => {
        ids = EMPTY;
        emit();
      },
    );
  }
  return ids;
}

/** De vastgepinde apps (ids), in de volgorde waarin je ze pinde; leeg zolang het laadt. */
export function useFavorites(): readonly string[] {
  return useSyncExternalStore(subscribe, current, () => null) ?? EMPTY;
}

/**
 * Pinnen of losmaken. `shown`: de apps die je nu kunt zien; een favoriet van een plugin die uit
 * staat, valt bij de volgende wijziging weg (anders telt hij mee voor de 6). false: al 6.
 * Meteen zichtbaar; lukt bewaren niet, dan terug zoals het was (en de fout gaat naar de aanroeper).
 */
export async function toggleFavorite(id: string, shown: ReadonlySet<string>): Promise<boolean> {
  const before = ids ?? EMPTY;
  const kept = before.filter((x) => shown.has(x));
  let next: string[];
  if (kept.includes(id)) next = kept.filter((x) => x !== id);
  else if (kept.length >= MAX_FAVORITES) return false;
  else next = [...kept, id];
  ids = next;
  emit();
  try {
    await api.request("PUT", URL, { favorites: next });
  } catch (e) {
    ids = before;
    emit();
    throw e;
  }
  return true;
}

/** Na uitloggen (een ander kan in dit tabblad inloggen) en in tests. */
export function resetFavorites(): void {
  asked = false;
  ids = null;
  emit();
}

/** In tests: een vaste lijst (geen verzoek). */
export function setFavoritesForTests(list: readonly string[] | null): void {
  asked = list !== null;
  ids = list;
  emit();
}

function recentKey(userId: string): string {
  return `platform.recentApps.${userId}`;
}

/** De apps waar je het laatst was, de nieuwste eerst (ids). */
export function recentApps(userId: string): string[] {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(recentKey(userId)) ?? "[]");
    return Array.isArray(raw) ? raw.filter((x): x is string => typeof x === "string").slice(0, MAX_RECENT) : [];
  } catch {
    return [];
  }
}

/** Na elke navigatie naar een app: vooraan in Recent gebruikt. */
export function noteRecent(userId: string, appId: string): void {
  const list = recentApps(userId);
  if (list[0] === appId) return;
  const next = [appId, ...list.filter((x) => x !== appId)].slice(0, MAX_RECENT);
  try {
    localStorage.setItem(recentKey(userId), JSON.stringify(next));
  } catch {
    // privévenster of vol: dan geen Recent gebruikt
  }
}

// --- de launcher (nav/Launcher.tsx): open of dicht, vanuit de knop, Ctrl+K en de onderbalk ---

let launcher = false;
const launcherListeners = new Set<() => void>();

// Wat je typt tussen Ctrl+K en het verschijnen van de launcher (de eerste keer laadt zijn chunk
// nog): niet naar de pagina eronder maar in het zoekveld van de launcher. Wie Ctrl+K drukt en
// meteen "bud" typt, ziet Budget.
let typed = "";
let catching = false;
let giveUp: ReturnType<typeof setTimeout> | undefined;

function catchKey(e: KeyboardEvent): void {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "Escape") {
    e.preventDefault();
    setLauncher(false);
    return;
  }
  if (e.key.length === 1) typed += e.key;
  else if (e.key === "Backspace") typed = typed.slice(0, -1);
  else if (e.key !== "Enter") return;
  e.preventDefault();
  e.stopPropagation();
}

function stopCatching(): void {
  if (catching) document.removeEventListener("keydown", catchKey, true);
  catching = false;
  clearTimeout(giveUp);
}

/** Open of sluit de launcher; "toggle" voor Ctrl+K. */
export function setLauncher(open: boolean | "toggle"): void {
  const next = open === "toggle" ? !launcher : open;
  if (next === launcher) return;
  launcher = next;
  typed = "";
  stopCatching();
  if (next && typeof document !== "undefined") {
    document.addEventListener("keydown", catchKey, true);
    catching = true;
    // Laadt de launcher niet (offline), dan na 3 s weer gewoon typen op de pagina
    giveUp = setTimeout(stopCatching, 3000);
  }
  for (const l of [...launcherListeners]) l();
}

/** Wat er al getypt is voor de launcher er stond (zonder iets te veranderen). */
export function typedSoFar(): string {
  return typed;
}

/** De launcher staat er (zijn zoekveld heeft de focus): vanaf nu typt de gebruiker daar zelf. */
export function launcherShown(): string {
  stopCatching();
  const all = typed;
  typed = "";
  return all;
}

export function useLauncher(): boolean {
  return useSyncExternalStore(
    (cb) => {
      launcherListeners.add(cb);
      return () => launcherListeners.delete(cb);
    },
    () => launcher,
    () => false,
  );
}
