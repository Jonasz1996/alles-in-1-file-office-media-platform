// Plugin navigatie (docs/navigatie.md): de API van /api/v1/navigatie. De browser praat nooit met
// Valhalla, Nominatim of een verkeersbron: alles gaat via de server, die ook de kaart serveert.
import { api } from "../api";

export const API = "/api/v1/navigatie";

export type Profiel = "auto" | "fiets" | "voet";

export interface Info {
  regions: { id: string; name: string }[];
  /** west, zuid, oost, noord; null zonder kaart */
  bounds: [number, number, number, number] | null;
  maxzoom: number;
  /** lon, lat, zoom */
  center: [number, number, number] | null;
  routing: boolean;
  traffic: boolean;
  attribution: string[];
  admin: boolean;
}

export interface Place {
  name: string;
  label: string;
  lat: number;
  lon: number;
}

export interface Melding {
  id: string;
  soort: string;
  titel: string;
  tekst: string;
  weg: string;
  /** [lon, lat] */
  punten: [number, number][];
  dicht: boolean;
  ernst: string;
  vertraging_s: number | null;
  begin: string | null;
  einde: string | null;
  bron: string;
  /** Alleen langs een route: meters vanaf het vertrek */
  op_route_m?: number;
}

export interface Stap {
  tekst: string;
  spraak: string;
  km: number;
  s: number;
  type: number;
  straat: string;
  /** Index in `lijn` waar de stap begint */
  i: number;
}

export interface Route {
  km: number;
  s: number;
  /** [lon, lat] */
  lijn: [number, number][];
  stappen: Stap[];
  verkeer: Melding[];
  vertraging_s: number;
}

export interface RouteResult {
  routes: Route[];
  vermeden: number;
  verkeer_fouten: Record<string, string>;
}

export interface Verkeer {
  items: Melding[];
  attribution: string[];
  errors: Record<string, string>;
  too_large?: boolean;
}

export const getInfo = (): Promise<Info> => api.request<Info>("GET", `${API}/info`);

export function search(q: string, near?: { lat: number; lon: number }): Promise<Place[]> {
  const p = new URLSearchParams({ q });
  if (near) {
    p.set("lat", near.lat.toFixed(4));
    p.set("lon", near.lon.toFixed(4));
  }
  return api.request<Place[]>("GET", `${API}/zoek?${p}`);
}

export const reverse = (lat: number, lon: number): Promise<Place> =>
  api.request<Place>("GET", `${API}/adres?lat=${lat.toFixed(6)}&lon=${lon.toFixed(6)}`);

export function planRoute(punten: { lat: number; lon: number }[], profiel: Profiel, vermijd: boolean): Promise<RouteResult> {
  return api.request<RouteResult>("POST", `${API}/route`, { punten, profiel, vermijd_afsluitingen: vermijd, alternatieven: 1 });
}

export function getTraffic(bbox: [number, number, number, number]): Promise<Verkeer> {
  return api.request<Verkeer>("GET", `${API}/verkeer?bbox=${bbox.map((v) => v.toFixed(4)).join(",")}`);
}

// --- beheer (Beheer → Plugins → Navigatie) ---

export interface RegionRow {
  id: string;
  name: string;
  name_en: string;
  bbox: [number, number, number, number];
  pbf: string[];
  estimate: { kaart: number; osm: number; routes: number; ram_bouwen: number };
  whole: boolean;
  status: "niet" | "bezig" | "klaar" | "fout" | "onderbroken";
  installed: { bytes: number; installed_at?: string } | null;
  job: { fase: string; done: number; total: number; error: string; started: string } | null;
  exact: { kaart: number; tiles: number; source: string; at: string } | null;
}

export interface Regions {
  storage: string;
  free: number | null;
  regions: RegionRow[];
  routedata: string[];
  routeserver: { ok: boolean; version?: string; error?: string };
}

export const getRegions = (): Promise<Regions> => api.request<Regions>("GET", `${API}/regios`);
export const computeSize = (id: string): Promise<RegionRow["exact"]> => api.request("POST", `${API}/regios/${id}/grootte`);
export const install = (id: string): Promise<unknown> => api.request("POST", `${API}/regios/${id}/installeren`);
export const removeRegion = (id: string): Promise<unknown> => api.request("DELETE", `${API}/regios/${id}`);

// --- hulp ---

/** Een grootte in bytes, leesbaar (MB tot GB). */
export function size(bytes: number | null | undefined): string {
  if (bytes == null) return "?";
  if (bytes >= 1e9) return `${(bytes / 1e9).toLocaleString("nl-BE", { maximumFractionDigits: 1 })} GB`;
  return `${Math.max(1, Math.round(bytes / 1e6)).toLocaleString("nl-BE")} MB`;
}

/** Een duur in seconden: "1 u 05" of "12 min". */
export function duration(s: number): string {
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} u ${String(m % 60).padStart(2, "0")}`;
}

export function distance(km: number): string {
  if (km < 1) return `${Math.round((km * 1000) / 10) * 10} m`;
  return `${km.toLocaleString("nl-BE", { maximumFractionDigits: km < 10 ? 1 : 0 })} km`;
}

/** Afstand in meters tussen twee punten [lon, lat] (vlak, goed genoeg op korte afstand). */
export function meters(a: readonly [number, number], b: readonly [number, number]): number {
  const lat = (((a[1] + b[1]) / 2) * Math.PI) / 180;
  const dx = (b[0] - a[0]) * 111_320 * Math.cos(lat);
  const dy = (b[1] - a[1]) * 110_540;
  return Math.hypot(dx, dy);
}

/** Waar op de lijn ben je? De index van het dichtste punt en de afstand ertoe (m). Zoekt vanaf
 * `from` vooruit (je rijdt niet terug), met een venster zodat een lange route snel blijft. */
export function nearestIndex(line: readonly (readonly [number, number])[], pos: readonly [number, number], from = 0): { i: number; d: number } {
  let best = { i: from, d: Number.POSITIVE_INFINITY };
  const end = Math.min(line.length, from + 400);
  for (let i = Math.max(0, from - 5); i < end; i++) {
    const d = meters(line[i], pos);
    if (d < best.d) best = { i, d };
  }
  return best;
}

/** De volgende stap na positie i op de lijn, en hoeveel meter tot het begin ervan. */
export function nextStep(route: Route, i: number): { step: Stap | null; index: number; meters: number } {
  const idx = route.stappen.findIndex((s) => s.i > i);
  if (idx < 0) return { step: null, index: -1, meters: 0 };
  let m = 0;
  for (let k = i; k < route.stappen[idx].i && k + 1 < route.lijn.length; k++) m += meters(route.lijn[k], route.lijn[k + 1]);
  return { step: route.stappen[idx], index: idx, meters: m };
}
