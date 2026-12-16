#!/usr/bin/env node
// Het groottebudget van de web-app (bouwontwerp §4.1), een harde poort in CI. Draait na
// `npm run build`: gzipt elk bestand in dist (niveau 9) en volgt de importgraaf vanaf
// index.html. De graaf (welke modules in welk chunk zitten, en wie wie importeert) schrijft
// vite.config.ts bij de build naar node_modules/.tmp/platform-chunks.json.
//
// Faalt (exitcode 1) als:
// - een grens hieronder overschreden wordt;
// - dist/sw.js een import of export bevat (een service worker in klassieke vorm kan dat niet);
// - een woordenboek van een ander gebied dan common, shell of auth (nl) in de eerste lading zit;
// - een module van media, de speler of muziek (fase 5) in de eerste lading zit, behalve de
//   kleine ingang src/media/index.ts (Keuze 33).
//
// Fase 5 (M0): drie regels erbij (Keuze 33). Elk telt wat er bij het openen bovenop de eerste
// lading binnenkomt: de chunks met hun statische imports, en het Nederlandse woordenboek.
// - mediaRoute: elke mediapagina apart (/media, bibliotheek, item, serie en /kijken);
// - player: alles met een module uit src/player/ samen (de speler, ook in de viewer);
// - music: alles met een module uit src/music/ samen (pagina's, gapless en de balk).
//
// Fase 6 (Z0): regels voor de nieuwe chunks (Keuze 45 en 48), op dezelfde manier geteld:
// - search: de pagina /zoeken (src/search/SearchPage.tsx, van Z4; de suggesties zijn een eigen
//   lazy chunk, geteld als elk ander lazy chunk);
// - mapRoute: /fotos/kaart (≤ 30 kB); mapData: de wereld van de kaart (dist/kaart/*.json, van Z5;
//   ≤ 60 kB; zolang Z5 hem niet maakt, staat er "nog niet gebouwd");
// - dupes: /dubbel; people: /fotos/personen en /fotos/personen/:id, elk apart;
// - van fase 6 mag in de eerste lading alleen het zoekveld in de balk (src/search/AppBarSearch.tsx
//   en zijn helpers); de plekken Plek, Personen en de waarschuwing bij delen zitten nooit in de
//   eerste lading of in de route Bestanden.
//
// Fase 6 (Z0b, Keuze 55, 66, 80 en 81): regels voor de chunks van gezichten (X2) en zoeken op
// beeld (X3), op dezelfde manier geteld, elk alles met een module uit zijn plek samen (ZOEK_GROUPS):
// - faces: src/photos/faces/ met het gebied photos_faces (≤ 12 kB);
// - beeld: het raster, src/search/beeld/ met het gebied beeld (≤ 15 kB);
// - likeRow: "Meer zoals deze" in het infopaneel, src/viewer/LikeRow.tsx met het gebied beeld
//   (≤ 3 kB);
// - zolang een pakket zijn chunk niet bouwt, staat er "nog niet gebouwd";
// - src/photos/faces/ hoort bij de modules van fase 6 (nooit in de eerste lading of in
//   Bestanden), en LikeRow is een lazy plek zoals Plek en Personen.
//
// Fase 6 (I2): de pagina /over (src/about/AboutPage.tsx met het gebied about, ≤ 8 kB), een rij
// in ZOEK_PAGES; src/about/ hoort bij de modules die nooit in de eerste lading of in Bestanden
// zitten. De regel in de routetabel zelf zit wel in de eerste lading (een paar tientallen bytes).
//
// Sport: /sport/:id? is één lazy chunk (src/sport/), geteld als elk ander lazy chunk.
//
// Gebruik: node scripts/budget.mjs [--json]

import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const WEB = fileURLToPath(new URL("..", import.meta.url));
const DIST = join(WEB, "dist");
const GRAPH = join(WEB, "node_modules/.tmp/platform-chunks.json");
const KB = 1000;

/** De grenzen in bytes gzip (§4.1). */
export const LIMITS = {
  // 101 KB: live tv (IPTV) voegt een route en een gebied toe aan de eerste lading (zat op de grens;
  // Sport, PR #13, verhoogde hem om dezelfde reden naar 101 KB)
  // 102 KB: de backlog van 30-11 (belletje, passkey-knop, knop Recent, Nieuw → Notitie) liet de
  // eerste lading op 101,00 KB staan; alles daarvan laadt al lazy, wat overblijft zijn de routes,
  // lader-items en een paar teksten in de schil
  // 102,1 KB: het pluginsysteem (docs/plugins.md). Zijn ingang (src/plugins/index.ts, ±0,3 KB) is
  // een eigen chunk die de route Bestanden, Tools en /beheer delen; in de eerste lading staat
  // alleen zijn naam in de preload-lijst van de lazy routes (±40 B). Zijn code zit er niet in.
  // 102,2 KB: NAS-toegang (Beheer → Plugins) voegt een lazy chunk toe; in de eerste lading
  // verandert alleen de preload-lijst (de grens werd met 2 bytes overschreden)
  // 102,5 KB: Inzichten (docs/inzichten.md) zet een menu-item in de balk, alleen als de plugin aan
  // staat. Daarvoor zit de kleine ingang src/plugins/index.ts (±0,3 KB, usePlugins) nu in de
  // eerste lading in plaats van in de route Bestanden (die werd 0,3 KB kleiner); de pagina zelf
  // (src/insights/) is een eigen chunk en nooit in de eerste lading
  // 102,6 KB: de downloadbalk van Torrents rechtsonder (media/TorrentBar.tsx) is een eigen chunk;
  // in de eerste lading zit alleen de lazy() met zijn plek in de schil (±0,1 KB)
  // 102,7 KB: het hamburgermenu op een telefoon (knop, icoon en de groepen in het menu, UX 1-12)
  // 102,9 KB: het zoekveld zoekt in een map van Bestanden alleen daaronder (Ctrl+F, 1-12)
  // 103,2 KB: sneltoetsen overal (Alt+Shift+letter naar elk onderdeel, UX 1-12)
  // 103,5 KB: de rondleiding (accountmenu en de schakel; de kaarten zijn een eigen chunk, UX 1-12)
  // 104,0 KB: eigen logo en achtergrond (huisstijl in /beheer; bovenbalk en inlogscherm, 1-12)
  // 104,5 KB: de achtergrond op elke pagina en de accentkleur (huisstijl, 1-12)
  // 104,7 KB: de tab "Mail & meldingen" in het hoofdmenu (mail en ntfy-client, 7-12)
  // 104,9 KB: de tab Games in het hoofdmenu (plugin games, 7-12)
  // 105,0 KB: de tab Camera's in het hoofdmenu (plugin camera, 7-12)
  // 105,2 KB: de knop "Hoe werkt dit?" in elke paginakop (plugin uitleg, 7-12)
  // 105,4 KB: de tab Dashboard in het hoofdmenu (plugin dashboard, 7-12)
  // 105,6 KB: de tab Gaming in het hoofdmenu (plugin gaming, 7-12)
  // 106,2 KB: het hoofdmenu per categorie (ui/NavGroup.tsx, uitklapgroepen, 7-12)
  // 106,4 KB: de tab Websites in het hoofdmenu (plugin websites, 7-12)
  // 106,7 KB: Overdracht (plugin overdracht, 7-12): menu-item, twee routes (/overdracht en de
  // publieke /o/<token>) en de tekst van een melding; de pagina's zelf laden lazy
  // 106,9 KB: de AI-assistent (plugin assistent, 7-12): alleen de lazy() en zijn plek in de schil
  // (±0,15 KB); knop, paneel en woordenboek zijn een eigen chunk die alleen laadt als hij aan staat
  // 107,8 KB: Thuis en Netwerk testen (plugins thuis-* en netwerk-*, 7-12): twee menugroepen met
  // elf items, twaalf routes en de tekst van een herinnering; de pagina's zelf laden lazy
  // 107,9 KB: de route Externe opslag (plugin extern, 7-12); de pagina laadt lazy
  // 108,3 KB: Gesprekken (plugin gesprekken, 7-12): menu-item, route, de lazy() van het belscherm,
  // de tekst van een melding en de token-brug van de Android-app in api.ts (±0,2 KB); pagina,
  // belscherm en WebRTC zijn eigen chunks
  // 108,5 KB: Budget (plugin budget, 7-12): route en menu-item; de pagina laadt lazy
  // 108,7 KB: QR-codes (plugin qr-codes, 7-12): menu-item en route; de pagina is een eigen chunk
  // 108,9 KB: Boodschappen (plugin boodschappen, 7-12): menu-item en route
  // 109,1 KB: Webscraper (plugin webscraper, 7-12): route en menu-item; de pagina laadt lazy
  // 109,3 KB: Ondertekenen (plugin ondertekenen, 7-12): route en menu-item; de pagina, het
  // tekenvlak en de Web eID-koppeling zijn een eigen chunk
  // 109,5 KB: Taken (plugin taken, 7-12): route en menu-item; de pagina laadt lazy
  // 109,7 KB: OPNsense (plugin opnsense, 7-12): route en menu-item (alleen beheerders); de pagina
  // laadt lazy
  // 109,9 KB: Boeken (plugin boeken, 7-12): route, menu-item en de soort Boeken in Media (gemeten
  // 109,8); de pagina laadt lazy
  // 110 KB: Toestel zoeken (plugin toestel-zoeken, 7-12): route en menu-item (gemeten 109,93); de
  // pagina laadt lazy
  // 110,2 KB: Browser (plugin chromium, 7-12): route en menu-item, alleen beheerders (gemeten
  // 110,08); de pagina laadt lazy
  // 110,4 KB: Workouts (plugin workouts, 8-12, vervangt wger): route en het menu-item van Sport
  // (gemeten 110,3); de pagina laadt lazy
  // 110,6 KB: testronde 8/12, bug 1 (sessie weg bij navigeren): verversen over tabbladen heen
  // één tegelijk, een fout van de server is geen uitloggen (gemeten 110,41)
  // 113,5 KB: de tabbladbalk (testronde 8/12): de apps per categorie voor het mega-menu
  // (nav/apps.ts), favorieten, de balk passend maken (nav/fit.ts), de onderbalk op een telefoon
  // en typen opvangen tot de launcher er staat (gemeten 113,3); de launcher zelf laadt lazy
  // 114,5 KB: Jonas 8-12, Werkplaats werd Studio en Tools: de vijftien editors staan per soort in
  // het menu Studio (apps en namen), Games kreeg de tabbladen Bibliotheek en Streamen (gemeten
  // 114,2); Inzichten in Beheer laadt lazy
  // 115 KB: Home Assistant en Eigen homepage (plugins home-assistant en homepage, bugfixronde
  // 8/12 punt 18): twee routes, twee menu-items en een icoon; samen met het Meldingscentrum
  // gemeten 114,76 (wat ruimte voor het schommelen van de hashes); de pagina laadt lazy
  // 115,5 KB: Jonas 8-12: Camera's een eigen tabblad, Video weer Films en Series (drie routes en
  // twee menu-items), Tools één link met tabbladen (de rij staat op elke tool-pagina en laadt met
  // die pagina; in de eerste lading de hub in de balk en het kleine gebied toolstabs in de routes),
  // gemeten 115,2; de pagina's laden lazy
  // 115,6 KB: Weer (plugin weer, 8-12): route, menu-item, Ctrl+K-regel en de tekst van een
  // melding (gemeten 115,3); de pagina, de radar en de Start-tegel zijn eigen chunks
  // 115,8 KB: de AI-assistent kijkt mee met wat een pagina van de server laadt (Jonas 8-12,
  // "pagina meesturen via de API"): watchJson in api.ts en het uitzetten ervan in de schil
  // (gemeten 115,59); de rest zit in het chunk van de assistent
  // 116,0 KB: Navigatie (plugin navigatie, 8-12): route, menu-item en Ctrl+K-regel (gemeten
  // 115,83); de pagina, het beheerblok en MapLibre zijn eigen chunks
  // 116,3 KB: meertalig (13/12): de standaardtaal van de installatie moet vóór het inloggen
  // gelden (applyInstallLocale in i18n/locale.ts, bij GET /api/v1/branding); gemeten 116,0 KB
  // 116,5 KB: Downloader (plugin downloader, 13-12): route, menu-item en Ctrl+K-regel; de pagina
  // laadt lazy
  // Printers (plugin printserver, 13-12): route, menu-item, icoon en de actie Afdrukken in het
  // register van Bestanden (+0,18 KB; samen met Downloader gemeten 116,3 KB); de pagina, het
  // formulier en de dialoog Afdrukken zijn eigen chunks
  // 116,7 KB: Voeding (plugin voeding, 13-12): de route en het derde tabblad van Sport (gemeten
  // net boven 116,5 KB); de pagina zelf is een eigen chunk
  // 116,9 KB: de basis stond al op 116,8 KB (13-12, na Jarvis en Voeding); Boeken deel 2 (13-12)
  // zet alleen de zin van de melding "nieuw boek" in het belletje (+0,04 KB); de lezer, Mijn
  // boeken en luisteren laden lazy. 117,0 KB: webcheck 14/12, een nieuwe versie bij het openen
  // meteen nemen (pwa/register.ts, +0,08 KB; de rest staat in het lazy chunk autoUpdate)
  // 117,2 KB: 16-12 gemeten 117,1 KB op main (CI van fb133f9); de tweetalige teksten van 0.9.1
  // zitten in lazy chunks (beheer, tools, diagram, taken, de foutcatalogi), dus dit is het
  // schommelen van de hashes en de basis van 14/12, niet een nieuwe functie in de schil
  initialJs: 117.2 * KB,
  // 47 KB: Favorieten (BACKLOG punt 25) zet een actie en de lijst met sterren in Bestanden (de
  // route zat op 45,4 KB); lazy maken kost meer (een gedeelde chunk voor het register)
  // 48 KB: AI-vergroten (foto's en video's) zet een actie en zijn teksten in Bestanden; de dialoog
  // zelf laadt lazy
  // 49 KB: "Uitpakken naar…" en "Inpakken als…" (7z, rar, tar) in het menu van Bestanden; de
  // kiezer en de dialoog laden pas bij het kiezen (browser/archive.tsx)
  // 49,1 KB: de andere editors als plugins (docs/plugins.md). Eén rechtsklik "Bewerken in …" met
  // de bestandstypes per editor (src/tools/editors.ts, ±0,4 KB) vervangt die van video en tekenen;
  // de editors zelf en hun brug laden pas bij het openen
  // 49,4 KB: slepen van je pc op een map en tussen twee vensters van het platform (UX 1-12)
  // 49,9 KB: het voorbeeldpaneel (knop, toets P en zijn teksten; het paneel zelf is een eigen chunk)
  // 50,1 KB: het welkom in een lege hoofdmap (rondleiding en voorbeeldmappen, UX 1-12)
  // 50,5 KB: de virusscan (actie, teksten; de dialoog en het paneel laden apart)
  // 51,5 KB: bugs 6/12: naam vragen bij Nieuw (11), Shift en misklik in de selectie (12), een PDF
  // meteen in een editor plus de actie Voorbeeld (13)
  // 52,1 KB: de tabbladen Mijn bestanden / Gedeeld met mij / Gedeeld door mij (7-12)
  // 52,2 KB: geen nieuwe code; de route stond op 52,09 KB en de namen van andere chunks in de
  // imports (andere hashes na de AI-assistent, 7-12) schommelen een paar bytes
  // 52,3 KB: geen nieuwe code in Bestanden; de route stond op 52,19 KB en de hashes van andere
  // chunks in de imports (zoeken "Ga naar" als eigen chunk, 7-12) schommelen een paar bytes
  // 52,3 KB: ook de actie "Ondertekenen…" op een PDF (plugin ondertekenen, 7-12) past erin: alleen
  // de regel in het menu; de pagina laadt pas bij het kiezen
  // 52,5 KB: bugfixronde 1 van 8/12 (punt 4): je bibliotheken met grootte en kopieën bovenaan
  // Mijn bestanden; alleen de lazy import en de plek, het paneel is een eigen chunk (blobinfo)
  // 54 KB: Jonas 8-12, elke bibliotheek een eigen sectie met de gewone lijst (gemeten 53,4 KB): de
  // lijst van een bibliotheek als sectie en welke bibliotheken je hebt (blobinfo/sections.ts); de
  // kopregels, in- en uitklappen en herschikken zijn een eigen chunk (LibrarySections)
  filesRoute: 54 * KB,
  lazyChunk: 50 * KB,
  heavyChunk: 60 * KB,
  initialCss: 12 * KB,
  // 8,5 KB: bugfixronde 1 van 8/12: sw.js draagt de namen van alle assets (629, elk met een hash)
  // en die lijst groeit met elke lazy chunk; de code van de service worker zelf veranderde niet
  // 8,7 KB: de basis zat op 13-12 al net boven 8,5 KB; Boeken deel 2 voegt chunks toe (de lezer,
  // de voortgang van luisterboeken, de speler als eigen chunk); de code zelf veranderde niet
  sw: 8.7 * KB,
  // Fase 5 (Keuze 33)
  mediaRoute: 45 * KB,
  // 36 KB: bugs 6/12: beeld-in-beeld over pagina's heen (14), menu weg na stilte op de tv (16)
  // 36,5 KB: bugfixronde 1 van 8/12: Nederlandse ondertitels standaard aan per profiel
  // (media/prefs.ts, de keuze in tracks.ts en de knop in het menu)
  player: 36.5 * KB,
  // 40,5 KB: YouTube (8-12): de kanaalpagina met albums en afspeellijsten, een eigen lazy chunk
  // (YouTubeArtists) die pas laadt als je een kanaal opent
  // 42 KB: Boeken deel 2 (13-12, gemeten 41,7 KB): luisterboeken in de muziekspeler (snelheid,
  // voortgang bij pauze en elke 15 s); de voortgang zelf (media/spoken.ts) laadt pas bij het
  // eerste luisterboek. De speler is nu een eigen chunk (Boeken start hem lazy): ±0,2 KB extra
  // aan imports tussen de chunks
  music: 42 * KB,
  // Fase 6 (Keuze 48). mapRoute en mapData staan in het ontwerp; search, dupes en people zijn
  // het voorstel van Z0: zoveel als een route van Bestanden of media
  search: 45 * KB,
  mapRoute: 30 * KB,
  mapData: 60 * KB,
  dupes: 45 * KB,
  people: 45 * KB,
  // Fase 6 (Z0b): de chunks van X2 en X3 (Keuze 66 en 81)
  faces: 12 * KB,
  beeld: 15 * KB,
  likeRow: 3 * KB,
  // Fase 6 (I2): /over, vaste tekst zonder aanroepen
  about: 8 * KB,
  // MapLibre (plugin navigatie, 8-12): de kaartbibliotheek (BSD-3) in één eigen chunk
  // (src/navigatie/kaart.ts), alleen geladen op /navigatie en nooit als de plugin uit staat. Eigen
  // grens omdat een vectorkaart met WebGL niet in 50 kB past (gemeten 307,6 KB); de worker van
  // MapLibre is een los bestand (?url) en geen chunk
  mapLib: 320 * KB,
};

/** Woordenboeken die in de eerste lading mogen (statisch in i18n/index.ts). */
const INITIAL_AREAS = /^src\/i18n\/areas\/(common|shell|auth)\.nl\.ts$/;
const AREA = /^src\/i18n\/areas\/(\w+)\.(nl|en)\.ts$/;
/** Woordenboeken die bij de route Bestanden horen. */
const FILES_AREAS = /^src\/i18n\/areas\/(browser|upload|sharing)\.nl\.ts$/;
/** De pagina's van media (routes.tsx) met hun woordenboeken (fase 5). */
export const MEDIA_PAGES = {
  "src/media/LibraryHome.tsx": ["media"],
  "src/media/Library.tsx": ["media"],
  "src/media/ItemPage.tsx": ["media"],
  "src/media/ShowPage.tsx": ["media"],
  "src/player/WatchPage.tsx": ["player", "media"],
};
/** Plugins (docs/plugins.md, richtlijn 1 en 7): hun code zit nooit in de eerste lading en nooit in de
 * route Bestanden, zodat een plugin die uit staat de web-app niets kost. Alleen de kleine ingang
 * src/plugins/index.ts (pluginOn) mag erin. Elke plugin met eigen web-code zet hier zijn map bij. */
export const PLUGIN_MODULE = /^src\/(admin\/(PluginsTab|NasAccess)\.tsx|tools\/(video|vector|photo|craft)\/|insights\/|navigatie\/)/;
/** De chunk van MapLibre (plugin navigatie): eigen grens mapLib in plaats van lazyChunk. */
const MAP_LIB = /(^|\/)node_modules\/maplibre-gl\//;
/** Modules van fase 5 die nooit in de eerste lading horen (alleen media/index.ts wel). */
const MEDIA_MODULE = /^src\/(media|player|music)\//;
const MEDIA_ENTRY = "src/media/index.ts";
/** De lazy pagina's van fase 6 (routes.tsx) met hun woordenboeken en hun grens (Keuze 48). */
export const ZOEK_PAGES = {
  "src/search/SearchPage.tsx": [["browser", "sharing", "search"], "search"],
  "src/photos/map/MapPage.tsx": [["photos_map"], "mapRoute"],
  "src/dupes/DupesPage.tsx": [["dupes"], "dupes"],
  "src/photos/people/PeoplePage.tsx": [["photos_people"], "people"],
  "src/photos/people/PersonPage.tsx": [["photos_people"], "people"],
  "src/about/AboutPage.tsx": [["about"], "about"],
};
/** Modules van fase 6; in de eerste lading alleen ZOEK_INITIAL (het zoekveld, Keuze 45). Met
 * gezichten (src/photos/faces/, X2) erbij; het raster van beeld valt onder src/search/. X1 zette
 * src/ocr/ erbij (de rij Tekst in beeld en de woorden in een foto): ook nooit in de eerste lading
 * of in de route Bestanden. I2 zette src/about/ erbij (de pagina /over). */
export const ZOEK_MODULE = /^src\/(search|dupes|ocr|about|photos\/(map|people|faces))\//;
export const ZOEK_INITIAL = new Set(["src/search/AppBarSearch.tsx", "src/search/appBar.ts", "src/search/types.ts"]);
/** De lazy plekken van fase 6: nooit in de eerste lading en nooit in de route Bestanden. LikeRow
 * kwam erbij in Z0b (X3). */
export const ZOEK_SLOTS = /^src\/(viewer\/(LocationRow|PeopleRow|LikeRow)|shares\/LocationWarning)\.tsx$/;
/** De lazy delen van X2 en X3 (Z0b): alles met een module uit hun plek samen, met hun gebied, tegen
 * hun grens in LIMITS. Zonder zo'n chunk: "nog niet gebouwd" met het pakket erbij. */
export const ZOEK_GROUPS = [
  { limit: "faces", modules: /^src\/photos\/faces\//, area: "photos_faces", pkg: "X2" },
  { limit: "beeld", modules: /^src\/search\/beeld\//, area: "beeld", pkg: "X3" },
  { limit: "likeRow", modules: /^src\/viewer\/LikeRow\.tsx$/, area: "beeld", pkg: "X3" },
];
/** De wereld van de kaart (Z5, Keuze 31): public/kaart/world-110m.<hash>.json. */
export const MAP_DATA = /^kaart\/[^/]+\.json$/;

/** De rijen van de wereld van de kaart: elk bestand onder kaart/ (gzip, via size) tegen mapData.
 * Geen wereld in de dist is een fout: dan blijft de kaart leeg (review golf 3, contract F4). */
export function mapDataRows(distFiles, size) {
  const worlds = [...distFiles].filter((f) => MAP_DATA.test(f)).sort();
  if (worlds.length === 0) {
    const detail = "geen dist/kaart/world-110m.<hash>.json; tools/kaart/maak_wereld.py";
    return [{ name: "mapData ontbreekt (Z5)", size: 0, limit: LIMITS.mapData, ok: false, detail }];
  }
  return worlds.map((f) => {
    const n = size(f);
    return { name: `mapData ${f}`, size: n, limit: LIMITS.mapData, ok: n <= LIMITS.mapData, detail: "" };
  });
}

/** Een highlighter of worker mag groter zijn. */
const HEAVY = /(\.worker\.ts|highlight)/i;

function fail(message) {
  console.error(`budget: ${message}`);
  process.exit(1);
}

function files(dir) {
  const out = [];
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) out.push(...files(full));
    else out.push(relative(DIST, full).split("\\").join("/"));
  }
  return out;
}

const gzCache = new Map();
function gz(file) {
  let size = gzCache.get(file);
  if (size === undefined) {
    size = gzipSync(readFileSync(join(DIST, file)), { level: 9 }).length;
    gzCache.set(file, size);
  }
  return size;
}

function kb(n) {
  return `${(n / KB).toFixed(1)} KB`;
}

/** De statische imports van index.html: module-scripts, modulepreloads en stylesheets. */
export function htmlRoots(html) {
  const js = [];
  const css = [];
  for (const tag of html.match(/<(script|link)\b[^>]*>/gi) ?? []) {
    const src = /\b(?:src|href)="\/?([^"]+)"/i.exec(tag)?.[1];
    if (!src || !src.startsWith("assets/")) continue;
    if (/^<script/i.test(tag) && /type="module"/i.test(tag)) js.push(src);
    else if (/rel="modulepreload"/i.test(tag)) js.push(src);
    else if (/rel="stylesheet"/i.test(tag)) css.push(src);
  }
  return { js, css };
}

/** Alle chunks die vanaf roots statisch geladen worden. */
export function closure(chunks, roots) {
  const seen = new Set();
  const stack = [...roots];
  while (stack.length) {
    const file = stack.pop();
    if (seen.has(file) || !chunks[file]) continue;
    seen.add(file);
    stack.push(...chunks[file].imports);
  }
  return seen;
}

/** Een top-level import of export, of een dynamische import(): in sw.js verboden. */
export function hasModuleSyntax(code) {
  return /(^|[;{}\n])\s*(import\b\s*[\w{*"']|export\b\s*[\w{*])/.test(code) || /\bimport\s*\(/.test(code);
}

function main() {
  const asJson = process.argv.includes("--json");
  if (!existsSync(join(DIST, "index.html"))) fail("geen dist/index.html; eerst `npm run build`");
  if (!existsSync(GRAPH)) fail(`geen ${relative(WEB, GRAPH)}; eerst \`npm run build\``);
  const { chunks } = JSON.parse(readFileSync(GRAPH, "utf8"));
  const distFiles = new Set(files(DIST));
  // De graaf moet bij deze dist horen
  const jsInDist = [...distFiles].filter((f) => /^assets\/.+\.js$/.test(f));
  const stale = Object.keys(chunks).filter((f) => !distFiles.has(f));
  const unknown = jsInDist.filter((f) => !chunks[f]);
  if (stale.length || unknown.length) {
    fail(`de chunkgraaf hoort niet bij deze dist (${[...stale, ...unknown].slice(0, 3).join(", ")}); opnieuw bouwen`);
  }

  const html = readFileSync(join(DIST, "index.html"), "utf8");
  const roots = htmlRoots(html);
  const initial = closure(chunks, roots.js);
  const initialCss = new Set(roots.css);
  for (const f of initial) for (const c of chunks[f].css) initialCss.add(c);

  const problems = [];
  const rows = [];
  const check = (name, size, limit, detail = "") => {
    const ok = size <= limit;
    rows.push({ name, size, limit, ok, detail });
    if (!ok) problems.push(`${name}: ${kb(size)} > ${kb(limit)}${detail ? ` (${detail})` : ""}`);
  };

  // 1. De eerste lading
  const initialJs = [...initial].reduce((sum, f) => sum + gz(f), 0);
  check("eerste lading JS", initialJs, LIMITS.initialJs, [...initial].sort().join(", "));
  const cssSize = [...initialCss].reduce((sum, f) => sum + gz(f), 0);
  check("eerste lading CSS", cssSize, LIMITS.initialCss, [...initialCss].sort().join(", "));

  // Geen woordenboek van een ander gebied in de eerste lading
  for (const f of initial) {
    for (const m of chunks[f].modules) {
      if (AREA.test(m) && !INITIAL_AREAS.test(m)) problems.push(`woordenboek ${m} zit in de eerste lading (${f})`);
    }
  }

  // 2. De route Bestanden: zijn chunk, wat hij daarnaast statisch laadt, en zijn woordenboeken
  const facade = (re) => Object.keys(chunks).filter((f) => chunks[f].facade && re.test(chunks[f].facade));
  const filesRoots = facade(/^src\/Files\.tsx$/);
  const filesGroup = new Set();
  if (filesRoots.length) {
    for (const f of closure(chunks, filesRoots)) if (!initial.has(f)) filesGroup.add(f);
    for (const f of facade(FILES_AREAS)) if (!initial.has(f)) filesGroup.add(f);
    const size = [...filesGroup].reduce((sum, f) => sum + gz(f), 0);
    check("route Bestanden", size, LIMITS.filesRoute, [...filesGroup].sort().join(", "));
  } else {
    problems.push("geen chunk voor src/Files.tsx gevonden");
  }

  // Plugins: niets in de eerste lading of in de route Bestanden
  for (const f of new Set([...initial, ...filesGroup])) {
    for (const m of chunks[f].modules) {
      if (PLUGIN_MODULE.test(m)) problems.push(`plugin-module ${m} zit in de eerste lading of in Bestanden (${f})`);
    }
  }

  // 3. Fase 5: elke mediapagina, de speler en muziek (Keuze 33)
  for (const f of initial) {
    for (const m of chunks[f].modules) {
      if (MEDIA_MODULE.test(m) && m !== MEDIA_ENTRY) problems.push(`${m} zit in de eerste lading (${f})`);
    }
  }
  const dict = (area) => facade(new RegExp(`^src/i18n/areas/${area}\\.nl\\.ts$`));
  /** De chunks bovenop de eerste lading: de closure van roots en de woordenboeken. */
  const extra = (roots, areas) => {
    const out = new Set();
    for (const f of closure(chunks, roots)) if (!initial.has(f)) out.add(f);
    for (const area of areas) for (const f of dict(area)) if (!initial.has(f)) out.add(f);
    return out;
  };
  const sum = (set) => [...set].reduce((total, f) => total + gz(f), 0);
  for (const [page, areas] of Object.entries(MEDIA_PAGES)) {
    const roots = facade(new RegExp(`^${page.replace(/[.]/g, "\\.")}$`));
    if (!roots.length) {
      problems.push(`geen chunk voor ${page} gevonden`);
      continue;
    }
    const group = extra(roots, areas);
    check(`mediapagina ${page.replace(/^src\//, "")}`, sum(group), LIMITS.mediaRoute, [...group].sort().join(", "));
  }
  const containing = (re) => Object.keys(chunks).filter((f) => chunks[f].modules.some((m) => re.test(m)));
  for (const [name, re, area, limit] of [
    ["speler (src/player)", /^src\/player\//, "player", LIMITS.player],
    ["muziek (src/music)", /^src\/music\//, "music", LIMITS.music],
  ]) {
    const roots = containing(re);
    if (!roots.length) {
      problems.push(`geen chunk met ${name} gevonden`);
      continue;
    }
    const group = extra(roots, [area]);
    check(name, sum(group), limit, [...group].sort().join(", "));
  }

  // 4. Fase 6: wat in de eerste lading en in Bestanden mag, de pagina's en de wereld (Keuze 48)
  for (const f of initial) {
    for (const m of chunks[f].modules) {
      if (ZOEK_MODULE.test(m) && !ZOEK_INITIAL.has(m)) problems.push(`${m} zit in de eerste lading (${f})`);
      if (ZOEK_SLOTS.test(m)) problems.push(`${m} zit in de eerste lading (${f})`);
    }
  }
  for (const f of filesGroup) {
    for (const m of chunks[f].modules) {
      if (ZOEK_SLOTS.test(m) || ZOEK_MODULE.test(m)) problems.push(`${m} zit in de route Bestanden (${f})`);
    }
  }
  for (const [page, [areas, limit]] of Object.entries(ZOEK_PAGES)) {
    const roots = facade(new RegExp(`^${page.replace(/[.]/g, "\\.")}$`));
    if (!roots.length) {
      problems.push(`geen chunk voor ${page} gevonden`);
      continue;
    }
    const group = extra(roots, areas);
    check(`${limit} ${page.replace(/^src\//, "")}`, sum(group), LIMITS[limit], [...group].sort().join(", "));
  }
  for (const { limit, modules, area, pkg } of ZOEK_GROUPS) {
    const roots = containing(modules);
    if (!roots.length) {
      rows.push({ name: `${limit} (nog niet gebouwd, ${pkg})`, size: 0, limit: LIMITS[limit], ok: true, detail: "" });
      continue;
    }
    const group = extra(roots, [area]);
    check(`${limit} (${pkg})`, sum(group), LIMITS[limit], [...group].sort().join(", "));
  }
  for (const r of mapDataRows(distFiles, gz)) {
    rows.push(r);
    if (!r.ok) problems.push(r.size ? `${r.name}: ${kb(r.size)} > ${kb(r.limit)}` : `${r.name} (${r.detail})`);
  }

  // 5. Elk ander lazy chunk apart
  let lazyCount = 0;
  let largest = { file: null, size: 0 };
  for (const f of Object.keys(chunks).sort()) {
    if (initial.has(f) || filesGroup.has(f)) continue;
    const heavy = HEAVY.test(chunks[f].facade ?? "") || chunks[f].modules.some((m) => HEAVY.test(m));
    const size = gz(f);
    lazyCount++;
    if (chunks[f].modules.some((m) => MAP_LIB.test(m))) {
      check(`mapLib ${f}`, size, LIMITS.mapLib, chunks[f].facade ?? "");
      continue;
    }
    if (size > largest.size) largest = { file: f, size };
    if (heavy) check(`highlighter/worker ${f}`, size, LIMITS.heavyChunk);
    else if (size > LIMITS.lazyChunk) check(`lazy chunk ${f}`, size, LIMITS.lazyChunk, chunks[f].facade ?? "");
  }
  rows.push({
    name: `grootste lazy chunk (van ${lazyCount})`,
    size: largest.size,
    limit: LIMITS.lazyChunk,
    ok: largest.size <= LIMITS.lazyChunk,
    detail: largest.file ?? "",
  });

  // 6. De service worker
  if (!distFiles.has("sw.js")) {
    problems.push("dist/sw.js ontbreekt");
  } else {
    const code = readFileSync(join(DIST, "sw.js"), "utf8");
    if (hasModuleSyntax(code)) problems.push("dist/sw.js bevat een import of export");
    check("sw.js", gz("sw.js"), LIMITS.sw);
  }

  if (asJson) {
    console.log(JSON.stringify({ ok: problems.length === 0, rows, problems }, null, 2));
  } else {
    for (const r of rows) {
      const mark = r.ok ? "ok  " : "FOUT";
      console.log(`${mark} ${r.name.padEnd(42)} ${kb(r.size).padStart(9)} / ${kb(r.limit)}`);
    }
    for (const p of problems) console.error(`FOUT ${p}`);
    console.log(problems.length ? `budget: ${problems.length} probleem/problemen` : "budget: binnen het budget");
  }
  process.exit(problems.length ? 1 : 0);
}

// Alleen als script (de functies hierboven zijn ook te importeren)
if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) main();
