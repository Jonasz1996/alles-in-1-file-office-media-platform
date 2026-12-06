// /sso?r=…: een andere app (bv. Home Assistant) vraagt om in te loggen met je platform-account
// (plugin "sso-apps", docs/sso-apps.md). Wie niet is ingelogd, ziet eerst de gewone login (met
// 2FA) op dit adres; daarna deze pagina. "Doorgaan" vraagt de code en stuurt je terug naar de app.
import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { errorText, t } from "../i18n";
import type { RouteProps } from "../router";
import { Button } from "../ui/Button";
import { PageTitle } from "../ui/PageTitle";

interface RequestInfo {
  client: string;
  allowed: boolean;
  redirect_host: string;
}

/** De aanvraag uit het adres (?r=…), of null. */
export function requestParam(search: string): string | null {
  const r = new URLSearchParams(search).get("r");
  return r && r.length < 8000 ? r : null;
}

export default function SsoPage(_: RouteProps): JSX.Element {
  const user = useCurrentUser();
  const r = requestParam(window.location.search);
  const [info, setInfo] = useState<RequestInfo | null>(null);
  const [error, setError] = useState<string | null>(r ? null : t("account.ssoApp.missing"));
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!r) return;
    api
      .request<RequestInfo>("POST", "/api/v1/sso/request", { r })
      .then(setInfo)
      .catch((e: unknown) => setError(errorText(e)));
  }, [r]);

  async function go() {
    setBusy(true);
    try {
      const out = await api.request<{ redirect: string }>("POST", "/api/v1/sso/authorize", { r });
      window.location.assign(out.redirect);
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  return (
    <main className="sso-page">
      <PageTitle>{t("account.ssoApp.title")}</PageTitle>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {!error && !info && <p>{t("common.loading")}</p>}
      {info && !info.allowed && <p role="alert">{t("account.ssoApp.notAllowed", { client: info.client })}</p>}
      {info && info.allowed && (
        <>
          <p>{t("account.ssoApp.ask", { client: info.client })}</p>
          <p className="muted">
            {t("account.ssoApp.as", { name: user?.display_name ?? "", email: user?.email ?? "", host: info.redirect_host })}
          </p>
          <p>
            <Button variant="primary" busy={busy} onClick={() => void go()}>
              {busy ? t("account.ssoApp.busy") : t("account.ssoApp.go", { client: info.client })}
            </Button>{" "}
            <Button variant="ghost" onClick={() => window.history.back()}>
              {t("account.ssoApp.cancel")}
            </Button>
          </p>
        </>
      )}
    </main>
  );
}
