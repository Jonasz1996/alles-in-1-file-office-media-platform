// De stijl van de ondertitels (backlog 20), zoals Plex en Jellyfin: grootte en achtergrond. Op
// dit toestel onthouden. De speler zet ze als data-attributen op .player; player.css past ze toe
// op ::cue (native ondertitels) en op .player-cue (bij upscaling, op het canvas).

export const SUB_SIZES = ["s", "m", "l", "xl"] as const;
export const SUB_BACKS = ["none", "half", "solid"] as const;

export type SubSize = (typeof SUB_SIZES)[number];
export type SubBack = (typeof SUB_BACKS)[number];

export interface SubStyle {
  size: SubSize;
  back: SubBack;
}

export const DEFAULT_SUB_STYLE: SubStyle = { size: "m", back: "half" };

export function isSubStyle(v: unknown): v is SubStyle {
  const s = v as Partial<SubStyle> | null;
  return (
    !!s &&
    typeof s === "object" &&
    (SUB_SIZES as readonly unknown[]).includes(s.size) &&
    (SUB_BACKS as readonly unknown[]).includes(s.back)
  );
}

/** De volgende in de rij (na de laatste weer de eerste). */
export function nextOf<T>(list: readonly T[], now: T): T {
  return list[(list.indexOf(now) + 1) % list.length];
}
