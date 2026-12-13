// De aanroepen van Sport (app/routers/sport.py): de Strava-vervanger in het platform.

import { api } from "../api";

const API = "/api/v1/sport";

/** De groepen van de keuzelijst, met hun sporten (zoals app/sport/track.SPORT_INFO). */
export const SPORT_GROUPS = {
  run: ["run", "trail", "vrun"],
  ride: ["ride", "gravel", "mtb", "ebike", "emtb", "vride"],
  walk: ["walk", "hike", "mountain"],
  winter: ["snowshoe", "ski", "xcski", "skate"],
  water: ["swim", "oswim", "row", "kayak", "canoe", "sup", "windsurf"],
  other: [
    "inline",
    "tri",
    "swimrun",
    "glide",
    "climb",
    "fitness",
    "yoga",
    "football",
    "tennis",
    "padel",
    "golf",
    "other",
  ],
} as const;
export type SportGroup = keyof typeof SPORT_GROUPS;
export type SportKind = (typeof SPORT_GROUPS)[SportGroup][number];
export const SPORTS: readonly SportKind[] = Object.values(SPORT_GROUPS).flat();
/** Sporten met het tempo (min/km) als maat in plaats van km/u. */
export const PACE_SPORTS: ReadonlySet<SportKind> = new Set<SportKind>([
  "run",
  "trail",
  "vrun",
  "walk",
  "hike",
  "mountain",
  "snowshoe",
  "swim",
  "oswim",
]);
/** De familie van de beste tijden (de records): wie erbij hoort, deelt de lijst. */
export function recordsFamily(s: SportKind | null): SportKind | null {
  if (!s) return "run";
  if (["run", "trail", "vrun"].includes(s)) return "run";
  if (["ride", "gravel", "mtb", "vride"].includes(s)) return "ride";
  if (["ebike", "emtb"].includes(s)) return "ebike";
  if (s === "walk" || s === "hike") return s;
  return null;
}

export interface ImportOutcome {
  name: string;
  status: "new" | "duplicate" | "error";
  id: string | null;
  reason: string | null;
}

export interface ActivityItem {
  id: string;
  name: string;
  sport: SportKind;
  start_at: string | null;
  day: string | null;
  distance: number;
  moving: number;
  elapsed: number;
  gain: number;
  avg_hr: number | null;
  /** "x,y x,y ..." op 0–1000 */
  preview: string;
}

export interface ActivityPage {
  items: ActivityItem[];
  cursor: string | null;
}

export interface Series {
  lat: number[];
  lon: number[];
  d: number[];
  t: (number | null)[] | null;
  ele: (number | null)[] | null;
  ele_raw: (number | null)[] | null;
  hr: (number | null)[] | null;
  cad: (number | null)[] | null;
  power: (number | null)[] | null;
  speed: (number | null)[] | null;
}

export interface Split {
  km: number;
  distance: number;
  seconds: number;
  elev: number;
  hr: number | null;
}

export interface Activity {
  id: string;
  name: string;
  sport: SportKind;
  start_at: string | null;
  day: string | null;
  notes: string;
  distance: number;
  elapsed: number;
  moving: number;
  gain: number;
  loss: number;
  ele_min: number | null;
  ele_max: number | null;
  max_speed: number;
  avg_hr: number | null;
  max_hr: number | null;
  avg_cad: number | null;
  avg_power: number | null;
  points: number;
  fixed: number;
  ele_filter: boolean;
  /** zuid, west, noord, oost */
  bbox: [number, number, number, number];
  efforts: Record<string, number>;
  calories: number | null;
  /** Wat een import meebracht (weer, beschrijving, ...) */
  meta: Record<string, unknown>;
  gear: GearRef[];
  /** gpx, tcx, fit of manual (zelf ingevoerd, zonder bestand) */
  source_name: string;
  source_fmt: string;
  series: Series;
  splits: Split[];
}

export interface ActivityPatch extends Partial<Numbers> {
  name?: string;
  sport?: SportKind;
  notes?: string;
  ele_filter?: boolean;
  /** De uitrusting (vervangt wat er was) */
  gear?: string[];
}

/** De cijfers van een activiteit zonder kaart (zelf ingevoerd of uit de totalen van het bestand). */
export interface Numbers {
  start_at: string;
  elapsed: number;
  moving: number | null;
  distance: number;
  gain: number;
  loss: number;
  avg_hr: number | null;
  max_hr: number | null;
  calories: number | null;
}

export interface ManualIn extends Partial<Numbers> {
  sport: SportKind;
  start_at: string;
  elapsed: number;
  name?: string | null;
  notes?: string;
}

export interface Totals {
  key: string;
  count: number;
  distance: number;
  moving: number;
  gain: number;
}

export interface Stats {
  year: number;
  years: number[];
  months: Totals[];
  weeks: Totals[];
  per_year: Totals[];
  per_sport: Totals[];
  all_time: Totals;
}

export interface RecordRow {
  distance: number;
  best: { id: string; name: string; day: string | null; seconds: number }[];
}

export interface Records {
  sport: SportKind;
  rows: RecordRow[];
}

export interface SportConfig {
  tiles: boolean;
  attribution: string | null;
  can_edit: boolean;
  tiles_url: string | null;
}

function query(
  params: Record<string, string | number | null | undefined>,
): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params))
    if (v !== null && v !== undefined && v !== "") q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : "";
}

/** Eén bestand (GPX, TCX, .gz of een zip) als ruwe body. */
export async function importFile(file: File): Promise<ImportOutcome[]> {
  const res = await api.rawRequest(`${API}/import`, {
    method: "POST",
    body: file,
    headers: {
      "Content-Type": "application/octet-stream",
      "X-File-Name": encodeURIComponent(file.name),
    },
  });
  return ((await res.json()) as { results: ImportOutcome[] }).results;
}

export async function importFiles(
  ids: readonly string[],
): Promise<ImportOutcome[]> {
  const r = await api.request<{ results: ImportOutcome[] }>(
    "POST",
    `${API}/import-files`,
    { ids },
  );
  return r.results;
}

export function activities(p: {
  sport?: SportKind | null;
  year?: number | null;
  q?: string | null;
  gear?: string | null;
  cursor?: string | null;
}): Promise<ActivityPage> {
  return api.request<ActivityPage>(
    "GET",
    `${API}/activities${query({ ...p, limit: 50 })}`,
  );
}

/** Zelf invoeren, zonder bestand. */
export function addActivity(body: ManualIn): Promise<Activity> {
  return api.request<Activity>("POST", `${API}/activities`, body);
}

export function activity(id: string): Promise<Activity> {
  return api.request<Activity>(
    "GET",
    `${API}/activities/${encodeURIComponent(id)}`,
  );
}

export function patchActivity(
  id: string,
  body: ActivityPatch,
): Promise<Activity> {
  return api.request<Activity>(
    "PATCH",
    `${API}/activities/${encodeURIComponent(id)}`,
    body,
  );
}

export function deleteActivity(id: string): Promise<void> {
  return api.request<void>(
    "DELETE",
    `${API}/activities/${encodeURIComponent(id)}`,
  );
}

/** Het originele bestand ophalen en als download aanbieden. */
export async function downloadSource(
  a: Pick<Activity, "id" | "source_name">,
): Promise<void> {
  const res = await api.rawRequest(
    `${API}/activities/${encodeURIComponent(a.id)}/file`,
  );
  const url = URL.createObjectURL(await res.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = a.source_name.replace(/\.gz$/i, "") || "activiteit.gpx";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export function stats(
  year?: number | null,
  sport?: SportKind | null,
): Promise<Stats> {
  return api.request<Stats>("GET", `${API}/stats${query({ year, sport })}`);
}

export function records(sport: SportKind): Promise<Records> {
  return api.request<Records>("GET", `${API}/records${query({ sport })}`);
}

export function sportConfig(): Promise<SportConfig> {
  return api.request<SportConfig>("GET", `${API}/config`);
}

export function saveSportConfig(
  tiles_url: string | null,
  attribution: string | null,
): Promise<SportConfig> {
  return api.request<SportConfig>("PUT", `${API}/config`, {
    tiles_url,
    attribution,
  });
}

/** Een kaarttegel via de server (met het token), als object-URL; null als hij er niet is. */
export async function tileUrl(
  z: number,
  x: number,
  y: number,
  signal?: AbortSignal,
): Promise<string | null> {
  try {
    const res = await api.rawRequest(`${API}/tiles/${z}/${x}/${y}`, { signal });
    return URL.createObjectURL(await res.blob());
  } catch {
    return null;
  }
}

// --- uitrusting (app/routers/sport_gear.py) ---------------------------------------------------

export const GEAR_KINDS = [
  "shoes",
  "bike",
  "trainer",
  "boat",
  "skis",
  "snowshoes",
  "racket",
  "board",
  "paddle",
  "skates",
  "other",
] as const;
export type GearKind = (typeof GEAR_KINDS)[number];

export interface GearRef {
  id: string;
  name: string;
  kind: GearKind;
  active: boolean;
}

export interface Gear extends GearRef {
  notes: string;
  /** meter, wat er al op stond vóór Sport */
  start_distance: number;
  /** meter; een melding als het totaal erover gaat */
  alert_distance: number | null;
  default_sports: SportKind[];
  /** meter: start_distance + de activiteiten */
  distance: number;
  moving: number;
  count: number;
  last: string | null;
  over: boolean;
}

export interface GearIn {
  name: string;
  kind: GearKind;
  notes?: string;
  active?: boolean;
  start_distance?: number;
  alert_distance?: number | null;
  default_sports?: SportKind[];
}

export function gearList(): Promise<Gear[]> {
  return api.request<Gear[]>("GET", `${API}/gear`);
}

export function addGear(body: GearIn): Promise<Gear> {
  return api.request<Gear>("POST", `${API}/gear`, body);
}

export function patchGear(id: string, body: Partial<GearIn>): Promise<Gear> {
  return api.request<Gear>(
    "PATCH",
    `${API}/gear/${encodeURIComponent(id)}`,
    body,
  );
}

export function deleteGear(id: string): Promise<void> {
  return api.request<void>("DELETE", `${API}/gear/${encodeURIComponent(id)}`);
}

// --- overnemen uit FitTrackee ---

export interface FtState {
  state: "running" | "done" | "failed";
  message: string;
  total: number;
  done: number;
  new: number;
  linked: number;
  updated: number;
  manual: number;
  failed: number;
  gear: number;
  photos: number;
  version: string;
  errors: string[];
  started_at: string;
  finished_at: string | null;
}

export function fittrackeeState(): Promise<FtState | null> {
  return api.request<FtState | null>("GET", `${API}/fittrackee`);
}

export function fittrackeeStart(
  url: string,
  email: string,
  password: string,
): Promise<FtState> {
  return api.request<FtState>("POST", `${API}/fittrackee`, {
    url,
    email,
    password,
  });
}

/** De foto's van een activiteit (overgenomen uit FitTrackee): ids van bestanden en hun map. */
export function photosOf(a: Pick<Activity, "meta">): {
  ids: string[];
  folder: string | null;
} {
  const ids = Array.isArray(a.meta.photos)
    ? a.meta.photos.filter((x): x is string => typeof x === "string")
    : [];
  const folder =
    typeof a.meta.photos_folder === "string" ? a.meta.photos_folder : null;
  return { ids, folder };
}
