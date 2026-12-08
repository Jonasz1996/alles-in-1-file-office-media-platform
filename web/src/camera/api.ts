// Camera's (plugin camera, docs/camera.md): de API van de app, die doorgeeft aan de camera-opnemer.
// Tijden zijn Unix-seconden. Beelden en video gaan via /api/v1/camera/media/<sleutel>/…: een
// <img> of <video> kan geen Authorization-kop sturen, de sleutel komt uit GET /cameras.

import { api } from "../api";

const API = "/api/v1/camera";
const ADMIN = "/api/v1/admin/camera";

export type Mode = "continu" | "beweging" | "geen";

export interface Camera {
  id: string;
  name: string;
  mode: Mode;
  recording: boolean;
  motion: boolean;
  live_at: number | null;
  first: number | null;
  /** Geen beeld meer van de opnemer (sinds, Unix-seconden, als bekend) */
  offline?: boolean;
  offline_since?: number | null;
  /** Wat de opnames van deze camera innemen, en hoeveel dagen hij ze bewaart (Jonas 8-12) */
  bytes?: number;
  retention_days?: number | null;
}

export interface CameraList {
  cameras: Camera[];
  key: string;
  segment_s: number | null;
  now: number;
  /** De schijf van de opnemer */
  disk?: { total: number; free: number } | null;
  /** Opnemer 1.2.0: opnames downloaden, naar Bestanden, vastzetten en verwijderen */
  manage?: boolean;
}

export interface Segment {
  name: string; // JJJJ-MM-DD/UUMMSS.mp4 (UTC)
  start: number;
  end: number;
  size: number;
}

export interface MotionEvent {
  id: number;
  start: number;
  end: number;
  score: number;
  open: boolean;
}

/** Een vastgezet stuk: de opnemer ruimt het niet op (bewaartijd, schijf bijna vol). */
export interface Pin {
  id: number;
  start: number;
  end: number;
  note: string;
  created: number;
}

export interface Timeline {
  segments: Segment[];
  events: MotionEvent[];
  /** Opnemer 1.2.0 */
  pins?: Pin[];
}

/** Per uur (UTC, begin in Unix-seconden) wat er is. */
export interface Hour {
  start: number;
  segments: number;
  seconds: number;
  bytes: number;
  events: number;
}

export interface Hours {
  hours: Hour[];
  bytes: number;
  pins: Pin[];
  retention_days: number;
}

export interface Deleted {
  deleted: number;
  bytes: number;
  /** Vastgezet, bleef staan */
  pinned: number;
  /** Nog bezig met opnemen, bleef staan */
  open: number;
  events: number;
}

export function cameras(): Promise<CameraList> {
  return api.request<CameraList>("GET", `${API}/cameras`);
}

export function timeline(cam: string, from: number, to: number): Promise<Timeline> {
  const q = new URLSearchParams({ from: String(Math.floor(from)), to: String(Math.ceil(to)) });
  return api.request<Timeline>("GET", `${API}/cameras/${encodeURIComponent(cam)}/timeline?${q}`);
}

export function hours(cam: string): Promise<Hours> {
  return api.request<Hours>("GET", `${API}/cameras/${encodeURIComponent(cam)}/hours`);
}

/** Een stuk als mp4 naar een map in Bestanden (op de achtergrond; een melding als het er staat). */
export function copyClip(cam: string, from: number, to: number, folderId: string): Promise<{ name: string }> {
  return api.request("POST", `${API}/cameras/${encodeURIComponent(cam)}/copy`, { from, to, folder_id: folderId });
}

export function pin(cam: string, from: number, to: number, note = ""): Promise<Pin> {
  return api.request("POST", `${ADMIN}/cameras/${encodeURIComponent(cam)}/pins`, { from, to, note });
}

export function unpin(cam: string, id: number): Promise<{ ok: boolean }> {
  return api.request("DELETE", `${ADMIN}/cameras/${encodeURIComponent(cam)}/pins/${id}`);
}

export function deleteRange(cam: string, from: number, to: number): Promise<Deleted> {
  return api.request("POST", `${ADMIN}/cameras/${encodeURIComponent(cam)}/delete`, { from, to });
}

const seg = encodeURIComponent;

export function liveUrl(key: string, cam: string, tick: number): string {
  return `${API}/media/${seg(key)}/${seg(cam)}/live.jpg?t=${tick}`;
}

export function segmentUrl(key: string, cam: string, s: Pick<Segment, "name">): string {
  const [day, file] = s.name.split("/");
  return `${API}/media/${seg(key)}/${seg(cam)}/segments/${seg(day ?? "")}/${seg(file ?? "")}`;
}

export function eventImageUrl(key: string, cam: string, id: number): string {
  return `${API}/media/${seg(key)}/${seg(cam)}/events/${id}.jpg`;
}

/** Een stuk (hoogstens een dag) als één mp4; download: als bestand met een naam. */
export function clipUrl(key: string, cam: string, from: number, to: number, download = false): string {
  const q = new URLSearchParams({ from: String(Math.floor(from)), to: String(Math.ceil(to)) });
  if (download) q.set("download", "1");
  return `${API}/media/${seg(key)}/${seg(cam)}/clip.mp4?${q}`;
}

// --- beheer ---------------------------------------------------------------------------------

export interface MotionSettings {
  enabled: boolean;
  percent: number;
  pixel: number;
  min_frames: number;
  post_s: number;
}

export interface CameraConfig {
  id: string;
  name: string;
  enabled: boolean;
  url: string;
  detect_url: string;
  username: string;
  /** Alleen bij bewaren; leeg = het oude houden */
  password?: string;
  has_password?: boolean;
  onvif: { host: string; port: number; profile: string };
  /** Merk (camera/brands.ts): ONVIF-poort en voorbeeldadressen; opnemer 1.1 bewaart het */
  brand?: string;
  mode: Mode;
  retention_days: number;
  motion: MotionSettings;
  notify: boolean;
  visible_to_all: boolean;
}

export interface Status {
  version: string;
  segment_s: number;
  disk: { total: number; free: number; min_free: number };
  cameras: Record<
    string,
    {
      recording: boolean;
      watching: boolean;
      motion?: boolean;
      bytes: number;
      first: number | null;
      live_at?: number | null;
      /** Opnemer 1.1: geen beeld sinds (Unix-seconden), met de reden in gewone woorden */
      down_since?: number | null;
      reason?: string;
      errors?: Record<string, string[]>;
    }
  >;
}

export interface Profile {
  token: string;
  name: string;
  encoding: string;
  width: number;
  height: number;
  stream_uri: string;
  snapshot_uri: string;
}

export interface Found {
  host: string;
  port: number;
  name: string;
  hardware: string;
}

export function getConfig(): Promise<{ cameras: CameraConfig[] }> {
  return api.request("GET", `${ADMIN}/config`);
}

export function putConfig(cameras: CameraConfig[]): Promise<{ cameras: CameraConfig[] }> {
  return api.request("PUT", `${ADMIN}/config`, { cameras });
}

export function status(): Promise<Status> {
  return api.request("GET", `${ADMIN}/status`);
}

export function probe(body: { host: string; port: number; username: string; password: string; camera?: string }): Promise<{
  info: { manufacturer?: string; model?: string };
  profiles: Profile[];
  /** Opnemer 1.1: de poort waar ONVIF antwoordde (ook een andere dan gevraagd) */
  port?: number;
}> {
  return api.request("POST", `${ADMIN}/onvif/probe`, body);
}

export function discover(): Promise<{ cameras: Found[] }> {
  return api.request("GET", `${ADMIN}/onvif/discover`);
}

// --- pure stukjes (getest in camera.test.ts) -----------------------------------------------------

/** Middernacht (lokale tijd) van de dag van t, en de volgende middernacht, in seconden. */
export function dayRange(t: number): [number, number] {
  const d = new Date(t * 1000);
  const start = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const end = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1);
  return [start.getTime() / 1000, end.getTime() / 1000];
}

/** Een stuk [a, b) als links en breedte in procent van [from, to), afgekapt. */
export function span(a: number, b: number, from: number, to: number): { left: number; width: number } | null {
  const lo = Math.max(a, from);
  const hi = Math.min(b, to);
  if (hi <= lo) return null;
  const len = to - from;
  return { left: ((lo - from) / len) * 100, width: Math.max(0.15, ((hi - lo) / len) * 100) };
}

/** Welk stuk afspelen voor tijd t, en waar daarin: het stuk dat t bevat, anders het eerste erna. */
export function seek(segments: readonly Segment[], t: number): { index: number; offset: number } | null {
  for (let i = 0; i < segments.length; i++) {
    const s = segments[i]!;
    if (t < s.end) return { index: i, offset: Math.max(0, t - s.start) };
  }
  return null;
}

/** Een aaneengesloten stuk opname: stukken die op elkaar volgen (hoogstens `gap` s ertussen). */
export interface Run {
  start: number;
  end: number;
  size: number;
  segments: number;
}

export function runs(segments: readonly Segment[], gap = 30): Run[] {
  const out: Run[] = [];
  for (const s of [...segments].sort((a, b) => a.start - b.start)) {
    const last = out[out.length - 1];
    if (last && s.start - last.end <= gap) {
      last.end = Math.max(last.end, s.end);
      last.size += s.size;
      last.segments += 1;
    } else {
      out.push({ start: s.start, end: s.end, size: s.size, segments: 1 });
    }
  }
  return out;
}

/** De vastgezette stukken die [a, b) raken. */
export function pinsIn(pins: readonly Pin[] | undefined, a: number, b: number): Pin[] {
  return (pins ?? []).filter((p) => p.start < b && p.end > a);
}

/** Een dag (lokale tijd) uit de uren van GET …/hours. */
export interface Day {
  start: number;
  end: number;
  segments: number;
  seconds: number;
  bytes: number;
  events: number;
}

/** De uren samen per dag in de tijdzone van de browser, de nieuwste eerst. */
export function days(rows: readonly Hour[]): Day[] {
  const byDay = new Map<number, Day>();
  for (const h of rows) {
    const [start, end] = dayRange(h.start);
    const d = byDay.get(start) ?? { start, end, segments: 0, seconds: 0, bytes: 0, events: 0 };
    d.segments += h.segments;
    d.seconds += h.seconds;
    d.bytes += h.bytes;
    d.events += h.events;
    byDay.set(start, d);
  }
  return [...byDay.values()].sort((a, b) => b.start - a.start);
}

/** "08:10" op de dag die om `dayStart` (lokale middernacht) begint, in Unix-seconden; null als
 * het geen tijd is. Ook rond de omschakeling van zomer- en wintertijd. */
export function timeOn(dayStart: number, value: string): number | null {
  const m = /^(\d{1,2}):(\d{2})$/.exec(value);
  if (!m) return null;
  const h = Number(m[1]);
  const min = Number(m[2]);
  if (h > 23 || min > 59) return null;
  const d = new Date(dayStart * 1000);
  return new Date(d.getFullYear(), d.getMonth(), d.getDate(), h, min).getTime() / 1000;
}

/** Een id uit een naam: kleine letters, cijfers en -, hoogstens 32 tekens. */
export function slug(name: string): string {
  return (
    name
      .normalize("NFD")
      .replace(/\p{Diacritic}/gu, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 32) || "camera"
  );
}

/** Een id dat nog vrij is (naam, naam-2, …). */
export function freeId(name: string, taken: readonly string[]): string {
  const base = slug(name);
  let id = base;
  for (let n = 2; taken.includes(id); n++) id = `${base.slice(0, 29)}-${n}`;
  return id;
}

export function newCamera(name: string, taken: readonly string[]): CameraConfig {
  return {
    id: freeId(name, taken),
    name,
    enabled: true,
    url: "",
    detect_url: "",
    username: "",
    password: "",
    onvif: { host: "", port: 80, profile: "" },
    brand: "",
    mode: "beweging",
    retention_days: 7,
    motion: { enabled: true, percent: 1, pixel: 25, min_frames: 2, post_s: 10 },
    notify: false,
    visible_to_all: false,
  };
}

/** Een ONVIF-adres zonder login erin (die staat apart: gebruiker en wachtwoord). */
export function withoutLogin(uri: string): string {
  try {
    const u = new URL(uri);
    u.username = "";
    u.password = "";
    return u.toString();
  } catch {
    return uri;
  }
}
