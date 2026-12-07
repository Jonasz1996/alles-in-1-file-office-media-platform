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
  // Een abonnement (BACKLOG punt 34): alleen lezen, elk uur ververst
  source_url?: string | null;
  refreshed_at?: string | null;
  refresh_error?: string | null;
  /** Hoe vaak een abonnement ververst, in minuten (null bij een eigen agenda). */
  refresh_minutes?: number | null;
  // Agenda's delen (BACKLOG punt 14): owner, write of read, en van wie hij is
  permission?: "owner" | "write" | "read";
  owner_name?: string | null;
  /** Wat erin past ("VEVENT,VTODO"); een takenlijst van de plugin taken heeft alleen VTODO. */
  components?: string;
}

/** De agenda's waarin je zelf iets kunt zetten (geen abonnementen). */
export function writable(list: readonly DavCollection[]): DavCollection[] {
  return list.filter((c) => !c.source_url && c.permission !== "read");
}

/** Waarin een afspraak past: geen takenlijst (alleen VTODO). */
export function forEvents(list: readonly DavCollection[]): DavCollection[] {
  return writable(list).filter((c) => !c.components || c.components.split(",").includes("VEVENT"));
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
  /** Herhaalt zich: elke keer in de periode is een eigen regel met hetzelfde id (BACKLOG punt 47). */
  repeats: boolean;
  /** Bij een verjaardag (component "BDAY", BACKLOG punt 51): de leeftijd, als het jaar bekend is. */
  age?: number | null;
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

export async function events(year: number, month: number, birthdays = false): Promise<AgendaEvent[]> {
  const { start, end } = monthRange(year, month);
  const params = new URLSearchParams({ start, end });
  if (birthdays) params.set("birthdays", "true");
  const list = await api.request<AgendaEvent[]>("GET", `${API}/events?${params}`);
  // Een verjaardag staat op 00:00 UTC; alleen die van deze maand (niet de laatste dag ervoor)
  const month0 = `${year}-${String(month + 1).padStart(2, "0")}`;
  return list.filter((e) => e.component !== "BDAY" || e.starts_at.startsWith(month0));
}

// --- Zoeken (BACKLOG punt 58) ---

export interface SearchHit extends AgendaEvent {
  location: string;
}

/** Afspraken en taken op titel of plaats, over alle maanden; wat komt eerst. Minstens 2 tekens. */
export function searchAgenda(q: string): Promise<SearchHit[]> {
  return api.request<SearchHit[]>("GET", `${API}/search?${new URLSearchParams({ q: q.trim() })}`);
}

// --- Verjaardagen (BACKLOG punt 51): aan of uit, per browser ---

const BIRTHDAYS_KEY = "agenda-verjaardagen";

export function showBirthdays(): boolean {
  try {
    return localStorage.getItem(BIRTHDAYS_KEY) !== "0";
  } catch {
    return true;
  }
}

export function setShowBirthdays(on: boolean): void {
  try {
    localStorage.setItem(BIRTHDAYS_KEY, on ? "1" : "0");
  } catch {
    // privévenster: dan alleen voor nu
  }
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

// --- Afspraken maken en wijzigen (BACKLOG punt 17) ---------------------------------------------

export interface EventDetail extends AgendaEvent {
  location: string;
  description: string;
  etag: string;
  /** Een gewone afspraak (geen taak, geen herhaling): de web-app mag hem wijzigen */
  editable: boolean;
}

/** Wat het formulier toont: datums JJJJ-MM-DD en tijden UU:MM in de tijdzone van de browser.
 * Bij een hele dag is endDate de laatste dag (inclusief). */
export interface EventForm {
  calendar_id: string;
  summary: string;
  allDay: boolean;
  startDate: string;
  startTime: string;
  endDate: string;
  endTime: string;
  location: string;
  description: string;
}

export interface EventBody {
  calendar_id: string;
  summary: string;
  start: string;
  end: string;
  all_day: boolean;
  location: string;
  description: string;
}

const pad = (n: number) => String(n).padStart(2, "0");
const localDate = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const localTime = (d: Date) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;

/** De dag na een datum (JJJJ-MM-DD), zonder tijdzone. */
export function nextDay(date: string, days = 1): string {
  const [y, m, d] = date.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

/** Een leeg formulier voor een dag: van 9 tot 10 uur. */
export function newForm(calendarId: string, day: string): EventForm {
  return {
    calendar_id: calendarId,
    summary: "",
    allDay: false,
    startDate: day,
    startTime: "09:00",
    endDate: day,
    endTime: "10:00",
    location: "",
    description: "",
  };
}

export function formOf(e: EventDetail): EventForm {
  if (e.all_day) {
    const first = e.starts_at.slice(0, 10);
    const last = nextDay(e.ends_at.slice(0, 10), -1);
    return {
      ...newForm(e.calendar_id, first),
      summary: e.summary ?? "",
      allDay: true,
      endDate: last < first ? first : last,
      location: e.location,
      description: e.description,
    };
  }
  const start = new Date(e.starts_at);
  const end = new Date(e.ends_at);
  return {
    calendar_id: e.calendar_id,
    summary: e.summary ?? "",
    allDay: false,
    startDate: localDate(start),
    startTime: localTime(start),
    endDate: localDate(end),
    endTime: localTime(end),
    location: e.location,
    description: e.description,
  };
}

/** Het formulier als body voor de server; null als het einde voor het begin ligt. */
export function bodyOf(f: EventForm): EventBody | null {
  const base = { calendar_id: f.calendar_id, summary: f.summary.trim(), all_day: f.allDay, location: f.location.trim(), description: f.description.trim() };
  if (f.allDay) {
    if (f.endDate < f.startDate) return null;
    return { ...base, start: `${f.startDate}T00:00:00Z`, end: `${nextDay(f.endDate)}T00:00:00Z` };
  }
  const start = new Date(`${f.startDate}T${f.startTime}`);
  const end = new Date(`${f.endDate}T${f.endTime}`);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime()) || end < start) return null;
  return { ...base, start: start.toISOString(), end: end.toISOString() };
}

export function getEvent(id: string): Promise<EventDetail> {
  return api.request<EventDetail>("GET", `${API}/events/${encodeURIComponent(id)}`);
}

export function createEvent(body: EventBody): Promise<EventDetail> {
  return api.request<EventDetail>("POST", `${API}/events`, body);
}

export function updateEvent(id: string, body: EventBody, etag: string): Promise<EventDetail> {
  return api.request<EventDetail>("PUT", `${API}/events/${encodeURIComponent(id)}`, body, { headers: { "If-Match": etag } });
}

export function deleteEvent(id: string, etag: string): Promise<void> {
  return api.request<void>("DELETE", `${API}/events/${encodeURIComponent(id)}`, undefined, { headers: { "If-Match": etag } });
}

// --- Contacten maken en wijzigen (BACKLOG punt 18) ----------------------------------------------

export interface ContactDetail extends Contact {
  etag: string;
}

export interface ContactBody {
  addressbook_id: string;
  name: string;
  emails: string[];
  phones: string[];
  org: string;
}

/** Eén regel per adres of nummer in het formulier; lege regels tellen niet. */
export function linesOf(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean)
    .slice(0, 10);
}

export function getContact(id: string): Promise<ContactDetail> {
  return api.request<ContactDetail>("GET", `${API}/contacts/${encodeURIComponent(id)}`);
}

export function createContact(body: ContactBody): Promise<ContactDetail> {
  return api.request<ContactDetail>("POST", `${API}/contacts`, body);
}

export function updateContact(id: string, body: ContactBody, etag: string): Promise<ContactDetail> {
  return api.request<ContactDetail>("PUT", `${API}/contacts/${encodeURIComponent(id)}`, body, { headers: { "If-Match": etag } });
}

export function deleteContact(id: string, etag: string): Promise<void> {
  return api.request<void>("DELETE", `${API}/contacts/${encodeURIComponent(id)}`, undefined, { headers: { "If-Match": etag } });
}

// --- Importeren en exporteren (BACKLOG punt 27) ---

export interface ImportResult {
  added: number;
  updated: number;
  failed: string[];
}

/** Een .ics of .vcf inlezen in deze agenda of dit adresboek. */
export function importInto(collectionId: string, data: string): Promise<ImportResult> {
  return api.request<ImportResult>("POST", `/api/v1/agenda/collections/${collectionId}/import`, { data });
}

/** De bestandsnaam uit Content-Disposition, of de reserve. */
export function fileNameOf(header: string | null, fallback: string): string {
  const m = header?.match(/filename="([^"]+)"/);
  return m ? m[1] : fallback;
}

/** De hele agenda (.ics) of het adresboek (.vcf) als bestand downloaden. */
export async function exportCollection(collectionId: string, fallback: string): Promise<void> {
  const res = await api.rawRequest(`/api/v1/agenda/collections/${collectionId}/export`);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = fileNameOf(res.headers.get("Content-Disposition"), fallback);
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

// --- Taken (BACKLOG punt 28) ---

export interface Task {
  id: string;
  calendar_id: string;
  summary: string;
  /** "2026-12-05" of een tijd in ISO; null zonder datum */
  due: string | null;
  done: boolean;
  etag: string;
}

export function tasks(): Promise<Task[]> {
  return api.request<Task[]>("GET", "/api/v1/agenda/tasks");
}

export function createTask(calendarId: string, summary: string, due: string | null): Promise<Task> {
  return api.request<Task>("POST", "/api/v1/agenda/tasks", { calendar_id: calendarId, summary, due: due || null });
}

export function setTaskDone(task: Task, done: boolean): Promise<Task> {
  return api.request<Task>("PUT", `/api/v1/agenda/tasks/${task.id}/done`, { done }, { headers: { "If-Match": task.etag } });
}

export function deleteTask(task: Task): Promise<void> {
  return api.request<void>("DELETE", `/api/v1/agenda/tasks/${task.id}`, undefined, { headers: { "If-Match": task.etag } });
}

/** Te laat: open, met een datum vóór vandaag (een dag als "2026-12-05", of een tijd). */
export function overdue(task: Pick<Task, "due" | "done">, now: Date = new Date()): boolean {
  if (task.done || !task.due) return false;
  if (task.due.length === 10) {
    const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    return task.due < today;
  }
  return new Date(task.due).getTime() < now.getTime();
}

// --- Abonnementen (BACKLOG punt 34) ---

/** De keuzes voor het verversinterval, in minuten. */
export const REFRESH_CHOICES = [15, 30, 60, 180, 360, 720, 1440, 10080] as const;

export function subscribe(url: string, name: string, color?: string | null, refreshMinutes?: number | null): Promise<DavCollection> {
  return api.request<DavCollection>("POST", `${API}/subscriptions`, {
    url,
    name: name.trim() || null,
    color: color || null,
    refresh_minutes: refreshMinutes ?? null,
  });
}

/** Naam, kleur en (bij een abonnement) verversinterval wijzigen. */
export function editCollection(
  id: string,
  change: { name?: string; color?: string; refresh_minutes?: number },
): Promise<DavCollection> {
  return api.request<DavCollection>("PATCH", `${API}/collections/${id}`, change);
}

/** Een abonnement van de afvalkalender (plugin afvalkalender)? */
export function isWaste(c: DavCollection): boolean {
  return !!c.source_url?.startsWith("afval:");
}

export function refreshSubscription(id: string): Promise<DavCollection> {
  return api.request<DavCollection>("POST", `${API}/collections/${id}/refresh`);
}

export function unsubscribe(id: string): Promise<void> {
  return api.request<void>("DELETE", `${API}/collections/${id}`);
}

// --- Agenda's delen (BACKLOG punt 14) ---

export interface CalendarShare {
  id: string;
  user_id: string | null;
  group_id: string | null;
  name: string;
  permission: "read" | "write";
}

export function calendarShares(id: string): Promise<CalendarShare[]> {
  return api.request<CalendarShare[]>("GET", `${API}/collections/${id}/shares`);
}

export function shareCalendar(
  id: string,
  to: { user_id: string } | { group_id: string },
  permission: "read" | "write",
): Promise<CalendarShare[]> {
  return api.request<CalendarShare[]>("POST", `${API}/collections/${id}/shares`, { ...to, permission });
}

export function unshareCalendar(shareId: string): Promise<void> {
  return api.request<void>("DELETE", `${API}/shares/${shareId}`);
}

/** Een agenda of adresboek dat met jou gedeeld is, verlaten (BACKLOG punt 36). */
export function leaveShared(collectionId: string): Promise<void> {
  return api.request<void>("DELETE", `${API}/collections/${collectionId}/share`);
}

// --- iCal-adres (feed) van een agenda: alleen lezen, zonder inloggen (docs/agenda-plugin.md) ---

export interface Feed {
  path: string | null;
}

export function getFeed(collectionId: string): Promise<Feed> {
  return api.request<Feed>("GET", `${API}/collections/${collectionId}/feed`);
}

/** Een nieuwe sleutel; het vorige adres werkt dan niet meer. */
export function newFeed(collectionId: string): Promise<Feed> {
  return api.request<Feed>("POST", `${API}/collections/${collectionId}/feed`);
}

export function stopFeed(collectionId: string): Promise<void> {
  return api.request<void>("DELETE", `${API}/collections/${collectionId}/feed`);
}

// --- Een andere agenda-app overnemen via haar iCal-adres (docs/agenda-plugin.md) ---

export interface TakeoverResult extends ImportResult {
  calendar_id: string;
  calendar_name: string;
}

/** Eén keer ophalen en alles als gewone afspraken in een eigen agenda zetten; opnieuw doen
 * dubbelt niets. Zonder naam: de naam uit de bron, of "Agenda". */
export function takeover(url: string, name: string): Promise<TakeoverResult> {
  return api.request<TakeoverResult>("POST", "/api/v1/agenda/takeover", { url, name: name.trim() || null });
}
