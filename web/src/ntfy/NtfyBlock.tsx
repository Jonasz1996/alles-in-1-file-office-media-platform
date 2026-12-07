// Meldingen op je telefoon (plugin ntfy, docs/ntfy.md): het blok op /account. Account.tsx laadt
// dit lazy, met het gebied ntfy, en alleen als de plugin aan staat.

import { type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";

const URL = "/api/v1/ntfy";

/** Het adres dat je in de ntfy-app als server invult. */
export function serverUrl(origin: string = window.location.origin): string {
  return `${origin}/ntfy`;
}

export default function NtfyBlock(): JSX.Element {
  // undefined: nog niet geladen; null: uit
  const [topic, setTopic] = useState<string | null | undefined>(undefined);
  // Een eigen ntfy-server (bv. die van het relaycluster): dan dat adres, anders <origin>/ntfy
  const [server, setServer] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api.request<{ topic: string | null; server?: string | null }>("GET", URL).then(
      (r) => {
        setTopic(r.topic);
        setServer(r.server ?? null);
      },
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, []);
  useEffect(load, [load]);

  async function run(work: () => Promise<void>) {
    setBusy(true);
    try {
      await work();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  const turnOn = (renew: boolean) =>
    run(async () => {
      if (renew && !(await confirm({ title: t("ntfy.renew"), message: t("ntfy.renewConfirm"), confirm: t("ntfy.renew") })))
        return;
      const r = await api.request<{ topic: string; server?: string | null }>("POST", URL, { renew });
      setTopic(r.topic);
      setServer(r.server ?? null);
    });
  const turnOff = () =>
    run(async () => {
      await api.request("DELETE", URL);
      setTopic(null);
    });
  const copy = (text: string) =>
    navigator.clipboard.writeText(text).then(
      () => toast(t("ntfy.copied"), { kind: "ok" }),
      () => {},
    );

  return (
    <section aria-labelledby="account-ntfy">
      <h2 id="account-ntfy">{t("ntfy.title")}</h2>
      <p className="muted">{t("ntfy.intro")}</p>
      {topic === null && (
        <Button disabled={busy} onClick={() => void turnOn(false)}>
          {t("ntfy.turnOn")}
        </Button>
      )}
      {topic && (
        <div className="stack">
          <p>{server ? t("ntfy.stepsOwn") : t("ntfy.steps")}</p>
          <Field label={t("ntfy.server")}>
            {(p) => <input {...p} readOnly value={server ?? serverUrl()} onFocus={(e) => e.currentTarget.select()} />}
          </Field>
          <Button onClick={() => void copy(server ?? serverUrl())}>{t("ntfy.copy")}</Button>
          <Field label={t("ntfy.topic")} hint={t("ntfy.secret")}>
            {(p) => <input {...p} readOnly value={topic} onFocus={(e) => e.currentTarget.select()} />}
          </Field>
          <Button onClick={() => void copy(topic)}>{t("ntfy.copy")}</Button>
          <p>
            <Button disabled={busy} onClick={() => void turnOn(true)}>
              {t("ntfy.renew")}
            </Button>{" "}
            <Button disabled={busy} onClick={() => void turnOff()}>
              {t("ntfy.turnOff")}
            </Button>
          </p>
        </div>
      )}
    </section>
  );
}
