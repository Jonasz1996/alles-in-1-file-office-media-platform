// /mail (plugin mail, docs/mail.md): een eenvoudige mailclient voor je eigen mailbox via IMAP en
// SMTP. Links de mappen, dan de lijst, dan de mail als tekst; een account toevoegen of wijzigen,
// en een nieuwe mail of een antwoord schrijven. De default export is de pagina van de route, in
// een eigen chunk die alleen laadt als de plugin aan staat.

import { type FormEvent, type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, t } from "../i18n";
import type { RouteProps } from "../router";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import "./mail.css";
import { MessagesTabs } from "../messages/MessagesTabs";

const API = "/api/v1/mail";

export interface MailAccount {
  id: string;
  name: string;
  email: string;
  imap_host: string;
  imap_port: number;
  smtp_host: string;
  smtp_port: number;
  username: string;
  smtp_security?: Security;
  smtp_login?: boolean;
}
type Security = "auto" | "tls" | "starttls" | "none";
interface Folder {
  name: string;
  use: string;
}
interface Summary {
  uid: number;
  from: string;
  subject: string;
  date: string | null;
  seen: boolean;
}
interface Message {
  uid: number;
  from: string;
  to: string;
  cc: string;
  subject: string;
  date: string | null;
  message_id: string;
  text: string;
  attachments: { index: number; name: string; type: string; size: number }[];
}
interface Draft {
  to: string;
  cc: string;
  subject: string;
  text: string;
  in_reply_to: string;
}

const q = (folder: string) => `folder=${encodeURIComponent(folder)}`;

/** "Re: " vooraan, maar niet twee keer. */
export function replySubject(subject: string): string {
  return /^re:/i.test(subject.trim()) ? subject : `Re: ${subject}`;
}

/** De tekst van een antwoord: een lege regel, dan het origineel met "> " ervoor. */
export function quote(m: Pick<Message, "from" | "text">): string {
  const lines = m.text.replace(/\s+$/, "").split("\n").map((l) => `> ${l}`);
  return `\n\n${m.from}:\n${lines.join("\n")}\n`;
}

export default function MailPage(_: RouteProps): JSX.Element {
  const [accounts, setAccounts] = useState<MailAccount[] | null>(null);
  const [current, setCurrent] = useState<string | null>(null);
  const [editing, setEditing] = useState<MailAccount | "new" | null>(null);

  const load = useCallback(() => {
    api.request<MailAccount[]>("GET", `${API}/accounts`).then(
      (list) => {
        setAccounts(list);
        setCurrent((c) => (c && list.some((a) => a.id === c) ? c : (list[0]?.id ?? null)));
      },
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, []);
  useEffect(load, [load]);

  const account = accounts?.find((a) => a.id === current) ?? null;
  return (
    <main className="mail-page wide">
      <MessagesTabs current="mail" />
      <PageTitle
        actions={
          accounts && accounts.length > 0 ? (
            <>
              {accounts.length > 1 && (
                <select aria-label={t("mail.accounts")} value={current ?? ""} onChange={(e) => setCurrent(e.target.value)}>
                  {accounts.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.email}
                    </option>
                  ))}
                </select>
              )}
              {account && <Button onClick={() => setEditing(account)}>{t("mail.editAccount")}</Button>}
              <Button onClick={() => setEditing("new")}>{t("mail.addAccount")}</Button>
            </>
          ) : undefined
        }
      >
        {t("mail.title")}
      </PageTitle>
      {accounts === null && <Spinner />}
      {editing && (
        <AccountForm
          account={editing === "new" ? null : editing}
          onDone={(id) => {
            setEditing(null);
            if (id !== undefined) {
              setCurrent(id);
              load();
            }
          }}
        />
      )}
      {!editing && accounts?.length === 0 && (
        <EmptyState icon="list" title={t("mail.title")} action={<Button onClick={() => setEditing("new")}>{t("mail.addAccount")}</Button>}>
          {t("mail.noAccount")}
        </EmptyState>
      )}
      {!editing && account && <Mailbox key={account.id} account={account} />}
    </main>
  );
}

function AccountForm({ account, onDone }: { account: MailAccount | null; onDone: (id?: string | null) => void }): JSX.Element {
  const [v, setV] = useState({
    name: account?.name ?? "",
    email: account?.email ?? "",
    imap_host: account?.imap_host ?? "",
    imap_port: account?.imap_port ?? 993,
    smtp_host: account?.smtp_host ?? "",
    smtp_port: account?.smtp_port ?? 465,
    username: account?.username ?? "",
    password: "",
    smtp_security: account?.smtp_security ?? ("auto" as Security),
    smtp_login: account?.smtp_login ?? true,
  });
  // De relay van de beheerder (bv. het Postfix-relaycluster): met één knop als SMTP-server
  const [relay, setRelay] = useState<{ host: string; port: number } | null>(null);
  useEffect(() => {
    api.request<{ relay: { host: string; port: number } | null }>("GET", `${API}/relay`).then(
      (r) => setRelay(r.relay),
      () => {},
    );
  }, []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof v) => (e: { target: { value: string } }) =>
    setV({ ...v, [k]: k.endsWith("_port") ? Number(e.target.value) : e.target.value });
  const useRelay = () =>
    relay && setV({ ...v, smtp_host: relay.host, smtp_port: relay.port, smtp_security: "none", smtp_login: false });

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body = { ...v, username: v.username || v.email };
      const saved = account
        ? await api.request<MailAccount>("PUT", `${API}/accounts/${account.id}`, body)
        : await api.request<MailAccount>("POST", `${API}/accounts`, body);
      onDone(saved.id);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!account) return;
    if (!(await confirm({ title: t("mail.removeAccount"), message: t("mail.removeConfirm"), confirm: t("mail.removeAccount"), danger: true })))
      return;
    try {
      await api.request("DELETE", `${API}/accounts/${account.id}`);
      onDone(null);
    } catch (err) {
      setError(errorText(err));
    }
  }

  const text = (k: keyof typeof v, label: string, type = "text", hint?: string) => (
    <Field label={label} hint={hint} error={null}>
      {(p) => <input {...p} type={type} value={String(v[k])} onChange={set(k)} autoComplete="off" />}
    </Field>
  );
  return (
    <form className="mail-account stack" onSubmit={submit}>
      <h2>{account ? t("mail.editAccount") : t("mail.addAccount")}</h2>
      {text("name", t("mail.name"))}
      {text("email", t("mail.email"), "email")}
      {text("username", t("mail.username"))}
      {text("password", t("mail.password"), "password", account ? t("mail.passwordKeep") : undefined)}
      {text("imap_host", t("mail.imapHost"))}
      {text("imap_port", t("mail.imapPort"), "number")}
      {text("smtp_host", t("mail.smtpHost"))}
      {text("smtp_port", t("mail.smtpPort"), "number", t("mail.portsHelp"))}
      <Field label={t("mail.security")}>
        {(p) => (
          <select {...p} value={v.smtp_security} onChange={(e) => setV({ ...v, smtp_security: e.target.value as Security })}>
            <option value="auto">{t("mail.securityAuto")}</option>
            <option value="tls">{t("mail.securityTls")}</option>
            <option value="starttls">{t("mail.securityStarttls")}</option>
            <option value="none">{t("mail.securityNone")}</option>
          </select>
        )}
      </Field>
      <label>
        <input type="checkbox" checked={v.smtp_login} onChange={(e) => setV({ ...v, smtp_login: e.target.checked })} /> {t("mail.smtpLogin")}
      </label>
      {relay && (
        <p>
          <Button onClick={useRelay}>{t("mail.useRelay", { host: relay.host })}</Button>
        </p>
      )}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <p>
        <Button type="submit" disabled={busy}>
          {t("mail.save")}
        </Button>{" "}
        <Button onClick={() => onDone()}>{t("mail.cancel")}</Button>{" "}
        {account && <Button onClick={() => void remove()}>{t("mail.removeAccount")}</Button>}
      </p>
    </form>
  );
}

function Mailbox({ account }: { account: MailAccount }): JSX.Element {
  const base = `${API}/${account.id}`;
  const [folders, setFolders] = useState<Folder[] | null>(null);
  const [folder, setFolder] = useState("INBOX");
  const [list, setList] = useState<{ total: number; items: Summary[]; page: number } | null>(null);
  const [open, setOpen] = useState<Message | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.request<Folder[]>("GET", `${base}/folders`).then(setFolders, (e) => setError(errorText(e)));
  }, [base]);

  const loadList = useCallback(
    (page = 0) => {
      if (page === 0) setList(null);
      api.request<{ total: number; items: Summary[]; page: number }>("GET", `${base}/messages?${q(folder)}&page=${page}`).then(
        (r) => setList((old) => (page === 0 || !old ? r : { ...r, items: [...old.items, ...r.items] })),
        (e) => setError(errorText(e)),
      );
    },
    [base, folder],
  );
  useEffect(() => {
    setOpen(null);
    loadList(0);
  }, [loadList]);

  async function show(uid: number) {
    try {
      setOpen(await api.request<Message>("GET", `${base}/message/${uid}?${q(folder)}`));
      setList((l) => l && { ...l, items: l.items.map((m) => (m.uid === uid ? { ...m, seen: true } : m)) });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function remove(uid: number) {
    try {
      await api.request("DELETE", `${base}/message/${uid}?${q(folder)}`);
      setOpen(null);
      setList((l) => l && { ...l, total: l.total - 1, items: l.items.filter((m) => m.uid !== uid) });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function download(uid: number, index: number, name: string) {
    try {
      const res = await api.rawRequest(`${base}/message/${uid}/attachment/${index}?${q(folder)}`);
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  if (error) return <p role="alert">{error}</p>;
  return (
    <div className="mail-box">
      <nav aria-label={t("mail.folders")} className="mail-folders">
        <Button onClick={() => setDraft({ to: "", cc: "", subject: "", text: "", in_reply_to: "" })}>{t("mail.compose")}</Button>
        {folders === null ? (
          <Spinner />
        ) : (
          <ul>
            {folders.map((f) => (
              <li key={f.name}>
                <button type="button" className={f.name === folder ? "current" : undefined} aria-current={f.name === folder} onClick={() => setFolder(f.name)}>
                  {f.name}
                </button>
              </li>
            ))}
          </ul>
        )}
      </nav>
      <section className="mail-list" aria-label={folder}>
        <p>
          <Button onClick={() => loadList(0)}>{t("mail.refresh")}</Button>
        </p>
        {list === null && <Spinner />}
        {list?.items.length === 0 && <p className="muted">{t("mail.empty")}</p>}
        {list && list.items.length > 0 && (
          <ul>
            {list.items.map((m) => (
              <li key={m.uid}>
                <button type="button" className={`${m.seen ? "" : "unread"} ${open?.uid === m.uid ? "current" : ""}`} onClick={() => void show(m.uid)}>
                  <strong>{m.subject || t("mail.noSubject")}</strong>
                  <span className="muted">
                    {m.from}
                    {m.date ? ` · ${fmt.dateTime(m.date)}` : ""}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {list && list.items.length < list.total && <Button onClick={() => loadList(list.page + 1)}>{t("mail.more")}</Button>}
      </section>
      <section className="mail-read" aria-live="polite">
        {draft ? (
          <Compose base={base} draft={draft} onDone={() => setDraft(null)} />
        ) : open ? (
          <article>
            <h2>{open.subject || t("mail.noSubject")}</h2>
            <p className="muted">
              {t("mail.from")}: {open.from}
              <br />
              {t("mail.to")}: {open.to}
              {open.cc && (
                <>
                  <br />
                  {t("mail.cc")}: {open.cc}
                </>
              )}
              {open.date && (
                <>
                  <br />
                  {fmt.dateTime(open.date)}
                </>
              )}
            </p>
            <p>
              <Button
                onClick={() =>
                  setDraft({ to: open.from, cc: "", subject: replySubject(open.subject), text: quote(open), in_reply_to: open.message_id })
                }
              >
                {t("mail.reply")}
              </Button>{" "}
              <Button onClick={() => void remove(open.uid)}>{t("mail.delete")}</Button>
            </p>
            {open.attachments.length > 0 && (
              <div>
                <h3>{t("mail.attachments")}</h3>
                <ul>
                  {open.attachments.map((a) => (
                    <li key={a.index}>
                      <button type="button" className="link" onClick={() => void download(open.uid, a.index, a.name)}>
                        {a.name}
                      </button>{" "}
                      <span className="muted">({fmt.bytes(a.size)})</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <pre className="mail-text">{open.text}</pre>
            <p className="muted">{t("mail.textOnly")}</p>
          </article>
        ) : null}
      </section>
    </div>
  );
}

function Compose({ base, draft, onDone }: { base: string; draft: Draft; onDone: () => void }): JSX.Element {
  const [v, setV] = useState(draft);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.request("POST", `${base}/send`, v);
      toast(t("mail.sent"), { kind: "ok" });
      onDone();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="stack" onSubmit={submit}>
      <h2>{t("mail.compose")}</h2>
      <Field label={t("mail.to")}>{(p) => <input {...p} value={v.to} onChange={(e) => setV({ ...v, to: e.target.value })} required />}</Field>
      <Field label={t("mail.cc")}>{(p) => <input {...p} value={v.cc} onChange={(e) => setV({ ...v, cc: e.target.value })} />}</Field>
      <Field label={t("mail.subject")}>
        {(p) => <input {...p} value={v.subject} onChange={(e) => setV({ ...v, subject: e.target.value })} />}
      </Field>
      <Field label={t("mail.text")}>
        {(p) => <textarea {...p} rows={14} value={v.text} onChange={(e) => setV({ ...v, text: e.target.value })} />}
      </Field>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <p>
        <Button type="submit" disabled={busy}>
          {t("mail.send")}
        </Button>{" "}
        <Button onClick={onDone}>{t("mail.cancel")}</Button>
      </p>
    </form>
  );
}
