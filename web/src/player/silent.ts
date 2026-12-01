// Stil of zonder beeld bij direct afspelen (Android-Chrome, 2026-11-30). canPlayType zegt soms
// ja op een codec die de browser niet decodeert. Chromium geeft dan geen fout: hij speelt het
// beeld zonder geluid (AC-3, E-AC-3, DTS in een .mp4) of het geluid zonder beeld (HEVC zonder
// decoder). Na een paar seconden spelen kijkt de speler of er geluid en beeld gedecodeerd is;
// zo niet, dan is het media_decode en valt de controller terug op MSE (withoutFile).
//
// Alleen met tellers die de browser echt heeft: webkitAudioDecodedByteCount (Chromium, Safari)
// of mozHasAudio (Firefox). Zonder teller: niets beweren.

import type { PlayOut } from "../media/types";

/** Na zoveel seconden spelen kijken (de eerste decoder-bytes zijn er dan zeker). */
export const CHECK_AFTER_S = 3;

export interface MediaCounters {
  currentTime: number;
  videoWidth: number;
  webkitAudioDecodedByteCount?: number;
  webkitVideoDecodedByteCount?: number;
  mozHasAudio?: boolean;
}

export type Missing = "audio" | "picture" | null;

/** Wat er ontbreekt bij deze sessie, of null (alles goed, of niet te zeggen). */
export function missingTrack(out: Pick<PlayOut, "mode" | "source">, v: MediaCounters): Missing {
  if (out.mode !== "direct" || v.currentTime < CHECK_AFTER_S) return null;
  const src = out.source;
  if (!src) return null;
  if (src.audio) {
    if (typeof v.webkitAudioDecodedByteCount === "number" && v.webkitAudioDecodedByteCount === 0) return "audio";
    if (v.mozHasAudio === false) return "audio";
  }
  if (src.video && v.videoWidth === 0) {
    const bytes = v.webkitVideoDecodedByteCount;
    if (bytes === undefined || bytes === 0) return "picture";
  }
  return null;
}
