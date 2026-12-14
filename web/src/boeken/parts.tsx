// Boeken: kleine stukken die de lijsten, de schrijver en het boek delen (hoes, stand, taal, datum).

import { type JSX, useState } from "react";
import { fmt, t } from "../i18n";
import { bcp47 } from "../i18n/locale";
import { Icon } from "../ui/Icon";
import type { Book, Format } from "./api";
import { status } from "./model";

/** De talen met een naam in het woordenboek (MARC, zoals Open Library). */
const LANG_CODES = ["dut", "eng", "ger", "fre", "spa", "ita"] as const;
type LangCode = (typeof LANG_CODES)[number];

function known(code: string): code is LangCode {
  return (LANG_CODES as readonly string[]).includes(code);
}

/** "Nederlands" voor dut; een andere taal als code (POR), geen taal als "Onbekend". */
export function langName(code: string | null | undefined): string {
  if (!code) return t("boeken.book.unknownLanguage");
  return known(code) ? t(`boeken.languages.${code}`) : code.toUpperCase();
}

/** "E-book en luisterboek" */
export function formatNames(formats: readonly Format[]): string {
  return fmt.list(formats.map((f) => t(`boeken.formats.${f}`)));
}

/** Een datum zonder tijd ("2026-03-01") als "1 mrt 2026", in elke tijdzone dezelfde dag. */
export function dayLabel(iso: string): string {
  return new Intl.DateTimeFormat(bcp47(), { dateStyle: "medium", timeZone: "UTC" }).format(new Date(`${iso}T00:00:00Z`));
}

/** Een maand van de kalender ("december 2026"), of een jaar zonder datum. */
export function monthLabel(key: string): string {
  if (key.length === 4) return t("boeken.calendar.later", { year: key });
  return new Intl.DateTimeFormat(bcp47(), { month: "long", year: "numeric", timeZone: "UTC" }).format(
    new Date(`${key}-01T00:00:00Z`),
  );
}

/** "klaar over 12 minuten" */
export function etaText(seconds: number): string {
  return t("boeken.activity.eta", { time: fmt.relative(Date.now() + seconds * 1000) });
}

/** Wanneer een boek verschijnt of verscheen: de datum als die er is, anders het jaar. */
export function whenText(book: Pick<Book, "release_date" | "year">): string {
  if (book.release_date) return dayLabel(book.release_date);
  return book.year === null ? "" : String(book.year);
}

/** Een hoes of foto; zonder (of als hij niet laadt) een icoon. */
export function Cover({
  src,
  size = "s",
  kind = "book",
}: {
  src: string | null;
  size?: "s" | "m" | "l";
  kind?: "book" | "author";
}): JSX.Element {
  const [broken, setBroken] = useState<string | null>(null);
  return (
    <span className={`boeken-cover size-${size} kind-${kind}`} aria-hidden="true">
      {src && broken !== src ? (
        <img src={src} alt="" loading="lazy" decoding="async" onError={() => setBroken(src)} />
      ) : (
        <Icon name={kind === "author" ? "user" : "document"} size={size === "s" ? 16 : 32} />
      )}
    </span>
  );
}

/** De stand van een boek: In bezit, Deels, Bezig (met hoever), Ontbreekt of Niet gevolgd. */
export function StatusBadge({ book }: { book: Pick<Book, "have" | "missing" | "monitored" | "grab"> }): JSX.Element {
  const s = status(book);
  const pct = s === "busy" && book.grab ? ` ${fmt.percent(book.grab.progress)}` : "";
  const missing = book.missing.length > 0 && s !== "unmonitored" ? t("boeken.book.missingList", { formats: formatNames(book.missing) }) : undefined;
  return (
    <span className={`boeken-status is-${s}`} title={missing}>
      {t(`boeken.status.${s}`)}
      {pct}
    </span>
  );
}
