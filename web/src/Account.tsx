// /account: je opslag, taal en thema, 2FA, je wachtwoord, de koppeling met de provider (SSO) en
// waar je ingelogd bent. De
// herstelcodes (RecoveryCodes) toont App na 2FA aanzetten of nieuwe codes.
//
// Fase 6 (Z6, Keuze 44): het blok Foto's (photos/people/PhotoSettingsBlock.tsx) is een eigen
// chunk met het gebied photos_people, niet voor een gast.
//
// Fase 6 (I2): onderaan "Over dit platform" met een link naar /over (de bronnen en licenties),
// voor iedereen die bij zijn account kan (niet zolang 2FA nog aan moet: dan is er alleen
// /account). De twee zinnen staan in het gebied about (routes.tsx laadt het mee).

import { type FormEvent, type JSX, useCallback, useEffect, useState } from "react";
import { type Api, type AppPassword, api, type SsoLink, type TotpSetup, type User } from "./api";
import { useCurrentUser, useShellActions } from "./currentUser";
import { errorText, fmt, lazyWithAreas, t } from "./i18n";
import { Link } from "./links";
import { usePlugins } from "./plugins";
import { setStartPage, startPage } from "./recent/start";
import type { RouteProps } from "./router";
import { Button } from "./ui/Button";
import { confirm } from "./ui/dialogs";
import { Field } from "./ui/Field";
import { LazySlot } from "./ui/LazySlot";
import { LanguageSwitch, ThemeSwitch } from "./ui/switches";
import { toast } from "./ui/toast";
import { UsageBar } from "./ui/UsageBar";

const PasskeysBlock = lazyWithAreas(() => import("./passkeys/PasskeysBlock"), ["passkeys"]);
// Plugin ntfy: alleen als hij aan staat, dan pas de chunk
const NtfyBlock = lazyWithAreas(() => import("./ntfy/NtfyBlock"), ["ntfy"]);
const PhotoSettingsBlock = lazyWithAreas(() => import("./photos/people/PhotoSettingsBlock"), ["photos_people"]);

export type AccountSession = Awaited<ReturnType<Api["sessions"]>>[number] & {
  /** Sinds P6: de browser en het besturingssysteem apart (null = onbekend) */
  browser?: string | null;
  os?: string | null;
};

/** Hoe een apparaat heet: "Firefox op Windows" in de taal van de app, anders de tekst van de server. */
export function deviceLabel(s: Pick<AccountSession, "device" | "browser" | "os">): string {
  if (s.browser && s.os) return t("account.sessions.deviceText", { browser: s.browser, os: s.os });
  return s.browser || s.os || s.device || t("account.sessions.unknownDevice");
}

/**
 * onChange: 2FA ging aan of uit, de gebruiker moet opnieuw opgehaald worden.
 * onCodes: nieuwe herstelcodes; App toont ze (en ververst de gebruiker).
 */
export function Account({
  user,
  onChange,
  onCodes,
}: {
  user: User;
  onChange: () => void;
  onCodes: (codes: string[]) => void;
}): JSX.Element {
  // Na een nieuw wachtwoord (of 2FA aan of uit) zijn de andere sessies uitgelogd: de lijst
  // opnieuw ophalen
  const [passwordChanged, setPasswordChanged] = useState(0);
  const plugins = usePlugins();
  // Inloggen via de provider: null zolang onbekend (of de server het niet kent)
  const [sso, setSso] = useState<SsoLink | null>(null);
  const loadSso = useCallback(() => {
    api.ssoLink().then(setSso, () => setSso(null));
  }, []);
  useEffect(loadSso, [loadSso, passwordChanged]);
  // Terug van de provider na koppelen: /account?sso=<code>
  useEffect(() => {
    if (!sso) return;
    const url = new URL(window.location.href);
    const code = url.searchParams.get("sso");
    if (!code) return;
    url.searchParams.delete("sso");
    window.history.replaceState(window.history.state, "", url);
    const label = { label: sso.label };
    if (code === "sso_linked") toast(t("account.sso.sso_linked", label), { kind: "ok" });
    else if (code === "sso_taken") toast(t("account.sso.sso_taken", label), { kind: "error" });
    else toast(t("account.sso.failed"), { kind: "error" });
  }, [sso]);

  // Na reset-account: alleen een eigen wachtwoord kiezen; daarna (opnieuw ophalen) 2FA
  if (user.password_change_required) return <TempPassword user={user} onChange={onChange} />;

  return (
    <main className="account">
      <h1>{t("account.title")}</h1>
      <p>
        {user.display_name} <span className="muted">({user.email})</span>
      </p>
      {user.totp_setup_required && (
        <p>
          <strong>{t("account.required2fa")}</strong> {t("account.required2faText")}
        </p>
      )}
      {!user.totp_setup_required && (
        <section aria-labelledby="account-storage">
          <h2 id="account-storage">{t("account.storage.title")}</h2>
          <UsageBar
            label={t("account.storage.label")}
            used={user.used_bytes}
            total={user.quota_bytes > 0 ? user.quota_bytes : null}
          />
          {user.quota_bytes <= 0 && <p className="muted">{t("account.storage.unlimited")}</p>}
        </section>
      )}
      <section aria-labelledby="account-look">
        <h2 id="account-look">{t("account.look.title")}</h2>
        <div className="stack">
          <LanguageSwitch />
          <ThemeSwitch />
          <p className="muted">{t("account.look.themeHelp")}</p>
          {user.role !== "guest" && <StartToday />}
        </div>
      </section>
      {!user.totp_setup_required && user.role !== "guest" && (
        <LazySlot>
          <PhotoSettingsBlock />
        </LazySlot>
      )}
      {user.totp_setup_required && sso && !sso.own_password && (
        // 2FA aanzetten vraagt een wachtwoord: een account van een SSO-login kiest er eerst een
        <PasswordChange totpEnabled={false} firstFor={sso.label} onChanged={() => setPasswordChanged((n) => n + 1)} />
      )}
      <section aria-labelledby="account-2fa">
        <h2 id="account-2fa">{t("account.totp.title")}</h2>
        {user.totp_enabled ? <TotpOn onChange={onChange} onCodes={onCodes} /> : <TotpOff onEnabled={onCodes} />}
      </section>
      {!user.totp_setup_required && (
        <LazySlot>
          <PasskeysBlock />
        </LazySlot>
      )}
      {!user.totp_setup_required && (
        <>
          <PasswordChange
            totpEnabled={user.totp_enabled}
            firstFor={sso && !sso.own_password ? sso.label : undefined}
            onChanged={() => setPasswordChanged((n) => n + 1)}
          />
          {sso?.enabled && <SsoBlock state={sso} totpEnabled={user.totp_enabled} onChange={loadSso} />}
          <Sessions reload={`${passwordChanged}-${user.totp_enabled}`} />
          {user.role !== "guest" && <AppPasswords email={user.email} />}
          {user.role !== "guest" && plugins?.has("ntfy") && (
            <LazySlot>
              <NtfyBlock />
            </LazySlot>
          )}
          <section aria-labelledby="account-about">
            <h2 id="account-about">{t("about.account.title")}</h2>
            <p>
              <Link to="/over">{t("about.account.link")}</Link>
            </p>
            <p>
              <Link to="/apps">{t("about.apps.link")}</Link>
            </p>
          </section>
        </>
      )}
    </main>
  );
}

const MIN_PASSWORD = 10;

function AppPasswords({ email }: { email: string }) {
  const [rows, setRows] = useState<AppPassword[] | null>(null);
  const [name, setName] = useState("");
  const [made, setMade] = useState<{ password: string; login: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const origin = window.location.origin;

  const load = useCallback(async () => {
    try {
      setRows(await api.appPasswords());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function make(e: FormEvent) {
    e.preventDefault();
    try {
      const row = await api.makeAppPassword(name.trim());
      setMade({ password: row.password, login: row.login });
      setName("");
      await load();
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function revoke(row: AppPassword) {
    const yes = await confirm({
      title: t("account.devices.revokeTitle", { name: row.name }),
      message: t("account.devices.revokeText"),
      confirm: t("account.devices.revoke"),
      danger: true,
    });
    if (!yes) return;
    try {
      await api.revokeAppPassword(row.id);
      toast(t("account.devices.revoked", { name: row.name }), { kind: "ok" });
      await load();
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <section aria-labelledby="account-devices">
      <h2 id="account-devices">{t("account.devices.title")}</h2>
      <p className="muted">{t("account.devices.help")}</p>
      <p>
        {t("account.devices.server")}: <code>{origin}</code>
        <br />
        {t("account.devices.webdav")}: <code>{`${origin}/remote.php/dav/files/${email}/`}</code>
      </p>
      {error && <p role="alert">{error}</p>}
      {made && (
        <div role="status">
          <h3>{t("account.devices.madeTitle")}</h3>
          <p>{t("account.devices.madeText", { login: made.login })}</p>
          <p>
            <code>{made.password}</code>
          </p>
          <Button onClick={() => setMade(null)}>{t("account.devices.done")}</Button>
        </div>
      )}
      {rows && rows.length === 0 && <p className="muted">{t("account.devices.none")}</p>}
      {rows && rows.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("account.sessions.device")}</th>
                <th>{t("account.devices.lastUsed")}</th>
                <th>
                  <span className="sr-only">{t("account.devices.revoke")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td>{row.name}</td>
                  <td>{row.last_used_at ? fmt.dateTime(row.last_used_at) : t("account.devices.never")}</td>
                  <td className="actions">
                    <Button
                      aria-label={t("account.devices.revokeLabel", { name: row.name })}
                      onClick={() => void revoke(row)}
                    >
                      {t("account.devices.revoke")}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <form className="toolbar" onSubmit={(e) => void make(e)}>
        <Field label={t("account.devices.name")}>
          {(c) => <input {...c} value={name} maxLength={200} required onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Button type="submit" disabled={!name.trim()}>
          {t("account.devices.make")}
        </Button>
      </form>
    </section>
  );
}

/** Na reset-account: alleen een eigen wachtwoord kiezen; daarna (opnieuw ophalen) 2FA. */
function TempPassword({ user, onChange }: { user: User; onChange: () => void }): JSX.Element {
  return (
    <main className="account">
      <h1>{t("account.title")}</h1>
      <p>
        {user.display_name} <span className="muted">({user.email})</span>
      </p>
      <p>
        <strong>{t("account.tempPassword")}</strong> {t("account.tempPasswordText")}
      </p>
      <PasswordChange totpEnabled={user.totp_enabled} temporary onChanged={onChange} />
    </main>
  );
}

function PasswordChange({
  totpEnabled,
  temporary = false,
  firstFor,
  onChanged,
}: {
  totpEnabled: boolean;
  /** Het huidige wachtwoord is het tijdelijke van reset-account */
  temporary?: boolean;
  /** Het account kwam van een SSO-login (deze provider) en heeft nog geen eigen wachtwoord */
  firstFor?: string;
  onChanged: () => void;
}) {
  const empty = { current: "", next: "", repeat: "", code: "" };
  const [form, setForm] = useState(empty);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setDone(false);
    if (form.next !== form.repeat) {
      setError(t("account.password.mismatch"));
      return;
    }
    setBusy(true);
    try {
      await api.changePassword(form.current, form.next, totpEnabled ? form.code : undefined);
      setForm(empty);
      setError(null);
      setDone(true);
      onChanged();
    } catch (err) {
      setError(errorText(err)); // ook "Te veel foute …" (429)
    } finally {
      setBusy(false);
    }
  }

  const field = (key: keyof typeof empty) => ({
    value: form[key],
    onChange: (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value }),
  });

  return (
    <section aria-labelledby="account-password">
      <h2 id="account-password">{firstFor ? t("account.password.firstTitle") : t("account.password.title")}</h2>
      {firstFor && <p>{t("account.password.first", { label: firstFor })}</p>}
      <form className="stack" onSubmit={submit}>
        {!firstFor && (
          <Field label={temporary ? t("account.tempPasswordCurrent") : t("account.password.current")}>
            {(c) => <input {...c} type="password" autoComplete="current-password" required {...field("current")} />}
          </Field>
        )}
        <Field label={t("account.password.next")} hint={t("account.password.hint", { min: MIN_PASSWORD })}>
          {(c) => (
            <input
              {...c}
              type="password"
              autoComplete="new-password"
              required
              minLength={MIN_PASSWORD}
              {...field("next")}
            />
          )}
        </Field>
        <Field label={t("account.password.repeat")}>
          {(c) => (
            <input
              {...c}
              type="password"
              autoComplete="new-password"
              required
              minLength={MIN_PASSWORD}
              {...field("repeat")}
            />
          )}
        </Field>
        {totpEnabled && (
          <Field label={t("account.password.code")}>
            {(c) => <input {...c} autoComplete="one-time-code" required {...field("code")} />}
          </Field>
        )}
        <div className="toolbar">
          <Button type="submit" busy={busy}>
            {t("account.password.submit")}
          </Button>
        </div>
        {done && (
          <p>
            <span className="badge ok">{t("account.password.done")}</span> {t("account.password.doneText")}
          </p>
        )}
        {error && <p role="alert">{error}</p>}
      </form>
    </section>
  );
}

/** Koppelen met de provider: altijd met je wachtwoord (en 2FA) bevestigd, nooit vanzelf. */
function SsoBlock({
  state,
  totpEnabled,
  onChange,
}: {
  state: SsoLink;
  totpEnabled: boolean;
  onChange: () => void;
}): JSX.Element {
  const label = { label: state.label };
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ password: "", code: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function start(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const { url } = await api.ssoLinkStart(form.password, totpEnabled ? form.code : undefined);
      window.location.assign(url);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  async function unlink() {
    const yes = await confirm({
      title: t("account.sso.unlinkTitle", label),
      message: t("account.sso.unlinkText", label),
      confirm: t("account.sso.unlink"),
      danger: true,
    });
    if (!yes) return;
    try {
      await api.ssoUnlink();
      onChange();
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    }
  }

  return (
    <section aria-labelledby="account-sso">
      <h2 id="account-sso">{t("account.sso.title", label)}</h2>
      {state.linked ? (
        <>
          <p>{t("account.sso.linked", label)}</p>
          {state.own_password ? (
            <div className="toolbar">
              <Button onClick={unlink}>{t("account.sso.unlink")}</Button>
            </div>
          ) : (
            <p className="muted">{t("account.sso.needPassword")}</p>
          )}
        </>
      ) : (
        <>
          <p>{t("account.sso.notLinked", label)}</p>
          {!open ? (
            <div className="toolbar">
              <Button onClick={() => setOpen(true)}>{t("account.sso.link", label)}</Button>
            </div>
          ) : (
            <form className="stack" onSubmit={start}>
              <p className="muted">{t("account.sso.confirm", label)}</p>
              <Field label={t("account.sso.password")}>
                {(c) => (
                  <input
                    {...c}
                    type="password"
                    autoComplete="current-password"
                    required
                    value={form.password}
                    onChange={(e) => setForm({ ...form, password: e.target.value })}
                  />
                )}
              </Field>
              {totpEnabled && (
                <Field label={t("account.sso.code")}>
                  {(c) => (
                    <input
                      {...c}
                      autoComplete="one-time-code"
                      required
                      value={form.code}
                      onChange={(e) => setForm({ ...form, code: e.target.value })}
                    />
                  )}
                </Field>
              )}
              <div className="toolbar">
                <Button type="submit" busy={busy}>
                  {t("account.sso.link", label)}
                </Button>
              </div>
              {error && <p role="alert">{error}</p>}
            </form>
          )}
        </>
      )}
    </section>
  );
}

function Sessions({ reload }: { reload: string }) {
  const [sessions, setSessions] = useState<AccountSession[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setSessions(await api.sessions());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, reload]);

  async function end(s: AccountSession) {
    // Altijd eerst een vraag (ook voor een ander apparaat): een losse Enter op de knop logt zo
    // niets uit
    const yes = await confirm(
      s.current
        ? {
            title: t("account.sessions.currentTitle"),
            message: t("account.sessions.currentText"),
            confirm: t("account.sessions.signOut"),
          }
        : {
            title: t("account.sessions.deviceTitle", { device: deviceLabel(s) }),
            message: t("account.sessions.deviceConfirmText"),
            confirm: t("account.sessions.signOut"),
          },
    );
    if (!yes) return;
    try {
      await api.revokeSession(s.id, s.current); // de eigen sessie: de app logt uit
      if (!s.current) {
        toast(t("account.sessions.signedOut", { device: deviceLabel(s) }), { kind: "ok" });
        await load();
      }
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function endOthers() {
    const yes = await confirm({
      title: t("account.sessions.othersTitle"),
      message: t("account.sessions.othersText"),
      confirm: t("account.sessions.othersConfirm"),
      danger: true,
    });
    if (!yes) return;
    try {
      await api.revokeOtherSessions();
      toast(t("account.sessions.othersDone"), { kind: "ok" });
      await load();
    } catch (e) {
      setError(errorText(e));
    }
  }

  const others = sessions?.filter((s) => !s.current).length ?? 0;

  return (
    <section aria-labelledby="account-sessions">
      <h2 id="account-sessions">{t("account.sessions.title")}</h2>
      <p className="muted">{t("account.sessions.help")}</p>
      {error && <p role="alert">{error}</p>}
      {sessions && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("account.sessions.device")}</th>
                <th className="wide-only">{t("account.sessions.ip")}</th>
                <th>{t("account.sessions.lastActive")}</th>
                <th className="wide-only">{t("account.sessions.since")}</th>
                <th>
                  <span className="sr-only">{t("account.sessions.signOut")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {sessions.map((s) => (
                <tr key={s.id}>
                  <td>
                    {deviceLabel(s)}
                    {s.current && (
                      <>
                        {" "}
                        <span className="badge ok">{t("account.sessions.current")}</span>
                      </>
                    )}
                  </td>
                  <td className="wide-only">{s.ip ?? "–"}</td>
                  <td>{fmt.dateTime(s.last_active_at)}</td>
                  <td className="wide-only">{fmt.dateTime(s.created_at)}</td>
                  <td className="actions">
                    <Button
                      aria-label={t("account.sessions.signOutLabel", { device: deviceLabel(s) })}
                      onClick={() => void end(s)}
                    >
                      {t("account.sessions.signOut")}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="toolbar">
        <Button onClick={() => void endOthers()} disabled={others === 0}>
          {t("account.sessions.signOutOthers")}
        </Button>
      </div>
    </section>
  );
}

function TotpOff({ onEnabled }: { onEnabled: (codes: string[]) => void }) {
  const [setup, setSetup] = useState<TotpSetup | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function start() {
    try {
      setSetup(await api.totpSetup());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function enable(e: FormEvent) {
    e.preventDefault();
    try {
      const codes = await api.totpEnable(code, password);
      setError(null);
      onEnabled(codes);
    } catch (err) {
      setError(errorText(err)); // ook "Te veel foute codes…" (429)
    }
  }

  if (!setup) {
    return (
      <>
        <p>{t("account.totp.intro")}</p>
        <Button onClick={() => void start()}>{t("account.totp.turnOn")}</Button>
        {error && <p role="alert">{error}</p>}
      </>
    );
  }

  return (
    <form className="stack" onSubmit={enable}>
      <p>{t("account.totp.scan")}</p>
      <img className="qr" alt={t("account.totp.qrAlt")} src={setup.qr} />
      <p className="muted">
        {t("account.totp.manual")} <code>{groups(setup.secret)}</code>
      </p>
      <Field label={t("account.totp.code")}>
        {(c) => (
          <input
            {...c}
            inputMode="numeric"
            autoComplete="one-time-code"
            required
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
        )}
      </Field>
      <Field label={t("account.totp.password")}>
        {(c) => (
          <input
            {...c}
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        )}
      </Field>
      <div className="toolbar">
        <Button type="submit" variant="primary">
          {t("account.totp.enable")}
        </Button>
        <Button onClick={() => setSetup(null)}>{t("common.cancel")}</Button>
      </div>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}

function TotpOn({ onChange, onCodes }: { onChange: () => void; onCodes: (codes: string[]) => void }) {
  const [mode, setMode] = useState<"idle" | "codes" | "off">("idle");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      if (mode === "codes") {
        const codes = await api.totpRecoveryCodes(code);
        setError(null);
        onCodes(codes);
      } else {
        await api.totpDisable(password, code);
        setError(null);
        onChange();
      }
    } catch (err) {
      setError(errorText(err));
    }
  }

  return (
    <>
      <p>
        <span className="badge ok">{t("account.totp.on")}</span> {t("account.totp.onText")}
      </p>
      {mode === "idle" ? (
        <div className="toolbar">
          <Button onClick={() => setMode("codes")}>{t("account.totp.newCodes")}</Button>
          <Button onClick={() => setMode("off")}>{t("account.totp.turnOff")}</Button>
        </div>
      ) : (
        <form className="stack" onSubmit={submit}>
          {mode === "off" && (
            <Field label={t("account.totp.passwordLabel")}>
              {(c) => (
                <input
                  {...c}
                  data-autofocus=""
                  type="password"
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              )}
            </Field>
          )}
          <Field label={t("account.totp.codeLabel")}>
            {(c) => (
              <input {...c} autoComplete="one-time-code" required value={code} onChange={(e) => setCode(e.target.value)} />
            )}
          </Field>
          <div className="toolbar">
            <Button type="submit" variant={mode === "off" ? "danger" : "primary"}>
              {mode === "off" ? t("account.totp.turnOff") : t("account.totp.makeCodes")}
            </Button>
            <Button onClick={() => setMode("idle")}>{t("common.cancel")}</Button>
          </div>
          {error && <p role="alert">{error}</p>}
        </form>
      )}
    </>
  );
}

/** De route /account: de ingelogde gebruiker en de acties van de schil. */
export default function AccountPage(_: RouteProps): JSX.Element | null {
  const user = useCurrentUser();
  const shell = useShellActions();
  if (!user) return null;
  return <Account user={user} onChange={shell.reloadUser} onCodes={shell.showRecoveryCodes} />;
}

/** Vandaag als eerste pagina (BACKLOG punt 46; tot 1-12 onderaan Vandaag), in deze browser. */
function StartToday(): JSX.Element {
  const [first, setFirst] = useState(() => startPage() === "/vandaag");
  return (
    <label className="check">
      <input
        type="checkbox"
        checked={first}
        onChange={(e) => {
          setFirst(e.target.checked);
          setStartPage(e.target.checked ? "/vandaag" : null);
        }}
      />
      {t("account.look.startToday")}
    </label>
  );
}

export function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }): JSX.Element {
  function download() {
    const text = `${t("account.codes.fileText")}\n\n${codes.join("\n")}\n`;
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = t("account.codes.fileName");
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  }

  return (
    <div className="stack">
      <p>
        <strong>{t("account.codes.keep")}</strong> {t("account.codes.keepText")}
      </p>
      <ul className="codes">
        {codes.map((c) => (
          <li key={c}>
            <code>{c}</code>
          </li>
        ))}
      </ul>
      <div className="toolbar">
        <Button onClick={download}>{t("account.codes.download")}</Button>
        <Button variant="primary" onClick={onDone}>
          {t("account.codes.done")}
        </Button>
      </div>
    </div>
  );
}

function groups(secret: string): string {
  return secret.replace(/(.{4})/g, "$1 ").trim();
}
