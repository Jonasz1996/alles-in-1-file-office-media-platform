// Favoriete en recent gebruikte tools, per browser (localStorage). Een gemak voor wie kijkt: werkt
// localStorage niet (privévenster, opslag uit), dan is de lijst gewoon leeg.
import { useSyncExternalStore } from "react";

const KEY = "platform.tools.prefs";
const MAX_RECENT = 6;
const MAX_FAVORITES = 50;

export interface ToolPrefs {
  favorites: string[];
  recent: string[];
}

const EMPTY: ToolPrefs = { favorites: [], recent: [] };
let cache: ToolPrefs | null = null;
const listeners = new Set<() => void>();

function ids(v: unknown, max: number): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string" && x.length < 64).slice(0, max) : [];
}

export function readPrefs(): ToolPrefs {
  if (cache) return cache;
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "null") as Partial<ToolPrefs> | null;
    cache = raw ? { favorites: ids(raw.favorites, MAX_FAVORITES), recent: ids(raw.recent, MAX_RECENT) } : EMPTY;
  } catch {
    cache = EMPTY;
  }
  return cache;
}

function write(next: ToolPrefs): void {
  cache = next;
  try {
    localStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    // niet bewaard; deze sessie werkt het wel
  }
  for (const l of listeners) l();
}

export function toggleFavorite(id: string): void {
  const p = readPrefs();
  const favorites = p.favorites.includes(id) ? p.favorites.filter((x) => x !== id) : [...p.favorites, id].slice(-MAX_FAVORITES);
  write({ ...p, favorites });
}

export function pushRecent(id: string): void {
  const p = readPrefs();
  if (p.recent[0] === id) return;
  write({ ...p, recent: [id, ...p.recent.filter((x) => x !== id)].slice(0, MAX_RECENT) });
}

export function useToolPrefs(): ToolPrefs {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    readPrefs,
    () => EMPTY,
  );
}

/** Voor tests: de cache vergeten. */
export function _resetPrefs(): void {
  cache = null;
}
