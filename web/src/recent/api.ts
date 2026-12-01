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
export function byDay<T>(
  hits: readonly T[],
  now: Date = new Date(),
  when: (hit: T) => string = (hit) => (hit as { node: { modified_at: string } }).node.modified_at,
): { day: string; offset: number; hits: T[] }[] {
  const start = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const today = start(now);
  const out: { day: string; offset: number; hits: T[] }[] = [];
  for (const hit of hits) {
    const at = new Date(when(hit));
    const day = `${at.getFullYear()}-${String(at.getMonth() + 1).padStart(2, "0")}-${String(at.getDate()).padStart(2, "0")}`;
    const last = out[out.length - 1];
    if (last && last.day === day) last.hits.push(hit);
    else out.push({ day, offset: Math.round((today - start(at)) / 86_400_000), hits: [hit] });
  }
  return out;
}

// Activiteit (BACKLOG punt 32): wie wat deed (api/app/routers/activity.py)

export type ActivityAction = "created" | "updated" | "renamed" | "moved" | "deleted" | "restored" | "shared" | "linked";

export interface ActivityItem {
  id: string;
  at: string;
  action: ActivityAction;
  name: string;
  kind: "file" | "dir";
  node_id: string;
  place: string | null;
  detail: string | null;
  actor_id: string | null;
  actor_name: string | null;
  mine: boolean;
  open: string | null;
}

export interface ActivityPage {
  items: ActivityItem[];
  more: boolean;
}

export function activity(folder: string | null, before: string | null = null): Promise<ActivityPage> {
  const q = new URLSearchParams({ limit: String(PAGE) });
  if (folder) q.set("folder", folder);
  if (before) q.set("before", before);
  return api.request<ActivityPage>("GET", `/api/v1/activity?${q}`);
}
