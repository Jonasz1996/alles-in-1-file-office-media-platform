// De aanroepen van Voeding (app/routers/voeding.py): het tabblad Voeding in Sport, het
// voedingsdeel van wger.

import { api } from "../api";
import { errorText } from "../i18n";
import { toast } from "../ui/toast";

export const V = "/api/v1/voeding";

export const NUTRIENTS = ["kcal", "protein", "carbs", "sugar", "fat", "sat_fat", "fiber", "salt"] as const;
export type Nutrient = (typeof NUTRIENTS)[number];
export type Totals = Record<Nutrient, number>;
export const GOALS = ["kcal", "protein", "carbs", "fat", "fiber"] as const;
export type Goals = Record<(typeof GOALS)[number], number | null>;

export interface Item {
  id: string;
  name: string;
  brand: string;
  barcode: string;
  kcal: number;
  protein: number;
  carbs: number;
  sugar: number | null;
  fat: number;
  sat_fat: number | null;
  fiber: number | null;
  salt: number | null;
  unit_name: string;
  unit_g: number | null;
  favorite: boolean;
  source: "eigen" | "off" | "wger";
  used?: number;
}

/** Een gevonden product van Open Food Facts (nog niet bewaard). */
export type Found = Omit<Item, "id" | "favorite" | "used"> & { source_id: string };

export interface Meal {
  id: string;
  name: string;
  time: string;
  items: { item: Item; grams: number }[];
  totals: Totals;
}

export interface Plan {
  id: string;
  name: string;
  goals: Goals;
  only_log: boolean;
  start: string | null;
  end: string | null;
  meals: Meal[];
  totals: Totals;
}

export interface Entry {
  id: string;
  day: string;
  time: string;
  meal: string;
  grams: number;
  note: string;
  item: Item;
  totals: Totals;
}

export interface Diary {
  day: string;
  entries: Entry[];
  totals: Totals;
  goals: Goals | null;
  plan: Plan | null;
}

export interface Overview {
  days: ({ day: string } & Totals)[];
  average: Totals | null;
  goals: Goals | null;
}

export interface WgerResult {
  plans: number;
  meals: number;
  items: number;
  log: number;
  skipped: number;
  source: Record<string, number>;
}

export const get = <T>(path: string): Promise<T> => api.request<T>("GET", `${V}${path}`);
export const send = <T>(method: string, path: string, body?: unknown): Promise<T> => api.request<T>(method, `${V}${path}`, body);

export function fail(e: unknown): void {
  toast(errorText(e), { kind: "error" });
}

/** De waarden van een hoeveelheid (per 100 g bewaard). */
export function amount(item: Pick<Item, Nutrient>, grams: number): Totals {
  const f = grams / 100;
  const out = {} as Totals;
  for (const k of NUTRIENTS) out[k] = Math.round((item[k] ?? 0) * f * 10) / 10;
  return out;
}

export function isoDay(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function shiftDay(day: string, n: number): string {
  const d = new Date(`${day}T12:00:00`);
  d.setDate(d.getDate() + n);
  return isoDay(d);
}
