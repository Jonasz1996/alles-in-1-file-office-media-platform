// Plugins in de web-app (docs/plugins.md): welke plugins aan staan, uit GET /api/v1/plugins.
//
// Een plugin die uit staat, is in de web-app nergens: geen menu-item, geen Tools-kaart, geen
// rechtsklik-actie, geen beheerblok. Zijn code staat in een eigen chunk (lazy import) die zo nooit
// geladen wordt. Gebruik:
//   - in een component: `usePlugins()` (null zolang het onbekend is);
//   - buiten React (een `when` van een actie, een filter in een register): `pluginOn("video-edit")`.
// Klein gehouden: dit zit in de route Bestanden (groottebudget, npm run budget). De lijst wordt één
// keer per bezoek gevraagd; /beheer → Plugins zet hem na een wijziging zelf (setPlugins).

import { useSyncExternalStore } from "react";
import { api } from "../api";

let on: ReadonlySet<string> | null = null;
let asked = false;
const listeners = new Set<() => void>();

/** De lijst die aan staat zetten (na een wijziging in /beheer, of in tests). */
export function setPlugins(ids: readonly string[] | null): void {
  on = ids && new Set(ids);
  for (const l of [...listeners]) l();
}

function current(): ReadonlySet<string> | null {
  if (!asked && api.loggedIn) {
    asked = true;
    // Een oude server zonder plugins of een netwerkfout: niets tonen wat een plugin is
    api.request<{ on: string[] }>("GET", "/api/v1/plugins").then((r) => setPlugins(r.on), () => {});
  }
  return on;
}

/** Staat deze plugin aan? Onbekend (nog niet geladen) telt als uit. */
export function pluginOn(id: string): boolean {
  return !!current()?.has(id);
}

/** Na uitloggen of in tests: vergeten. */
export function resetPlugins(): void {
  asked = false;
  setPlugins(null);
}

/** De plugins die aan staan (null: nog niet geladen). */
export function usePlugins(): ReadonlySet<string> | null {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    current,
    () => null,
  );
}
