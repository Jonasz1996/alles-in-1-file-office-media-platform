// Plugin weer (docs/weer.md): de API van /api/v1/weer. Alles komt uit de cache van de server; de
// browser praat nooit met een weerdienst.
import { api } from "../api";

export const API = "/api/v1/weer";

export interface Loc {
  name: string;
  lat: number;
  lon: number;
  province: string;
  country: string;
  admin1?: string;
}

export interface Warning {
  level: "yellow" | "orange" | "red";
  kind: string;
  headline?: string;
  event?: string;
  description?: string;
  onset?: string;
  expires?: string;
}

export interface Summary {
  location: Loc;
  updated: string | null;
  available: boolean;
  attribution: string;
  temp?: number | null;
  feels?: number | null;
  text?: string;
  icon?: string;
  rain?: string;
  min?: number | null;
  max?: number | null;
  warning: { level: Warning["level"]; kind: string; headline: string } | null;
}

export interface Hour {
  time: string;
  temp: number | null;
  pop: number | null;
  mm: number | null;
  wind: number | null;
  gusts: number | null;
  wind_dir: string;
  text: string;
  icon: string;
}

export interface Day {
  date: string;
  min: number | null;
  max: number | null;
  mm: number | null;
  pop: number | null;
  wind: number | null;
  gusts: number | null;
  wind_dir: string;
  sunrise: string | null;
  sunset: string | null;
  uv: number | null;
  sun_hours: number | null;
  text: string;
  icon: string;
}

export interface Forecast extends Summary {
  current?: {
    temp: number | null;
    feels: number | null;
    feels_text: string;
    humidity: number | null;
    pressure: number | null;
    clouds: number | null;
    visibility_km: number | null;
    wind: number | null;
    gusts: number | null;
    wind_deg: number | null;
    wind_dir: string;
    beaufort: number | null;
    uv: number | null;
  };
  hourly?: Hour[];
  daily?: Day[];
  air?: Record<string, number | null>;
  air_text?: string;
  warnings: Warning[];
  moon: { age: number; lit: number; name: string };
  updated_days?: string | null;
  updated_warnings?: string | null;
}

export interface Drempels {
  vorst: boolean;
  vorst_grens: number;
  wind: boolean;
  wind_grens: number;
  regen: boolean;
  regen_grens: number;
  hitte: boolean;
  hitte_grens: number;
}

export interface Prefs {
  default: Loc;
  favorites: Loc[];
  drempels: Drempels;
  meldingen: boolean;
  waarschuwingen: boolean;
  ochtend: boolean;
  ochtend_uur: number;
  thuis: boolean;
  provinces?: string[];
  radar?: boolean;
  plugin_meldingen?: boolean;
}

export interface Advice {
  soort: string;
  text: string;
  link: string;
}

export interface History {
  date: string;
  hdd: number | null;
  sun_h: number | null;
  min: number | null;
  max: number | null;
  mm: number | null;
}

export function locQuery(loc: Pick<Loc, "lat" | "lon" | "name"> | null): string {
  if (!loc) return "";
  return `lat=${loc.lat}&lon=${loc.lon}&name=${encodeURIComponent(loc.name)}`;
}

export const getSummary = (signal?: AbortSignal) => api.request<Summary>("GET", `${API}/huidig`, undefined, { signal });
export const getForecast = (loc: Loc | null, fetchNow = false, signal?: AbortSignal) =>
  api.request<Forecast>("GET", `${API}/voorspelling?${locQuery(loc)}${fetchNow ? "&ophalen=1" : ""}`, undefined, { signal });
export const search = (q: string) => api.request<Loc[]>("GET", `${API}/zoek?q=${encodeURIComponent(q)}`);
export const getPrefs = () => api.request<Prefs>("GET", `${API}/voorkeuren`);
export const savePrefs = (p: Prefs) => api.request<Prefs>("PUT", `${API}/voorkeuren`, p);
export const getThuis = (days = 60) => api.request<{ location: Loc; advice: Advice[]; history: History[] }>("GET", `${API}/thuis?dagen=${days}`);

export function sameLoc(a: Pick<Loc, "lat" | "lon">, b: Pick<Loc, "lat" | "lon">): boolean {
  return a.lat.toFixed(2) === b.lat.toFixed(2) && a.lon.toFixed(2) === b.lon.toFixed(2);
}

export function deg(v: number | null | undefined): string {
  return v === null || v === undefined ? "–" : `${Math.round(v)}°`;
}

export function num(v: number | null | undefined, digits = 0): string {
  return v === null || v === undefined ? "–" : v.toFixed(digits).replace(".", ",");
}

/** "14:30" uit "2026-12-08T14:30" (de server geeft lokale tijd, Europe/Brussels). */
export function hhmm(t: string | null | undefined): string {
  return t ? t.slice(11, 16) : "";
}
