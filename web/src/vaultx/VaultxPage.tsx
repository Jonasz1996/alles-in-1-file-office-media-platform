// /vaultx (plugin vaultx, docs/vaultx.md): de snapshots die VaultX op media zette, en de viewer
// van VaultX. De viewer opent in een eigen venster met een getekend adres; de server geeft hem
// Content-Security-Policy: sandbox (de HTML komt van VaultX, niet van het platform).
import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { EmptyState } from "../ui/EmptyState";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { ToolsTabs } from "../tools/ToolsTabs";

export interface Snapshot {
  id: string;
  size: number;
  created_at: string | null;
  instance: string | null;
  head: { version?: string; counts?: Record<string, number> } | null;
}

/** De laatste poging van VaultX (bugfixronde 8/12 punt 12): ook een geweigerde. */
export interface VaultxAttempt {
  at: string;
  ok: boolean;
  what: string;
  error: string | null;
}

export interface VaultxStatus {
  snapshots: Snapshot[];
  viewer: boolean;
  viewer_url: string | null;
  download_url: string | null;
  last?: VaultxAttempt | null;
}

/** De regel over de laatste poging: wanneer, wat, en gelukt of geweigerd met de reden. */
export function attemptText(a: VaultxAttempt): string {
  const when = fmt.dateTime(new Date(a.at));
  return a.ok
    ? t("vaultx.lastOk", { when, what: a.what })
    : t("vaultx.lastFailed", { when, what: a.what, error: a.error ?? "" });
}

/** "20261207T101500Z" → een Date (de id is het tijdstip in UTC). */
export function dateOfId(id: string): Date | null {
  const m = /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z$/.exec(id);
  return m ? new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6])) : null;
}

export default function VaultxPage(_: RouteProps): JSX.Element {
  const user = useCurrentUser();
  const [status, setStatus] = useState<VaultxStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api.request<VaultxStatus>("GET", "/api/v1/vaultx").then(
      (s) => live && setStatus(s),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, []);

  return (
    <main className="wide">
      <PageTitle>{t("vaultx.title")}</PageTitle>
      <ToolsTabs current="vaultx" />
      <p className="muted">{t("vaultx.intro")}</p>
      {error && <p role="alert">{error}</p>}
      {!status && !error && <Spinner />}
      {status?.last && (
        <p className={status.last.ok ? "muted" : "error"} data-last-attempt="">
          <Icon name={status.last.ok ? "check" : "warning"} size={16} /> {attemptText(status.last)}
        </p>
      )}
      {status && !status.snapshots.length && (
        <EmptyState icon="shield" title={t("vaultx.none")}>
          <p>{t("vaultx.noneText")}</p>
          {user?.role === "admin" && <Link to="/beheer/plugins">{t("vaultx.setUp")}</Link>}
        </EmptyState>
      )}
      {status && status.snapshots.length > 0 && (
        <>
          <p className="row">
            {status.viewer_url ? (
              <a className="btn primary" href={status.viewer_url} target="vaultx-viewer" rel="noopener noreferrer" data-viewer="">
                <Icon name="shield" size={20} />
                {t("vaultx.open")}
              </a>
            ) : (
              <span className="muted">{t("vaultx.noViewer")}</span>
            )}{" "}
            {status.download_url && (
              <a className="btn" href={status.download_url} download="">
                <Icon name="download" size={20} />
                {t("vaultx.download")}
              </a>
            )}
          </p>
          <table className="table">
            <caption className="sr-only">{t("vaultx.list")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("vaultx.created")}</th>
                <th scope="col">{t("vaultx.instance")}</th>
                <th scope="col">{t("vaultx.version")}</th>
                <th scope="col">{t("vaultx.items")}</th>
                <th scope="col">{t("vaultx.notes")}</th>
                <th scope="col">{t("vaultx.size")}</th>
              </tr>
            </thead>
            <tbody>
              {status.snapshots.map((s) => {
                const when = dateOfId(s.id);
                return (
                  <tr key={s.id}>
                    <td>{when ? fmt.dateTime(when) : s.id}</td>
                    <td>{s.instance ?? ""}</td>
                    <td>{s.head?.version ?? ""}</td>
                    <td>{s.head?.counts?.items ?? ""}</td>
                    <td>{s.head?.counts?.notes ?? ""}</td>
                    <td>{fmt.bytes(s.size)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </>
      )}
    </main>
  );
}
