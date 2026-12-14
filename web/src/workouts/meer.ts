// Workouts, deel 2 (app/routers/workouts_meer.py): profiel (kg/lb, stang, schijven, rust),
// kalender, statistieken, trofeeën, lichaamsmaten, voortgangsfoto's. Plus de eenheid: de server
// bewaart altijd kg; wie lb kiest, ziet en typt lb.

import { useEffect, useState } from "react";
import { get, type Muscle, send } from "./api";

export interface Profile {
  unit: "kg" | "lb";
  height_cm: number | null;
  birth_year: number | null;
  sex: "m" | "v" | "";
  activity: number;
  goal_per_week: number;
  bar_kg: number;
  plates: number[];
  rest_s: number;
  sound: boolean;
}

export const DEFAULT_PROFILE: Profile = {
  unit: "kg",
  height_cm: null,
  birth_year: null,
  sex: "",
  activity: 1.375,
  goal_per_week: 3,
  bar_kg: 20,
  plates: [25, 20, 15, 10, 5, 2.5, 1.25],
  rest_s: 90,
  sound: true,
};

let cached: Profile | null = null;
let pending: Promise<Profile> | null = null;
const listeners = new Set<(p: Profile) => void>();

export function loadProfile(): Promise<Profile> {
  if (cached) return Promise.resolve(cached);
  pending ??= get<Profile>("/profile").then(
    (p) => {
      cached = p;
      return p;
    },
    () => DEFAULT_PROFILE,
  );
  return pending;
}

export async function saveProfile(p: Profile): Promise<Profile> {
  const out = await send<Profile>("PUT", "/profile", p);
  cached = out;
  for (const l of listeners) l(out);
  return out;
}

/** Het profiel (eerst de standaard tot het geladen is). */
export function useProfile(): Profile {
  const [p, setP] = useState<Profile>(cached ?? DEFAULT_PROFILE);
  useEffect(() => {
    let live = true;
    void loadProfile().then((x) => live && setP(x));
    listeners.add(setP);
    return () => {
      live = false;
      listeners.delete(setP);
    };
  }, []);
  return p;
}

export const LB = 0.45359237;

/** kg (zoals bewaard) → wat de gebruiker ziet. */
export function shown(kg: number | null | undefined, unit: Profile["unit"]): number | null {
  if (kg === null || kg === undefined) return null;
  return unit === "lb" ? Math.round((kg / LB) * 10) / 10 : kg;
}

/** Wat de gebruiker typte → kg. */
export function stored(v: number | null, unit: Profile["unit"]): number | null {
  if (v === null) return null;
  return unit === "lb" ? Math.round(v * LB * 1000) / 1000 : v;
}

/** De schijven per kant voor een totaal gewicht (in dezelfde eenheid als stang en schijven). */
export function platesFor(total: number, bar: number, plates: readonly number[]): { per: number[]; rest: number } {
  let left = Math.round(((total - bar) / 2) * 1000) / 1000;
  const per: number[] = [];
  if (left <= 0) return { per, rest: Math.max(0, Math.round((total - bar) * 100) / 100) };
  for (const p of [...plates].sort((a, b) => b - a)) {
    while (left + 1e-9 >= p && per.length < 40) {
      per.push(p);
      left = Math.round((left - p) * 1000) / 1000;
    }
  }
  return { per, rest: Math.round(left * 2 * 100) / 100 };
}

/** BMI, en het energieverbruik volgens Mifflin-St Jeor × activiteit. */
export function bmi(weightKg: number, heightCm: number): number {
  const m = heightCm / 100;
  return Math.round((weightKg / (m * m)) * 10) / 10;
}

export function bmr(weightKg: number, heightCm: number, age: number, sex: Profile["sex"]): number {
  const base = 10 * weightKg + 6.25 * heightCm - 5 * age;
  return Math.round(base + (sex === "m" ? 5 : sex === "v" ? -161 : -78));
}

export interface Template {
  n: number;
  name: string;
  name_en: string;
  about: string;
  days: string[];
  items: { day: string; exercise_id: string; sets: number; reps: string }[];
}

export interface CalDay {
  sessions: { id: string; title: string; day: string; routine: boolean }[];
  planned: { routine_id: string; name: string; day: string }[];
  activities: { id: string; name: string; sport: string }[];
  weight: number | null;
}

export interface Stats {
  weeks: number;
  sessions: number;
  muscles: Record<Muscle, { sets: number; volume: number }>;
  total_sessions: number;
  total_kg: number;
  avg_minutes: number | null;
  streak: number;
  longest_streak: number;
  top: { exercise_id: string; sessions: number }[];
}

export interface Trophy {
  id: string;
  kind: string;
  need: number;
  earned: string | null;
  progress: number;
  value: number;
}

export interface MeasureCat {
  id: string;
  name: string;
  unit: string;
  values: { day: string; value: number; note: string }[];
}

export interface Photo {
  id: string;
  day: string;
  note: string;
  node_id: string;
  name: string;
  thumb: string | null;
  large: string | null;
}

/** Vandaag als YYYY-MM-DD (lokale tijd). */
export function todayIso(): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** Een korte pieptoon en trilling (einde van de rust). */
export function beep(sound: boolean): void {
  try {
    navigator.vibrate?.([200, 100, 200]);
  } catch {
    /* geen trilfunctie */
  }
  if (!sound) return;
  try {
    const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.frequency.value = 880;
    g.gain.setValueAtTime(0.2, ctx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.6);
    o.connect(g).connect(ctx.destination);
    o.start();
    o.stop(ctx.currentTime + 0.6);
    o.onended = () => void ctx.close();
  } catch {
    /* geen geluid */
  }
}
