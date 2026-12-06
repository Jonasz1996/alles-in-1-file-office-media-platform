// Beheer → Plugins → Inloggen bij andere apps (docs/sso-apps.md): welke apps met een
// platform-account mogen inloggen (OpenID Connect). De API staat in api/app/routers/sso.py. Een
// eigen chunk: laadt alleen als je de kaart van de plugin openklapt.
import { type FormEvent, type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";

const URL = "/api/v1/admin/sso";

type Who = "users" | "admins";

export interface SsoClient {
  id: string;
  name: string;
  redirect_uris: string[];
  who: Who;
  created_at: string;
}

interface SsoAdmin {
  issuer: string;
  discovery: string;
  clients: SsoClient[];
}

interface Draft {
  id: string | null;
  name: string;
  redirects: string;
  who: Who;
}

const EMPTY: Draft = { id: null, name: "", redirects: "", who: "users" };

/** De terugkeeradressen uit het tekstvak: één per regel, lege regels weg. */
export function redirectLines(text: string): string[] {
  return text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
}

export default function SsoApps(): JSX.Element {
  const [data, setData] = useState<SsoAdmin | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [secret, setSecret] = useState<{ id: string; secret: string } | null>(null);
  const [busy, setBusy] = useState(false);

  function load() {
    api
      .request<SsoAdmin>("GET", URL)
      .then(setData)
      .catch((e: unknown) => setError(errorText(e)));
  }
  useEffect(load, []);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!draft) return;
    setBusy(true);
    const body = { name: draft.name, redirect_uris: redirectLines(draft.redirects), who: draft.who };
    try {
      if (draft.id) {
        await api.request("PUT", `${URL}/clients/${draft.id}`, body);
      } else {
        const got = await api.request<{ client: SsoClient; secret: string }>("POST", `${URL}/clients`, body);
        setSecret({ id: got.client.id, secret: got.secret });
      }
      toast(t("admin.ssoApps.saved"), { kind: "ok" });
      setDraft(null);
      setError(null);
      load();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function newSecret(c: SsoClient) {
    try {
      const got = await api.request<{ client: SsoClient; secret: string }>("POST", `${URL}/clients/${c.id}/secret`);
      setSecret({ id: c.id, secret: got.secret });
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function remove(c: SsoClient) {
    const ok = await confirm({
      title: t("admin.ssoApps.removeTitle", { name: c.name }),
      message: t("admin.ssoApps.removeText"),
      confirm: t("admin.ssoApps.remove"),
      danger: true,
    });
    if (!ok) return;
    try {
      await api.request("DELETE", `${URL}/clients/${c.id}`);
      if (secret?.id === c.id) setSecret(null);
      load();
    } catch (err) {
      setError(errorText(err));
    }
  }

  if (error && !data) {
    return (
      <p role="alert" className="error">
        {error}
      </p>
    );
  }
  if (!data) return <p>{t("common.loading")}</p>;
  return (
    <div className="sso-apps">
      <p className="muted">{t("admin.ssoApps.intro")}</p>
      <p>
        {t("admin.ssoApps.issuer")}: <code>{data.issuer}</code>
        <br />
        {t("admin.ssoApps.discovery")}: <code>{data.discovery}</code>
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {secret && (
        <div role="status" className="sso-secret">
          <p>
            {t("admin.ssoApps.clientId")}: <code>{secret.id}</code>
            <br />
            {t("admin.ssoApps.secret")}: <code>{secret.secret}</code>
          </p>
          <p className="muted">{t("admin.ssoApps.secretNote")}</p>
        </div>
      )}
      {data.clients.length === 0 && <p>{t("admin.ssoApps.none")}</p>}
      <ul>
        {data.clients.map((c) => (
          <li key={c.id}>
            <strong>{c.name}</strong> <code>{c.id}</code> ·{" "}
            {c.who === "admins" ? t("admin.ssoApps.whoAdmins") : t("admin.ssoApps.whoUsers")}
            <br />
            {c.redirect_uris.map((u) => (
              <code key={u}>{u} </code>
            ))}
            <br />
            <Button
              variant="link"
              onClick={() => setDraft({ id: c.id, name: c.name, redirects: c.redirect_uris.join("\n"), who: c.who })}
            >
              {t("admin.ssoApps.edit")}
            </Button>{" "}
            <Button variant="link" onClick={() => void newSecret(c)}>
              {t("admin.ssoApps.newSecret")}
            </Button>{" "}
            <Button variant="link" onClick={() => void remove(c)}>
              {t("admin.ssoApps.remove")}
            </Button>
          </li>
        ))}
      </ul>
      {draft ? (
        <form onSubmit={(e) => void save(e)}>
          <Field label={t("admin.ssoApps.name")}>
            {(p) => (
              <input
                {...p}
                required
                maxLength={100}
                value={draft.name}
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
              />
            )}
          </Field>
          <Field label={t("admin.ssoApps.redirects")} hint={t("admin.ssoApps.redirectsHelp")}>
            {(p) => (
              <textarea
                {...p}
                rows={3}
                value={draft.redirects}
                onChange={(e) => setDraft({ ...draft, redirects: e.target.value })}
              />
            )}
          </Field>
          <Field label={t("admin.ssoApps.who")}>
            {(p) => (
              <select {...p} value={draft.who} onChange={(e) => setDraft({ ...draft, who: e.target.value as Who })}>
                <option value="users">{t("admin.ssoApps.whoUsers")}</option>
                <option value="admins">{t("admin.ssoApps.whoAdmins")}</option>
              </select>
            )}
          </Field>
          <Button type="submit" variant="primary" busy={busy}>
            {t("admin.ssoApps.save")}
          </Button>{" "}
          <Button variant="ghost" onClick={() => setDraft(null)}>
            {t("account.ssoApp.cancel")}
          </Button>
        </form>
      ) : (
        <Button onClick={() => setDraft(EMPTY)}>{t("admin.ssoApps.add")}</Button>
      )}
    </div>
  );
}
