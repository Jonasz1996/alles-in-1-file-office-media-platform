// Huisstijl (zoals bij Nextcloud): een eigen logo en achtergrond die een beheerder instelt in
// /beheer. De API staat in api/app/routers/branding.py; GET /api/v1/branding is openbaar, want
// het inlogscherm heeft het nodig. Eén verzoek per sessie; na een wijziging in /beheer opnieuw.
import { useEffect, useState } from "react";

export type BrandingKind = "logo" | "background";

export interface Branding {
  logo: string | null;
  background: string | null;
}

const NONE: Branding = { logo: null, background: null };
let current: Branding = NONE;
let loading: Promise<Branding> | null = null;
const listeners = new Set<(b: Branding) => void>();

/** Het adres van de afbeelding; met v voor altijd in de cache. */
export function brandingUrl(kind: BrandingKind, v: string): string {
  return `/api/v1/branding/${kind}?v=${encodeURIComponent(v)}`;
}

export function setBranding(b: Branding): void {
  current = { logo: b.logo ?? null, background: b.background ?? null };
  for (const l of listeners) l(current);
}

export function loadBranding(fetchFn: typeof fetch = fetch): Promise<Branding> {
  loading ??= fetchFn("/api/v1/branding", { credentials: "same-origin" })
    .then((r) => (r.ok ? (r.json() as Promise<Branding>) : NONE))
    .catch(() => NONE)
    .then((b) => {
      setBranding(b);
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
