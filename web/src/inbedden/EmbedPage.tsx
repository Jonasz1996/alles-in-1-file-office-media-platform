// Ingebedde pagina's (plugins home-assistant en homepage, docs/inbedden.md; bugfixronde 8/12
// punt 18): een site van de gebruiker (Home Assistant, een eigen homepage) over de hele pagina in
// een iframe, met een knop om ze in een eigen venster te openen. Het platform logt nergens in: dat
// gebeurt in de site zelf (ook SSO daar). De CSP van de web-app laat alleen het ingevulde adres
// toe (main.web_csp); de site moet zelf inbedden toestaan.
//
// Home Assistant: de knop Inloggen opent de login in een apart venster (Jonas 8-12). Authentik
// weigert bewust ingebed te worden (X-Frame-Options DENY), dus de SSO-knop van Home Assistant
// werkt niet binnen het kader. Venster en kader zitten op dezelfde site en delen dus de login van
// Home Assistant: is het venster dicht (of zegt de helper van Home Assistant dat de login klaar is,
// infra/home-assistant/platform-popup.js), dan herlaadt het kader en is Home Assistant er.
import { type JSX, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { isLoginDone, LOGIN_WINDOW, mixedContent, originOf, popupFeatures } from "./embed";
import "./inbedden.css";

const EMBED_RELOAD = "platform-embed-reload";

// De site draait in haar eigen origin (scripts, inloggen, formulieren, pop-ups en downloads
// werken), maar mag het tabblad van het platform niet zomaar wegnavigeren: alleen na een klik
// van de gebruiker (een link met target _top op een eigen homepage).
const SANDBOX =
  "allow-scripts allow-same-origin allow-forms allow-popups allow-popups-to-escape-sandbox allow-downloads allow-modals allow-top-navigation-by-user-activation";

/** Eén keer herladen per 30 s (zoals App.reloadOnce): daarna blijft de melding staan. */
function reloadOnce(): boolean {
  try {
    const last = Number(sessionStorage.getItem(EMBED_RELOAD) ?? 0);
    if (Date.now() - last < 30_000) return false;
    sessionStorage.setItem(EMBED_RELOAD, String(Date.now()));
  } catch {
    return false;
  }
  window.location.reload();
  return true;
}

/** Het inlogvenster van Home Assistant. open() opent het; daarna herlaadt `reload` het kader:
 * - zegt de helper van Home Assistant dat de login klaar is: media sluit het venster;
 * - gaat het venster dicht;
 * - kom je terug naar media terwijl het nog open staat.
 * "Dicht" zonder dat media net de focus terugkreeg kan ook betekenen dat de login langs een site
 * met Cross-Origin-Opener-Policy ging (de SSO-login): het venster bestaat dan nog, maar media
 * ziet het niet meer. Daarom herlaadt het kader dan ook de eerstvolgende keer dat je terugkomt
 * naar media (binnen 10 minuten). */
function useLoginWindow(url: string | null, reload: () => void): { open(): void; waiting: boolean } {
  const popup = useRef<Window | null>(null);
  const [waiting, setWaiting] = useState(false);
  const focusedAt = useRef(0);
  const armedUntil = useRef(0);

  useEffect(() => {
    if (!url) return;
    const origin = originOf(url);
    const onFocus = () => {
      focusedAt.current = Date.now();
      if (popup.current) {
        reload();
      } else if (Date.now() < armedUntil.current) {
        armedUntil.current = 0;
        reload();
      }
    };
    const onMessage = (e: MessageEvent) => {
      if (!isLoginDone(e, origin)) return;
      const w = popup.current;
      popup.current = null;
      armedUntil.current = 0;
      w?.close();
      setWaiting(false);
      reload();
    };
    window.addEventListener("focus", onFocus);
    window.addEventListener("message", onMessage);
    return () => {
      window.removeEventListener("focus", onFocus);
      window.removeEventListener("message", onMessage);
    };
  }, [url, reload]);

  useEffect(() => {
    if (!waiting) return;
    const timer = window.setInterval(() => {
      const w = popup.current;
      if (w && !w.closed) return;
      popup.current = null;
      setWaiting(false);
      if (w && Date.now() - focusedAt.current > 1000) armedUntil.current = Date.now() + 600_000;
      reload();
    }, 250);
    return () => window.clearInterval(timer);
  }, [waiting, reload]);

  const open = useCallback(() => {
    if (!url) return;
    const w = window.open(url, LOGIN_WINDOW, popupFeatures(520, 720));
    if (!w) {
      toast(t("inbedden.ha.popupBlocked"), { kind: "error" });
      return;
    }
    w.focus();
    popup.current = w;
    setWaiting(true);
  }, [url]);

  return { open, waiting };
}

export function EmbedPage({ plugin }: { plugin: "home-assistant" | "homepage" }): JSX.Element {
  const user = useCurrentUser();
  const title = plugin === "home-assistant" ? t("inbedden.ha.title") : t("inbedden.homepage.title");
  const hint = plugin === "home-assistant" ? t("inbedden.ha.hint") : t("inbedden.homepage.hint");
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [round, setRound] = useState(0);
  const [blocked, setBlocked] = useState(false);
  // Herladen na het inlogvenster: wat vlak na elkaar komt (venster dicht, focus terug, bericht van
  // de helper) wordt één keer herladen
  const pending = useRef(0);
  const reload = useCallback(() => {
    if (pending.current) return;
    pending.current = window.setTimeout(() => {
      pending.current = 0;
      setRound((r) => r + 1);
    }, 300);
  }, []);
  useEffect(() => {
    const timer = pending;
    return () => window.clearTimeout(timer.current);
  }, []);
  const login = useLoginWindow(plugin === "home-assistant" ? url : null, reload);

  useEffect(() => {
    let live = true;
    api.request<{ url: string }>("GET", `/api/v1/${plugin}`).then(
      (r) => live && setUrl(r.url),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [plugin]);

  // De CSP hoort bij het geladen document: wie de plugin net aanzette of het adres wijzigde, heeft
  // in dit tabblad nog de oude, zonder dit adres in frame-src. Blokkeert de browser het frame
  // daarom, dan één keer herladen: de server geeft dan de nieuwe CSP (main.web_csp).
  useEffect(() => {
    const origin = url ? originOf(url) : "";
    if (!origin) return;
    const onViolation = (e: SecurityPolicyViolationEvent) => {
      const directive = e.effectiveDirective || e.violatedDirective;
      if (!directive.startsWith("frame-src") && !directive.startsWith("child-src")) return;
      if (originOf(e.blockedURI) !== origin) return;
      if (!reloadOnce()) setBlocked(true);
    };
    document.addEventListener("securitypolicyviolation", onViolation);
    return () => document.removeEventListener("securitypolicyviolation", onViolation);
  }, [url]);

  return (
    <main className="wide embed-page">
      <PageTitle
        actions={
          url ? (
            <>
              {plugin === "home-assistant" && (
                <Button icon="user" variant="primary" onClick={login.open}>
                  {t("inbedden.ha.login")}
                </Button>
              )}
              <Button icon="rotate" onClick={() => setRound(round + 1)}>
                {t("inbedden.reload")}
              </Button>
              <a className="btn" href={url} target="_blank" rel="noopener noreferrer">
                <Icon name="link" size={16} /> {t("inbedden.open")}
              </a>
            </>
          ) : undefined
        }
      >
        {title}
      </PageTitle>
      {error && <p role="alert">{error}</p>}
      {url === null && !error && <Spinner />}
      {url === "" &&
        (user?.role === "admin" ? (
          <p>
            {t("inbedden.unset")} <Link to={`/beheer/plugins#plugin-${plugin}`}>{t("inbedden.setUp")}</Link>
          </p>
        ) : (
          <p className="muted">
            {t("inbedden.unset")} {t("inbedden.askAdmin")}
          </p>
        ))}
      {url && mixedContent(url) && <p role="alert">{t("inbedden.mixed")}</p>}
      {blocked && <p role="alert">{t("inbedden.blocked")}</p>}
      {login.waiting && (
        <p role="status" className="embed-waiting">
          {t("inbedden.ha.waiting")}
        </p>
      )}
      {url && (
        <>
          <iframe
            key={round}
            className="embed-frame"
            src={url}
            title={t("inbedden.frame", { name: title })}
            referrerPolicy="no-referrer"
            allow="fullscreen"
            sandbox={SANDBOX}
          />
          <p className="muted embed-hint">{hint}</p>
        </>
      )}
    </main>
  );
}
