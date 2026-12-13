// Downloader (plugin downloader): types en hulpjes zonder React, zodat ze te testen zijn.

import type { MessageKey } from "../i18n";

export const API = "/api/v1/downloader";

export type Kind = "http" | "ftp" | "video" | "torrent";
export type State = "queued" | "active" | "paused" | "done" | "failed" | "infected";

export interface Item {
  id: string;
  url: string;
  kind: Kind;
  mode: string;
  name: string;
  size: number | null;
  done_bytes: number;
  speed: number;
  parts: number;
  state: State;
  error: string | null;
  virus: string | null;
  attempts: number;
  node_id: string | null;
  torrent_id: string | null;
  file: boolean;
  created_at: string;
  done_at: string | null;
}

export interface Package {
  id: string;
  name: string;
  target: "cloud" | "pc";
  folder_id: string | null;
  folder_name: string | null;
  scan: boolean;
  extract: boolean;
  created_at: string;
  items: Item[];
}

export interface Caps {
  scan: boolean;
  video: boolean;
  torrent: boolean;
  extract: boolean;
  keep_days: number;
}

export interface Overview {
  packages: Package[];
  caps: Caps;
}

// Zoals app/downloader/links.py (find): de links in een stuk tekst, zonder dubbele
const FIND = /(?:magnet:\?[^\s"'<>]+|(?:https?|ftps?):\/\/[^\s"'<>]+)/gi;

export function findLinks(text: string): string[] {
  const seen = new Set<string>();
  for (const m of text.matchAll(FIND)) {
    seen.add(m[0].replace(/[).,;\]>'"]+$/, ""));
    if (seen.size >= 500) break;
  }
  return [...seen];
}

const ERRORS = new Set([
  "network",
  "private",
  "webpage",
  "too_big",
  "incomplete",
  "changed",
  "ftp",
  "video",
  "video_off",
  "torrent_admin",
  "torrent_pc",
  "torrent_off",
  "torrent_url",
  "torrent",
  "scan_off",
  "scan_failed",
  "scan_too_big",
  "folder",
  "place",
  "unpack",
  "expired",
  "error",
]);

/** De reden van de server ("status_404", "network: ReadTimeout", "video: …") als sleutel en
 * eventueel een detail. Een onbekende reden (bv. van qBittorrent) blijft zoals hij is. */
export function errorKey(
  code: string,
): { key: MessageKey; vars?: Record<string, string>; detail: string } | { text: string } {
  const i = code.indexOf(": ");
  const base = i < 0 ? code : code.slice(0, i);
  const detail = i < 0 ? "" : code.slice(i + 2);
  const status = /^status_(\d{3})$/.exec(base);
  if (status) return { key: "downloader.error.status", vars: { code: status[1] }, detail };
  if (ERRORS.has(base)) return { key: `downloader.error.${base}` as MessageKey, detail };
  return { text: code };
}

/** Is er nog iets bezig (dan vaker verversen)? */
export function busy(packages: readonly Package[]): boolean {
  return packages.some((p) => p.items.some((i) => i.state === "queued" || i.state === "active"));
}

/** Klaar voor de pc en nog niet opgehaald op deze pagina: de ids die net klaar kwamen. */
export function newlyReady(packages: readonly Package[], watching: ReadonlySet<string>): string[] {
  const out: string[] = [];
  for (const p of packages) {
    if (p.target !== "pc") continue;
    for (const i of p.items) if (i.state === "done" && i.file && watching.has(i.id)) out.push(i.id);
  }
  return out;
}

export function pct(i: Item): number | null {
  if (i.state === "done") return 100;
  if (!i.size) return null;
  return Math.min(100, Math.floor((i.done_bytes / i.size) * 100));
}
