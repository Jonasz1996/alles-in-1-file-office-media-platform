// Getallen en tijden van Inzichten als tekst, per eenheid van de maat.

import { fmt, locale, t } from "../i18n";
import type { BucketUnit, FieldDef, Unit } from "./api";

export function value(v: number, unit: Unit): string {
  switch (unit) {
    case "bytes":
      return fmt.bytes(v);
    case "pct":
      return `${fmt.number(v, { maximumFractionDigits: 1 })}%`;
    case "hours":
      return t("insights.units.hours", { v: fmt.number(v, { maximumFractionDigits: v < 10 ? 1 : 0 }) });
    case "km":
      return t("insights.units.km", { v: fmt.number(v, { maximumFractionDigits: v < 100 ? 1 : 0 }) });
    case "m":
      return t("insights.units.m", { v: fmt.number(Math.round(v)) });
    case "s":
      return fmt.duration(v);
    case "bpm":
      return t("insights.units.bpm", { v: fmt.number(Math.round(v)) });
    case "load":
      return fmt.number(v, { maximumFractionDigits: 2 });
    default:
      return fmt.number(v, { maximumFractionDigits: v < 10 && v % 1 ? 1 : 0 });
  }
}

/** Kort, voor de as: "1,2 GB", "35%", "1,2k". */
export function short(v: number, unit: Unit): string {
  if (unit === "bytes" || unit === "pct" || unit === "s") return value(v, unit);
  return fmt.number(v, { notation: "compact", maximumFractionDigits: 1 });
}

const MONTHS = new Map<string, Intl.DateTimeFormat>();
function df(key: string, o: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  let f = MONTHS.get(`${locale()}|${key}`);
  if (!f) {
    f = new Intl.DateTimeFormat(locale() === "nl" ? "nl-BE" : "en-GB", { ...o, timeZone: "UTC" });
    MONTHS.set(`${locale()}|${key}`, f);
  }
  return f;
}

/** Een tijdsleutel van de server ("2026-12-01T13", "2026-12", …) als tekst; die is al in de
 * tijdzone van het platform, dus hier als UTC lezen. */
export function timeLabel(key: string, unit: BucketUnit | null, long = false): string {
  const [date, time = ""] = key.split("T");
  const [y, m = "01", d = "01"] = date.split("-");
  const [hh = "00", mm = "00"] = time.split(":");
  const at = new Date(Date.UTC(+y, +m - 1, +d, +hh, +mm));
  if (Number.isNaN(at.getTime())) return key;
  switch (unit) {
    case "minute":
    case "hour":
      return long
        ? df("dt", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(at)
        : df("t", { hour: "2-digit", minute: "2-digit" }).format(at);
    case "month":
      return df("m", { month: "short", year: "numeric" }).format(at);
    case "week":
      return long ? t("insights.week", { d: df("d", { day: "numeric", month: "short" }).format(at) }) : df("d", { day: "numeric", month: "short" }).format(at);
    default:
      return df(long ? "dl" : "d", long ? { weekday: "short", day: "numeric", month: "short" } : { day: "numeric", month: "short" }).format(at);
  }
}

export function label(f: Pick<FieldDef, "label" | "label_en">): string {
  return locale() === "en" ? f.label_en : f.label;
}
