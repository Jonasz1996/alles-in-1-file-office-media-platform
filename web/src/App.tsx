// De schil van de app: inloggen, de balk bovenaan met het accountmenu, de routetabel en wat
// altijd klaarstaat (dialogen, meldingen, sneltoetsen, uploads). Pagina's laden lazy.
//
// Fase 5 (M0): Media en Muziek in het menu en de plek van de muziekbalk, alleen als media aan
// staat (media/index.ts). Zonder media is de schil die van fase 4.
//
// Fase 6 (Z0): het zoekveld in de balk bovenaan, met Ctrl/Cmd+F (search/AppBarSearch.tsx).
// Testronde 8/12: de tabbladbalk, zes categorieën met een mega-menu, favorieten en de launcher
// met alle apps (Ctrl/Cmd+K); welke apps waar staan: nav/apps.ts.
// 0.8.2: Dubbel (/dubbel) in het menu, net als Prullenbak niet voor een gast.

import {
  Component,
  type ErrorInfo,
  type JSX,
  lazy,
  type ReactNode,
  Suspense,
  use,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { ApiError, api, type User, watchJson } from "./api";
import { brandingUrl, useBranding } from "./branding";
import { clipboard } from "./browser/clipboard";
import { clearUndo } from "./browser/undo";
import { CurrentUser, ShellActionsContext } from "./currentUser";
import { liveEvents } from "./events";
import {
  type Area,
  applyAccountLocale,
  areasLoaded,
  errorText,
  isNetworkError,
  type Locale,
  lazyWithAreas,
  loadAreas,
  type MessageKey,
  locale,
  setLocale,
  t,
} from "./i18n";
import { LOCALES } from "./i18n/locale";
import { Link } from "./links";
import { Login } from "./Login";
import { mediaEvents, musicBar, resetMedia, showMediaNav, useMediaStatus } from "./media";
import { type App, appAt, CATEGORIES, currentApp, HUBS, sections, visibleApps } from "./nav/apps";
import { noteRecent, resetFavorites, setLauncher, useFavorites, useLauncher } from "./nav/favorites";
import { useFitFavorites } from "./nav/fit";
import { officeListener } from "./office/listener";
import { markReady } from "./perf";
import { AppStatus } from "./pwa/AppStatus";
import {
  type NavSection,
  navigate,
  navigationKind,
  type RouteDef,
  useLocation,
  useNavSectionOverride,
  useRestoreScroll,
} from "./router";
import { startPage } from "./recent/start";
import { allowed, isPublicPath, publicRoutes, type Resolved, resolve } from "./routes";
import { AppBarSearch } from "./search/AppBarSearch";
import { NoAccess } from "./shellPages";
import { DialogHost } from "./ui/dialogs";
import { formatCombo, useShortcuts } from "./ui/keys";
import type { MenuItem } from "./ui/menu";
import { Icon } from "./ui/Icon";
import { NavGroup } from "./ui/NavGroup";
import { MenuButton } from "./ui/Menu";
import { focusPage, requestPageFocus } from "./ui/PageTitle";
import { ShortcutHelp, openShortcutHelp } from "./ui/ShortcutHelp";
import { closeTour, openTour, subscribeTour, tourOpen } from "./onboarding/tour";
import { navKeys } from "./navKeys";
import { OfflineScreen } from "./ui/OfflineScreen";
import { setTheme, type Theme, useTheme } from "./ui/theme";
import { announce, ToastRegion } from "./ui/toast";
import { uploadStatus } from "./uploadStatus";
import { usePlugins } from "./plugins";

// --- pagina's laden ---

type PageModule = Awaited<ReturnType<RouteDef["load"]>>;
const pages = new Map<RouteDef, Promise<PageModule>>();

/** Het chunk (en de woordenboeken) van een route; één keer per route, ook bij vooraf laden. */
function loadPage(def: RouteDef): Promise<PageModule> {
  let p = pages.get(def);
  if (!p) {
    p = def.load();
    pages.set(def, p);
  }
  return p;
}

/** De pagina zelf. Hetzelfde onderdeel (Bestanden op / en op /map/:id) blijft staan bij een
 * andere route, net als vroeger. */
function RoutePage({ route }: { route: Resolved }): JSX.Element {
  const Page = use(loadPage(route.def)).default;
  return <Page params={route.params} />;
}

const CHUNK_RELOAD = "platform-chunk-reload";

/** Lukte het laden van een stuk van de app niet (nieuwe versie uitgerold, oud chunk weg)? */
function isChunkError(e: unknown): boolean {
  const msg = e instanceof Error ? `${e.name} ${e.message}` : String(e);
  return /dynamically imported module|module script failed|Importing a module|ChunkLoadError|Unable to preload/i.test(msg);
}

/** Eén keer herladen per 10 s: daarna de foutpagina, anders blijft hij herladen. */
function reloadOnce(): boolean {
  try {
    const last = Number(sessionStorage.getItem(CHUNK_RELOAD) ?? 0);
    if (Date.now() - last < 10_000) return false;
    sessionStorage.setItem(CHUNK_RELOAD, String(Date.now()));
  } catch {
    return false;
  }
  window.location.reload();
  return true;
}

class PageBoundary extends Component<{ path: string; children: ReactNode }, { error: unknown; path: string }> {
  state = { error: null as unknown, path: this.props.path };

  static getDerivedStateFromError(error: unknown) {
    return { error };
  }

  static getDerivedStateFromProps(
    props: { path: string },
    state: { error: unknown; path: string },
  ): { error: unknown; path: string } | null {
    // Naar een andere pagina: opnieuw proberen
    return props.path !== state.path ? { error: null, path: props.path } : null;
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    // Een mislukte lading niet onthouden: bij de volgende navigatie opnieuw proberen
    pages.clear();
    if (isChunkError(error) && reloadOnce()) return;
    console.error(error, info.componentStack);
  }

  render() {
    if (this.state.error === null) return this.props.children;
    return (
      <main>
        <h1 data-page-title="" tabIndex={-1}>
          {t("shell.chunkError.title")}
        </h1>
        {!isChunkError(this.state.error) && <p role="alert">{errorText(this.state.error)}</p>}
        <button type="button" className="primary" onClick={() => window.location.reload()}>
          {t("shell.chunkError.reload")}
        </button>
      </main>
    );
  }
}

/** Voor een lazy onderdeel buiten de pagina (uploadlade, herstelcodes): lukt zijn chunk niet
 * (bijv. een nieuwe versie uitgerold), dan fallback (standaard niets), maar nooit de hele app
 * laten verdwijnen. Niet herladen: dat zou lopende uploads afbreken of de herstelcodes, die maar
 * één keer te zien zijn, weggooien. Een mislukte lazy() blijft mislukt; de volgende navigatie
 * naar een pagina herlaadt wel (PageBoundary). */
class ChunkBoundary extends Component<{ children: ReactNode; fallback?: ReactNode }, { error: unknown }> {
  state = { error: null as unknown };

  static getDerivedStateFromError(error: unknown) {
    return { error };
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error(error, info.componentStack);
  }

  render() {
    return this.state.error === null ? this.props.children : (this.props.fallback ?? null);
  }
}

/** Na elke navigatie (een ander pad): titel, focus naar de kop en een aankondiging. Staat in
 * dezelfde Suspense als de pagina, dus loopt pas als die er staat. */
function AfterNavigation({ route, path }: { route: Resolved; path: string }): null {
  const shown = useRef<string | null>(null);
  const titleKey = route.def.title;
  useRestoreScroll(true);
  // Alleen bij een ander pad (niet bij ?bestand= of een filter)
  useEffect(() => {
    if (shown.current === path) return; // StrictMode draait het effect twee keer
    const first = shown.current === null;
    shown.current = path;
    // Pas hier vertalen: tijdens het renderen kan het gebied van de pagina nog laden (deze
    // component rendert naast de pagina die nog suspendt), het effect loopt pas als die er staat
    const title = t(titleKey);
    document.title = t("shell.pageTitle", { title });
    if (first) {
      // De eerste pagina: geen focus verplaatsen of aankondigen (de browser doet dat al)
      markReady("route");
      return;
    }
    if (navigationKind() !== "replace") {
      requestPageFocus();
      focusPage();
    }
    announce(t("shell.navigated", { title }));
  }, [path, titleKey]);
  return null;
}

/** Een route die bestaat maar niet voor jouw rol is, als pagina (zie shellPages.tsx). */
const NO_ACCESS: RouteDef = {
  pattern: "*",
  areas: [],
  title: "shell.noAccess.title",
  section: null,
  load: () => Promise.resolve({ default: () => <NoAccess /> }),
};

function Loading(): JSX.Element {
  return <main className="center">{t("common.loading")}</main>;
}

/** Wat altijd klaarstaat, ook op een publieke link. */
function Overlays(): JSX.Element {
  return (
    <>
      <DialogHost />
      <ToastRegion />
      <ShortcutHelp />
      <TourHost />
      <AppStatus />
    </>
  );
}

/** De titel van het tabblad meteen bij een ander pad (testronde 8-12, bug 4). AfterNavigation
 * zet hem pas als de pagina er staat, en een trage pagina liet zo de vorige titel staan (URL
 * /sport, tabblad nog "VaultX"). Is het woordenboek van de titel er nog niet: eerst "Laden…", dan
 * de titel zodra het woordenboek er is (dat komt vóór het chunk), tenzij de pagina er al een zette. */
function useTitleAtOnce(titleKey: MessageKey, path: string): void {
  useLayoutEffect(() => {
    const area = titleKey.slice(0, titleKey.indexOf(".")) as Area;
    const full = () => t("shell.pageTitle", { title: t(titleKey) });
    if (areasLoaded([area])) {
      document.title = full();
      return;
    }
    const waiting = t("shell.pageTitle", { title: t("common.loading") });
    document.title = waiting;
    let live = true;
    loadAreas([area]).then(
      () => {
        if (live && document.title === waiting) document.title = full();
      },
      () => undefined, // de pagina zelf toont de fout
    );
    return () => {
      live = false;
    };
  }, [titleKey, path]);
}

function PageArea({ route, path }: { route: Resolved; path: string }): JSX.Element {
  useTitleAtOnce(route.def.title, path);
  return (
    <div id="inhoud" tabIndex={-1}>
      <PageBoundary path={path}>
        <Suspense fallback={<Loading />}>
          <AfterNavigation route={route} path={path} />
          <RoutePage route={route} />
        </Suspense>
      </PageBoundary>
    </div>
  );
}

// --- office (fase 4, Keuze 33) ---

/** De meldingen van office (office/notices.ts) en hun woordenboek, pas bij de eerste
 * gebeurtenis office.*: ze horen niet bij de eerste lading. */
const officeEvents = officeListener(() =>
  Promise.all([import("./office/notices"), loadAreas(["office"])]).then(([m]) => m),
);

// --- de app ---


/** Het account moet eerst af: een eigen wachtwoord na reset-account, of verplichte 2FA. */
function accountUnfinished(user: User): boolean {
  return user.totp_setup_required || user.password_change_required === true;
}

export function App(): JSX.Element {
  const { path } = useLocation();
  // Een publieke link werkt zonder in te loggen: dan niets van de login (geen refresh, geen
  // live stroom), ook niet als je toevallig ook ingelogd bent
  if (isPublicPath(path)) {
    return (
      <>
        <PageArea route={resolve(path, publicRoutes)} path={path} />
        <Overlays />
      </>
    );
  }
  return <LoggedIn path={path} />;
}

/** Bij het opstarten: het chunk van de eerste pagina laden terwijl /auth/refresh loopt. */
function prefetch(path: string): void {
  const route = resolve(path);
  if (route.def.pattern !== "/" && route.def.pattern !== "/map/:id") return;
  loadPage(route.def).catch(() => {}); // de fout komt straks bij het tonen
  route.def.preload?.(route.params);
}

type Boot = { state: "checking" } | { state: "offline" } | { state: "done"; message: string | null };

/** Geen verbinding (fetch gooit) of de server zelf hapert (5xx, ook van de proxy): dan is de
 * login niet weg, dus niet het inlogscherm (testronde 8/12: "Fout 500" en daarna uitgelogd). */
function isOffline(e: unknown): boolean {
  return isNetworkError(e) || (e instanceof ApiError && e.status >= 500);
}

function LoggedIn({ path }: { path: string }): JSX.Element {
  const [user, setUser] = useState<User | null>(null);
  const [boot, setBoot] = useState<Boot>({ state: "checking" });
  // Nieuwe herstelcodes blijven staan tot "Ik heb ze bewaard", ook als intussen de
  // gebruiker ververst is en de rest van de app verschijnt.
  const [codes, setCodes] = useState<string[] | null>(null);

  const reloadUser = useCallback(() => {
    api
      .me()
      .then((u) => {
        if (api.loggedIn) setUser(u); // niet terug als er intussen is uitgelogd
      })
      .catch(() => {});
  }, []);

  const login = useCallback((u: User) => {
    if (applyAccountLocale(u.locale)) return; // de pagina herlaadt in de taal van het account
    setUser(u);
    // De eerste pagina na het inloggen (BACKLOG punt 46): Vandaag, als je dat koos
    if (u.role !== "guest" && startPage() && window.location.pathname === "/") navigate(startPage() ?? "/", { replace: true });
  }, []);

  const check = useCallback(() => {
    setBoot({ state: "checking" });
    api
      .refresh()
      .then((u) => {
        const failed = api.lastRefresh.error ?? null;
        if (!u && isOffline(failed)) return setBoot({ state: "offline" });
        // Bijv. 403 account_disabled: terug naar inloggen, met de reden
        const message = !u && failed && failed.status === 403 ? errorText(failed) : null;
        if (u) login(u);
        setBoot({ state: "done", message });
      })
      .catch((e: unknown) => {
        if (isOffline(e)) setBoot({ state: "offline" });
        else setBoot({ state: "done", message: errorText(e) });
      });
  }, [login]);

  useEffect(() => {
    api.onLoggedOut = () => {
      uploadStatus.stopAll();
      liveEvents.stop();
      // Wat de vorige gebruiker knipte of kopieerde, of nog ongedaan kon maken, is niet van de
      // volgende die in dit tabblad inlogt
      clipboard.clear();
      clearUndo();
      resetMedia();
      resetFavorites();
      setCodes(null);
      setUser(null);
    };
    api.onSetupRequired = reloadUser;
    prefetch(window.location.pathname);
    check();
  }, [reloadUser, check]);

  // Live gebeurtenissen zolang er iemand ingelogd is (en niet eerst 2FA moet aanzetten); één
  // stroom voor alle tabbladen van die gebruiker (events.ts)
  const live = user !== null && !accountUnfinished(user) ? user.id : null;
  useEffect(() => {
    if (!live) return;
    const stopOffice = liveEvents.subscribe(officeEvents);
    const stopMedia = liveEvents.subscribe(mediaEvents);
    liveEvents.start(live);
    return () => {
      liveEvents.stop();
      stopOffice();
      stopMedia();
    };
  }, [live]);

  const actions = useMemo(
    () => ({
      reloadUser,
      showRecoveryCodes: (newCodes: string[]) => {
        setCodes(newCodes);
        reloadUser(); // 2FA staat nu aan: meteen overal zo tonen
      },
    }),
    [reloadUser],
  );

  const guest = user?.role === "guest";
  // Gasten hebben geen eigen bestanden: op / zien ze wat met hen gedeeld is
  const redirect = user !== null && guest && path === "/" && !accountUnfinished(user);
  useLayoutEffect(() => {
    if (redirect) navigate("/gedeeld", { replace: true });
  }, [redirect]);

  // Ook offline de overlays: de offline-balk van AppStatus (P1) hoort juist hier
  if (boot.state === "offline")
    return (
      <>
        <OfflineScreen onRetry={check} />
        <Overlays />
      </>
    );
  if (boot.state === "checking") return <Loading />;
  if (!user)
    return (
      <>
        <Login onLoggedIn={login} message={boot.message} />
        <Overlays />
      </>
    );

  async function logout() {
    uploadStatus.stopAll(); // de uploads blijven op de server staan en gaan later verder
    liveEvents.stop();
    clipboard.clear(); // zie api.onLoggedOut
    clearUndo();
    resetMedia();
    resetFavorites();
    await api.logout();
    setCodes(null);
    setUser(null);
    navigate("/");
  }

  // 2FA verplicht en nog niet aan, of een tijdelijk wachtwoord (reset-account): alleen /account
  // (eigen wachtwoord kiezen, 2FA aanzetten) en uitloggen.
  const setupRequired = accountUnfinished(user);
  const route = setupRequired ? resolve("/account") : resolve(path);

  function codesDone() {
    setCodes(null);
    reloadUser();
  }

  let page: ReactNode;
  if (codes) {
    page = (
      <div id="inhoud" tabIndex={-1}>
        <main>
          <h1>{t("shell.recoveryCodes")}</h1>
          {/* Lukt het chunk niet, dan toch de codes: ze zijn maar één keer te zien */}
          <ChunkBoundary fallback={<PlainRecoveryCodes codes={codes} onDone={codesDone} />}>
            <Suspense fallback={<p>{t("common.loading")}</p>}>
              <RecoveryCodes codes={codes} onDone={codesDone} />
            </Suspense>
          </ChunkBoundary>
        </main>
      </div>
    );
  } else if (redirect) page = null;
  // Geen toegang gaat ook door PageArea: titel, focus naar de kop en de aankondiging zoals bij
  // elke andere pagina
  else if (!allowed(route.def, user.role)) page = <PageArea route={{ def: NO_ACCESS, params: {} }} path={path} />;
  else page = <PageArea route={route} path={setupRequired ? "/account" : path} />;

  return (
    <CurrentUser.Provider value={user}>
      <ShellActionsContext.Provider value={actions}>
        <a className="skip-link" href="#inhoud">
          {t("shell.skip")}
        </a>
        <TopBar user={user} section={route.def.section} setupRequired={setupRequired} onLogout={logout} />
        {page}
        <MusicBarSlot />
        <UploadSlot />
        {user.role === "admin" && !setupRequired && (
          <ChunkBoundary>
            <Suspense fallback={null}>
              <TorrentBar />
            </Suspense>
          </ChunkBoundary>
        )}
        <CallSlot setupRequired={setupRequired} guest={user.role === "guest"} />
        <Overlays />
      </ShellActionsContext.Provider>
    </CurrentUser.Provider>
  );
}

const RecoveryCodes = lazyWithAreas<{ codes: string[]; onDone: () => void }>(
  () => import("./Account").then((m) => ({ default: m.RecoveryCodes })),
  ["account"],
);

/** De herstelcodes zonder het chunk van Account: alleen de lijst en de knop. */
function PlainRecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }): JSX.Element {
  return (
    <div className="stack">
      <p>{t("shell.recoveryCodesKeep")}</p>
      <ul className="codes">
        {codes.map((c) => (
          <li key={c}>
            <code>{c}</code>
          </li>
        ))}
      </ul>
      <button type="button" className="primary" onClick={onDone}>
        {t("shell.recoveryCodesDone")}
      </button>
    </div>
  );
}

// De rondleiding (onboarding/): de kaarten zijn een eigen chunk, pas als hij opengaat
const Tour = lazyWithAreas(() => import("./onboarding/Tour"), ["onboarding"]);

function TourHost(): JSX.Element | null {
  const isOpen = useSyncExternalStore(subscribeTour, tourOpen, tourOpen);
  if (!isOpen) return null;
  return (
    <Suspense fallback={null}>
      <Tour onClose={closeTour} />
    </Suspense>
  );
}

/** De uploadlade (upload/index.ts, P3), alleen als er iets in de wachtrij staat: anders hoeven
 * zijn chunk en dat van de wachtrij niet te laden. m.UploadTray is zelf al lazy (lazyWithAreas)
 * en React weigert een lazy die op een lazy uitkomt: daarom een gewone component eromheen. */
// Het belletje met meldingen (notify/Bell.tsx): een eigen chunk, de eerste lading blijft klein
const Bell = lazy(() => import("./notify/Bell"));

const UploadTray = lazy(() =>
  import("./upload/index").then((m) => {
    const Tray = m.UploadTray;
    return { default: () => <Tray /> };
  }),
);

function UploadSlot(): JSX.Element | null {
  const busy = useSyncExternalStore(uploadStatus.subscribe, uploadStatus.busy, () => false);
  if (!busy) return null;
  return (
    <ChunkBoundary>
      <Suspense fallback={null}>
        <UploadTray />
      </Suspense>
    </ChunkBoundary>
  );
}

/** De muziekbalk (music/MusicBar.tsx, M9; Keuze 37), alleen als er muziek speelt: anders hoeven
 * zijn chunk en het gebied "music" niet te laden. Hij staat buiten de pagina, dus blijft hij
 * staan (en spelen) bij navigeren. */
const MusicBar = lazyWithAreas(() => import("./music/MusicBar"), ["music"]);

function MusicBarSlot(): JSX.Element | null {
  const visible = useSyncExternalStore(musicBar.subscribe, musicBar.visible, () => false);
  if (!visible) return null;
  return (
    <ChunkBoundary>
      <Suspense fallback={null}>
        <MusicBar />
      </Suspense>
    </ChunkBoundary>
  );
}

/** De downloadbalk van Torrents rechtsonder (media/TorrentBar.tsx), voor een beheerder: zijn
 * chunk kijkt zelf of media aan staat en toont niets zolang er geen torrent bezig is. */
const TorrentBar = lazyWithAreas(() => import("./media/TorrentBar"), ["media"]);

/** De AI-assistent: een knop in de balk bovenaan, links van het belletje (plugin assistent,
 * docs/assistent.md; Jonas, 7-12). Zijn chunk en woordenboek laden alleen als de plugin aan
 * staat. */
const Assistent = lazyWithAreas(() => import("./assistent/Assistent"), ["assistent"]);

/** Jarvis (plugin jarvis, docs/jarvis.md; Jonas 13-12): de microfoonknop links van de assistent
 * (handsfree aan/uit). Alleen met de assistent erbij; chunk en woordenboek alleen als aan. */
const Jarvis = lazyWithAreas(() => import("./jarvis/JarvisSlot"), ["jarvis"]);

function JarvisSlot(): JSX.Element | null {
  const plugins = usePlugins();
  const { path } = useLocation();
  // Een gast heeft geen assistent: dan toont de knop zelf niets (bridge.ts)
  if (!plugins?.has("jarvis") || !plugins.has("assistent") || path.startsWith("/tv")) return null;
  return (
    <ChunkBoundary>
      <Suspense fallback={null}>
        <Jarvis />
      </Suspense>
    </ChunkBoundary>
  );
}

function AssistentSlot(): JSX.Element | null {
  const plugins = usePlugins();
  const on = !!plugins?.has("assistent");
  // Uit: ook niet meer meekijken bij het opstarten (api.ts, watchJson)
  useEffect(() => {
    if (plugins && !on) watchJson(null);
  }, [plugins, on]);
  if (!on) return null;
  return (
    <ChunkBoundary>
      <Suspense fallback={null}>
        <Assistent />
      </Suspense>
    </ChunkBoundary>
  );
}

/** Het belscherm van Gesprekken (plugin gesprekken): een oproep komt op elke pagina binnen en
 * loopt door als je verder klikt. Zijn chunk laadt alleen als de plugin aan staat. */
const CallHost = lazyWithAreas(() => import("./gesprekken/CallHost"), ["gesprekken"]);

function CallSlot({ setupRequired, guest }: { setupRequired: boolean; guest: boolean }): JSX.Element | null {
  const plugins = usePlugins();
  if (setupRequired || guest || !plugins?.has("gesprekken")) return null;
  return (
    <ChunkBoundary>
      <Suspense fallback={null}>
        <CallHost />
      </Suspense>
    </ChunkBoundary>
  );
}

// --- de balk bovenaan ---

function TopBar({
  user,
  section,
  setupRequired,
  onLogout,
}: {
  user: User;
  section: NavSection | null;
  setupRequired: boolean;
  onLogout: () => void;
}): JSX.Element {
  const override = useNavSectionOverride();
  const theme = useTheme();
  const guest = user.role === "guest";
  // Gedeeld met mij is een tabblad van Bestanden (Jonas 7-12); alleen gasten hebben het als tab
  const raw = override ?? section;
  const current = raw === "shared" && !guest ? "files" : raw;
  // Welke apps (plugins, media, rol): nav/apps.ts, voor het menu, de launcher en de favorieten
  const plugins = usePlugins();
  // Fase 5: Media en Muziek alleen als media aan staat (een gast: met een gedeelde bibliotheek)
  const media = showMediaNav(useMediaStatus(!setupRequired), guest);
  const brand = useBranding();
  const admin = user.role === "admin";
  const apps = useMemo(() => visibleApps({ guest, admin, media, plugins }), [guest, admin, media, plugins]);

  // Op een telefoon zit het menu achter een knop (hamburger); na een klik op een link dicht
  const [navOpen, setNavOpen] = useState(false);
  const { path } = useLocation();
  useEffect(() => setNavOpen(false), [path]);
  const here = currentApp(apps, current, path);
  const favorites = useFavorites();
  const pinned = favorites.map((id) => apps.find((a) => a.id === id)).filter((a): a is App => !!a);
  // Te smal: de favorieten eerst alleen als icoon, dan de laatste weg (nav/fit.ts)
  const bar = useRef<HTMLElement>(null);
  const fitKey = [pinned.map((a) => a.id).join(), apps.map((a) => a.id).join(), locale(), user.display_name].join("|");
  useFitFavorites(bar, fitKey);
  // Recent gebruikt (de launcher): na elke navigatie naar een app
  useEffect(() => {
    const app = appAt(apps, path);
    if (app) noteRecent(user.id, app.id);
  }, [apps, path, user.id]);

  // Sneltoetsen overal (UX 1-12): Alt+Shift+letter naar een onderdeel; ? toont ze allemaal.
  // Ctrl/Cmd+K opent de launcher met alle apps (tabbladbalk, testronde 8/12)
  useShortcuts(
    setupRequired
      ? []
      : [
          ...navKeys({ guest, admin, media, plugins }).map((k) => ({
            combo: k.combo,
            label: t("shell.nav.go", { name: t(k.label) }),
            run: () => navigate(k.to),
          })),
          { combo: "mod+k", label: t("shell.launcher.key"), allowInInput: true, run: () => setLauncher("toggle") },
        ],
  );

  const link = (a: App, tip = false, current = here?.id === a.id) => (
    <Link key={a.id} to={a.href} aria-current={current ? "page" : undefined} title={tip ? t(a.label) : undefined}>
      <Icon name={a.icon} size={20} />
      <span>{t(a.label)}</span>
    </Link>
  );

  const themes: { value: Theme; label: string }[] = [
    { value: "light", label: t("shell.theme.light") },
    { value: "dark", label: t("shell.theme.dark") },
    { value: "system", label: t("shell.theme.system") },
  ];
  // Een taal erbij = LOCALES + vertaalbestanden (docs/meertalig.md)
  const languages: { value: Locale; label: string }[] = LOCALES.map((l) => ({ value: l, label: t(`shell.language.${l}`) }));

  const items: MenuItem[] = [
    ...(setupRequired
      ? []
      : [{ id: "account", label: t("shell.account.account"), icon: "user" as const, onSelect: () => navigate("/account") }]),
    // Agenda en contacten (CalDAV/CardDAV): alleen lezen, en hoe je een app verbindt
    ...(setupRequired ? [] : [{ id: "agenda", label: t("shell.account.agenda"), icon: "list" as const, onSelect: () => navigate("/agenda") }]),
    {
      id: "theme",
      label: t("shell.account.theme"),
      icon: theme === "dark" ? "moon" : "sun",
      items: themes.map((o) => ({
        id: `theme-${o.value}`,
        label: o.label,
        checked: theme === o.value,
        radio: true,
        onSelect: () => setTheme(o.value),
      })),
    },
    {
      id: "language",
      label: t("shell.account.language"),
      icon: "language",
      items: languages.map((o) => ({
        id: `language-${o.value}`,
        label: o.label,
        checked: locale() === o.value,
        radio: true,
        onSelect: () => {
          if (o.value !== locale()) void setLocale(o.value, { account: true });
        },
      })),
    },
    {
      id: "shortcuts",
      label: t("shell.account.shortcuts"),
      icon: "keyboard",
      shortcut: "?",
      onSelect: openShortcutHelp,
    },
    { id: "tour", label: t("shell.account.tour"), icon: "info", onSelect: openTour },
    // Tabbladbalk (testronde 8/12): Beheer en de downloads van de apps uit de balk, naar hier
    ...(admin && !setupRequired
      ? [{ id: "admin", label: t("shell.nav.admin"), icon: "shield" as const, separatorBefore: true, onSelect: () => navigate("/beheer") }]
      : []),
    ...(!guest && !setupRequired && plugins?.has("apps")
      ? [{ id: "apps", label: t("shell.nav.apps"), icon: "download" as const, separatorBefore: !admin, onSelect: () => navigate("/apps") }]
      : []),
    { id: "logout", label: t("shell.account.logout"), icon: "logout", separatorBefore: true, onSelect: onLogout },
  ];

  // Op een telefoon: een onderbalk met 4 favorieten (of de gewone startpunten) en Alles
  const quick = (pinned.length > 0 ? pinned : QUICK.flatMap((id) => apps.filter((a) => a.id === id))).slice(0, 4);

  return (
    <>
    <header ref={bar} className={navOpen ? "topbar nav-open" : "topbar"}>
      {!setupRequired && (
        <button
          type="button"
          className="icon-button nav-toggle"
          aria-expanded={navOpen}
          aria-controls="hoofdmenu"
          aria-label={t("shell.nav.toggle")}
          title={t("shell.nav.toggle")}
          onClick={() => setNavOpen(!navOpen)}
        >
          <Icon name={navOpen ? "close" : "menu"} size={20} />
        </button>
      )}
      <strong className="brand">
        {brand.logo && <img className="brand-logo" src={brandingUrl("logo", brand.logo)} alt="" height="28" />}
        {t("shell.brand")}
      </strong>
      {!setupRequired && (
        <nav id="hoofdmenu" aria-label={t("shell.nav.label")}>
          {/* Zes categorieën met een mega-menu (testronde 8/12, ui/NavGroup.tsx); één onderdeel
              voor jou = gewoon een link, een lege categorie valt weg */}
          {CATEGORIES.map((cat) => {
            // Tools (Jonas 8-12): één link; de tools staan daar als tabbladen (HUBS)
            const hub = apps.find((a) => a.id === HUBS[cat]);
            if (hub) return link(hub, false, here?.cat === cat);
            return (
              <NavGroup
                key={cat}
                label={t(`shell.nav.cat.${cat}`)}
                parts={sections(apps, cat).map((part) => ({
                  key: part.sub ?? cat,
                  title: part.sub ? t(`shell.nav.sub.${part.sub}` as MessageKey) : null,
                  items: part.apps.map((a) => ({ key: a.id, node: link(a), current: here?.id === a.id })),
                }))}
              />
            );
          })}
        </nav>
      )}
      {!setupRequired && pinned.length > 0 && (
        <nav className="nav-favorites" aria-label={t("shell.nav.favorites")}>
          {pinned.map((a) => link(a, true))}
        </nav>
      )}
      <span className="spacer" />
      {!setupRequired && <AppBarSearch />}
      {!setupRequired && (
        <button
          type="button"
          className="icon-button launcher-button"
          aria-label={t("shell.launcher.open")}
          title={t("shell.launcher.openKey", { keys: formatCombo("mod+k") })}
          aria-haspopup="dialog"
          onClick={() => setLauncher(true)}
        >
          <Icon name="grid" size={20} />
        </button>
      )}
      {!setupRequired && <JarvisSlot />}
      {!setupRequired && <AssistentSlot />}
      {!setupRequired && (
        <ChunkBoundary>
          <Suspense fallback={null}>
            <Bell />
          </Suspense>
        </ChunkBoundary>
      )}
      <MenuButton
        items={items}
        label={t("shell.account.menu", { name: user.display_name })}
        className={current === "account" || current === "admin" || current === "apps" ? "current" : undefined}
      >
        {user.display_name}
      </MenuButton>
    </header>
    {!setupRequired && (
      <nav className="bottom-bar" aria-label={t("shell.nav.quick")}>
        {quick.map((a) => link(a))}
        <button type="button" aria-haspopup="dialog" onClick={() => setLauncher(true)}>
          <Icon name="grid" size={20} />
          <span>{t("shell.launcher.all")}</span>
        </button>
      </nav>
    )}
    {!setupRequired && <LauncherSlot apps={apps} userId={user.id} />}
    </>
  );
}

/** Op een telefoon zonder favorieten: deze in de onderbalk (de eerste vier die je hebt). */
const QUICK = ["bestanden", "fotos", "films", "vandaag", "gedeeld", "dashboard", "muziek", "tools"];

const Launcher = lazy(() => import("./nav/Launcher"));

/** De launcher met alle apps (nav/Launcher.tsx, een eigen chunk): pas bij het eerste openen. */
function LauncherSlot({ apps, userId }: { apps: readonly App[]; userId: string }): JSX.Element | null {
  const open = useLauncher();
  if (!open) return null;
  return (
    <ChunkBoundary>
      <Suspense fallback={null}>
        <Launcher apps={apps} userId={userId} onClose={() => setLauncher(false)} />
      </Suspense>
    </ChunkBoundary>
  );
}
