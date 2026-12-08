// De routekaart van de assistent (Jonas 8-12, docs/assistent.md): welke onderdelen deze gebruiker
// heeft, met hun naam en adres. Het model navigeert met een naam (ga_naar "Agenda"); wij zoeken het
// adres op. Zo verzint het geen adressen meer (de vorige versie stuurde naar /bestanden, dat niet
// bestaat: Bestanden is "/"). Eén bron voor het menu en voor de assistent: nav/apps.ts, plus de
// pagina's die geen app in het menu zijn (Zoeken, Prullenbak, de tabbladen van Beheer, ...).

import { t } from "../i18n";
import { type App, type Who, visibleApps } from "../nav/apps";
import { allowed, resolve } from "../routes";

export interface Page {
  name: string;
  to: string;
  /** De id van de app (nav/apps.ts), of de sleutel van een pagina zonder app (EXTRA) */
  app?: string;
}

type Role = "admin" | "user" | "guest";

interface Extra {
  key: string;
  to: string;
  admin?: true;
  media?: true;
}

// prettier-ignore
const EXTRA: readonly Extra[] = [
  { key: "zoeken", to: "/zoeken" },
  { key: "prullenbak", to: "/prullenbak" },
  { key: "recent", to: "/recent" },
  { key: "favorieten", to: "/favorieten" },
  { key: "gedeeldMetMij", to: "/gedeeld" },
  { key: "gedeeldDoorMij", to: "/gedeeld/door-mij" },
  { key: "albums", to: "/albums" },
  { key: "personen", to: "/fotos/personen" },
  { key: "kaart", to: "/fotos/kaart" },
  { key: "dubbel", to: "/dubbel" },
  { key: "activiteit", to: "/activiteit" },
  { key: "account", to: "/account" },
  { key: "apps", to: "/apps" },
  { key: "over", to: "/over" },
  { key: "media", to: "/media", media: true },
  { key: "verzoeken", to: "/media/verzoeken", media: true },
  { key: "torrents", to: "/media/torrents", media: true, admin: true },
  { key: "beheer", to: "/beheer", admin: true },
  { key: "gebruikers", to: "/beheer/gebruikers", admin: true },
  { key: "opslag", to: "/beheer/opslag", admin: true },
  { key: "achtergrondtaken", to: "/beheer/taken", admin: true },
  { key: "groepen", to: "/beheer/groepen", admin: true },
  { key: "beveiliging", to: "/beheer/beveiliging", admin: true },
  { key: "zoekindex", to: "/beheer/zoeken", admin: true },
  { key: "mediabeheer", to: "/beheer/media", admin: true, media: true },
  { key: "downloaden", to: "/beheer/downloaden", admin: true, media: true },
  { key: "plugins", to: "/beheer/plugins", admin: true },
];

/** Andere woorden voor een pagina (genormaliseerd, zie norm) */
const ALIASES: Record<string, string> = {
  "mijn bestanden": "/",
  hoofdmap: "/",
  home: "/",
  start: "/",
  bestanden: "/",
  files: "/",
  instellingen: "/account",
  settings: "/account",
  profiel: "/account",
  kalender: "/agenda",
  calendar: "/agenda",
  prullenmand: "/prullenbak",
  trash: "/prullenbak",
  search: "/zoeken",
  admin: "/beheer",
};

function appName(a: App): string {
  // "Overzicht" zegt alleen iets binnen Thuis
  return a.id === "thuis" ? t("shell.nav.cat.thuis") : t(a.label);
}

/** Alle pagina's voor deze gebruiker: de apps (in de volgorde van het menu) en de rest. */
export function pageList(who: Who, role: Role): Page[] {
  const out: Page[] = visibleApps(who).map((a) => ({ name: appName(a), to: a.href, app: a.id }));
  for (const e of EXTRA) {
    if ((e.admin && !who.admin) || (e.media && !who.media)) continue;
    const r = resolve(e.to);
    if (r.def.pattern === "*" || !allowed(r.def, role) || out.some((p) => p.to === e.to)) continue;
    // De sleutel als id: de server kiest er de tools mee (APP_MODULE in assistent_tools.py)
    out.push({ name: t(`assistent.pages.${e.key}` as Parameters<typeof t>[0]), to: e.to, app: e.key });
  }
  return out;
}

/** Kleine letters, zonder accenten, leestekens en "'s": "Foto's" → "fotos". */
export function norm(s: string): string {
  return s
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/['’]s\b/g, "s")
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

function under(path: string, to: string): boolean {
  if (to === "/") return path === "/" || path.startsWith("/map/");
  return path === to || path.startsWith(`${to}/`);
}

/** De pagina waar je nu bent: die met het langste adres dat bij het pad past. */
export function pageAt(pages: readonly Page[], path: string): Page | null {
  let best: Page | null = null;
  for (const p of pages) {
    if (under(path, p.to) && (!best || p.to.length > best.to.length)) best = p;
  }
  return best;
}

/** Bestaat dit adres (een route, niet "Pagina niet gevonden") en mag deze rol erheen? */
export function exists(path: string, role: Role): boolean {
  const r = resolve(path.split(/[?#]/)[0]);
  return r.def.pattern !== "*" && allowed(r.def, role);
}

/** Een pagina bij een naam: precies, dan een ander woord ervoor, dan het begin of een deel van
 * de naam (alleen als dat er één is). */
export function byName(pages: readonly Page[], name: string): Page | null {
  const want = norm(name);
  if (!want) return null;
  const exact = pages.find((p) => norm(p.name) === want || p.app === want);
  if (exact) return exact;
  const alias = ALIASES[want];
  if (alias) return pages.find((p) => p.to === alias) ?? null;
  const starts = pages.filter((p) => norm(p.name).startsWith(want) || want.startsWith(norm(p.name)));
  if (starts.length === 1) return starts[0];
  const parts = pages.filter((p) => norm(p.name).includes(want));
  return parts.length === 1 ? parts[0] : null;
}

/** De namen, voor het model (ga_naar en de systeemprompt). */
export function names(pages: readonly Page[]): string[] {
  return pages.map((p) => p.name);
}
