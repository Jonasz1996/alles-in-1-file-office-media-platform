// Kleine hulpjes van de pagina Websites volgen (plugin websites), los te testen.

import { type MessageKey, t } from "../i18n";

export interface DiffLine {
  t: "same" | "add" | "del" | "skip";
  text: string;
}

/** De keuzes voor "Controleren om de" (minuten). */
export const INTERVALS = [5, 15, 30, 60, 180, 360, 720, 1440, 10080];

export function intervalLabel(min: number): string {
  if (min % 10080 === 0) return t("websites.every.weeks", { n: min / 10080 });
  if (min % 1440 === 0) return t("websites.every.days", { n: min / 1440 });
  if (min % 60 === 0) return t("websites.every.hours", { n: min / 60 });
  return t("websites.every.minutes", { n: min });
}

const ERRORS = ["unreachable", "too_big", "private", "kind", "filter_empty", "parse"] as const;

/** De tekst bij last_error van de server ("status_404" → "De website antwoordt met 404"). */
export function errorKey(code: string): MessageKey {
  if (code.startsWith("status_")) return "websites.err.status";
  return (ERRORS as readonly string[]).includes(code) ? (`websites.err.${code}` as MessageKey) : "websites.err.unknown";
}

/** Alleen http(s) als link (geen javascript:). */
export function safeUrl(url: string): string | null {
  return /^https?:\/\//i.test(url) ? url : null;
}

export function hostOf(url: string): string {
  try {
    return new URL(url).host || url;
  } catch {
    return url;
  }
}
