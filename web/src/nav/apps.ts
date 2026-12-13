// De apps van het hoofdmenu (tabbladbalk, testronde 8/12; voorstel van Jonas): vaste categorieën
// met een mega-menu, een launcher met alle apps (Ctrl+K), favorieten in de balk en een onderbalk op
// een telefoon. Jonas 8-12 (GUI-aanpassingen): Werkplaats en de kop "Maken" weg; Studio (de
// editors per soort) en Tools (met Netwerk & systemen en Web) zijn eigen tabbladen, de Browser
// ook; Gaming staat bij Media → Games, Inzichten in Beheer. Later die dag: Camera's een eigen
// tabblad (13-12: Jarvis ook), Video weer Films en Series, Tools één link met tabbladen (HUBS). Eén lijst voor alles (ui/NavGroup.tsx, nav/Launcher.tsx, de onderbalk
// in App.tsx). Een app van een plugin staat in de categorie en onder de kop uit het manifest van
// die plugin (`menu` en `subgroup` in api/app/plugins/catalog.py); api/tests/test_plugins.py
// controleert dat deze lijst daarmee klopt. Eén regel per app: die test leest de regels.
// Een plugin die uit staat, staat nergens: niet in het menu, niet in de launcher, niet als favoriet.
import type { MessageKey } from "../i18n";
import type { NavSection } from "../router";
import type { IconName } from "../ui/Icon";

export const CATEGORIES = ["start", "bestanden", "communicatie", "media", "camera", "thuis", "studio", "tools", "browser", "jarvis"] as const;
export type Category = (typeof CATEGORIES)[number];

/** Een categorie die in de balk één link is naar haar eerste app, waar de rest als tabbladen
 * staat (Jonas 8-12: Tools zonder openklapmenu; tools/ToolsTabs.tsx). De launcher toont ze wel
 * allemaal. */
export const HUBS: Partial<Record<Category, string>> = { tools: "tools" };

/** De koppen binnen een categorie, in volgorde (zoals catalog.SUBGROUPS). Een app zonder kop in
 * zo'n categorie (Studio, Tools) staat bovenaan, over de hele breedte. */
export const SUBGROUPS: Partial<Record<Category, readonly string[]>> = {
  thuis: ["huishouden", "keuken", "geld"],
  // Zoals de soorten op de pagina Studio (crafts/CraftsPage.tsx, GROUPS)
  studio: ["document", "image", "video", "3d"],
  tools: ["netwerk", "web"],
};

export interface AppDef {
  id: string;
  to: string;
  label: MessageKey;
  icon: IconName;
  cat: Category;
  sub?: string;
  /** De markering in het menu (route.section, of wat de pagina zelf zet) */
  section: NavSection;
  /** all: iedereen die ingelogd is; own: niet de gast; guest: alleen de gast; admin */
  who: "all" | "own" | "guest" | "admin";
  /** Een van deze plugins moet aan staan */
  plugins?: readonly string[];
  /** Alleen als media aan staat (voor jou) */
  media?: true;
  /** Het adres als de eerste plugin uit staat maar een andere aan (Sport zonder sport: Workouts) */
  fallback?: string;
  /** Alleen als deze app er niet is: dan zit hij er als tabblad in (Gaming in Games) */
  insteadOf?: string;
}

// prettier-ignore
export const APPS: readonly AppDef[] = [
  { id: "dashboard", to: "/dashboard", label: "shell.nav.dashboard", icon: "dashboard", cat: "start", section: "dashboard", who: "all", plugins: ["dashboard"] },
  { id: "vandaag", to: "/vandaag", label: "shell.nav.today", icon: "sun", cat: "start", section: "today", who: "own" },
  { id: "agenda", to: "/agenda", label: "shell.nav.agenda", icon: "calendar", cat: "start", section: "agenda", who: "own", plugins: ["agenda"] },
  { id: "taken", to: "/taken", label: "shell.nav.tasks", icon: "check", cat: "start", section: "taken", who: "own", plugins: ["taken"] },
  { id: "homepage", to: "/homepage", label: "shell.nav.homepage", icon: "globe", cat: "start", section: "homepage", who: "own", plugins: ["homepage"] },
  { id: "bestanden", to: "/", label: "shell.nav.files", icon: "folder", cat: "bestanden", section: "files", who: "own" },
  { id: "fotos", to: "/fotos", label: "shell.nav.photos", icon: "photo", cat: "bestanden", section: "photos", who: "own" },
  { id: "gedeeld", to: "/gedeeld", label: "shell.nav.shared", icon: "share", cat: "bestanden", section: "shared", who: "guest" },
  { id: "overdracht", to: "/overdracht", label: "shell.nav.transfer", icon: "send", cat: "bestanden", section: "transfer", who: "own", plugins: ["overdracht"] },
  { id: "downloader", to: "/downloader", label: "shell.nav.downloader", icon: "download", cat: "bestanden", section: "downloader", who: "own", plugins: ["downloader"] },
  { id: "sync", to: "/sync", label: "shell.nav.sync", icon: "sync", cat: "bestanden", section: "files", who: "own", plugins: ["sync"] },
  { id: "ondertekenen", to: "/ondertekenen", label: "shell.nav.sign", icon: "pen", cat: "bestanden", section: "sign", who: "own", plugins: ["ondertekenen"] },
  { id: "documenten", to: "/thuis/documenten", label: "shell.nav.thuis.documents", icon: "lock", cat: "bestanden", section: "documents", who: "own", plugins: ["thuis-documenten"] },
  { id: "mail", to: "/mail", label: "shell.nav.mail", icon: "mail", cat: "communicatie", section: "messages", who: "own", plugins: ["mail"] },
  { id: "gesprekken", to: "/gesprekken", label: "shell.nav.chat", icon: "comment", cat: "communicatie", section: "chat", who: "own", plugins: ["gesprekken"] },
  { id: "meldingscentrum", to: "/meldingen", label: "shell.nav.push", icon: "bell", cat: "communicatie", section: "messages", who: "admin", plugins: ["meldingen"] },
  { id: "meldingen", to: "/pushmeldingen", label: "shell.nav.push", icon: "bell", cat: "communicatie", section: "messages", who: "own", plugins: ["ntfy-client"], insteadOf: "meldingscentrum" },
  { id: "films", to: "/media/films", label: "shell.nav.films", icon: "video", cat: "media", section: "media", who: "all", media: true },
  { id: "series", to: "/media/series", label: "shell.nav.series", icon: "tv", cat: "media", section: "media", who: "all", media: true },
  { id: "live", to: "/live", label: "shell.nav.live", icon: "tv", cat: "media", section: "media", who: "all", media: true, plugins: ["iptv"] },
  { id: "muziek", to: "/muziek", label: "shell.nav.music", icon: "audio", cat: "media", section: "music", who: "all", media: true },
  { id: "boeken", to: "/boeken", label: "shell.nav.books", icon: "book", cat: "media", section: "books", who: "all", media: true, plugins: ["boeken"] },
  { id: "games", to: "/games", label: "shell.nav.games", icon: "gamepad", cat: "media", section: "games", who: "all", media: true, plugins: ["games"] },
  { id: "gaming", to: "/gaming", label: "shell.nav.gaming", icon: "play", cat: "media", section: "games", who: "own", plugins: ["gaming"], insteadOf: "games" },
  { id: "camera", to: "/camera", label: "shell.nav.camera", icon: "camera", cat: "camera", section: "camera", who: "own", plugins: ["camera"] },
  { id: "jarvis", to: "/jarvis", label: "shell.nav.jarvis", icon: "mic", cat: "jarvis", section: "jarvis", who: "own", plugins: ["jarvis"] },
  { id: "sport", to: "/sport", label: "shell.nav.sport", icon: "activity", cat: "media", section: "sport", who: "own", plugins: ["sport", "workouts", "voeding"], fallback: "/sport/workouts" },
  { id: "home-assistant", to: "/home-assistant", label: "shell.nav.homeAssistant", icon: "smarthome", cat: "thuis", section: "homeassistant", who: "own", plugins: ["home-assistant"] },
  { id: "thuis", to: "/thuis", label: "shell.nav.thuis.home", icon: "home", cat: "thuis", sub: "huishouden", section: "home", who: "own", plugins: ["thuis"] },
  { id: "voertuigen", to: "/thuis/voertuigen", label: "shell.nav.thuis.vehicles", icon: "car", cat: "thuis", sub: "huishouden", section: "vehicles", who: "own", plugins: ["thuis-voertuigen"] },
  { id: "planten", to: "/thuis/planten", label: "shell.nav.thuis.plants", icon: "plant", cat: "thuis", sub: "huishouden", section: "plants", who: "own", plugins: ["thuis-planten"] },
  { id: "inventaris", to: "/thuis/inventaris", label: "shell.nav.thuis.inventory", icon: "archive", cat: "thuis", sub: "huishouden", section: "inventory", who: "own", plugins: ["thuis-inventaris"] },
  { id: "onderhoud", to: "/thuis/onderhoud", label: "shell.nav.thuis.chores", icon: "wrench", cat: "thuis", sub: "huishouden", section: "chores", who: "own", plugins: ["thuis-onderhoud"] },
  { id: "weer", to: "/weer", label: "shell.nav.weather", icon: "sun", cat: "thuis", sub: "huishouden", section: "weather", who: "own", plugins: ["weer"] },
  { id: "navigatie", to: "/navigatie", label: "shell.nav.navigation", icon: "location", cat: "thuis", sub: "huishouden", section: "navigation", who: "own", plugins: ["navigatie"] },
  { id: "verbruik", to: "/thuis/verbruik", label: "shell.nav.thuis.energy", icon: "bolt", cat: "thuis", sub: "huishouden", section: "energy", who: "own", plugins: ["thuis-verbruik"] },
  { id: "recepten", to: "/thuis/recepten", label: "shell.nav.thuis.recipes", icon: "utensils", cat: "thuis", sub: "keuken", section: "recipes", who: "own", plugins: ["thuis-recepten"] },
  { id: "boodschappen", to: "/boodschappen", label: "shell.nav.thuis.shopping", icon: "cart", cat: "thuis", sub: "keuken", section: "boodschappen", who: "own", plugins: ["boodschappen"] },
  { id: "budget", to: "/budget", label: "shell.nav.budget", icon: "wallet", cat: "thuis", sub: "geld", section: "budget", who: "own", plugins: ["budget"] },
  { id: "kosten", to: "/thuis/kosten", label: "shell.nav.thuis.costs", icon: "receipt", cat: "thuis", sub: "geld", section: "costs", who: "own", plugins: ["thuis-kosten"] },
  { id: "studio", to: "/studio", label: "shell.nav.studio", icon: "palette", cat: "studio", section: "studio", who: "own" },
  { id: "doc-edit", to: "/studio/doc-edit", label: "shell.nav.editor.doc-edit", icon: "document", cat: "studio", sub: "document", section: "studio", who: "own", plugins: ["doc-edit"] },
  { id: "sheet-edit", to: "/studio/sheet-edit", label: "shell.nav.editor.sheet-edit", icon: "grid", cat: "studio", sub: "document", section: "studio", who: "own", plugins: ["sheet-edit"] },
  { id: "slides-edit", to: "/studio/slides-edit", label: "shell.nav.editor.slides-edit", icon: "tv", cat: "studio", sub: "document", section: "studio", who: "own", plugins: ["slides-edit"] },
  { id: "pdf-edit", to: "/studio/pdf-edit", label: "shell.nav.editor.pdf-edit", icon: "pdf", cat: "studio", sub: "document", section: "studio", who: "own", plugins: ["pdf-edit"] },
  { id: "layout-edit", to: "/studio/layout-edit", label: "shell.nav.editor.layout-edit", icon: "file", cat: "studio", sub: "document", section: "studio", who: "own", plugins: ["layout-edit"] },
  { id: "diagrammen", to: "/studio/diagram-edit", label: "shell.nav.diagrams", icon: "diagram", cat: "studio", sub: "document", section: "studio", who: "own", plugins: ["diagrammen"] },
  { id: "photo-edit", to: "/studio/photo-edit", label: "shell.nav.editor.photo-edit", icon: "image", cat: "studio", sub: "image", section: "studio", who: "own", plugins: ["photo-edit"] },
  { id: "raw-edit", to: "/studio/raw-edit", label: "shell.nav.editor.raw-edit", icon: "photo", cat: "studio", sub: "image", section: "studio", who: "own", plugins: ["raw-edit"] },
  { id: "vector-edit", to: "/studio/vector-edit", label: "shell.nav.editor.vector-edit", icon: "pen", cat: "studio", sub: "image", section: "studio", who: "own", plugins: ["vector-edit"] },
  { id: "ui-design", to: "/studio/ui-design", label: "shell.nav.editor.ui-design", icon: "monitor", cat: "studio", sub: "image", section: "studio", who: "own", plugins: ["ui-design"] },
  { id: "video-edit", to: "/studio/video-edit", label: "shell.nav.editor.video-edit", icon: "video", cat: "studio", sub: "video", section: "studio", who: "own", plugins: ["video-edit"] },
  { id: "effects-edit", to: "/studio/effects-edit", label: "shell.nav.editor.effects-edit", icon: "bolt", cat: "studio", sub: "video", section: "studio", who: "own", plugins: ["effects-edit"] },
  { id: "audio-edit", to: "/studio/audio-edit", label: "shell.nav.editor.audio-edit", icon: "audio", cat: "studio", sub: "video", section: "studio", who: "own", plugins: ["audio-edit"] },
  { id: "cad-edit", to: "/studio/cad-edit", label: "shell.nav.editor.cad-edit", icon: "wrench", cat: "studio", sub: "3d", section: "studio", who: "own", plugins: ["cad-edit"] },
  { id: "material-edit", to: "/studio/material-edit", label: "shell.nav.editor.material-edit", icon: "image", cat: "studio", sub: "3d", section: "studio", who: "own", plugins: ["material-edit"] },
  { id: "texture-paint", to: "/studio/texture-paint", label: "shell.nav.editor.texture-paint", icon: "palette", cat: "studio", sub: "3d", section: "studio", who: "own", plugins: ["texture-paint"] },
  { id: "tools", to: "/tools", label: "shell.nav.tools", icon: "toolbox", cat: "tools", section: "tools", who: "all" },
  { id: "qr", to: "/qr", label: "shell.nav.qr", icon: "qr", cat: "tools", section: "qr", who: "own", plugins: ["qr-codes"] },
  { id: "netwerk", to: "/netwerk", label: "shell.nav.network", icon: "wifi", cat: "tools", sub: "netwerk", section: "speedtest", who: "own", plugins: ["netwerk-snelheid", "netwerk-sitecheck"] },
  { id: "opnsense", to: "/opnsense", label: "shell.nav.opnsense", icon: "shield", cat: "tools", sub: "netwerk", section: "opnsense", who: "admin", plugins: ["opnsense"] },
  { id: "op-afstand", to: "/op-afstand", label: "shell.nav.remote", icon: "monitor", cat: "tools", sub: "netwerk", section: "remote", who: "own", plugins: ["rustdesk"] },
  { id: "printers", to: "/printers", label: "shell.nav.printers", icon: "printer", cat: "tools", sub: "netwerk", section: "printers", who: "own", plugins: ["printserver"] },
  { id: "toestel", to: "/toestel-zoeken", label: "shell.nav.findDevice", icon: "location", cat: "tools", sub: "netwerk", section: "toestel", who: "own", plugins: ["toestel-zoeken"] },
  { id: "vaultx", to: "/vaultx", label: "shell.nav.vaultx", icon: "safe", cat: "tools", sub: "netwerk", section: "vaultx", who: "own", plugins: ["vaultx"] },
  { id: "websites", to: "/websites", label: "shell.nav.websites", icon: "eye", cat: "tools", sub: "web", section: "websites", who: "own", plugins: ["websites"] },
  { id: "webscraper", to: "/webscraper", label: "shell.nav.webscraper", icon: "code", cat: "tools", sub: "web", section: "webscraper", who: "own", plugins: ["webscraper"] },
  { id: "browser", to: "/browser", label: "shell.nav.browser", icon: "globe", cat: "browser", section: "browser", who: "admin", plugins: ["chromium"] },
];

export interface Who {
  guest: boolean;
  admin: boolean;
  /** Media aan voor deze gebruiker (showMediaNav) */
  media: boolean;
  /** De plugins die aan staan (null: nog niet geladen; dan geen apps van plugins) */
  plugins: ReadonlySet<string> | null;
}

/** Een app zoals de gebruiker hem ziet: met het adres dat bij zijn plugins hoort. */
export type App = AppDef & { href: string };

function allowed(a: AppDef, who: Who): boolean {
  if (a.who === "own" && who.guest) return false;
  if (a.who === "guest" && !who.guest) return false;
  if (a.who === "admin" && !who.admin) return false;
  if (a.media && !who.media) return false;
  return !a.plugins || a.plugins.some((p) => who.plugins?.has(p));
}

/** De apps voor deze gebruiker, in de volgorde van de lijst. */
export function visibleApps(who: Who): App[] {
  const shown = APPS.filter((a) => allowed(a, who));
  const ids = new Set(shown.map((a) => a.id));
  return shown
    .filter((a) => !a.insteadOf || !ids.has(a.insteadOf))
    .map((a) => ({
      ...a,
      href: a.fallback && a.plugins && !who.plugins?.has(a.plugins[0]) ? a.fallback : a.to,
    }));
}

/** De koppen van een categorie met hun apps; zonder koppen één groep met kop null. Apps zonder
 * kop in een categorie met koppen (Studio, Tools) komen eerst, als groep met kop null. */
export function sections(apps: readonly App[], cat: Category): { sub: string | null; apps: App[] }[] {
  const mine = apps.filter((a) => a.cat === cat);
  const subs = SUBGROUPS[cat];
  if (!subs) return mine.length ? [{ sub: null, apps: mine }] : [];
  const loose = mine.filter((a) => !a.sub);
  return [
    ...(loose.length ? [{ sub: null, apps: loose }] : []),
    ...subs.map((sub) => ({ sub, apps: mine.filter((a) => a.sub === sub) })).filter((s) => s.apps.length > 0),
  ];
}

function under(path: string, href: string): boolean {
  return href === "/" || path === href || path.startsWith(`${href}/`);
}

/** De app waar je nu bent: die van de markering (section); delen apps er een (Bestanden en
 * Synchroniseren, Mail en Meldingen), dan die met het langste adres dat bij het pad past. */
export function currentApp(apps: readonly App[], section: NavSection | null, path: string): App | null {
  const same = apps.filter((a) => a.section === section);
  if (same.length <= 1) return same[0] ?? null;
  const fits = same.filter((a) => under(path, a.href)).sort((a, b) => b.href.length - a.href.length);
  return fits[0] ?? same[0];
}

/** De app bij een pad, voor "Recent gebruikt" (zonder markering: alleen het adres). */
export function appAt(apps: readonly App[], path: string): App | null {
  const fits = apps.filter((a) => a.href !== "/" && under(path, a.href)).sort((a, b) => b.href.length - a.href.length);
  if (fits[0]) return fits[0];
  return path === "/" || path.startsWith("/map/") ? (apps.find((a) => a.id === "bestanden") ?? null) : null;
}
