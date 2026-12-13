// De routetabel (frozen na P0; fase 4 voegt /bewerken/:id toe, van O0; fase 5 de pagina's van
// media en muziek, van M0; fase 6 de kaart, personen en dubbele bestanden, van Z0, en /over, van
// I2). Elke pagina is lazy:
// load() wacht op het chunk én op de woordenboeken die de pagina nodig heeft, zodat t() meteen
// werkt bij de eerste render.

import type { ComponentType } from "react";
import { preloadFolder } from "./browser/preload";
import { type Area, loadAreas, type MessageKey } from "./i18n";
import { match, type NavSection, type RouteDef, type RouteProps } from "./router";
import NotFound from "./shellPages";

type PageModule = { default: ComponentType<RouteProps> };

// Eén belofte per chunk: / en /map/:id delen Bestanden, en de schil ziet dan bij de tweede
// route meteen een geladen pagina (geen "Laden…" en Bestanden blijft gewoon staan)
const loading = new Map<() => Promise<PageModule>, Promise<PageModule>>();

function loadOnce(chunk: () => Promise<PageModule>, areas: readonly Area[]): Promise<PageModule> {
  let p = loading.get(chunk);
  if (!p) {
    p = Promise.all([chunk(), loadAreas(areas)]).then(([m]) => m);
    // Mislukt (geen verbinding): de volgende keer opnieuw proberen
    p.catch(() => loading.delete(chunk));
    loading.set(chunk, p);
  }
  return p;
}

function route(
  pattern: string,
  chunk: () => Promise<PageModule>,
  areas: readonly Area[],
  title: MessageKey,
  section: NavSection | null,
  extra?: Pick<RouteDef, "roles" | "preload">,
): RouteDef {
  return {
    pattern,
    areas,
    title,
    section,
    ...extra,
    load: () => loadOnce(chunk, areas),
  };
}

const files = () => import("./Files");
const websitesPage = () => import("./websites/WebsitesPage");
const photos: readonly Area[] = ["photos", "browser", "sharing"];
const browse: readonly Area[] = ["browser", "upload", "sharing"];
const media: readonly Area[] = ["media"];
const watch: readonly Area[] = ["player", "media"];
const music: readonly Area[] = ["music"];
const people: readonly Area[] = ["photos_people"];
/** Alleen wie eigen bestanden heeft (geen gast). */
const own: Pick<RouteDef, "roles"> = { roles: ["admin", "user"] };
// Alle onderdelen van Thuis delen één pagina (en dus één chunk)
const thuisItems = () => import("./thuis/ItemsPage");

/** Alle pagina's voor wie ingelogd is, in volgorde: de eerste die past, wint. */
export const routes: readonly RouteDef[] = [
  route("/", files, browse, "browser.title", "files", { preload: () => preloadFolder(null) }),
  route("/map/:id", files, browse, "browser.title", "files", { preload: (p) => preloadFolder(p.id) }),
  // Fase 6 (Z4): de zoekpagina met chips, snippets en de stand beeld (search/SearchPage.tsx)
  route("/zoeken", () => import("./search/SearchPage"), ["browser", "sharing", "search"], "search.title", null),
  route("/gedeeld", () => import("./SharedWithMe"), ["sharing", "browser"], "sharing.sharedWithMe", "shared"),
  route("/gedeeld/door-mij", () => import("./shares/MyShares"), ["sharing", "browser"], "sharing.myShares", "shared"),
  route("/prullenbak", () => import("./Trash"), ["trash", "browser"], "trash.title", "files", {
    roles: ["admin", "user"],
  }),
  route("/fotos", () => import("./photos/PhotosPage"), photos, "photos.title", "photos", { roles: ["admin", "user"] }),
  route("/albums", () => import("./photos/AlbumsPage"), photos, "photos.albums", "photos", { roles: ["admin", "user"] }),
  route("/album/:id", () => import("./photos/AlbumPage"), photos, "photos.album", "photos"),
  // Ontdekken (idee J4): personen, plaatsen en dingen; gebruikt ook de teksten van photos_people
  route("/fotos/ontdekken", () => import("./photos/ExplorePage"), ["photos", "photos_people"], "photos.explore.title", "photos", own),
  // Fase 6 (Z0, Keuze 48): elk een eigen chunk en een eigen gebied, gevuld door Z5 en Z6. Alleen
  // eigen bestanden, dus niet voor gasten (die hebben er geen)
  route("/fotos/kaart", () => import("./photos/map/MapPage"), ["photos_map"], "photos_map.title", "photos", own),
  route("/fotos/personen", () => import("./photos/people/PeoplePage"), people, "photos_people.title", "photos", own),
  route("/fotos/personen/:id", () => import("./photos/people/PersonPage"), people, "photos_people.person", "photos", own),
  route("/dubbel", () => import("./dupes/DupesPage"), ["dupes"], "dupes.title", "files", own),
  route("/beheer/:tab?", () => import("./Beheer"), ["admin"], "admin.title", "admin", { roles: ["admin"] }),
  // Beheer → Inzichten met een dashboard (Jonas 8-12, "inzichten naar beheer")
  route("/beheer/:tab/:id", () => import("./Beheer"), ["admin"], "admin.title", "admin", { roles: ["admin"] }),
  // Account linkt naar /over (I2): daarom ook het gebied about (het woordenboek van /over; de link
  // gebruikt er twee zinnen van)
  route("/account", () => import("./Account"), ["account", "about"], "account.title", "account"),
  // Fase 6 (I2, Keuze 29 en K1-13): de bronnen en licenties. Voor iedereen die is ingelogd, ook een
  // gast, en met de analyse aan of uit; een eigen chunk zonder aanroepen (about/AboutPage.tsx)
  route("/over", () => import("./about/AboutPage"), ["about"], "about.title", null),
  // Fase 11, stap 9: de downloadpagina voor de client-apps (about/AppsPage.tsx)
  route("/apps", () => import("./about/AppsPage"), ["about"], "about.apps.title", "apps"),
  // De editor (fase 4, Keuze 32): een eigen pagina, zodat herladen en Terug werken. Zonder office
  // is hij er niet (de pagina zegt dan "niet gevonden", zoals in fase 3)
  route("/bewerken/:id", () => import("./office/EditorPage"), ["office"], "office.title", null),
  // Media en muziek (fase 5, Keuze 33): elke pagina een eigen chunk, gevuld door M2, M6 en M9.
  // Zonder media zijn ze er niet (de poort media/Gate.tsx zegt dan "niet gevonden"). Gasten mogen:
  // ze zien de bibliotheken die met hen gedeeld zijn
  route("/media", () => import("./media/LibraryHome"), media, "media.title", "media"),
  // Jonas 8-12: Video weer opgesplitst in Films en Series (dezelfde start, één soort)
  route("/media/films", () => import("./media/LibraryHome"), media, "media.kinds.movies", "media"),
  route("/media/series", () => import("./media/LibraryHome"), media, "media.kinds.shows", "media"),
  route("/media/videos", () => import("./media/LibraryHome"), media, "media.kinds.videos", "media"),
  route("/media/bibliotheek/:id", () => import("./media/Library"), media, "media.library", "media"),
  route("/media/item/:node", () => import("./media/ItemPage"), media, "media.item", "media"),
  route("/media/serie/:id", () => import("./media/ShowPage"), media, "media.show", "media"),
  // Fase 11, stap 6: een film of serie vragen (media/RequestsPage.tsx)
  route("/media/verzoeken", () => import("./media/RequestsPage"), media, "media.requests.title", "media"),
  // De pagina Torrents: zoeken via Prowlarr, downloaden via qBittorrent, verzoeken in eigen woorden
  // (media/TorrentsPage.tsx)
  route("/media/torrents", () => import("./media/TorrentsPage"), media, "media.torrents.title", "media"),
  // Fase 11, stap 9: het begin van de app voor de LG webOS-tv (tv/TvStart.tsx, tv/tv.ts)
  route("/tv", () => import("./tv/TvStart"), media, "media.title", "media"),
  // Live tv (IPTV): de kanalen, de speler en de gids (live/LivePage.tsx)
  route("/live/:id?", () => import("./live/LivePage"), ["live", "media"], "live.title", "media"),
  route("/kijken/:node", () => import("./player/WatchPage"), watch, "player.title", "media"),
  route("/muziek", () => import("./music/MusicHome"), music, "music.title", "music"),
  route("/muziek/album/:id", () => import("./music/AlbumPage"), music, "music.album", "music"),
  route("/muziek/artiest/:key", () => import("./music/ArtistPage"), music, "music.artist", "music"),
  route("/muziek/lijst/:id", () => import("./music/PlaylistPage"), music, "music.playlist", "music"),
  // Recent: je laatst gewijzigde bestanden over alle mappen heen (recent/RecentPage.tsx)
  route("/recent", () => import("./recent/RecentPage"), ["recent", "browser"], "recent.title", "files", own),
  // Favorieten: eigen mappen en bestanden met een ster (recent/FavoritesPage.tsx)
  route("/favorieten", () => import("./recent/FavoritesPage"), ["recent", "browser"], "recent.favorites.title", "files", own),
  // Vandaag: afspraken, taken, laatste bestanden en nieuwe opmerkingen (recent/TodayPage.tsx)
  route("/vandaag", () => import("./recent/TodayPage"), ["recent", "agenda", "notify", "browser"], "recent.start.title", "today", own),
  // Activiteit: wie wat deed, ook per map met ?map=<id> (recent/ActivityPage.tsx)
  route("/activiteit", () => import("./recent/ActivityPage"), ["recent"], "recent.activity.title", "files"),
  // Agenda en contacten (CalDAV/CardDAV): lezen en verbinden
  route("/agenda", () => import("./agenda/AgendaPage"), ["agenda"], "agenda.title", "agenda"),
  // Mail (plugin mail, docs/mail.md): een eigen mailclient voor je IMAP/SMTP-mailbox
  route("/mail", () => import("./mail/MailPage"), ["mail", "berichten"], "mail.title", "messages", own),
  // ntfy-client (plugin ntfy-client): de web-app als ntfy-app, servers en topics van de gebruiker
  // Dashboard met widgets (plugin dashboard, docs/dashboard.md)
  route("/dashboard", () => import("./dashboard/DashboardPage"), ["dashboard", "notify"], "dashboard.title", "dashboard"),
  // Gaming (plugin gaming, docs/gaming.md): Moonlight Web openen. Jonas 8-12: een tabblad van
  // Media → Games, dus dezelfde markering in het menu
  route("/gaming", () => import("./gaming/GamingPage"), ["gaming"], "gaming.title", "games", own),
  // Home Assistant en je eigen homepage, ingebed (plugins home-assistant en homepage, docs/inbedden.md)
  route("/home-assistant", () => import("./inbedden/HomeAssistantPage"), ["inbedden"], "inbedden.ha.title", "homeassistant", own),
  route("/homepage", () => import("./inbedden/HomepagePage"), ["inbedden"], "inbedden.homepage.title", "homepage", own),
  // Downloader (plugin downloader, docs/downloader.md): alles downloaden, de pyLoad-vervanger
  route("/downloader", () => import("./downloader/DownloaderPage"), ["downloader"], "downloader.title", "downloader", own),
  // Overdracht (plugin overdracht, docs/overdracht.md): bestanden versturen en ontvangen
  route("/overdracht/:id?", () => import("./overdracht/OverdrachtPage"), ["overdracht"], "overdracht.title", "transfer", own),
  // Externe opslag (plugin extern, docs/externe-opslag.md): een tabblad van Bestanden
  route("/extern/:id?", () => import("./extern/ExternPage"), ["extern", "browser", "sharing"], "extern.title", "files", own),
  // Synchroniseren (plugin sync, docs/synchroniseren.md): het platform als Syncthing-apparaat
  route("/sync", () => import("./sync/SyncPage"), ["sync", "browser", "sharing"], "sync.title", "files", own),
  // Thuis (plugins thuis en thuis-*, docs/thuis.md): het overzicht, de onderdelen (één chunk voor
  // alle onderdelen, thuis/ItemsPage.tsx) en verbruik uit Home Assistant
  route("/thuis", () => import("./thuis/ThuisPage"), ["thuis"], "thuis.title", "home", own),
  route("/thuis/voertuigen/:id?", thuisItems, ["thuis"], "thuis.sections.voertuigen", "vehicles", own),
  route("/thuis/planten/:id?", thuisItems, ["thuis"], "thuis.sections.planten", "plants", own),
  route("/thuis/inventaris/:id?", thuisItems, ["thuis"], "thuis.sections.inventaris", "inventory", own),
  route("/thuis/onderhoud/:id?", thuisItems, ["thuis"], "thuis.sections.onderhoud", "chores", own),
  route("/thuis/kosten/:id?", thuisItems, ["thuis"], "thuis.sections.kosten", "costs", own),
  route("/thuis/recepten/:id?", thuisItems, ["thuis"], "thuis.sections.recepten", "recipes", own),
  route("/thuis/documenten/:id?", thuisItems, ["thuis"], "thuis.sections.documenten", "documents", own),
  route("/thuis/verbruik", () => import("./thuis/VerbruikPage"), ["thuis"], "thuis.sections.verbruik", "energy", own),
  // Weer (plugin weer, docs/weer.md)
  route("/weer", () => import("./weer/WeerPage"), ["weer"], "weer.title", "weather", own),
  // Navigatie (plugin navigatie, docs/navigatie.md)
  route("/navigatie", () => import("./navigatie/NavigatiePage"), ["navigatie"], "navigatie.title", "navigation", own),
  // Netwerk testen (plugins netwerk-snelheid en netwerk-sitecheck, docs/netwerk.md)
  route("/netwerk", () => import("./netwerk/NetwerkPage"), ["netwerk", "toolstabs"], "netwerk.title", "speedtest", own),
  route("/netwerk/snelheid", () => import("./netwerk/NetwerkPage"), ["netwerk", "toolstabs"], "netwerk.speed.title", "speedtest", own),
  route("/netwerk/sitecheck", () => import("./netwerk/NetwerkPage"), ["netwerk", "toolstabs"], "netwerk.site.title", "speedtest", own),
  // OPNsense (plugin opnsense, docs/opnsense.md): alleen beheerders
  route("/opnsense", () => import("./opnsense/OpnsensePage"), ["opnsense", "toolstabs"], "opnsense.title", "opnsense", {
    roles: ["admin"],
  }),
  // Printers (plugin printserver, docs/printserver.md): verbinden, opdrachten en (beheerder) Beheer
  route("/printers", () => import("./printers/PrintersPage"), ["printers", "toolstabs"], "printers.title", "printers", own),
  // Toestel zoeken (plugin toestel-zoeken, docs/toestel-zoeken.md): ?toestel=<id>
  route("/toestel-zoeken", () => import("./toestel/ToestelPage"), ["toestel", "toolstabs"], "toestel.title", "toestel", own),
  // Jarvis (plugin jarvis, docs/jarvis.md): de assistent met spraak, een eigen hoofdtabblad
  route("/jarvis", () => import("./jarvis/JarvisPage"), ["jarvis"], "jarvis.title", "jarvis", own),
  // Browser (plugin chromium, docs/browser.md): alleen beheerders
  route("/browser", () => import("./chromium/BrowserPage"), ["chromium"], "chromium.title", "browser", {
    roles: ["admin"],
  }),
  // Gesprekken (plugin gesprekken, docs/gesprekken.md): chatten en bellen
  route("/gesprekken/:id?", () => import("./gesprekken/GesprekkenPage"), ["gesprekken"], "gesprekken.title", "chat", own),
  // Budget (plugin budget, docs/budget.md): /budget, /budget/rekeningen/:id, /budget/rapporten, …
  route("/budget/:tab?/:id?", () => import("./budget/BudgetPage"), ["budget"], "budget.title", "budget", own),
  // Boodschappen (plugin boodschappen, docs/boodschappen.md)
  route("/boodschappen/:id?", () => import("./boodschappen/BoodschappenPage"), ["boodschappen"], "boodschappen.title", "boodschappen", own),
  // Ondertekenen (plugin ondertekenen, docs/ondertekenen.md): /ondertekenen, /ondertekenen/handtekeningen,
  // /ondertekenen/controleren; de pagina's van de PDF tonen we met de viewer (gebied viewer)
  route("/ondertekenen/:tab?", () => import("./ondertekenen/OndertekenenPage"), ["ondertekenen", "viewer"], "ondertekenen.title", "sign", own),
  // QR-codes (plugin qr-codes, docs/qr.md)
  route("/qr", () => import("./qr/QrPage"), ["qr", "tools", "browser", "toolstabs"], "qr.title", "qr", own),
  // VaultX-snapshots (plugin vaultx, docs/vaultx.md)
  route("/vaultx", () => import("./vaultx/VaultxPage"), ["vaultx", "toolstabs"], "vaultx.title", "vaultx", own),
  // Op afstand (plugin rustdesk, docs/rustdesk.md)
  route("/op-afstand", () => import("./rustdesk/RemotePage"), ["rustdesk", "toolstabs"], "rustdesk.title", "remote", own),
  // Games (plugin games, docs/games.md): de bibliotheken Games
  route("/games", () => import("./games/GamesPage"), ["games"], "games.title", "games"),
  // Boeken (plugin boeken, docs/boeken.md): vervangt Readarr; /boeken/gewenst, /boeken/schrijver/<id>,
  // /boeken/boek/<id>. Ook voor een gast met een gedeelde bibliotheek (alleen lezen en downloaden)
  route("/boeken/:view?/:id?", () => import("./boeken/BoekenPage"), ["boeken"], "boeken.title", "books"),
  // Camera's (plugin camera, docs/camera.md): live beeld en tijdlijn; niet voor gasten
  route("/camera", () => import("./camera/CameraPage"), ["camera"], "camera.title", "camera", own),
  // Websites volgen (plugin websites, docs/websites.md): /websites/settings en /websites/edit/:id
  // zijn de adressen die de Chrome-extensie van changedetection.io gebruikt
  route("/websites", websitesPage, ["websites", "toolstabs"], "websites.title", "websites", own),
  route("/websites/settings", websitesPage, ["websites", "toolstabs"], "websites.extension", "websites", own),
  route("/websites/edit/:id", websitesPage, ["websites", "toolstabs"], "websites.title", "websites", own),
  // Webscraper (plugin webscraper, docs/webscraper.md): /webscraper/nieuw, /webscraper/:id/:tab
  route("/webscraper/:id?/:tab?", () => import("./scraper/ScraperPage"), ["webscraper", "toolstabs"], "webscraper.title", "webscraper", own),
  // Taken (plugin taken, docs/taken.md): /taken/mijn-dag, /taken/<lijst>/<taak>; delen met de agenda
  route("/taken/:view?/:task?", () => import("./taken/TakenPage"), ["taken", "agenda"], "taken.title", "taken", own),
  // Meldingscentrum (plugin meldingen, docs/meldingen.md): Communicatie → Meldingen, statusbord per
  // app en alle meldingen van de hele cluster (alle ntfy-kanalen). Voor de beheerder (de API laat gewone gebruikers toe met de optie iedereen)
  route("/meldingen", () => import("./meldingen/MeldingenPage"), ["meldingen", "berichten"], "meldingen.title", "messages", own),
  route("/pushmeldingen", () => import("./ntfyclient/NtfyClientPage"), ["ntfyc", "berichten"], "ntfyc.title", "messages", own),
  // Sport (de Strava-vervanger, vervangt Endurain): eigen activiteiten, dus niet voor gasten
  // (één route met één chunk: het budget van de eerste lading)
  // Workouts (plugin workouts, vervangt wger): het tabblad Workouts in Sport; vóór /sport/:id
  route("/sport/workouts/:view?/:id?", () => import("./workouts/WorkoutsPage"), ["workouts"], "workouts.title", "sport", own),
  // Voeding (plugin voeding, het voedingsdeel van wger): het tabblad Voeding in Sport; vóór /sport/:id
  route("/sport/voeding/:view?/:id?", () => import("./voeding/VoedingPage"), ["voeding"], "voeding.title", "sport", own),
  route("/sport/:id?", () => import("./sport/SportPage"), ["sport"], "sport.title", "sport", own),
  // Inzichten (plugin inzichten, docs/inzichten.md): dashboards en monitoring, een eigen chunk
  route("/inzichten/:id?", () => import("./insights/InsightsPage"), ["insights"], "insights.title", "insights", own),
  // Tools (IT-Tools-achtig, en snelkoppelingen): één chunk voor het overzicht, elke groep tools
  // laadt apart (tools/registry.ts). Ook voor een gast (de tools draaien in de browser)
  route("/tools/:tool?", () => import("./tools/ToolsPage"), ["tools", "browser", "toolstabs"], "tools.title", "tools"),
  // Studio: alle editors (plugins met download) op één plek, installeren voor de beheerder
  route("/studio/:tool?", () => import("./crafts/CraftsPage"), ["tools", "browser"], "tools.crafts.title", "studio", own),
  // Deze pagina zit in de schil zelf (App gebruikt NoAccess uit hetzelfde bestand): geen chunk
  route("*", () => Promise.resolve({ default: NotFound }), [], "shell.notFound.title", null),
];

/** Pagina's buiten de login (een publieke link werkt zonder account, ook als je ingelogd bent). */
export const publicRoutes: readonly RouteDef[] = [
  route("/s/:token", () => import("./Public"), ["public", "upload"], "public.title", null),
  // Een overdracht downloaden of bestanden sturen (plugin overdracht)
  route("/o/:token", () => import("./overdracht/PublicTransfer"), ["overdracht"], "overdracht.public.title", null),
];

/** Het adres valt onder de publieke pagina's: dan niets van de login (geen refresh, geen live stroom). */
export function isPublicPath(path: string): boolean {
  return path === "/s" || path.startsWith("/s/") || path.startsWith("/o/");
}

export interface Resolved {
  def: RouteDef;
  params: Record<string, string>;
}

/** De route voor een pad; met "*" als laatste vindt hij er altijd een. */
export function resolve(path: string, table: readonly RouteDef[] = routes): Resolved {
  for (const def of table) {
    const params = match(def.pattern, path);
    if (params) return { def, params };
  }
  const last = table[table.length - 1];
  return { def: last, params: {} };
}

/** Of deze rol er mag komen (zonder roles: iedereen die ingelogd is). */
export function allowed(def: RouteDef, role: "admin" | "user" | "guest"): boolean {
  return !def.roles || def.roles.includes(role);
}
