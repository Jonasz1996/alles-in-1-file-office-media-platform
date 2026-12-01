// /beheer/beveiliging: inloggen via Authentik (of een andere OpenID Connect-provider), naast de
// eigen accounts. Het client-geheim gaat alleen naar de server (versleuteld bewaard) en komt nooit
// terug. De API staat in api/app/routers/auth_oidc.py.
import { type FormEvent, type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";

const ADMIN = "/api/v1/admin/oidc";

interface SsoConfig {
  enabled: boolean;
  issuer: string;
  client_id: string;
  has_secret: boolean;
  label: string;
  create_users: boolean;
  trust_email: boolean;
  group: string;
  redirect_base: string;
  redirect_uri: string;
}

export function SsoBlock(): JSX.Element {
  const [config, setConfig] = useState<SsoConfig | null>(null);
  const [form, setForm] = useState<Omit<SsoConfig, "enabled" | "has_secret" | "redirect_uri">>({
    issuer: "",
    client_id: "",
    label: "Authentik",
    create_users: false,
    trust_email: false,
    group: "",
    redirect_base: "",
  });
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function apply(c: SsoConfig) {
    setConfig(c);
    setForm({
      issuer: c.issuer,
      client_id: c.client_id,
      label: c.label,
      create_users: c.create_users,
      trust_email: c.trust_email,
      group: c.group,
      redirect_base: c.redirect_base,
    });
  }

  useEffect(() => {
    api
      .request<SsoConfig>("GET", ADMIN)
      .then(apply)
      .catch((e: unknown) => setError(errorText(e)));
  }, []);

  async function save(e: FormEvent, off = false) {
    e.preventDefault();
    setBusy(true);
    try {
      const body = off ? { ...form, issuer: "", client_id: "" } : form;
      apply(await api.request<SsoConfig>("PUT", ADMIN, { ...body, secret, keep_secret: !secret && !off }));
      setSecret("");
      setError(null);
      toast(off ? t("admin.sso.turnedOff") : t("admin.sso.saved"), { kind: "ok" });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const set = (p: Partial<typeof form>) => setForm({ ...form, ...p });
  return (
    <section aria-labelledby="admin-sso-title">
      <h2 id="admin-sso-title">
        {t("admin.sso.title")}
        {config && (
          <>
            {": "}
            <span className={`badge ${config.enabled ? "ok" : "degraded"}`}>{config.enabled ? t("admin.sso.on") : t("admin.sso.off")}</span>
          </>
        )}
      </h2>
      <p className="muted">{t("admin.sso.intro")}</p>
      {config && (
        <form className="stack" onSubmit={(e) => void save(e)}>
          <p>
            {t("admin.sso.redirect")} <code>{config.redirect_uri}</code>
          </p>
          <Field label={t("admin.sso.issuer")} hint={t("admin.sso.issuerHint")}>
            {(c) => <input {...c} type="url" value={form.issuer} onChange={(e) => set({ issuer: e.target.value })} />}
          </Field>
          <Field label={t("admin.sso.clientId")}>{(c) => <input {...c} value={form.client_id} onChange={(e) => set({ client_id: e.target.value })} />}</Field>
          <Field label={t("admin.sso.secret")} hint={config.has_secret ? t("admin.sso.secretKept") : undefined}>
            {(c) => <input {...c} type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} />}
          </Field>
          <Field label={t("admin.sso.label")}>{(c) => <input {...c} maxLength={40} value={form.label} onChange={(e) => set({ label: e.target.value })} />}</Field>
          <Field label={t("admin.sso.group")} hint={t("admin.sso.groupHint")}>
            {(c) => <input {...c} value={form.group} onChange={(e) => set({ group: e.target.value })} />}
          </Field>
          <Field label={t("admin.sso.base")} hint={t("admin.sso.baseHint")}>
            {(c) => <input {...c} type="url" value={form.redirect_base} onChange={(e) => set({ redirect_base: e.target.value })} />}
          </Field>
          <label className="check">
            <input type="checkbox" checked={form.create_users} onChange={(e) => set({ create_users: e.target.checked })} />
            {t("admin.sso.createUsers")}
          </label>
          <label className="check">
            <input type="checkbox" checked={form.trust_email} onChange={(e) => set({ trust_email: e.target.checked })} />
            {t("admin.sso.trustEmail")}
          </label>
          <p className="muted">{t("admin.sso.linkNote")}</p>
          {error && <p role="alert">{error}</p>}
          <div className="row">
            <Button type="submit" variant="primary" busy={busy}>
              {t("admin.sso.save")}
            </Button>
            {config.enabled && (
              <Button onClick={(e) => void save(e as unknown as FormEvent, true)} disabled={busy}>
                {t("admin.sso.turnOff")}
              </Button>
            )}
          </div>
        </form>
      )}
      {!config && error && <p role="alert">{error}</p>}
    </section>
  );
}
