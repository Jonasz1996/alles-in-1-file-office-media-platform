// Het beveiligingslog op /beheer/beveiliging (BACKLOG punt 2): aanmeldingen (gelukt, mislukt, op
// slot), wachtwoord en 2FA, accounts en publieke links, de nieuwste eerst, met een filter op soort
// en "Meer". De API staat in api/app/routers/admin_securitylog.py; 180 dagen bewaard.
import { type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";

const URL = "/api/v1/admin/security/events";

export interface SecurityEvent {
  id: string;
  at: string;
  kind: string;
  user_id: string | null;
  user_name: string | null;
  actor_name: string | null;
  email: string | null;
  ip: string | null;
  detail: string | null;
}

interface Page {
  events: SecurityEvent[];
  next: string | null;
  kinds: string[];
}

/** De querystring voor een pagina. */
export function eventsQuery(kind: string, before: string | null): string {
  const q = new URLSearchParams();
  if (kind) q.set("kind", kind);
  if (before) q.set("before", before);
  const s = q.toString();
  return s ? `?${s}` : "";
}

/** Rood voor wat aandacht vraagt (mislukt, op slot, geblokkeerd). */
export function isAlarm(kind: string): boolean {
  return (
    kind === "login_failed" ||
    kind === "login_locked" ||
    kind === "user_blocked"
  );
}

/** De soorten die de server kent (app/securitylog.py, KINDS), met een tekst. */
export const KINDS = [
  "login_ok",
  "login_failed",
  "login_locked",
  "password_changed",
  "password_set_by_admin",
  "totp_on",
  "totp_off",
  "totp_reset_by_admin",
  "user_created",
  "user_changed",
  "user_blocked",
  "user_unblocked",
  "user_deleted",
  "link_created",
  "link_removed",
  "sso_login",
  "sso_linked",
  "sso_unlinked",
] as const;
type Kind = (typeof KINDS)[number];

function kindLabel(kind: string): string {
  return (KINDS as readonly string[]).includes(kind)
    ? t(`admin.securityLog.kinds.${kind as Kind}`)
    : kind;
}

export default function SecurityLogBlock(): JSX.Element {
  const [kind, setKind] = useState("");
  const [page, setPage] = useState<Page | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    async (k: string, before: string | null, prev: SecurityEvent[]) => {
      setBusy(true);
      try {
        const got = await api.request<Page>(
          "GET",
          URL + eventsQuery(k, before),
        );
        setPage({ ...got, events: [...prev, ...got.events] });
        setError(null);
      } catch (e) {
        setError(errorText(e));
      } finally {
        setBusy(false);
      }
    },
    [],
  );

  useEffect(() => {
    void load(kind, null, []);
  }, [kind, load]);

  return (
    <section
      aria-labelledby="admin-securitylog-title"
      data-admin="security-log"
    >
      <h2 id="admin-securitylog-title">{t("admin.securityLog.title")}</h2>
      <p className="muted">{t("admin.securityLog.intro")}</p>
      <Field label={t("admin.securityLog.filter")}>
        {(c) => (
          <select
            {...c}
            name="security-kind"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
          >
            <option value="">{t("admin.securityLog.all")}</option>
            {(page?.kinds ?? []).map((k) => (
              <option key={k} value={k}>
                {kindLabel(k)}
              </option>
            ))}
          </select>
        )}
      </Field>
      {page && page.events.length === 0 && (
        <p className="muted">{t("admin.securityLog.empty")}</p>
      )}
      {page && page.events.length > 0 && (
        <div>
          <table className="admin-table">
            <thead>
              <tr>
                <th>{t("admin.securityLog.when")}</th>
                <th>{t("admin.securityLog.what")}</th>
                <th>{t("admin.securityLog.who")}</th>
                <th>{t("admin.securityLog.ip")}</th>
                <th>{t("admin.securityLog.detail")}</th>
              </tr>
            </thead>
            <tbody>
              {page.events.map((e) => (
                <tr key={e.id} data-kind={e.kind}>
                  <td>{fmt.dateTime(e.at)}</td>
                  <td>
                    {isAlarm(e.kind) ? (
                      <strong className="badge down">
                        {kindLabel(e.kind)}
                      </strong>
                    ) : (
                      kindLabel(e.kind)
                    )}
                  </td>
                  <td>
                    {e.user_name ?? e.email ?? "—"}
                    {e.actor_name && (
                      <span className="muted">
                        {" "}
                        · {t("admin.securityLog.by", { name: e.actor_name })}
                      </span>
                    )}
                  </td>
                  <td>{e.ip ?? ""}</td>
                  <td>{e.detail ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {page?.next && (
        <Button
          busy={busy}
          onClick={() => void load(kind, page.next, page.events)}
        >
          {t("admin.securityLog.more")}
        </Button>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
