// Taken (plugin taken): de logica zonder DOM, los te testen: adressen, sorteren, de groepen
// van Gepland, datums en herhalingen (RRULE) als tekst.

import { collator, fmt, type MessageKey, t } from "../i18n";
import { bcp47 } from "../i18n/locale";
import type { NewTask, Overview, Smart, Sort, Task, TaskList, View } from "./api";

export type SmartView = Exclude<View, "list">;

// --- adressen: /taken/mijn-dag, /taken/belangrijk, …, /taken/<lijst-id>/<taak-id> ---

export const SLUGS: Record<SmartView, string> = {
  myday: "mijn-dag",
  important: "belangrijk",
  planned: "gepland",
  assigned: "toegewezen",
  all: "alle",
  completed: "voltooid",
};
const BY_SLUG = new Map(Object.entries(SLUGS).map(([view, slug]) => [slug, view as SmartView]));

export const SMART_ORDER: readonly SmartView[] = ["myday", "important", "planned", "assigned", "all", "completed"];

export interface Where {
  view: View;
  list: string | null;
}

export function where(param: string | undefined): Where {
  if (!param) return { view: "myday", list: null };
  const view = BY_SLUG.get(param);
  return view ? { view, list: null } : { view: "list", list: param };
}

export function pathOf(w: Where, task?: string | null): string {
  const base = w.view === "list" ? `/taken/${w.list ?? ""}` : `/taken/${SLUGS[w.view]}`;
  return task ? `${base}/${task}` : base;
}

/** De sleutel van een weergave in de voorkeuren (sorteren, voltooide verbergen). */
export function viewKey(w: Where): string {
  return w.view === "list" ? (w.list ?? "") : w.view;
}

/** De slimme lijsten in de zijbalk: Mijn dag altijd, de rest zoals ingesteld. */
export function smartViews(o: Overview, current: View): SmartView[] {
  return SMART_ORDER.filter((v) => {
    if (v === "myday" || v === current) return true;
    if (!o.prefs.smart[v as Smart]) return false;
    return !(o.prefs.hide_empty_smart && o.counts[v] === 0);
  });
}

/** De lijsten onder de slimme lijsten: eerst die zonder groep, dan per groep. De standaardlijst
 * (Taken) staat bij de slimme lijsten. */
export function sidebarGroups(o: Overview): { group: string | null; lists: TaskList[] }[] {
  const lists = o.lists.filter((l) => !l.is_default);
  const out: { group: string | null; lists: TaskList[] }[] = [{ group: null, lists: lists.filter((l) => !l.group) }];
  const names = [...new Set(lists.map((l) => l.group).filter((g): g is string => !!g))].sort(collator.compare);
  for (const group of names) out.push({ group, lists: lists.filter((l) => l.group === group) });
  return out;
}

/** Lijsten waarin je iets kunt zetten (verplaatsen, kopiëren, overnemen). */
export function writableLists(o: Overview): TaskList[] {
  return o.lists.filter((l) => l.permission !== "read");
}

/** Wat een nieuwe taak in deze weergave meekrijgt; null: hier voeg je niets toe. */
export function newTaskFor(w: Where, today: string): Omit<NewTask, "title"> | null {
  switch (w.view) {
    case "myday":
      return { myday: true };
    case "important":
      return { important: true };
    case "planned":
      return { due: today };
    case "all":
      return {};
    case "list":
      return { list_id: w.list };
    default:
      return null;
  }
}

/** Hoort de taak (nog) in deze weergave? Na een wijziging valt ze er soms uit (een ster weg in
 * Belangrijk); dat toont de lijst pas na het opnieuw laden, zoals in To Do. */
export function belongs(task: Task, w: Where, today: string, me: string, dueToday: boolean): boolean {
  switch (w.view) {
    case "myday":
      return task.myday || (dueToday && !task.done && !!task.due && task.due <= today);
    case "important":
      return task.important;
    case "planned":
      return !!task.due || !!task.reminder;
    case "assigned":
      return task.assignee?.id === me;
    case "completed":
      return task.done;
    case "list":
      return task.list_id === w.list;
    default:
      return true;
  }
}

// --- sorteren ---

function created(task: Task): number {
  return task.created_at ? Date.parse(task.created_at) : 0;
}

/** De eigen volgorde: met een plek (X-APPLE-SORT-ORDER) eerst, de rest op aanmaakdatum. */
function custom(newOnTop: boolean): (a: Task, b: Task) => number {
  return (a, b) => {
    if (a.order !== null && b.order !== null) return a.order - b.order || created(a) - created(b);
    if (a.order !== null) return -1;
    if (b.order !== null) return 1;
    return newOnTop ? created(b) - created(a) : created(a) - created(b);
  };
}

export function sortTasks(list: readonly Task[], sort: Sort, o: { starredOnTop: boolean; newOnTop: boolean }): Task[] {
  const base = custom(o.newOnTop);
  const by: Record<Sort, (a: Task, b: Task) => number> = {
    custom: base,
    myday: base,
    important: (a, b) => Number(b.important) - Number(a.important) || base(a, b),
    due: (a, b) => {
      if (a.due === b.due) return base(a, b);
      if (!a.due) return 1;
      if (!b.due) return -1;
      return a.due < b.due ? -1 : 1;
    },
    title: (a, b) => collator.compare(a.title, b.title) || base(a, b),
    created: (a, b) => created(b) - created(a),
  };
  const sorted = [...list].sort(by[sort]);
  if (!o.starredOnTop || sort === "important") return sorted;
  return [...sorted.filter((x) => x.important), ...sorted.filter((x) => !x.important)];
}

/** Open en voltooid apart; voltooid met de laatste bovenaan. */
export function splitDone(list: readonly Task[]): { open: Task[]; done: Task[] } {
  const done = list.filter((x) => x.done);
  done.sort((a, b) => (b.completed_at ?? "").localeCompare(a.completed_at ?? ""));
  return { open: list.filter((x) => !x.done), done };
}

/** Een nieuwe volgorde na slepen: id komt vóór before (null: achteraan). */
export function reorder(ids: readonly string[], id: string, before: string | null): string[] {
  const rest = ids.filter((x) => x !== id);
  const at = before === null ? rest.length : rest.indexOf(before);
  rest.splice(at < 0 ? rest.length : at, 0, id);
  return rest;
}

// --- datums (een dag is "2026-12-08", in de tijdzone van de browser) ---

const pad = (n: number) => String(n).padStart(2, "0");

export function isoDay(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function parseDay(day: string): Date {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(y, m - 1, d);
}

export function addDays(day: string, n: number): string {
  const d = parseDay(day);
  d.setDate(d.getDate() + n);
  return isoDay(d);
}

/** Maandag = 1 … zondag = 7. */
export function weekday(day: string): number {
  return parseDay(day).getDay() || 7;
}

/** De eerstvolgende maandag na vandaag ("Volgende week" in To Do). */
export function nextMonday(today: string): string {
  return addDays(today, 8 - weekday(today));
}

export type PlannedGroup = "earlier" | "today" | "tomorrow" | "week" | "later";
export const PLANNED_GROUPS: readonly PlannedGroup[] = ["earlier", "today", "tomorrow", "week", "later"];

/** De dag waarop een geplande taak staat: de vervaldag, anders de dag van de herinnering. */
export function planDay(task: Task): string | null {
  if (task.due) return task.due;
  return task.reminder ? isoDay(new Date(task.reminder)) : null;
}

export function plannedGroup(day: string, today: string): PlannedGroup {
  if (day < today) return "earlier";
  if (day === today) return "today";
  if (day === addDays(today, 1)) return "tomorrow";
  return day <= addDays(today, 7 - weekday(today)) ? "week" : "later";
}

/** Gepland: per groep (Eerder, Vandaag, Morgen, Deze week, Later), op datum. */
export function groupPlanned(list: readonly Task[], today: string): { id: PlannedGroup; tasks: Task[] }[] {
  const dated = list.map((task) => ({ task, day: planDay(task) ?? today }));
  dated.sort((a, b) => (a.day === b.day ? 0 : a.day < b.day ? -1 : 1));
  return PLANNED_GROUPS.map((id) => ({ id, tasks: dated.filter((x) => plannedGroup(x.day, today) === id).map((x) => x.task) })).filter(
    (g) => g.tasks.length > 0,
  );
}

export type DueState = "overdue" | "today" | "later";

export function dueState(task: Pick<Task, "due" | "done">, today: string): DueState | null {
  if (!task.due || task.done) return null;
  return task.due < today ? "overdue" : task.due === today ? "today" : "later";
}

/** "wo 9 dec" (met het jaar erbij als dat gevraagd is). */
export function shortDay(day: string, withYear = false): string {
  const options: Intl.DateTimeFormatOptions = { weekday: "short", day: "numeric", month: "short" };
  if (withYear) options.year = "numeric";
  return new Intl.DateTimeFormat(bcp47(), options).format(parseDay(day));
}

/** "Vandaag", "Morgen", "Gisteren" of "wo 9 dec" (met het jaar als het een ander jaar is). */
export function dayLabel(day: string, today: string): string {
  if (day === today) return t("taken.day.today");
  if (day === addDays(today, 1)) return t("taken.day.tomorrow");
  if (day === addDays(today, -1)) return t("taken.day.yesterday");
  return shortDay(day, day.slice(0, 4) !== today.slice(0, 4));
}

/** Een herinnering: "Morgen om 09:00". */
export function momentLabel(iso: string, today: string): string {
  return t("taken.day.at", { day: dayLabel(isoDay(new Date(iso)), today), time: fmt.time(iso) });
}

/** Herinneringen zoals in To Do: later vandaag (over drie uur, op het hele uur), morgen 9 uur
 * en volgende week (maandag 9 uur). Later vandaag kan niet meer na 21 uur. */
export function laterToday(now: Date): Date | null {
  const d = new Date(now);
  d.setMinutes(0, 0, 0);
  d.setHours(d.getHours() + 4);
  return d.getDate() === now.getDate() && d.getHours() <= 22 ? d : null;
}

export function at9(day: string): Date {
  const d = parseDay(day);
  d.setHours(9, 0, 0, 0);
  return d;
}

/** De waarde van een <input type="datetime-local"> voor een tijd (in de zone van de browser). */
export function localInput(iso: string): string {
  const d = new Date(iso);
  return `${isoDay(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

// --- herhalen (RRULE) ---

export type Freq = "DAILY" | "WEEKLY" | "MONTHLY" | "YEARLY";
export const DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"] as const;
const WORKDAYS = "MO,TU,WE,TH,FR";

export interface Rule {
  freq: Freq;
  interval: number;
  days: string[];
  count: number | null;
  until: string | null;
  /** Wat we niet zelf beheren (BYMONTHDAY, BYSETPOS, …): blijft staan */
  rest: string[];
}

export const PRESETS = {
  daily: "FREQ=DAILY",
  weekdays: `FREQ=WEEKLY;BYDAY=${WORKDAYS}`,
  weekly: "FREQ=WEEKLY",
  monthly: "FREQ=MONTHLY",
  yearly: "FREQ=YEARLY",
} as const;
export type Preset = keyof typeof PRESETS;

export function parseRule(text: string | null | undefined): Rule | null {
  if (!text) return null;
  const parts = new Map<string, string>();
  const rest: string[] = [];
  for (const part of text.toUpperCase().replace(/^RRULE:/, "").split(";")) {
    const [k, v] = part.split("=");
    if (!k || v === undefined) continue;
    if (["FREQ", "INTERVAL", "BYDAY", "COUNT", "UNTIL"].includes(k)) parts.set(k, v);
    else rest.push(part);
  }
  const freq = parts.get("FREQ");
  if (freq !== "DAILY" && freq !== "WEEKLY" && freq !== "MONTHLY" && freq !== "YEARLY") return null;
  const interval = Math.max(1, Number(parts.get("INTERVAL") ?? 1) || 1);
  const count = parts.has("COUNT") ? Number(parts.get("COUNT")) || null : null;
  const days = (parts.get("BYDAY") ?? "").split(",").filter((d) => (DAYS as readonly string[]).includes(d));
  // BYDAY met een getal ervoor (1MO, -1FR: de eerste maandag) beheren we niet zelf
  const odd = (parts.get("BYDAY") ?? "").split(",").filter((d) => d && !(DAYS as readonly string[]).includes(d));
  if (odd.length) rest.push(`BYDAY=${odd.join(",")}`);
  return { freq, interval, days, count, until: parts.get("UNTIL") ?? null, rest };
}

export function ruleText(rule: Rule): string {
  const parts = [`FREQ=${rule.freq}`];
  if (rule.interval > 1) parts.push(`INTERVAL=${rule.interval}`);
  const byday = rule.rest.find((p) => p.startsWith("BYDAY="));
  if (rule.days.length && !byday) parts.push(`BYDAY=${DAYS.filter((d) => rule.days.includes(d)).join(",")}`);
  parts.push(...rule.rest);
  if (rule.count) parts.push(`COUNT=${rule.count}`);
  else if (rule.until) parts.push(`UNTIL=${rule.until}`);
  return parts.join(";");
}

export function presetOf(text: string | null): Preset | null {
  const rule = parseRule(text);
  if (!rule || rule.count || rule.until || rule.rest.length) return null;
  const normal = ruleText(rule);
  for (const [k, v] of Object.entries(PRESETS)) if (v === normal) return k as Preset;
  return null;
}

/** "ma", "di", … in de taal van de app (1 januari 2024 was een maandag). */
export function weekdayName(code: string, style: "short" | "long" = "short"): string {
  const i = (DAYS as readonly string[]).indexOf(code);
  return new Intl.DateTimeFormat(bcp47(), { weekday: style }).format(new Date(2024, 0, 1 + Math.max(0, i)));
}

const EVERY: Record<Freq, MessageKey> = {
  DAILY: "taken.repeat.every.day",
  WEEKLY: "taken.repeat.every.week",
  MONTHLY: "taken.repeat.every.month",
  YEARLY: "taken.repeat.every.year",
};

/** De herhaling als zin: "Werkdagen", "Om de 2 weken op ma, do", "Maandelijks, nog 3 keer". */
export function repeatLabel(text: string | null): string {
  const rule = parseRule(text);
  if (!rule) return t("taken.repeat.unknown");
  let what: string;
  if (rule.freq === "WEEKLY" && rule.interval === 1 && rule.days.join(",") === WORKDAYS) what = t("taken.repeat.weekdays");
  else {
    what = t(EVERY[rule.freq], { n: rule.interval });
    if (rule.freq === "WEEKLY" && rule.days.length) {
      what = t("taken.repeat.on", { what, days: DAYS.filter((d) => rule.days.includes(d)).map((d) => weekdayName(d)).join(", ") });
    }
  }
  if (rule.count) return t("taken.repeat.times", { what, n: rule.count });
  if (rule.until) {
    const u = rule.until;
    return t("taken.repeat.until", { what, date: fmt.date(`${u.slice(0, 4)}-${u.slice(4, 6)}-${u.slice(6, 8)}T12:00:00`) });
  }
  return what;
}

// --- kleine hulpjes ---

/** Een vaste kleur per categorie (dezelfde naam, dezelfde kleur): een van de 7 tagkleuren
 * (--tag-1 … --tag-7 in tokens.css, ook in het donkere thema). */
export function catColor(name: string): number {
  let h = 0;
  for (const c of name.toLowerCase()) h = (h * 31 + c.charCodeAt(0)) % 7919;
  return (h % 7) + 1;
}

export function initials(name: string): string {
  const words = name.trim().split(/[\s@._-]+/).filter(Boolean);
  return words
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase() ?? "")
    .join("");
}

export const COLORS = {
  blue: "#2563eb",
  green: "#16a34a",
  red: "#dc2626",
  orange: "#ea580c",
  purple: "#7c3aed",
  pink: "#db2777",
  teal: "#0d9488",
  gray: "#6b7280",
} as const;

/** Een bestandsnaam voor een export (letters, cijfers, - en _). */
export function exportName(name: string, ext: string): string {
  const base = name.replace(/[^\p{L}\p{N}_-]+/gu, "-").replace(/^-+|-+$/g, "");
  return `${base.slice(0, 60) || "taken"}.${ext}`;
}
