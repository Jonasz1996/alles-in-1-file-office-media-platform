// Voorkeuren per mediaprofiel (bugfixronde 1 van 8/12, punt 3: "nl subs default aan op iedere
// serie en film, instelling per profiel"): de taal waarin de speler vanzelf een ondertitel aanzet
// als het geluid een andere taal is ("off" = uit). De server bewaart ze per profiel
// (GET/PUT /api/v1/media/prefs; het profiel komt uit X-Media-Profile, api.ts). Eén keer per
// profiel opgehaald; lukt dat niet, dan geldt de standaard (nl).
import { api, mediaProfileToken } from "../api";

export interface MediaPrefs {
  profile: string;
  /** Een taal ("nl") of "off" */
  subtitles: string;
}

export const DEFAULT_PREFS: MediaPrefs = { profile: "self", subtitles: "nl" };
const URL = "/api/v1/media/prefs";

let cache: { token: string | null; value: Promise<MediaPrefs> } | null = null;

export function mediaPrefs(): Promise<MediaPrefs> {
  const token = mediaProfileToken();
  if (!cache || cache.token !== token) {
    const value = api.request<MediaPrefs>("GET", URL).catch(() => DEFAULT_PREFS);
    cache = { token, value };
  }
  return cache.value;
}

export async function setSubtitlePref(subtitles: string): Promise<MediaPrefs> {
  const out = await api.request<MediaPrefs>("PUT", URL, { subtitles });
  cache = { token: mediaProfileToken(), value: Promise.resolve(out) };
  return out;
}

/** Alleen voor tests. */
export function forgetPrefs(): void {
  cache = null;
}
