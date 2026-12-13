// De taal van de app. Volgorde: het account (na het inloggen, zie applyAccountLocale), dan de
// keuze op dit apparaat (localStorage platform-locale), dan de standaardtaal van deze installatie
// (Beheer → Huisstijl of PLATFORM_DEFAULT_LOCALE; onthouden in platform-locale-install, zie
// applyInstallLocale), dan de taal van de browser, en anders Engels (de standaard voor de
// publieke release, 13/12). Een taal erbij: LOCALES, Locale (types.ts) en de vertaalbestanden
// <gebied>.<taal>.ts (docs/meertalig.md). Losse module zonder imports, zodat i18n/index.ts en
// i18n/fmt.ts hem allebei kunnen gebruiken zonder kringverwijzing.

import type { Locale } from "./types";

export const LOCALE_KEY = "platform-locale";
/** De standaardtaal van de installatie, zoals de server ze het laatst gaf */
export const INSTALL_LOCALE_KEY = "platform-locale-install";

/** De talen van de app; zonder passende taal Engels. */
export const LOCALES: readonly Locale[] = ["nl", "en"];

export function isLocale(value: unknown): value is Locale {
  return LOCALES.includes(value as Locale);
}

/** De taal uit een bewaarde keuze, de standaard van de installatie en de eerste taal van de browser. */
export function detectLocale(
  stored: string | null | undefined,
  languages: readonly string[] | undefined,
  install?: string | null,
): Locale {
  if (isLocale(stored)) return stored;
  if (isLocale(install)) return install;
  const base = languages?.find((l) => typeof l === "string" && l)?.toLowerCase().slice(0, 2);
  return isLocale(base) ? base : "en";
}

function storedLocale(key = LOCALE_KEY): string | null {
  try {
    return globalThis.localStorage?.getItem(key) ?? null;
  } catch {
    return null; // opslag uit
  }
}

/**
 * De standaardtaal van de installatie (GET /api/v1/branding, ook vóór het inloggen): onthouden, en
 * geldt ze voor dit apparaat (geen eigen keuze) en is ze anders dan de taal van nu, één keer
 * herladen. Zonder standaard: de taal van de browser.
 */
export function applyInstallLocale(l: unknown): void {
  try {
    const want = isLocale(l) ? l : null;
    if (want) localStorage.setItem(INSTALL_LOCALE_KEY, want);
    else localStorage.removeItem(INSTALL_LOCALE_KEY);
    const next = detectLocale(localStorage.getItem(LOCALE_KEY), navigator.languages, want);
    if (next !== current && sessionStorage.getItem(INSTALL_LOCALE_KEY) !== next) {
      sessionStorage.setItem(INSTALL_LOCALE_KEY, next);
      location.reload();
    }
  } catch {
    /* opslag uit: niets */
  }
}

function browserLanguages(): readonly string[] | undefined {
  // Alleen in een browser: Node (de tests) heeft ook een navigator, met de taal van de machine
  if (typeof document === "undefined") return undefined;
  const nav = globalThis.navigator as Navigator | undefined;
  if (!nav) return undefined;
  return nav.languages?.length ? nav.languages : nav.language ? [nav.language] : undefined;
}

let current: Locale = detectLocale(storedLocale(), browserLanguages(), storedLocale(INSTALL_LOCALE_KEY));

export function currentLocale(): Locale {
  return current;
}

/** Alleen voor tests en voor initI18n: de taal wisselt in de app altijd via herladen. */
export function setCurrentLocale(l: Locale): void {
  current = l;
}

/** De BCP 47-tag voor Intl: Nederlands uit Nederland, Engels met Europese datums. */
export function bcp47(l: Locale = current): string {
  return l === "nl" ? "nl-NL" : "en-GB";
}

/** Bewaart de keuze op dit apparaat; false als dat niet lukt (opslag uit). */
export function storeLocale(l: Locale): boolean {
  try {
    globalThis.localStorage?.setItem(LOCALE_KEY, l);
    return globalThis.localStorage?.getItem(LOCALE_KEY) === l;
  } catch {
    return false;
  }
}
