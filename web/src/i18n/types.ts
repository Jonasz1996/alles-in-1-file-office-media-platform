// Typen voor de vertalingen. MessageKey komt uit de Nederlandse woordenboeken (de bron), en
// uitsluitend via `import type`: dit bestand laadt geen enkel woordenboek in de bundel.

import type about from "./areas/about.nl";
import type account from "./areas/account.nl";
import type admin from "./areas/admin.nl";
import type agenda from "./areas/agenda.nl";
import type auth from "./areas/auth.nl";
import type beeld from "./areas/beeld.nl";
import type browser from "./areas/browser.nl";
import type common from "./areas/common.nl";
import type dupes from "./areas/dupes.nl";
import type live from "./areas/live.nl";
import type media from "./areas/media.nl";
import type music from "./areas/music.nl";
import type onboarding from "./areas/onboarding.nl";
import type mail from "./areas/mail.nl";
import type notify from "./areas/notify.nl";
import type ntfy from "./areas/ntfy.nl";
import type ntfyc from "./areas/ntfyc.nl";
import type meldingen from "./areas/meldingen.nl";
import type berichten from "./areas/berichten.nl";
import type games from "./areas/games.nl";
import type camera from "./areas/camera.nl";
import type websites from "./areas/websites.nl";
import type assistent from "./areas/assistent.nl";
import type jarvis from "./areas/jarvis.nl";
import type nasshare from "./areas/nasshare.nl";
import type blobinfo from "./areas/blobinfo.nl";
import type uitleg from "./areas/uitleg.nl";
import type filminfo from "./areas/filminfo.nl";
import type dashboard from "./areas/dashboard.nl";
import type gaming from "./areas/gaming.nl";
import type inbedden from "./areas/inbedden.nl";
import type rustdesk from "./areas/rustdesk.nl";
import type muziekmappen from "./areas/muziekmappen.nl";
import type vaultx from "./areas/vaultx.nl";
import type overdracht from "./areas/overdracht.nl";
import type downloader from "./areas/downloader.nl";
import type qr from "./areas/qr.nl";
import type ondertekenen from "./areas/ondertekenen.nl";
import type opnsense from "./areas/opnsense.nl";
import type toestel from "./areas/toestel.nl";
import type chromium from "./areas/chromium.nl";
import type boodschappen from "./areas/boodschappen.nl";
import type workouts from "./areas/workouts.nl";
import type voeding from "./areas/voeding.nl";
import type diagram from "./areas/diagram.nl";
import type gesprekken from "./areas/gesprekken.nl";
import type extern from "./areas/extern.nl";
import type sync from "./areas/sync.nl";
import type thuis from "./areas/thuis.nl";
import type netwerk from "./areas/netwerk.nl";
import type weer from "./areas/weer.nl";
import type updates from "./areas/updates.nl";
import type navigatie from "./areas/navigatie.nl";
import type budget from "./areas/budget.nl";
import type webscraper from "./areas/webscraper.nl";
import type taken from "./areas/taken.nl";
import type boeken from "./areas/boeken.nl";
import type passkeys from "./areas/passkeys.nl";
import type comments from "./areas/comments.nl";
import type recent from "./areas/recent.nl";
import type ocr from "./areas/ocr.nl";
import type office from "./areas/office.nl";
import type photos from "./areas/photos.nl";
import type photosFaces from "./areas/photos_faces.nl";
import type photosMap from "./areas/photos_map.nl";
import type photosPeople from "./areas/photos_people.nl";
import type player from "./areas/player.nl";
import type publicArea from "./areas/public.nl";
import type reset from "./areas/reset.nl";
import type pwa from "./areas/pwa.nl";
import type search from "./areas/search.nl";
import type sharing from "./areas/sharing.nl";
import type shell from "./areas/shell.nl";
import type sport from "./areas/sport.nl";
import type insights from "./areas/insights.nl";
import type tools from "./areas/tools.nl";
import type toolstabs from "./areas/toolstabs.nl";
import type printers from "./areas/printers.nl";
import type trash from "./areas/trash.nl";
import type upload from "./areas/upload.nl";
import type versions from "./areas/versions.nl";
import type viewer from "./areas/viewer.nl";

export type Locale = "nl" | "en";

export type Area =
  | "common"
  | "shell"
  | "auth"
  | "pwa"
  | "browser"
  | "upload"
  | "viewer"
  | "public"
  | "photos"
  | "admin"
  | "account"
  | "sharing"
  | "trash"
  | "versions"
  | "office"
  // Fase 5 (M0): de gebieden van M2, M6 en M9
  | "media"
  | "player"
  | "music"
  // Fase 6 (Z0): de gebieden van Z4, Z5 en Z6 (Keuze 48)
  | "search"
  | "photos_map"
  | "dupes"
  | "photos_people"
  // Fase 6 (Z0b): de gebieden van X2 en X3 (Keuze 55)
  | "photos_faces"
  | "beeld"
  // Fase 6 (X1): tekst in beeld (OCR)
  | "ocr"
  // Fase 6 (I2): de pagina /over (bronnen en licenties)
  | "about"
  // "Kan niet inloggen?" (app.cli reset-account)
  | "reset"
  // Live tv (IPTV): de pagina /live
  | "live"
  // Sport: de Strava-vervanger (sport/)
  | "sport"
  // Inzichten: dashboards en monitoring (insights/, plugin inzichten)
  | "insights"
  // Agenda en contacten (agenda/, CalDAV en CardDAV)
  | "agenda"
  // Meldingen: het belletje bovenaan (notify/)
  // Mail (mail/, plugin mail)
  | "mail"
  | "notify"
  // Meldingen op je telefoon (ntfy/, plugin ntfy)
  | "ntfy"
  // ntfy-client: de web-app als ntfy-app (ntfyclient/, plugin ntfy-client)
  | "ntfyc"
  // Meldingscentrum (meldingen/, plugin meldingen)
  | "meldingen"
  // De tabbladen van "Mail & meldingen" (messages/)
  | "berichten"
  // Games (plugin games): de pagina /games
  | "games"
  // Camera's (plugin camera): de pagina /camera
  | "camera"
  // Websites volgen (plugin websites): de pagina /websites
  | "websites"
  // AI-assistent (plugin assistent): de knop en het chatpaneel
  | "assistent"
  // Jarvis (plugin jarvis): de assistent met spraak
  | "jarvis"
  // Delen via NAS (plugin nas-shares)
  | "nasshare"
  // Opslag per bestand (plugin blobinfo)
  | "blobinfo"
  | "uitleg"
  | "filminfo"
  | "dashboard"
  | "gaming"
  // Ingebed: Home Assistant en je eigen homepage (plugins home-assistant en homepage)
  | "inbedden"
  | "rustdesk"
  | "muziekmappen"
  | "vaultx"
  | "overdracht"
  // Downloader (plugin downloader): de pagina /downloader
  | "downloader"
  | "qr"
  // Ondertekenen (plugin ondertekenen)
  | "ondertekenen"
  // OPNsense (plugin opnsense)
  | "opnsense"
  // Toestel zoeken (plugin toestel-zoeken)
  | "toestel"
  // Browser (plugin chromium)
  | "chromium"
  | "boodschappen"
  // Workouts (plugin workouts, vervangt wger)
  | "workouts"
  // Voeding (plugin voeding, het voedingsdeel van wger)
  | "voeding"
  | "diagram"
  | "gesprekken"
  // Externe opslag (plugin extern)
  | "extern"
  // Synchroniseren (plugin sync): het platform als Syncthing-apparaat
  | "sync"
  // Thuis (plugins thuis-*) en Netwerk testen (plugins netwerk-*)
  | "thuis"
  | "netwerk"
  // Weer (plugin weer): de pagina /weer en de tegel op Start
  | "weer"
  // Over & updates (plugin updates): Beheer → Over & updates
  | "updates"
  // Navigatie (plugin navigatie): de pagina /navigatie
  | "navigatie"
  // Budget (plugin budget): de pagina /budget
  | "budget"
  // Webscraper (plugin webscraper): de pagina /webscraper
  | "webscraper"
  // Taken (plugin taken, vervangt Microsoft To Do): de pagina /taken
  | "taken"
  // Boeken (plugin boeken, vervangt Readarr): de pagina /boeken
  | "boeken"
  // De rondleiding voor nieuwe gebruikers (onboarding/)
  | "onboarding"
  // Passkeys: inloggen zonder wachtwoord (passkeys/)
  | "passkeys"
  // Recent: je laatst gewijzigde bestanden (recent/)
  | "recent"
  // Opmerkingen bij mappen en bestanden (comments/)
  | "comments"
  // Tools: hulpjes in de browser en snelkoppelingen (tools/)
  | "tools"
  // De tabbladen van Tools op elke tool-pagina (tools/ToolsTabs.tsx; klein, zonder het hele tools)
  | "toolstabs"
  // Printers (plugin printserver, printers/): /printers en Afdrukken in Bestanden
  | "printers";

/** Meervoudsvormen (Intl.PluralRules); "other" is altijd nodig. Een object met de sleutel
 * "other" is daarom altijd een meervoud, nooit een groep sleutels. */
export interface PluralForms {
  readonly zero?: string;
  readonly one?: string;
  readonly two?: string;
  readonly few?: string;
  readonly many?: string;
  readonly other: string;
}

/** Een woordenboek zoals het in het geheugen staat. */
export interface Messages {
  readonly [key: string]: string | PluralForms | Messages;
}

/** De vorm van een vertaling van woordenboek T: dezelfde sleutels, met gewone strings. Een
 * ontbrekende of extra sleutel in een .en.ts-bestand is zo een tsc-fout. */
export type Translation<T> = {
  readonly [K in keyof T]: T[K] extends string
    ? string
    : T[K] extends { readonly other: string }
      ? PluralForms
      : Translation<T[K]>;
};

/** Alle sleutels van een woordenboek als punt-paden: "selected", "nav.files". */
type Leaves<T, P extends string> = {
  [K in keyof T & string]: T[K] extends string
    ? `${P}${K}`
    : T[K] extends { readonly other: string }
      ? `${P}${K}`
      : Leaves<T[K], `${P}${K}.`>;
}[keyof T & string];

export interface Dictionaries {
  common: typeof common;
  shell: typeof shell;
  auth: typeof auth;
  pwa: typeof pwa;
  browser: typeof browser;
  upload: typeof upload;
  viewer: typeof viewer;
  public: typeof publicArea;
  photos: typeof photos;
  admin: typeof admin;
  account: typeof account;
  sharing: typeof sharing;
  trash: typeof trash;
  versions: typeof versions;
  office: typeof office;
  media: typeof media;
  player: typeof player;
  music: typeof music;
  search: typeof search;
  reset: typeof reset;
  photos_map: typeof photosMap;
  dupes: typeof dupes;
  photos_people: typeof photosPeople;
  photos_faces: typeof photosFaces;
  beeld: typeof beeld;
  ocr: typeof ocr;
  about: typeof about;
  live: typeof live;
  sport: typeof sport;
  insights: typeof insights;
  agenda: typeof agenda;
  mail: typeof mail;
  notify: typeof notify;
  ntfy: typeof ntfy;
  ntfyc: typeof ntfyc;
  meldingen: typeof meldingen;
  berichten: typeof berichten;
  games: typeof games;
  camera: typeof camera;
  websites: typeof websites;
  assistent: typeof assistent;
  jarvis: typeof jarvis;
  nasshare: typeof nasshare;
  blobinfo: typeof blobinfo;
  uitleg: typeof uitleg;
  filminfo: typeof filminfo;
  dashboard: typeof dashboard;
  gaming: typeof gaming;
  inbedden: typeof inbedden;
  rustdesk: typeof rustdesk;
  muziekmappen: typeof muziekmappen;
  vaultx: typeof vaultx;
  overdracht: typeof overdracht;
  downloader: typeof downloader;
  qr: typeof qr;
  ondertekenen: typeof ondertekenen;
  opnsense: typeof opnsense;
  toestel: typeof toestel;
  chromium: typeof chromium;
  boodschappen: typeof boodschappen;
  workouts: typeof workouts;
  voeding: typeof voeding;
  diagram: typeof diagram;
  gesprekken: typeof gesprekken;
  extern: typeof extern;
  sync: typeof sync;
  thuis: typeof thuis;
  netwerk: typeof netwerk;
  weer: typeof weer;
  updates: typeof updates;
  navigatie: typeof navigatie;
  budget: typeof budget;
  webscraper: typeof webscraper;
  taken: typeof taken;
  boeken: typeof boeken;
  onboarding: typeof onboarding;
  passkeys: typeof passkeys;
  recent: typeof recent;
  comments: typeof comments;
  tools: typeof tools;
  toolstabs: typeof toolstabs;
  printers: typeof printers;
}

/** "browser.title", "common.close", "shell.nav.files": gebied, dan het pad in het woordenboek. */
export type MessageKey = { [A in Area]: Leaves<Dictionaries[A], `${A}.`> }[Area];

/**
 * Een foutcatalogus (i18n/errors/<gebied>.ts): de Engelse tekst per foutcode van de API. De
 * catalogi schrijven dit type uit (`satisfies Record<string, { en: string }>`, zonder imports):
 * api/tests/test_error_catalog.py leest ze met een reguliere expressie.
 */
export type ErrorCatalog = Record<string, { en: string }>;
