// Meldingen op je telefoon (plugin ntfy, docs/ntfy.md): het blok op /account. Account.tsx laadt
// dit lazy, met het gebied ntfy, en alleen als de plugin aan staat. Met een QR-code (een link
// ntfy://<host>/<onderwerp> die de ntfy-app opent en volgt) en een testmelding (bugfixronde 8/12
// punt 16).

import { type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";
import "./ntfy.css";

const URL = "/api/v1/ntfy";

/** Het adres dat je in de ntfy-app als server invult: het platform zelf (het antwoordt op
 * /<onderwerp>/json, zoals een ntfy-server; /ntfy ervoor werkt ook nog). */
export function serverUrl(origin: string = window.location.origin): string {
  return origin;
}

/** De link die de ntfy-app opent en meteen volgt (docs.ntfy.sh/subscribe/phone, "deep links"):
 * ntfy://<host>/<onderwerp>, met secure=false voor http. Een server met een pad kan zo niet
 * (de app neemt alleen host en poort): dan null. */
export function deepLink(server: string, topic: string, display = "Platform"): string | null {
  let url: globalThis.URL;
  try {
    url = new globalThis.URL(server);
  } catch {
    return null;
  }
  if ((url.protocol !== "https:" && url.protocol !== "http:") || url.pathname.replace(/\/+$/, "") !== "") return null;
  const q = new URLSearchParams({ display });
  if (url.protocol === "http:") q.set("secure", "false");
  return `ntfy://${url.host}/${encodeURIComponent(topic)}?${q}`;
}

export default function NtfyBlock(): JSX.Element {
  // undefined: nog niet geladen; null: uit
  const [topic, setTopic] = useState<string | null | undefined>(undefined);
  // Een eigen ntfy-server (bv. die van het relaycluster): dan dat adres, anders het platform zelf
  const [server, setServer] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [qr, setQr] = useState<string | null>(null);
  const shown = server ?? serverUrl();
  const link = topic ? deepLink(shown, topic) : null;

  useEffect(() => {
    setQr(null);
    if (!link) return;
    let stop = false;
    api.request<{ svg: string }>("POST", "/api/v1/qr", { text: link }).then(
      (r) => {
        if (!stop) setQr(r.svg);
      },
      () => {},
    );
    return () => {
      stop = true;
    };
  }, [link]);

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
      const r = await api.request<{ topic: string; server?: string | null }>("POST", URL, {
        renew,
        origin: window.location.origin,
      });
      setTopic(r.topic);
      setServer(r.server ?? null);
    });
  const turnOff = () =>
    run(async () => {
      await api.request("DELETE", URL);
      setTopic(null);
    });
  const sendTest = () =>
    run(async () => {
      await api.request("POST", `${URL}/test`);
      toast(t("ntfy.testSent"), { kind: "ok" });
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
          {link && (
            <figure className="ntfy-qr">
              {qr ? <img src={qr} alt={t("ntfy.qrAlt")} width={176} height={176} /> : <span className="ntfy-qr-wait" />}
              <figcaption className="muted">
                {t("ntfy.qrHelp")} <a href={link}>{t("ntfy.qrOpen")}</a>
              </figcaption>
            </figure>
          )}
          <Field label={t("ntfy.server")}>
            {(p) => <input {...p} readOnly value={shown} onFocus={(e) => e.currentTarget.select()} />}
          </Field>
          <Button onClick={() => void copy(shown)}>{t("ntfy.copy")}</Button>
          <Field label={t("ntfy.topic")} hint={t("ntfy.secret")}>
            {(p) => <input {...p} readOnly value={topic} onFocus={(e) => e.currentTarget.select()} />}
          </Field>
          <Button onClick={() => void copy(topic)}>{t("ntfy.copy")}</Button>
          <p>
            <Button disabled={busy} onClick={() => void sendTest()}>
              {t("ntfy.test")}
            </Button>{" "}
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
