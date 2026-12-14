// /gaming (plugin gaming, docs/gaming.md): spellen streamen van je Sunshine-pc's naar de browser
// met Moonlight Web, een losse container (infra/gaming).
//
// Jonas 8-12: Moonlight Web staat ingebed in de pagina (iframe), met de knop Volledig scherm. De
// aanvulling van het platform in de container (infra/gaming/platform/platform.js) zet de muis
// standaard op Relative en het scherm vol bij de eerste klik in het beeld (de muis zit dan vast),
// en opent een spel in hetzelfde kader. Toetsen als Esc en Alt+Tab naar het spel sturen
// (Keyboard Lock) kan alleen het bovenste venster: Moonlight Web vraagt dat met een bericht, en
// deze pagina doet het voor hem zolang het scherm vol staat.
//
// Kan het niet ingebed (een http-adres in een https-pagina, of een andere site dan media: daar
// kan Moonlight Web zijn login niet bewaren), dan zegt de pagina waarom en blijft de knop om
// Moonlight Web in een eigen venster te openen.
import { type JSX, type RefObject, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { GamesTabs } from "../games/GamesTabs";
import { errorText, t } from "../i18n";
import { originOf } from "../inbedden/embed";
import { useFrameBlocked } from "../inbedden/useFrameBlocked";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { ALLOW, embedMode, frameMessage, keyboardLock, SANDBOX } from "./frame";
import "./gaming.css";

export interface GamingStatus {
  url: string;
  reachable: boolean;
}

/** Waarom de knop er (niet) is: "unset" (geen adres), "down" (antwoordt niet) of "ok". */
export function stateOf(s: GamingStatus): "unset" | "down" | "ok" {
  if (!s.url) return "unset";
  return s.reachable ? "ok" : "down";
}

/** Zo lang na het laden van het kader mag de aanvulling van het platform zich melden. */
const HELLO_WAIT_MS = 3000;

function GamingFrame({
  url,
  reachable,
  frame,
}: {
  url: string;
  reachable: boolean;
  frame: RefObject<HTMLIFrameElement | null>;
}): JSX.Element {
  const origin = originOf(url);
  const blocked = useFrameBlocked(url);
  // Meldt de aanvulling (platform.js) zich? Zonder opent Moonlight Web een spel in een nieuw
  // tabblad: dan vraagt de pagina om de container bij te werken.
  const [helper, setHelper] = useState<"wait" | "yes" | "no">("wait");
  const timer = useRef(0);

  useEffect(() => {
    if (!origin) return;
    const keyboard = keyboardLock();
    let locked = false;
    const unlock = () => {
      if (locked) keyboard?.unlock?.();
      locked = false;
    };
    const onMessage = (e: MessageEvent) => {
      if (e.origin !== origin || e.source !== frame.current?.contentWindow) return;
      const msg = frameMessage(e.data);
      if (msg?.kind === "hello") {
        setHelper("yes");
      } else if (msg?.kind === "lock" && keyboard?.lock && document.fullscreenElement) {
        locked = true;
        keyboard.lock(msg.keys).catch(() => undefined);
      }
    };
    const onFullscreen = () => {
      if (!document.fullscreenElement) unlock();
    };
    window.addEventListener("message", onMessage);
    document.addEventListener("fullscreenchange", onFullscreen);
    return () => {
      window.removeEventListener("message", onMessage);
      document.removeEventListener("fullscreenchange", onFullscreen);
      window.clearTimeout(timer.current);
      unlock();
    };
  }, [origin, frame]);

  const onLoad = () => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setHelper((h) => (h === "wait" ? "no" : h)), HELLO_WAIT_MS);
  };

  return (
    <>
      {blocked && <p role="alert">{t("gaming.blocked")}</p>}
      <iframe
        ref={frame}
        className="gaming-frame"
        src={url}
        title={t("gaming.frame")}
        referrerPolicy="no-referrer"
        allow={ALLOW}
        sandbox={SANDBOX}
        onLoad={onLoad}
      />
      <p className="muted gaming-hint">{t("gaming.hint")}</p>
      {helper === "no" && reachable && <p className="muted gaming-hint">{t("gaming.noHelper")}</p>}
    </>
  );
}

export default function GamingPage(_: RouteProps): JSX.Element {
  const user = useCurrentUser();
  const [status, setStatus] = useState<GamingStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [round, setRound] = useState(0);
  const frame = useRef<HTMLIFrameElement>(null);

  useEffect(() => {
    let live = true;
    setError(null);
    api.request<GamingStatus>("GET", "/api/v1/gaming").then(
      (s) => live && setStatus(s),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [round]);

  const state = status ? stateOf(status) : null;
  const url = status?.url ?? "";
  const mode = url ? embedMode(url) : null;
  const embedded = mode === "frame";

  const fullscreen = () => {
    const el = frame.current;
    if (!el) return;
    el.requestFullscreen({ navigationUI: "hide" }).then(
      () => el.focus(),
      () => toast(t("gaming.fullscreenFailed"), { kind: "error" }),
    );
  };

  return (
    <main className={embedded ? "wide gaming-page gaming-embedded" : "wide gaming-page"}>
      <PageTitle
        actions={
          <>
            {embedded && (
              <Button icon="fullscreen" variant="primary" onClick={fullscreen}>
                {t("gaming.fullscreen")}
              </Button>
            )}
            <Button icon="rotate" onClick={() => setRound(round + 1)}>
              {embedded ? t("gaming.reload") : t("gaming.check")}
            </Button>
            {embedded && (
              <a className="btn" href={url} target="moonlight-web" rel="noopener noreferrer">
                <Icon name="link" size={16} /> {t("gaming.own")}
              </a>
            )}
          </>
        }
      >
        {t("gaming.title")}
      </PageTitle>
      <GamesTabs current="stream" />
      {error && <p role="alert">{error}</p>}
      {!status && !error && <Spinner />}
      {status && embedded && state === "down" && (
        <p role="status" className="gaming-state gaming-down">
          <Icon name="warning" size={20} /> {t("gaming.state.down")}
        </p>
      )}
      {status && embedded && <GamingFrame key={round} url={url} reachable={status.reachable} frame={frame} />}
      {status && !embedded && (
        <section className="gaming-card" aria-live="polite">
          <p className={`gaming-state gaming-${state}`}>
            <Icon name={state === "ok" ? "check" : "warning"} size={20} /> {t(`gaming.state.${state ?? "unset"}`)}
          </p>
          {state === "unset" &&
            (user?.role === "admin" ? (
              <p>
                <Link to="/beheer/plugins#plugin-gaming">{t("gaming.setUp")}</Link>
              </p>
            ) : (
              <p className="muted">{t("gaming.askAdmin")}</p>
            ))}
          {mode === "mixed" && <p>{t("gaming.mixed")}</p>}
          {mode === "site" && <p>{t("gaming.site")}</p>}
          {url && (
            <p>
              <a
                className="btn primary gaming-play"
                href={url}
                target="moonlight-web"
                rel="noopener noreferrer"
                data-play=""
              >
                <Icon name="play" size={20} />
                {t("gaming.play")}
              </a>
            </p>
          )}
          {url && <p className="muted gaming-url">{url}</p>}
        </section>
      )}
      <details className="gaming-help" open={!embedded}>
        <summary>{t("gaming.howTitle")}</summary>
        <p className="muted">{t("gaming.intro")}</p>
        <ol>
          <li>{t("gaming.how1")}</li>
          <li>{embedded ? t("gaming.how2") : t("gaming.how2Own")}</li>
          <li>{t("gaming.how3")}</li>
          <li>{t("gaming.how4")}</li>
        </ol>
        <p className="muted">{t("gaming.outside")}</p>
      </details>
    </main>
  );
}
