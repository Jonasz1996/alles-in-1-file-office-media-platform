// De aanroepen van Workouts (app/routers/workouts.py): het tabblad Workouts in Sport, de
// vervanger van wger.

import { api } from "../api";
import { errorText, locale } from "../i18n";
import { toast } from "../ui/toast";

export const W = "/api/v1/workouts";

export type Category = "borst" | "rug" | "benen" | "schouders" | "armen" | "buik" | "cardio" | "overig";
export const CATEGORIES: readonly Category[] = ["borst", "rug", "benen", "schouders", "armen", "buik", "cardio", "overig"];
export type Equipment = "stang" | "dumbbell" | "machine" | "kabel" | "lichaam" | "kettlebell" | "band" | "";
export const EQUIPMENT: readonly Equipment[] = ["stang", "dumbbell", "machine", "kabel", "lichaam", "kettlebell", "band", ""];
export type Kind = "weight" | "reps" | "time" | "distance";
export const KINDS: readonly Kind[] = ["weight", "reps", "time", "distance"];

export interface Exercise {
  id: string;
  name: string;
  name_en: string;
  category: Category;
  equipment: Equipment;
  kind: Kind;
  notes: string;
  own: boolean;
  muscles: Muscle[];
  muscles2: Muscle[];
  aliases: string;
}

export const MUSCLES = [
  "borst",
  "voorste-schouder",
  "zijschouder",
  "achterste-schouder",
  "biceps",
  "triceps",
  "onderarm",
  "buik",
  "schuine-buik",
  "lats",
  "trapezius",
  "onderrug",
  "bilspieren",
  "quadriceps",
  "hamstrings",
  "kuiten",
  "adductoren",
] as const;
export type Muscle = (typeof MUSCLES)[number];

export interface Progression {
  mode: "linear" | "double" | "week";
  weight_step?: number;
  reps_step?: number;
  every?: number;
}

export interface RoutineItem {
  id?: string;
  day: string;
  exercise_id: string;
  sets: number;
  reps: string;
  weight: number | null;
  rest_s: number | null;
  note: string;
  superset?: string;
  rir?: number | null;
  progression?: Progression | null;
}

export interface Routine {
  id: string;
  name: string;
  description: string;
  archived: boolean;
  days: string[];
  items: RoutineItem[];
  start?: string | null;
  end?: string | null;
  schedule?: Record<string, number[]>;
}

export interface WSet {
  id?: string;
  exercise_id: string;
  reps: number | null;
  weight: number | null;
  seconds: number | null;
  distance: number | null;
  rir: number | null;
  done: boolean;
  note: string;
  rest_s?: number | null;
}

export interface PlanLine {
  exercise_id: string;
  sets: number;
  reps: string;
  rest_s: number | null;
  rir: number | null;
  superset: string;
  note: string;
}

export interface NewRecord {
  exercise_id: string;
  kind: "best_weight" | "best_e1rm" | "max_reps";
  value: number;
  before: number;
}

export interface SessionSummary {
  id: string;
  name: string;
  day: string;
  routine_name: string | null;
  started_at: string;
  ended_at: string | null;
  impression: number | null;
  sets: number;
  volume: number;
  exercise_ids: string[];
}

export interface SessionDetail {
  id: string;
  name: string;
  day: string;
  routine_id: string | null;
  routine_name: string | null;
  started_at: string;
  ended_at: string | null;
  notes: string;
  impression: number | null;
  sets: WSet[];
  previous: Record<string, WSet[]>;
  plan?: PlanLine[];
  records?: NewRecord[];
}

export interface Overview {
  weeks: { week: string; sessions: number; volume: number }[];
  total_sessions: number;
  this_week: number;
  routines: number;
  last_weight: { day: string; weight: number } | null;
}

export interface ProgressPoint {
  session_id: string;
  at: string;
  best_weight: number | null;
  best_e1rm: number | null;
  volume: number;
  max_reps: number | null;
  sets: number;
  seconds: number | null;
  distance: number | null;
}

export interface Record_ {
  value: number;
  at: string;
  session_id: string;
}

export interface Progress {
  exercise: Exercise;
  points: ProgressPoint[];
  records: Record<"best_weight" | "best_e1rm" | "volume" | "max_reps", Record_ | null>;
}

export interface Weight {
  day: string;
  weight: number;
  note: string;
}

export interface WgerResult {
  version: string;
  weights: number;
  exercises: number;
  routines: number;
  sessions: number;
  sets: number;
  skipped: number;
  no_routines: boolean;
  measures: number;
  photos: number;
  source: Record<string, number>;
}

export const get = <T>(path: string): Promise<T> => api.request<T>("GET", `${W}${path}`);
export const send = <T>(method: string, path: string, body?: unknown): Promise<T> =>
  api.request<T>(method, `${W}${path}`, body);

/** Een ISO-tijd als waarde voor <input type="datetime-local"> (lokale tijd). */
export function toLocalInput(iso: string): string {
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** Terug van <input type="datetime-local"> naar ISO (met de tijdzone van de browser). */
export function fromLocalInput(v: string): string | null {
  if (!v) return null;
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

/** Het volume van gedane sets: gewicht × herhalingen. */
export function volume(sets: readonly WSet[]): number {
  return Math.round(sets.reduce((s, x) => s + (x.done ? (x.weight ?? 0) * (x.reps ?? 0) : 0), 0) * 10) / 10;
}

/** De sets gegroepeerd per oefening, in de volgorde waarin de oefeningen voor het eerst staan. */
export function groupSets<T extends { exercise_id: string }>(sets: readonly T[]): { exercise_id: string; rows: { set: T; index: number }[] }[] {
  const out: { exercise_id: string; rows: { set: T; index: number }[] }[] = [];
  sets.forEach((set, index) => {
    let g = out.find((x) => x.exercise_id === set.exercise_id);
    if (!g) {
      g = { exercise_id: set.exercise_id, rows: [] };
      out.push(g);
    }
    g.rows.push({ set, index });
  });
  return out;
}

/** De sets na het groeperen weer plat, zodat sets van één oefening bij elkaar staan. */
export function flatten<T extends { exercise_id: string }>(sets: readonly T[]): T[] {
  return groupSets(sets).flatMap((g) => g.rows.map((r) => r.set));
}

/** De naam van een oefening in de taal van de app (een standaardoefening heeft ook een Engelse). */
export function exerciseName(e: Exercise | undefined): string {
  if (!e) return "?";
  return locale().startsWith("en") && e.name_en ? e.name_en : e.name;
}

/** Een fout als melding. */
export function fail(e: unknown): void {
  toast(errorText(e), { kind: "error" });
}

/** De indruk van een training (1 zwaar, 2 gewoon, 3 goed, zoals in wger) als sleutel. */
export const IMPRESSION = { 1: "hard", 2: "normal", 3: "good" } as const;

/** Een bestand van de server bewaren (met het token, dus niet met een gewone link). */
export async function download(path: string, name: string): Promise<void> {
  const res = await api.rawRequest(`${W}${path}`);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
