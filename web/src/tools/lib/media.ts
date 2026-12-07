// Tools → Converteren, audio en video: de opties voor POST /api/v1/tools/media/convert
// (api/app/routers/media_convert.py ConvertOpts) en tijden als 1:23 of 1:02:03.

export type MediaTarget = "mp4" | "mov" | "mkv" | "webm" | "gif" | "mp3" | "m4a" | "aac" | "ogg" | "opus" | "flac" | "wav";
export const VIDEO_TARGETS: ReadonlySet<MediaTarget> = new Set(["mp4", "mov", "mkv", "webm", "gif"]);

export interface MediaOpts {
  target: MediaTarget;
  video: boolean;
  audio: boolean;
  height: number;
  quality: "hoog" | "normaal" | "klein";
  audio_k: number;
  fps: number;
  start_s: number;
  end_s: number;
  speed: 0.5 | 1 | 1.5 | 2;
  mono: boolean;
  normalize: boolean;
}

/** "90", "1:30", "1:02:03" of "1:30,5" naar seconden; leeg = 0; ongeldig = null. */
export function parseClock(text: string): number | null {
  const s = text.trim().replace(",", ".");
  if (!s) return 0;
  if (!/^\d+(:\d{1,2}){0,2}(\.\d+)?$/.test(s)) return null;
  const parts = s.split(":").map(Number);
  if (parts.slice(1).some((p) => p >= 60)) return null;
  return parts.reduce((acc, p) => acc * 60 + p, 0);
}

/** Wat de server krijgt: zonder beeld bij een geluidsformaat, zonder geluid als "dempen". */
export function mediaOpts(o: Omit<MediaOpts, "video" | "audio"> & { mute: boolean }): MediaOpts {
  const video = VIDEO_TARGETS.has(o.target);
  const { mute, ...rest } = o;
  return { ...rest, video, audio: !(video && (mute || o.target === "gif")), height: video ? o.height : 0, fps: video ? o.fps : 0 };
}
