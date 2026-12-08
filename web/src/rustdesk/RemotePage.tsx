// /op-afstand (plugin rustdesk, docs/rustdesk.md): computers op afstand bedienen met RustDesk over
// je eigen server (infra/rustdesk). De instellingen om een toestel op die server te zetten (met
// kopieerknoppen), of de server antwoordt, en de webclient als de beheerder er een invulde.
import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { Button, IconButton } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import "./rustdesk.css";
import { ToolsTabs } from "../tools/ToolsTabs";

export interface RemoteStatus {
  id_server: string;
  relay_server: string;
  key: string;
  web_url: string;
  reachable: boolean;
}

/** De regels om over te nemen in RustDesk (Instellingen → Netwerk), alleen wat er is. */
export function rows(s: RemoteStatus): { key: "idServer" | "relay" | "key"; value: string }[] {
  const out: { key: "idServer" | "relay" | "key"; value: string }[] = [
    { key: "idServer", value: s.id_server },
    { key: "relay", value: s.relay_server },
    { key: "key", value: s.key },
  ];
  return out.filter((r) => r.value);
}

async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    toast(t("rustdesk.copied"), { kind: "ok" });
  } catch (e) {
    toast(errorText(e), { kind: "error" });
  }
}

export default function RemotePage(_: RouteProps): JSX.Element {
  const user = useCurrentUser();
  const [status, setStatus] = useState<RemoteStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let live = true;
    setError(null);
    api.request<RemoteStatus>("GET", "/api/v1/rustdesk").then(
      (s) => live && setStatus(s),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [tick]);

  const state = !status ? null : !status.id_server ? "unset" : status.reachable ? "ok" : "down";
  return (
    <main className="wide remote-page">
      <PageTitle
        actions={
          <Button icon="rotate" onClick={() => setTick(tick + 1)}>
            {t("rustdesk.check")}
          </Button>
        }
      >
        {t("rustdesk.title")}
      </PageTitle>
      <ToolsTabs current="op-afstand" />
      <p className="muted">{t("rustdesk.intro")}</p>
      {error && <p role="alert">{error}</p>}
      {!status && !error && <Spinner />}
      {status && (
        <section className="remote-card" aria-live="polite">
          <p className={`remote-state remote-${state}`}>
            <Icon name={state === "ok" ? "check" : "warning"} size={20} /> {t(`rustdesk.state.${state ?? "unset"}`)}
          </p>
          {state === "unset" &&
            (user?.role === "admin" ? (
              <p>
                <Link to="/beheer/plugins">{t("rustdesk.setUp")}</Link>
              </p>
            ) : (
              <p className="muted">{t("rustdesk.askAdmin")}</p>
            ))}
          {rows(status).length > 0 && (
            <dl className="remote-rows">
              {rows(status).map((r) => (
                <div key={r.key}>
                  <dt>{t(`rustdesk.rows.${r.key}`)}</dt>
                  <dd>
                    <code>{r.value}</code>
                    <IconButton icon="copy" label={t("rustdesk.copy")} onClick={() => void copy(r.value)} />
                  </dd>
                </div>
              ))}
            </dl>
          )}
          <p className="media-actions">
            {status.web_url && (
              <a className="btn primary" href={status.web_url} target="rustdesk-web" rel="noopener noreferrer">
                <Icon name="fullscreen" size={16} />
                {t("rustdesk.web")}
              </a>
            )}
            <a className="btn" href="https://rustdesk.com/download" target="_blank" rel="noopener noreferrer">
              <Icon name="download" size={16} />
              {t("rustdesk.download")}
            </a>
          </p>
        </section>
      )}
      <section className="remote-help">
        <h2>{t("rustdesk.howTitle")}</h2>
        <ol>
          <li>{t("rustdesk.how1")}</li>
          <li>{t("rustdesk.how2")}</li>
          <li>{t("rustdesk.how3")}</li>
        </ol>
      </section>
    </main>
  );
}
