// Meldingscentrum: filters naar de query van /api/v1/meldingen/problemen, en kleine hulpjes
// (los van de pagina, zodat ze een test hebben).

import { fmt, t } from "../i18n";
import type { Kanaal, Probleem } from "./MeldingenPage";

export interface Filters {
  kanaal: string | null;
  levels: number[];
  staat: "open" | "dicht" | "alle";
  ongelezen: boolean;
  sort: "tijd" | "prio";
}

// De vaste prioriteitentabel voor alle apps (centraal meldingsysteem 8/12)
export const LEVELS = [
  [5, "meldingen.prio5"],
  [4, "meldingen.prio4"],
  [3, "meldingen.prio3"],
  [2, "meldingen.prio2"],
  [1, "meldingen.prio1"],
] as const;

/** De query; `from` = de lijst tot nu toe (Meer laden: op tijd vanaf de laatste, op ernst met offset). */
export function filterQuery(f: Filters, from?: Probleem[]): string {
  const q = new URLSearchParams();
  if (f.kanaal) q.set("kanaal", f.kanaal);
  if (f.levels.length)
    q.set("prio", [...f.levels].sort((a, b) => b - a).join(","));
  if (f.staat !== "alle") q.set("staat", f.staat);
  if (f.ongelezen) q.set("ongelezen", "1");
  if (f.sort !== "tijd") q.set("sort", f.sort);
  if (from?.length) {
    if (f.sort === "prio") q.set("offset", String(from.length));
    else q.set("before", from[from.length - 1].last_at);
  }
  return q.toString();
}

/** Alleen http(s)-links uit een melding openen (geen javascript: of data:). */
export function safeLink(url: string | null): string | null {
  return url && /^https?:\/\//i.test(url) ? url : null;
}

/** Waarom het ophalen van een kanaal niet lukt, in gewone woorden (testronde 13/12). */
export function pollText(k: Pick<Kanaal, "error" | "error_since" | "detail">): string {
  const code = k.error ?? "";
  const known = ["auth", "server", "unreachable", "stopped"].includes(code) ? code : "unreachable";
  let text = t(`meldingen.poll.${known}` as "meldingen.poll.auth");
  if (k.error_since) text = `${text} ${t("meldingen.since", { at: fmt.dateTime(k.error_since) })}`;
  // Wat de server zelf zei (HTTP-status en foutmelding van ntfy of de proxy ervoor)
  return k.detail ? `${text} (${k.detail})` : text;
}

export function stateLabel(k: Pick<Kanaal, "state" | "error">): string {
  if (k.state === "unknown" && k.error) return t("meldingen.unreachable");
  return t(`meldingen.${k.state}`);
}
