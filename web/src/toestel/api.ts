// Toestel zoeken (plugin toestel-zoeken): de API (app/routers/toestel_zoeken.py) en wat de pagina
// uitrekent (puur, getest in toestel.test.ts).
import { api } from "../api";

export const API = "/api/v1/toestel-zoeken";

export interface Location {
  at: string;
  lat: number;
  lon: number;
  accuracy: number | null;
  altitude: number | null;
  speed: number | null;
  bearing: number | null;
  provider: string;
  battery: number | null;
  reason: "schedule" | "locate" | "app";
}

export interface Place {
  name: string | null;
  admin1: string | null;
  country: string | null;
}

export type CommandKind = "ring" | "stop" | "locate";
export type CommandStatus = "pending" | "delivered" | "busy" | "done" | "failed" | "expired";

export interface Command {
  id: string;
  kind: CommandKind;
  message: string;
  status: CommandStatus;
  created_at: string;
  delivered_at: string | null;
  done_at: string | null;
  detail: string;
}

export interface Device {
  id: string;
  name: string;
  model: string;
  os: string;
  app_version: string;
  enabled: boolean;
  created_at: string;
  last_seen_at: string | null;
  battery: number | null;
  charging: boolean | null;
  network: string;
  interval_min: number | null;
  direct: boolean;
  online: boolean;
  problem: string;
  last: Location | null;
  place: Place | null;
  commands: Command[];
}

export interface Overview {
  devices: Device[];
  tiles: boolean;
  attribution: string | null;
  keep_days: number;
}

export function getOverview(): Promise<Overview> {
  return api.request<Overview>("GET", `${API}/overview`);
}

export function renameDevice(id: string, name: string): Promise<Device> {
  return api.request<Device>("PATCH", `${API}/devices/${id}`, { name });
}

export function removeDevice(id: string): Promise<void> {
  return api.request<void>("DELETE", `${API}/devices/${id}`);
}

export function getLocations(id: string, hours: number): Promise<Location[]> {
  return api.request<Location[]>("GET", `${API}/devices/${id}/locations?hours=${hours}`);
}

export function sendCommand(id: string, kind: CommandKind, message = ""): Promise<Command> {
  return api.request<Command>("POST", `${API}/devices/${id}/commands`, { kind, message });
}

/** Een kaarttegel via de server (met het token), als object-URL; null als hij er niet is. */
export async function tileUrl(z: number, x: number, y: number, signal?: AbortSignal): Promise<string | null> {
  try {
    const res = await api.rawRequest(`${API}/tiles/${z}/${x}/${y}`, { signal });
    return URL.createObjectURL(await res.blob());
  } catch {
    return null;
  }
}

/** "Gent, Oost-Vlaanderen, België": wat er is, zonder herhaling. */
export function placeText(place: Place | null): string {
  if (!place) return "";
  const parts: string[] = [];
  for (const p of [place.name, place.admin1, place.country]) {
    if (p && !parts.includes(p)) parts.push(p);
  }
  return parts.join(", ");
}

export type Reach = "off" | "direct" | "recent" | "stale" | "never";

/** Hoe snel het toestel een opdracht krijgt: meteen (een open stroom), bij de volgende ronde,
 * of het meldde zich al lang niet meer (stale: twee rondes en een kwartier te laat). */
export function reach(d: Device, now: number = Date.now()): Reach {
  if (!d.enabled) return "off";
  if (d.online) return "direct";
  if (!d.last_seen_at) return "never";
  const every = (d.interval_min ?? 15) * 60_000;
  return now - Date.parse(d.last_seen_at) <= 2 * every + 15 * 60_000 ? "recent" : "stale";
}

/** De nieuwste opdracht van het toestel (de server geeft ze nieuwste eerst). */
export function latestCommand(d: Device): Command | null {
  return d.commands[0] ?? null;
}

/** Rinkelt het toestel nu (of is het onderweg)? Dan toont de pagina "Stoppen" als hoofdknop. */
export function ringing(d: Device): boolean {
  const c = latestCommand(d);
  return !!c && c.kind === "ring" && (c.status === "pending" || c.status === "delivered" || c.status === "busy");
}

/** Meter per pixel in Webmercator op deze breedte en zoom (tegels van 256 px). */
export function metersPerPixel(lat: number, z: number): number {
  return (156543.03392 * Math.cos((lat * Math.PI) / 180)) / 2 ** z;
}

/** Een link naar OpenStreetMap op deze plek (een nieuw tabblad, om er heen te gaan). */
export function osmLink(lat: number, lon: number): string {
  const la = lat.toFixed(6);
  const lo = lon.toFixed(6);
  return `https://www.openstreetmap.org/?mlat=${la}&mlon=${lo}#map=17/${la}/${lo}`;
}

