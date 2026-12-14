// Huisstijl (zoals bij Nextcloud): een eigen logo en achtergrond die een beheerder instelt in
// /beheer. De API staat in api/app/routers/branding.py; GET /api/v1/branding is openbaar, want
// het inlogscherm heeft het nodig. Eén verzoek per sessie; na een wijziging in /beheer opnieuw.
import { useEffect, useState } from "react";
import { applyInstallLocale } from "./i18n/locale";

export type BrandingKind = "logo" | "background";

export interface Branding {
  logo: string | null;
  background: string | null;
  /** "#rrggbb", of null voor het standaardblauw */
  accent?: string | null;
  /** De standaardtaal van deze installatie (null: de taal van de browser) */
  locale?: string | null;
  /** Of die taal in Beheer gekozen is (anders PLATFORM_DEFAULT_LOCALE of niets) */
  locale_set?: boolean;
}

const NONE: Branding = { logo: null, background: null, accent: null };
let current: Branding = NONE;
let loading: Promise<Branding> | null = null;
const listeners = new Set<(b: Branding) => void>();

/** Het adres van de afbeelding; met v voor altijd in de cache. */
export function brandingUrl(kind: BrandingKind, v: string): string {
  return `/api/v1/branding/${kind}?v=${encodeURIComponent(v)}`;
}

export function setBranding(b: Branding): void {
  current = { logo: b.logo ?? null, background: b.background ?? null, accent: b.accent ?? null };
  applyBackground(current.background);
  applyAccent(current.accent ?? null);
  for (const l of listeners) l(current);
}

/** De achtergrond op elke pagina (zoals bij Nextcloud): een klasse op <html> en het adres in
 * --brand-bg; base.css legt hem schermvullend achter alles en de pagina's op een paneel. */
export function applyBackground(v: string | null, root: HTMLElement | undefined = globalThis.document?.documentElement): void {
  if (!root) return;
  if (v) {
    root.style.setProperty("--brand-bg", `url("${brandingUrl("background", v)}")`);
    root.classList.add("brand-bg");
  } else {
    root.style.removeProperty("--brand-bg");
    root.classList.remove("brand-bg");
  }
}

export function loadBranding(fetchFn: typeof fetch = fetch): Promise<Branding> {
  loading ??= fetchFn("/api/v1/branding", { credentials: "same-origin" })
    .then((r) => (r.ok ? (r.json() as Promise<Branding>) : NONE))
    .catch(() => NONE)
    .then((b) => {
      setBranding(b);
      // Alleen als de server het veld kent (een oudere server zegt niets: niets veranderen)
      if ("locale" in b) applyInstallLocale(b.locale);
      return current;
    });
  return loading;
}

/** De huisstijl in een component; eerst leeg (de standaard), daarna wat de server zegt. */
export function useBranding(): Branding {
  const [b, setB] = useState<Branding>(current);
  useEffect(() => {
    listeners.add(setB);
    void loadBranding();
    return () => {
      listeners.delete(setB);
    };
  }, []);
  return b;
}

const ACCENT_VARS = ["--accent", "--focus", "--accent-fg", "--selected", "--selected-fg"];

/** Tekst op de accentkleur: zwart op een lichte kleur, wit op een donkere (WCAG-luminantie). */
export function accentText(hex: string): string {
  const lin = (i: number) => {
    const c = Number.parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  const l = 0.2126 * lin(1) + 0.7152 * lin(3) + 0.0722 * lin(5);
  // Het punt waar zwart en wit even veel contrast geven
  return l > 0.179 ? "#1a1a1a" : "#ffffff";
}

/** De accentkleur (huisstijl): knoppen, links, focus en de selectie, in beide thema's. */
export function applyAccent(hex: string | null, root: HTMLElement | undefined = globalThis.document?.documentElement): void {
  if (!root) return;
  if (!hex || !/^#[0-9a-f]{6}$/i.test(hex)) {
    for (const v of ACCENT_VARS) root.style.removeProperty(v);
    return;
  }
  root.style.setProperty("--accent", hex);
  root.style.setProperty("--focus", hex);
  root.style.setProperty("--accent-fg", accentText(hex));
  root.style.setProperty("--selected", `color-mix(in srgb, ${hex} 22%, var(--bg))`);
  root.style.setProperty("--selected-fg", `color-mix(in srgb, ${hex} 55%, var(--fg))`);
}
