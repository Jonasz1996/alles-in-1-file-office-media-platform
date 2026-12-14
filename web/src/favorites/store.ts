// Favorieten (BACKLOG punt 25): welke eigen mappen en bestanden een ster hebben, voor het menu
// in Bestanden. Eén keer geladen (GET /api/v1/favorites/ids), daarna bijgehouden bij elke klik.
// De API staat in api/app/routers/favorites.py; de pagina /favorieten in recent/FavoritesPage.

import { api } from "../api";

let ids: Set<string> | null = null;
// Van wie de lijst is: na uitloggen en inloggen als iemand anders opnieuw laden
let owner: string | null = null;
let loading: Promise<void> | null = null;
const listeners = new Set<() => void>();

function changed(): void {
  for (const l of [...listeners]) l();
}

/** Laadt de ids van deze gebruiker als dat nog niet gebeurde (een fout: later opnieuw). */
export function loadFavorites(user: string): Promise<void> {
  if (owner !== user) {
    owner = user;
    ids = null;
    loading = null;
  }
  if (ids) return Promise.resolve();
  loading ??= api
    .request<string[]>("GET", "/api/v1/favorites/ids")
    .then((got) => {
      if (owner !== user) return;
      ids = new Set(got);
      changed();
    })
    .finally(() => {
      loading = null;
    });
  return loading;
}

/** Of de node een ster heeft; null zolang de lijst niet geladen is. */
export function isFavorite(id: string): boolean | null {
  return ids ? ids.has(id) : null;
}

export async function setFavorite(id: string, on: boolean): Promise<void> {
  await api.request<void>(on ? "PUT" : "DELETE", `/api/v1/favorites/${id}`);
  ids ??= new Set();
  if (on) ids.add(id);
  else ids.delete(id);
  changed();
}

export function subscribeFavorites(cb: () => void): () => void {
  listeners.add(cb);
  return () => {
    listeners.delete(cb);
  };
}

/** Alleen voor tests. */
export function resetFavoritesForTests(start: string[] | null = null): void {
  ids = start ? new Set(start) : null;
  owner = start ? "test" : null;
  loading = null;
}
