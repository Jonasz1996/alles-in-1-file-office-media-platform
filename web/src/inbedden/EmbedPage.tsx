// Ingebedde pagina's (plugins home-assistant en homepage, docs/inbedden.md; bugfixronde 8/12
// punt 18): een site van de gebruiker (Home Assistant, een eigen homepage) over de hele pagina in
// een iframe, met een knop om ze in een eigen venster te openen. Het platform logt nergens in: dat
// gebeurt in de site zelf (ook SSO daar). De CSP van de web-app laat alleen het ingevulde adres
// toe (main.web_csp); de site moet zelf inbedden toestaan.
import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { mixedContent, originOf } from "./embed";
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

export function EmbedPage({ plugin }: { plugin: "home-assistant" | "homepage" }): JSX.Element {
  const user = useCurrentUser();
  const title = plugin === "home-assistant" ? t("inbedden.ha.title") : t("inbedden.homepage.title");
  const hint = plugin === "home-assistant" ? t("inbedden.ha.hint") : t("inbedden.homepage.hint");
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [round, setRound] = useState(0);
  const [blocked, setBlocked] = useState(false);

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
