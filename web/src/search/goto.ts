// "Ga naar" in de suggesties van het zoekveld bovenaan (Ctrl/Cmd+F): pagina's, instellingen,
// tools en editors, zonder de server. Hoort bij het lazy chunk van Suggest.tsx. De namen van de
// tools komen uit het gebied tools (Suggest laadt dat op de achtergrond); tot dan alleen de
// pagina's en instellingen.

import { api } from "../api";
import { type MessageKey, t } from "../i18n";
import { visibleTools } from "../tools/registry";

/** Een plek om naartoe te gaan. */
export interface Place {
  label: string;
  href: string;
  /** Extra zoekwoorden (Nederlands en Engels) */
  words: string;
}

/** Wie er zoekt: wat je mag zien. */
export interface Who {
  guest: boolean;
  admin: boolean;
  media: boolean;
  plugins: ReadonlySet<string> | null;
  /** De teksten van de tools zijn geladen */
  tools: boolean;
}

type Need = "own" | "admin" | "media" | `plugin:${string}`;
type Row = [href: string, label: MessageKey, words: string, need?: Need];

const PAGES: readonly Row[] = [
  ["/", "search.goto.files", "bestanden mappen documenten files folders home", "own"],
  ["/vandaag", "search.goto.today", "vandaag start today", "own"],
  ["/agenda", "search.goto.agenda", "agenda kalender afspraken taken contacten calendar tasks contacts", "plugin:agenda"],
  ["/fotos", "search.goto.photos", "fotos foto's afbeeldingen tijdlijn photos pictures", "own"],
  ["/albums", "search.goto.albums", "albums fotoalbum", "own"],
  ["/fotos/kaart", "search.goto.map", "kaart plaatsen wereld map places", "own"],
  ["/fotos/personen", "search.goto.people", "personen gezichten mensen people faces", "own"],
  ["/media", "search.goto.media", "media films series tv movies shows bibliotheek", "media"],
  ["/muziek", "search.goto.music", "muziek albums artiesten afspeellijsten music artists playlists", "media"],
  ["/live", "search.goto.live", "live tv iptv zenders kanalen gids channels guide", "plugin:iptv"],
  ["/media/torrents", "search.goto.torrents", "torrents downloaden download thepiratebay prowlarr", "plugin:mediabeheer"],
  ["/media/verzoeken", "search.goto.requests", "verzoeken film vragen requests", "plugin:mediabeheer"],
  ["/recent", "search.goto.recent", "recent laatst gewijzigd recent", "own"],
  ["/favorieten", "search.goto.favorites", "favorieten ster favorites starred", "own"],
  ["/gedeeld", "search.goto.shared", "gedeeld met mij shared with me", undefined],
  ["/gedeeld/door-mij", "search.goto.myShares", "gedeeld door mij links delen my shares", "own"],
  ["/prullenbak", "search.goto.trash", "prullenbak verwijderd herstellen trash deleted restore", "own"],
  ["/dubbel", "search.goto.dupes", "dubbele bestanden duplicaten duplicates", "own"],
  ["/activiteit", "search.goto.activity", "activiteit wie wat gedaan activity", undefined],
  ["/sport", "search.goto.sport", "sport fitness lopen fietsen activiteiten strava", "plugin:sport"],
  ["/inzichten", "search.goto.insights", "inzichten dashboard grafieken monitoring insights", "plugin:inzichten"],
  ["/tools", "search.goto.tools", "tools hulpmiddelen utilities", undefined],
  ["/studio", "search.goto.studio", "studio editors bewerken word excel foto video", "own"],
  ["/apps", "search.goto.apps", "apps android windows tv telefoon download", "plugin:apps"],
  // Alles uit het hoofdmenu (Jonas 7-12: "zoeken zoals bij Nextcloud", ook de plugins)
  ["/dashboard", "shell.nav.dashboard", "dashboard widgets overzicht start", "plugin:dashboard"],
  ["/mail", "search.goto.mail", "mail e-mail inbox imap smtp berichten email", "plugin:mail"],
  ["/meldingen", "shell.nav.alerts", "meldingscentrum meldingen status storingen problemen alerts brandjes clusterforge", "plugin:meldingen"],
  ["/pushmeldingen", "search.goto.push", "pushmeldingen ntfy meldingen notificaties push notifications", "plugin:ntfy-client"],
  ["/gesprekken", "shell.nav.chat", "gesprekken chat bellen videobellen berichten talk call", "plugin:gesprekken"],
  ["/extern", "search.goto.extern", "externe opslag nas smb sftp ftp nfs share server external storage", "plugin:extern"],
  ["/downloader", "shell.nav.downloader", "downloader downloaden pyload jdownloader links download ftp video torrent", "plugin:downloader"],
  ["/overdracht", "shell.nav.transfer", "bestandsoverdracht overdracht wetransfer gokapi versturen delen transfer", "plugin:overdracht"],
  ["/navigatie", "shell.nav.navigation", "navigatie gps kaart route routeplanner verkeer file navigation map", "plugin:navigatie"],
  ["/weer", "search.goto.weather", "weer weerbericht regen radar temperatuur waarschuwing weather", "plugin:weer"],
  ["/netwerk", "search.goto.network", "netwerk snelheidstest speedtest site-check sitecheck ping network", "plugin:netwerk-snelheid"],
  ["/netwerk", "search.goto.network", "netwerk site-check sitecheck website controleren network", "plugin:netwerk-sitecheck"],
  ["/camera", "shell.nav.camera", "camera camera's beveiliging opnames motioneye cameras", "plugin:camera"],
  ["/games", "shell.nav.games", "games spellen bibliotheek", "plugin:games"],
  ["/gaming", "shell.nav.gaming", "gaming moonlight streamen spelen", "plugin:gaming"],
  ["/op-afstand", "shell.nav.remote", "op afstand rustdesk extern bureaublad remote desktop", "plugin:rustdesk"],
  ["/vaultx", "shell.nav.vaultx", "vaultx kluis wachtwoorden notities snapshots vault", "plugin:vaultx"],
  ["/websites", "shell.nav.websites", "websites volgen wijzigingen changedetection monitor", "plugin:websites"],
  ["/webscraper", "shell.nav.webscraper", "webscraper scrapen harvester scraper", "plugin:webscraper"],
  ["/qr", "shell.nav.qr", "qr codes qr-codes maken scannen", "plugin:qr-codes"],
  ["/thuis", "shell.nav.thuis.home", "thuis huishouden home overzicht", "plugin:thuis"],
  ["/thuis/voertuigen", "shell.nav.thuis.vehicles", "voertuigen auto onderhoud tanken vehicles car", "plugin:thuis-voertuigen"],
  ["/thuis/planten", "shell.nav.thuis.plants", "planten water geven plants", "plugin:thuis-planten"],
  ["/thuis/inventaris", "shell.nav.thuis.inventory", "inventaris spullen garantie inventory", "plugin:thuis-inventaris"],
  ["/thuis/onderhoud", "shell.nav.thuis.chores", "huisonderhoud klusjes taken chores", "plugin:thuis-onderhoud"],
  ["/thuis/kosten", "shell.nav.thuis.costs", "vaste kosten abonnementen rekeningen costs", "plugin:thuis-kosten"],
  ["/budget", "shell.nav.budget", "budget geld uitgaven inkomsten money", "plugin:budget"],
  ["/thuis/recepten", "shell.nav.thuis.recipes", "recepten koken eten recipes", "plugin:thuis-recepten"],
  ["/boodschappen", "shell.nav.thuis.shopping", "boodschappen lijst winkel shopping", "plugin:boodschappen"],
  ["/thuis/documenten", "shell.nav.thuis.documents", "documentenkluis documenten papieren documents", "plugin:thuis-documenten"],
  ["/thuis/verbruik", "shell.nav.thuis.energy", "verbruik energie stroom gas water energy", "plugin:thuis-verbruik"],
  // Instellingen
  ["/account", "search.goto.account", "account instellingen profiel settings", undefined],
  ["/account#account-look", "search.goto.look", "taal weergave thema donker licht startpagina language theme dark", undefined],
  ["/account#account-password", "search.goto.password", "wachtwoord wijzigen password", undefined],
  ["/account#account-2fa", "search.goto.twoFactor", "tweestapsverificatie mfa totp 2fa code", undefined],
  ["/account#account-sessions", "search.goto.sessions", "sessies afmelden ingelogd sessions logout", undefined],
  ["/account#account-devices", "search.goto.devices", "apparaten koppelen devices", undefined],
  ["/account#account-storage", "search.goto.storage", "opslag ruimte quota storage", "own"],
  ["/beheer", "search.goto.admin", "beheer admin overzicht", "admin"],
  ["/beheer/gebruikers", "search.goto.users", "gebruikers accounts users", "admin"],
  ["/beheer/groepen", "search.goto.groups", "groepen groups", "admin"],
  ["/beheer/opslag", "search.goto.adminStorage", "opslag schijven storage disks", "admin"],
  ["/beheer/taken", "search.goto.jobs", "taken achtergrond jobs", "admin"],
  ["/beheer/beveiliging", "search.goto.security", "beveiliging logboek security log", "admin"],
  ["/beheer/plugins", "search.goto.plugins", "plugins uitbreidingen aanzetten extensions", "admin"],
  ["/beheer/media", "search.goto.adminMedia", "media bibliotheken scannen beheer libraries", "admin"],
  ["/beheer/office", "search.goto.adminOffice", "office onlyoffice documenten bewerken", "admin"],
  ["/beheer/zoeken", "search.goto.adminSearch", "zoeken index ocr gezichten beheer search", "admin"],
];

function allowed(need: Need | undefined, who: Who): boolean {
  if (!need) return true;
  if (need === "own") return !who.guest;
  if (need === "admin") return who.admin;
  if (need === "media") return who.media;
  return !who.guest && (who.plugins?.has(need.slice(7)) ?? false);
}

/** Kleine letters, zonder accenten (é → e). */
export function fold(s: string): string {
  return s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
}

/** Een plugin zoals Beheer → Plugins hem kent (alleen voor een beheerder geladen). */
export interface PluginPlace {
  id: string;
  name: string;
  description: string;
}

/** Alle plekken voor deze gebruiker; extra: de plugins (beheerder), elk naar zijn kaart. */
export function places(who: Who, plugins: readonly PluginPlace[] = []): Place[] {
  const out: Place[] = PAGES.filter(([, , , need]) => allowed(need, who)).map(([href, label, words]) => ({
    href,
    label: t(label),
    words,
  }));
  if (who.tools) {
    for (const d of visibleTools(who.plugins)) {
      // Een editor zonder eigen bestanden (gast) niet: Studio is er niet voor gasten
      if (d.plugin && who.guest) continue;
      out.push({
        href: d.plugin ? `/studio/${d.id}` : `/tools/${d.id}`,
        label: t(`tools.items.${d.id}.name` as MessageKey),
        words: d.keywords,
      });
    }
  }
  // Eén regel per adres en naam (Netwerk hoort bij twee plugins)
  const seen = new Set<string>();
  const unique = out.filter((p) => {
    const key = `${p.href}|${p.label}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  out.length = 0;
  out.push(...unique);
  if (who.admin) {
    for (const p of plugins) {
      out.push({
        href: `/beheer/plugins#plugin-${p.id}`,
        label: t("search.goto.plugin", { name: p.name }),
        words: `plugin ${p.id.replace(/-/g, " ")} ${p.description}`,
      });
    }
  }
  return out;
}

/** De plekken die bij q passen, de beste eerst: elk getypt woord is het begin van een woord in de
 * naam of de zoekwoorden ("prul" vindt Prullenbak, "oma" niet automatisch); een naam die met q
 * begint wint, dan een naam waarin elk woord begint. */
export function matchPlaces(list: readonly Place[], q: string, max = 5): Place[] {
  const words = fold(q).split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const all = fold(q.trim());
  const scored: [number, number, Place][] = [];
  list.forEach((p, i) => {
    const name = fold(p.label);
    const own = name.split(/[^\p{L}\p{N}]+/u);
    const hay = [...own, ...fold(p.words).split(/[^\p{L}\p{N}]+/u)];
    if (!words.every((w) => hay.some((h) => h.startsWith(w)))) return;
    const score = name.startsWith(all) ? 3 : words.every((w) => own.some((h) => h.startsWith(w))) ? 2 : 1;
    scored.push([score, i, p]);
  });
  scored.sort((a, b) => b[0] - a[0] || a[1] - b[1]);
  return scored.slice(0, max).map(([, , p]) => p);
}

let pluginCache: Promise<PluginPlace[]> | null = null;
let pluginsKnown: PluginPlace[] = [];

/** De plugins voor een beheerder (Beheer → Plugins), één keer per sessie; een fout geeft niets.
 * Pas bij de eerste toets in het zoekveld bovenaan (Suggest), niet bij het openen van een pagina. */
export function loadPluginPlaces(): Promise<PluginPlace[]> {
  pluginCache ??= api.request<{ plugins: PluginPlace[] }>("GET", "/api/v1/admin/plugins").then(
    (r) => {
      pluginsKnown = (r.plugins ?? []).map((p) => ({ id: p.id, name: p.name, description: p.description }));
      return pluginsKnown;
    },
    () => {
      pluginCache = null;
      return [];
    },
  );
  return pluginCache;
}

/** Wat loadPluginPlaces al ophaalde (leeg als nog niet). */
export function knownPluginPlaces(): readonly PluginPlace[] {
  return pluginsKnown;
}
