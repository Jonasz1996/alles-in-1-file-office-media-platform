// Afspeeldiagnose (Android-Chrome, 2026-11-29): wat de i-knop van de speler toont, ook als het
// afspelen mislukte. Puur (de browser komt binnen als DiagEnv), zodat het in vitest te testen is.
// De regels zijn ook als tekst te kopiëren (een screenshot van een gsm is soms te klein). Geen
// sid of ander geheim: de sid zit in de adressen, die staan er niet in.

import type { ClientProfile, PlayOut } from "../media/types";
import type { EngineKind } from "./engine";

export interface DiagEnv {
  /** MediaSource.isTypeSupported (of ManagedMediaSource); null zonder MSE */
  isTypeSupported: ((type: string) => boolean) | null;
  managed: boolean;
  canPlayType(type: string): string;
  /** Een service worker bedient deze pagina */
  serviceWorker: boolean;
  userAgent: string;
}

export interface DiagInput {
  out: PlayOut | null;
  kind: EngineKind | null;
  profile: ClientProfile | null;
  mediaError: { code: number; message: string } | null;
  error: unknown;
  picture: { width: number; height: number } | null;
  /** De speler viel terug op MSE (het bestand of native HLS speelde niet) */
  fellBack?: boolean;
  /** Wat er bij direct afspelen ontbrak: geluid of beeld */
  missing?: "audio" | "picture" | null;
  /** Tijd tot het eerste beeld (ms) */
  ttffMs?: number | null;
}

/** De sleutels onder player.diag (in deze volgorde in het paneel). */
export type DiagKey =
  | "engine"
  | "mode"
  | "reasons"
  | "container"
  | "video"
  | "audio"
  | "mime"
  | "mseMime"
  | "fileMime"
  | "hls"
  | "engines"
  | "client"
  | "sw"
  | "fallback"
  | "error"
  | "mediaError"
  | "picture"
  | "ttff"
  | "ua";

export type DiagRow = [DiagKey, string];

const MEDIA_ERRORS: Record<number, string> = {
  1: "MEDIA_ERR_ABORTED",
  2: "MEDIA_ERR_NETWORK",
  3: "MEDIA_ERR_DECODE",
  4: "MEDIA_ERR_SRC_NOT_SUPPORTED",
};

function safe<T>(fn: () => T, fallback: T): T {
  try {
    return fn();
  } catch {
    return fallback;
  }
}

/** canPlayType als leesbaar woord: "" wordt "nee". */
function word(answer: string): string {
  return answer === "" ? "nee" : answer;
}

export function engineName(kind: EngineKind | null, managed: boolean): string {
  if (kind === null) return "geen";
  if (kind === "mse") return managed ? "MMS (ManagedMediaSource)" : "MSE";
  if (kind === "hls") return "native HLS";
  return "bestand (<video src>)";
}

export function errorCode(e: unknown): string | null {
  if (e === null || e === undefined) return null;
  const err = e as { status?: unknown; code?: unknown; name?: unknown; message?: unknown };
  const parts: string[] = [];
  if (typeof err.code === "string" && err.code) parts.push(err.code);
  if (typeof err.status === "number") parts.push(String(err.status));
  if (!parts.length && typeof err.name === "string") parts.push(err.name);
  if (typeof err.message === "string" && err.message) parts.push(err.message.slice(0, 120));
  return parts.join(" · ") || String(e).slice(0, 120);
}

/** De regels van het paneel. */
export function diagRows(input: DiagInput, env: DiagEnv): DiagRow[] {
  const { out, profile } = input;
  const rows: DiagRow[] = [];
  rows.push(["engine", engineName(input.kind, env.managed)]);
  rows.push(["mode", out ? out.mode : "-"]);
  rows.push(["reasons", out?.reasons.length ? out.reasons.join(", ") : "-"]);
  rows.push(["container", out?.source?.container ?? "-"]);
  rows.push(["video", out?.source?.video ?? "-"]);
  const ch = out?.source?.audio_channels;
  rows.push(["audio", out?.source?.audio ? `${out.source.audio}${ch ? ` (${ch} kan.)` : ""}` : "-"]);
  rows.push(["mime", out?.mime ?? "-"]);
  if (out?.mime) {
    const mse = env.isTypeSupported ? safe(() => env.isTypeSupported?.(out.mime) ?? false, false) : null;
    rows.push(["mseMime", mse === null ? "geen MSE" : mse ? "ja" : "nee"]);
    rows.push(["fileMime", word(safe(() => env.canPlayType(out.mime), ""))]);
  }
  rows.push(["hls", word(safe(() => env.canPlayType("application/vnd.apple.mpegurl"), ""))]);
  if (profile) {
    const e = profile.engines;
    const on = [e.mse && "mse", e.mms && "mms", e.native_hls && "native_hls"].filter(Boolean).join(", ");
    rows.push(["engines", on || "geen"]);
    rows.push(["client", `${profile.client.name || "-"} (${profile.base})`]);
  }
  rows.push(["sw", env.serviceWorker ? "ja" : "nee"]);
  if (input.fellBack) {
    const why = input.missing === "audio" ? "geen geluid" : input.missing === "picture" ? "geen beeld" : "speelde niet";
    rows.push(["fallback", `ja: bestand/native HLS ${why}, nu via MSE`]);
  }
  rows.push(["error", errorCode(input.error) ?? "-"]);
  const me = input.mediaError;
  rows.push([
    "mediaError",
    me ? `${me.code} ${MEDIA_ERRORS[me.code] ?? ""}${me.message ? `: ${me.message}` : ""}`.trim() : "-",
  ]);
  if (input.picture && input.picture.height > 0) rows.push(["picture", `${input.picture.width}×${input.picture.height}`]);
  if (typeof input.ttffMs === "number") rows.push(["ttff", `${(input.ttffMs / 1000).toFixed(1)} s`]);
  rows.push(["ua", env.userAgent.slice(0, 200)]);
  return rows;
}

/** De regels als tekst om te kopiëren. label: de naam van een sleutel in de taal van de kijker. */
export function diagText(rows: DiagRow[], label: (k: DiagKey) => string): string {
  return rows.map(([k, v]) => `${label(k)}: ${v}`).join("\n");
}

/** De browser van nu. */
export function browserDiagEnv(video?: HTMLVideoElement | null): DiagEnv {
  const g = globalThis as unknown as {
    ManagedMediaSource?: { isTypeSupported(t: string): boolean };
    MediaSource?: { isTypeSupported(t: string): boolean };
  };
  const ms = g.ManagedMediaSource ?? g.MediaSource ?? null;
  const el = video ?? document.createElement("video");
  return {
    isTypeSupported: ms ? (t) => ms.isTypeSupported(t) : null,
    managed: !!g.ManagedMediaSource,
    canPlayType: (t) => el.canPlayType(t),
    serviceWorker: safe(() => !!navigator.serviceWorker?.controller, false),
    userAgent: navigator.userAgent,
  };
}
