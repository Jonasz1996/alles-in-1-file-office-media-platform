// Getallen van Sport leesbaar maken: afstand, tijd, tempo en snelheid.

import { fmt, t } from "../i18n";
import { PACE_SPORTS, type SportGroup, type SportKind } from "./api";

export function km(meters: number, digits = 2): string {
  return fmt.number(meters / 1000, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function meters(m: number): string {
  return fmt.number(Math.round(m));
}

/** 1:02:03 of 12:34 */
export function duration(seconds: number): string {
  return fmt.duration(seconds);
}

/** Tempo per km (5:12) uit seconden en meters; "–" zonder afstand. */
export function pace(seconds: number, distance: number): string {
  if (distance < 1 || seconds <= 0) return "–";
  return duration((seconds / distance) * 1000);
}

/** km/u uit m/s */
export function speedKmh(ms: number): string {
  return fmt.number(ms * 3.6, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
}

/** Lopen en wandelen in tempo, de rest in km/u. */
export function usesPace(sport: SportKind): boolean {
  return PACE_SPORTS.has(sport);
}

export function groupLabel(g: SportGroup): string {
  return g === "other" ? t("sport.groups.misc") : t(`sport.groups.${g}`);
}

/** "1:02:03" of "45:00" of "90" (minuten) → seconden; null als het niet te lezen is. */
export function parseDuration(text: string): number | null {
  const parts = text.trim().split(":");
  if (!parts.length || parts.length > 3 || parts.some((p) => !/^\d+$/.test(p))) return null;
  const n = parts.map(Number);
  if (n.length === 1) return n[0] * 60;
  if (n.length === 2) return n[0] * 60 + n[1];
  return n[0] * 3600 + n[1] * 60 + n[2];
}

/** Een getal zoals de gebruiker het typt (komma of punt); null als het leeg of fout is. */
export function parseNumber(text: string): number | null {
  const s = text.trim().replace(",", ".");
  if (!s) return null;
  const v = Number(s);
  return Number.isFinite(v) && v >= 0 ? v : null;
}

export function sportLabel(s: SportKind): string {
  // "other" kan geen sleutel zijn (een object met "other" is een meervoud): daarom "misc"
  return s === "other" ? t("sport.sports.misc") : t(`sport.sports.${s}`);
}
