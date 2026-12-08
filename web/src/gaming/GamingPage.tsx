// /gaming (plugin gaming, docs/gaming.md): spellen streamen van je Sunshine-pc's naar de browser
// met Moonlight Web, een losse container (infra/gaming). Deze pagina toont of Moonlight Web
// antwoordt en opent het in een eigen venster (geen iframe: de CSP is vast en een http-adres in
// het LAN mag niet in een https-pagina).
import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { GamesTabs } from "../games/GamesTabs";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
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

export default function GamingPage(_: RouteProps): JSX.Element {
  const user = useCurrentUser();
  const [status, setStatus] = useState<GamingStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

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
  }, [tick]);

  const state = status ? stateOf(status) : null;
  return (
    <main className="wide gaming-page">
      <PageTitle
        actions={
          <Button icon="rotate" onClick={() => setTick(tick + 1)}>
            {t("gaming.check")}
          </Button>
        }
      >
        {t("gaming.title")}
      </PageTitle>
      <GamesTabs current="stream" />
      <p className="muted">{t("gaming.intro")}</p>
      {error && <p role="alert">{error}</p>}
      {!status && !error && <Spinner />}
      {status && (
        <section className="gaming-card" aria-live="polite">
          <p className={`gaming-state gaming-${state}`}>
            <Icon name={state === "ok" ? "check" : "warning"} size={20} /> {t(`gaming.state.${state ?? "unset"}`)}
          </p>
          {state === "unset" &&
            (user?.role === "admin" ? (
              <p>
                <Link to="/beheer/plugins">{t("gaming.setUp")}</Link>
              </p>
            ) : (
              <p className="muted">{t("gaming.askAdmin")}</p>
            ))}
          {status.url && (
            <p>
              <a className="btn primary gaming-play" href={status.url} target="moonlight-web" rel="noopener noreferrer" data-play="">
                <Icon name="play" size={20} />
                {t("gaming.play")}
              </a>
            </p>
          )}
          {status.url && <p className="muted gaming-url">{status.url}</p>}
        </section>
      )}
      <section className="gaming-help">
        <h2>{t("gaming.howTitle")}</h2>
        <ol>
          <li>{t("gaming.how1")}</li>
          <li>{t("gaming.how2")}</li>
          <li>{t("gaming.how3")}</li>
          <li>{t("gaming.how4")}</li>
        </ol>
        <p className="muted">{t("gaming.outside")}</p>
      </section>
    </main>
  );
}
