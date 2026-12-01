// Plugins in de web-app (docs/plugins.md): welke plugins aan staan, uit GET /api/v1/plugins.
//
// Een plugin die uit staat, is in de web-app nergens: geen menu-item, geen Tools-kaart, geen
// rechtsklik-actie, geen beheerblok. Zijn code staat in een eigen chunk (lazy import) die zo nooit
// geladen wordt. Gebruik:
//   - in een component: `const on = usePlugin("video-edit")` (false zolang het onbekend is);
//   - buiten React (een `when` van een actie, een filter in een register): `pluginOn("video-edit")`.
// Dit bestand is klein en importeert niets zwaars: het zit in de hoofdbundel.

import { useSyncExternalStore } from "react";
import { api } from "../api";

const URL = "/api/v1/plugins";
/** Na zoveel ms vraagt de app opnieuw (een beheerder kan iets uitzetten in een ander tabblad). */
export const PLUGINS_TTL = 5 * 60_000;

let on: ReadonlySet<string> | null = null;
let at = Number.NEGATIVE_INFINITY;
let inflight: Promise<void> | null = null;
const listeners = new Set<() => void>();

function emit(): void {
  for (const l of [...listeners]) l();
}

/** De lijst die aan staat zetten (na een wijziging in /beheer, of in tests). */
export function setPlugins(ids: readonly string[] | null): void {
  const next = ids === null ? null : new Set(ids);
  at = Date.now();
  if (next && on && next.size === on.size && [...next].every((id) => on?.has(id))) return;
  on = next;
  emit();
}

/** Opnieuw vragen (twee keer tegelijk is één verzoek). */
export function loadPlugins(): Promise<void> {
  if (inflight) return inflight;
  if (!api.loggedIn) return Promise.resolve();
  const p = api.request<{ on: string[] }>("GET", URL).then(
    (r) => setPlugins(r.on),
    () => {
      // Een oude server zonder plugins (404) of een netwerkfout: niets verbergen wat er was
      at = Date.now();
    },
  );
  inflight = p;
  void p.finally(() => {
    if (inflight === p) inflight = null;
  });
  return p;
}

function current(): ReadonlySet<string> | null {
  if (Date.now() - at >= PLUGINS_TTL) void loadPlugins();
  return on;
}

/** Staat deze plugin aan? Onbekend (nog niet geladen) telt als uit. */
export function pluginOn(id: string): boolean {
  return current()?.has(id) ?? false;
}

/** Na uitloggen: vergeten. */
export function resetPlugins(): void {
  on = null;
  at = Number.NEGATIVE_INFINITY;
  emit();
}

function subscribe(cb: () => void): () => void {
  listeners.add(cb);
  return () => {
    listeners.delete(cb);
  };
}

/** De plugins die aan staan (null: nog niet geladen). */
export function usePlugins(): ReadonlySet<string> | null {
  return useSyncExternalStore(subscribe, current, () => null);
}

export function usePlugin(id: string): boolean {
  return usePlugins()?.has(id) ?? false;
}
