// Recent (BACKLOG punt 13): je laatst gewijzigde bestanden (api/app/routers/recent.py).

import { api, type SearchHit } from "../api";

export interface RecentPage {
  results: SearchHit[];
  more: boolean;
}

export const PAGE = 50;

export function recent(limit: number = PAGE): Promise<RecentPage> {
  return api.request<RecentPage>("GET", `/api/v1/recent?limit=${limit}`);
}

/** Groepen per dag ("Vandaag", "Gisteren", of de datum), in de volgorde van de lijst. */
export function byDay<T extends { node: { modified_at: string } }>(
  hits: readonly T[],
  now: Date = new Date(),
): { day: string; offset: number; hits: T[] }[] {
  const start = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const today = start(now);
  const out: { day: string; offset: number; hits: T[] }[] = [];
  for (const hit of hits) {
    const at = new Date(hit.node.modified_at);
    const day = `${at.getFullYear()}-${String(at.getMonth() + 1).padStart(2, "0")}-${String(at.getDate()).padStart(2, "0")}`;
    const last = out[out.length - 1];
    if (last && last.day === day) last.hits.push(hit);
    else out.push({ day, offset: Math.round((today - start(at)) / 86_400_000), hits: [hit] });
  }
  return out;
}
