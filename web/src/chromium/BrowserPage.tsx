// /browser (plugin chromium, docs/browser.md): één Chromium in een container (infra/browser), van
// overal te gebruiken in dezelfde sessie. De browser staat op een eigen adres, een andere origin
// dan het platform (zie api/app/chromium/__init__.py): deze pagina haalt een ticket en opent dat
// adres in een eigen venster, waar het ticket het cookie van dat adres wordt. Volledig scherm
// doet de browser zelf (de knop in zijn zijbalk, of F11).
import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import "./chromium.css";

export interface ChromiumStatus {
  address: string;
  state: "unset" | "down" | "auth" | "ok";
}

const WINDOW = "platform-browser";

/** Het venster openen vóór het ticket er is (anders houdt de pop-upblokker het tegen), zonder
 * opener: de pagina's op het adres van de browser kunnen dit venster dan niet aansturen. */
export function openWindow(open: (url: string, target: string) => Window | null): Window | null {
  const w = open("about:blank", WINDOW);
  if (w) w.opener = null;
  return w;
}

export default function BrowserPage(_: RouteProps): JSX.Element {
  const [status, setStatus] = useState<ChromiumStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [blocked, setBlocked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let live = true;
    setError(null);
    api.request<ChromiumStatus>("GET", "/api/v1/chromium").then(
      (s) => live && setStatus(s),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [tick]);

  async function open(here: boolean): Promise<void> {
    setError(null);
    setBlocked(false);
    const w = here ? null : openWindow((url, target) => window.open(url, target));
    if (!here && !w) {
      setBlocked(true);
      return;
    }
    setBusy(true);
    try {
      const { url } = await api.request<{ url: string }>("POST", "/api/v1/chromium/ticket");
      if (w) w.location.href = url;
      else window.location.assign(url);
    } catch (e) {
      w?.close();
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const state = status?.state;
  return (
    <main className="wide chromium-page">
      <PageTitle
        actions={
          <Button icon="rotate" onClick={() => setTick(tick + 1)}>
            {t("chromium.check")}
          </Button>
        }
      >
        {t("chromium.title")}
      </PageTitle>
      <p className="muted">{t("chromium.intro")}</p>
      {error && <p role="alert">{error}</p>}
      {!status && !error && <Spinner />}
      {status && state && (
        <section className="chromium-card" aria-live="polite">
          <p className={`chromium-state chromium-${state}`}>
            <Icon name={state === "ok" ? "check" : "warning"} size={20} /> {t(`chromium.state.${state}`)}
          </p>
          {state === "unset" ? (
            <p>
              <Link to="/beheer/plugins">{t("chromium.setUp")}</Link>
            </p>
          ) : (
            <p className="chromium-actions">
              <Button variant="primary" icon="fullscreen" busy={busy} onClick={() => void open(false)} data-open="">
                {t("chromium.open")}
              </Button>
              {blocked && (
                <Button variant="link" onClick={() => void open(true)}>
                  {t("chromium.here")}
                </Button>
              )}
            </p>
          )}
          {blocked && <p role="alert">{t("chromium.blocked")}</p>}
          {status.address && <p className="muted chromium-address">{status.address}</p>}
        </section>
      )}
      <section className="chromium-help">
        <h2>{t("chromium.howTitle")}</h2>
        <ol>
          <li>{t("chromium.how1")}</li>
          <li>{t("chromium.how2")}</li>
          <li>{t("chromium.how3")}</li>
          <li>{t("chromium.how4")}</li>
        </ol>
        <p className="muted">{t("chromium.only")}</p>
      </section>
    </main>
  );
}
