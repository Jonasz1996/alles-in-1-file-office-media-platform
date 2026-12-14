// /apps (fase 11, stap 9): de downloadpagina voor de client-apps. Nu de app voor de LG webOS-tv
// (het .ipk maakt de server zelf, met het adres van dit platform erin); Android en later Windows
// en Linux staan erbij als "later" tot een beheerder het bestand in de map apps van de data legt.
// De API: GET /api/v1/apps. Downloaden gaat met het token (fetch), dus via een blob.

import { type JSX, useEffect, useState } from "react";
import { api, formatBytes, formatDate } from "../api";
import { useCurrentUser } from "../currentUser";
import { errorText, t } from "../i18n";
import { usePlugins } from "../plugins";
import type { RouteProps } from "../router";
import { Button } from "../ui/Button";
import { PageTitle } from "../ui/PageTitle";
import { toast } from "../ui/toast";

interface ClientApp {
  id: string;
  platform: "webos" | "android" | "windows" | "linux" | "linuxarm" | "macos" | "ios";
  state: "ready" | "later" | "web";
  version: string | null;
  file: string | null;
  size: number | null;
  fetched_at?: string | null;
  // Kanaal stabiel (14/12): tags clients-v*; `file` en `version` zijn dan het kanaal test
  stable_version?: string | null;
  stable_file?: string | null;
}

// "0.8.1+70" (Android: versie + versionCode) → "0.8.1 (70)"
function showVersion(v: string): string {
  const [name, code] = v.split("+");
  return code ? `${name} (${code})` : name;
}

// De laatste ronde van het ophalen (alleen voor een beheerder): GET /api/v1/apps/status
interface FetchStatus {
  at: string | null;
  error: string | null;
}

async function download(file: string | null | undefined): Promise<void> {
  if (!file) return;
  const res = await api.rawRequest(file);
  const name =
    /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ??
    file.split("?")[0].split("/").pop() ??
    "app";
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

// Platformen met uitleg in stappen: about.apps.<platform>.step1 … stepN
const STEPS: Partial<Record<ClientApp["platform"], number>> = { webos: 4, linuxarm: 3, macos: 3, ios: 3 };

function Steps({ platform }: { platform: ClientApp["platform"] }): JSX.Element | null {
  const count = STEPS[platform];
  if (!count) return null;
  return (
    <ol className="apps-steps">
      {Array.from({ length: count }, (_, i) => (
        <li key={i}>{t(`about.apps.${platform}.step${i + 1}` as Parameters<typeof t>[0])}</li>
      ))}
    </ol>
  );
}

export default function AppsPage(props: RouteProps): JSX.Element {
  // De client-apps zijn een plugin (standaard aan): uit = een uitleg
  const plugins = usePlugins();
  if (plugins !== null && !plugins.has("apps")) {
    return (
      <main className="wide">
        <PageTitle>{t("about.apps.title")}</PageTitle>
        <p className="muted">{t("about.apps.off")}</p>
      </main>
    );
  }
  return <Apps {...props} />;
}

function Apps(_: RouteProps): JSX.Element {
  const [apps, setApps] = useState<ClientApp[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const admin = useCurrentUser()?.role === "admin";
  const [status, setStatus] = useState<FetchStatus | null>(null);

  function loadStatus() {
    if (!admin) return;
    api
      .request<FetchStatus>("GET", "/api/v1/apps/status")
      .then(setStatus)
      .catch(() => setStatus(null));
  }

  async function refresh() {
    setBusy("refresh");
    try {
      setApps(await api.request<ClientApp[]>("POST", "/api/v1/apps/refresh"));
      toast(t("about.apps.refreshed"), { kind: "ok" });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(null);
      loadStatus();
    }
  }

  useEffect(() => {
    api
      .request<ClientApp[]>("GET", "/api/v1/apps")
      .then(setApps)
      .catch((e) => setError(errorText(e)));
    loadStatus();
  }, [admin]);

  async function get(app: ClientApp, file: string | null | undefined, key: string) {
    setBusy(key);
    try {
      await download(file);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(null);
    }
  }

  return (
    <main className="page about-page" data-apps="">
      <PageTitle>{t("about.apps.title")}</PageTitle>
      <p>{t("about.apps.intro")}</p>
      {admin && (
        <p>
          <Button busy={busy === "refresh"} onClick={() => void refresh()}>
            {t("about.apps.refresh")}
          </Button>{" "}
          <span className="muted">{t("about.apps.refreshHint")}</span>
        </p>
      )}
      {admin && status?.at && (
        <p className="muted" data-apps-status="">
          {t("about.apps.lastRound", { date: formatDate(status.at) })}
          {status.error ? ` ${t("about.apps.lastError", { error: status.error })}` : ""}
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      {apps?.map((app) => (
        <section key={app.id} aria-labelledby={`apps-${app.id}`} data-app={app.id}>
          <h2 id={`apps-${app.id}`}>{t(`about.apps.${app.platform}.name`)}</h2>
          <p className="muted">{t(`about.apps.${app.platform}.text`)}</p>
          {app.state === "web" ? (
            <Steps platform={app.platform} />
          ) : app.state === "ready" ? (
            <>
              {app.stable_file && (
                <p>
                  <Button
                    variant="primary"
                    busy={busy === `${app.id}-stabiel`}
                    onClick={() => void get(app, app.stable_file, `${app.id}-stabiel`)}
                  >
                    {t("about.apps.downloadStable")}
                  </Button>{" "}
                  <span className="muted">
                    {app.stable_version ? t("about.apps.version", { version: showVersion(app.stable_version) }) : ""}
                  </span>
                </p>
              )}
              <p>
                <Button
                  variant={app.stable_file ? "default" : "primary"}
                  busy={busy === app.id}
                  onClick={() => void get(app, app.file, app.id)}
                >
                  {app.stable_file ? t("about.apps.downloadTest") : t("about.apps.download")}
                </Button>{" "}
                <span className="muted">
                  {app.version ? t("about.apps.version", { version: showVersion(app.version) }) : ""}
                  {app.size ? ` ${formatBytes(app.size)}` : ""}
                  {admin && app.fetched_at ? ` ${t("about.apps.fetched", { date: formatDate(app.fetched_at) })}` : ""}
                </span>
              </p>
              <Steps platform={app.platform} />
            </>
          ) : (
            <p className="muted">{t("about.apps.later")}</p>
          )}
        </section>
      ))}
    </main>
  );
}
