// Agenda en contacten lezen (api/app/routers/agenda.py). Toevoegen en wijzigen gebeurt in een
// agenda- of contactenapp via CalDAV en CardDAV (api/app/routers/caldav.py).

import { api } from "../api";

const API = "/api/v1/agenda";

export interface DavCollection {
  id: string;
  kind: "calendar" | "addressbook";
  name: string;
  color: string | null;
  items: number;
}

export interface Overview {
  calendars: DavCollection[];
  addressbooks: DavCollection[];
  login: string;
  caldav: string;
  carddav: string;
}

export interface AgendaEvent {
  id: string;
  calendar_id: string;
  component: string | null;
  summary: string | null;
  starts_at: string;
  ends_at: string;
  all_day: boolean;
  repeats: boolean;
}

export interface Contact {
  id: string;
  addressbook_id: string;
  name: string;
  emails: string[];
  phones: string[];
  org: string | null;
}

export function overview(): Promise<Overview> {
  return api.request<Overview>("GET", API);
}

/** Begin en einde (exclusief) van een maand in de tijdzone van de browser, als ISO in UTC. */
export function monthRange(year: number, month: number): { start: string; end: string } {
  return {
    start: new Date(year, month, 1).toISOString(),
    end: new Date(year, month + 1, 1).toISOString(),
  };
}

export function events(year: number, month: number): Promise<AgendaEvent[]> {
  const { start, end } = monthRange(year, month);
  return api.request<AgendaEvent[]>("GET", `${API}/events?${new URLSearchParams({ start, end })}`);
}

export function contacts(q: string): Promise<Contact[]> {
  const s = q.trim();
  return api.request<Contact[]>("GET", s ? `${API}/contacts?${new URLSearchParams({ q: s })}` : `${API}/contacts`);
}

/** De dag (JJJJ-MM-DD) in de tijdzone van de browser; een hele dag staat in UTC op 00:00. */
export function dayKey(e: AgendaEvent): string {
  const d = new Date(e.starts_at);
  if (e.all_day) return e.starts_at.slice(0, 10);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** De afspraken per dag, in volgorde; per dag eerst de hele dagen. */
export function byDay(list: readonly AgendaEvent[]): [string, AgendaEvent[]][] {
  const out = new Map<string, AgendaEvent[]>();
  for (const e of list) {
    const k = dayKey(e);
    out.set(k, [...(out.get(k) ?? []), e]);
  }
  return [...out.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([k, es]) => [k, [...es].sort((a, b) => Number(b.all_day) - Number(a.all_day) || a.starts_at.localeCompare(b.starts_at))]);
}

/** Het volledige adres voor een app: waar de web-app zelf geladen is, plus het pad. */
export function fullUrl(origin: string, path: string): string {
  return origin.replace(/\/$/, "") + path;
}
