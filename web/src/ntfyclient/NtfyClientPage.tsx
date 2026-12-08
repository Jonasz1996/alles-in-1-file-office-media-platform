// /pushmeldingen (plugin ntfy-client, docs/ntfy-client.md): de web-app als ntfy-app. Links je
// topics (met het aantal ongelezen) en servers, rechts de meldingen: lezen, als gelezen markeren,
// wissen, en zelf een bericht sturen. De server haalt elke minuut op; deze pagina ververst bij een
// live gebeurtenis "ntfy-client" en met de knop Vernieuwen. Een eigen chunk, alleen als de plugin
// aan staat.

import { type FormEvent, type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { useReloadOn } from "../events";
import { errorText, fmt, t } from "../i18n";
import type { RouteProps } from "../router";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import "./ntfyclient.css";
import { MessagesTabs } from "../messages/MessagesTabs";

const API = "/api/v1/ntfy-client";

interface Server {
  id: string;
  name: string;
  url: string;
  username: string;
  auth: "none" | "login" | "token";
  /** De ingebouwde meldingen van het platform (Meldingen op je telefoon): alleen lezen */
  builtin?: boolean;
}
interface Sub {
  id: string;
  server_id: string;
  topic: string;
  name: string;
  muted?: boolean;
  /** Zoals in de ntfy-app: eronder komt een bericht binnen als gelezen, zonder melding */
  min_priority?: number;
}

// De prioriteiten van ntfy (1 min, 2 laag, 3 standaard, 4 hoog, 5 urgent) als ondergrens
const PRIORITIES = [
  [1, "ntfyc.prio1"],
  [2, "ntfyc.prio2"],
  [3, "ntfyc.prio3"],
  [4, "ntfyc.prio4"],
  [5, "ntfyc.prio5"],
] as const;
interface State {
  servers: Server[];
  subs: Sub[];
  unread: Record<string, number>;
}
export interface Message {
  id: string;
  sub_id: string;
  topic: string;
  at: string;
  title: string | null;
  message: string;
  priority: number;
  tags: string[];
  click: string | null;
  read: boolean;
}

/** Alleen http(s)-links uit een bericht openen (geen javascript: of data:). */
export function safeLink(url: string | null): string | null {
  return url && /^https?:\/\//i.test(url) ? url : null;
}

export default function NtfyClientPage(_: RouteProps): JSX.Element {
  const [state, setState] = useState<State | null>(null);
  const [current, setCurrent] = useState<string | null>(null); // null = alle
  const [items, setItems] = useState<Message[] | null>(null);
  const [more, setMore] = useState(false);
  const [form, setForm] = useState<"server" | "topic" | Server | null>(null);

  const loadState = useCallback(() => {
    api.request<State>("GET", API).then(setState, (e) => toast(errorText(e), { kind: "error" }));
  }, []);
  const loadItems = useCallback(
    (before?: string) => {
      const q = new URLSearchParams();
      if (current) q.set("sub", current);
      if (before) q.set("before", before);
      api.request<{ items: Message[] }>("GET", `${API}/messages?${q}`).then(
        (r) => {
          setItems((old) => (before && old ? [...old, ...r.items] : r.items));
          setMore(r.items.length === 50);
        },
        (e) => toast(errorText(e), { kind: "error" }),
      );
    },
    [current],
  );
  const reload = useCallback(() => {
    loadState();
    loadItems();
  }, [loadState, loadItems]);
  useEffect(loadState, [loadState]);
  useEffect(() => {
    setItems(null);
    loadItems();
  }, [loadItems]);
  useReloadOn((e) => e.type === "ntfy-client", reload, 300);

  async function refresh() {
    try {
      const r = await api.request<{ new: number; errors: Record<string, string> }>("POST", `${API}/refresh`);
      const bad = Object.keys(r.errors);
      if (bad.length && state) {
        const topics = state.subs.filter((s) => bad.includes(s.id)).map((s) => s.topic);
        toast(t("ntfyc.error", { topics: topics.join(", ") }), { kind: "error" });
      }
      reload();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function act(work: () => Promise<unknown>) {
    try {
      await work();
      reload();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  const sub = state?.subs.find((s) => s.id === current) ?? null;
  const subServer = sub ? state?.servers.find((s) => s.id === sub.server_id) : undefined;
  const label = (s: Sub) => s.name || s.topic;
  const totalUnread = Object.values(state?.unread ?? {}).reduce((a, b) => a + b, 0);

  return (
    <main className="ntfyc-page">
      <MessagesTabs current="push" />
      <PageTitle
        actions={
          state && state.subs.length > 0 ? <Button onClick={() => void refresh()}>{t("ntfyc.refresh")}</Button> : undefined
        }
      >
        {t("ntfyc.title")}
      </PageTitle>
      {state === null && <Spinner />}
      {state && state.servers.length === 0 && !form && (
        <EmptyState icon="list" title={t("ntfyc.title")} action={<Button onClick={() => setForm("server")}>{t("ntfyc.addServer")}</Button>}>
          {t("ntfyc.noServer")}
        </EmptyState>
      )}
      {form === "server" || (form && typeof form === "object") ? (
        <ServerForm server={typeof form === "object" ? form : null} onDone={() => { setForm(null); loadState(); }} />
      ) : null}
      {form === "topic" && state && (
        <TopicForm servers={state.servers.filter((s) => !s.builtin)} onDone={() => { setForm(null); reload(); }} />
      )}
      {state && state.servers.length > 0 && !form && (
        <div className="ntfyc-box">
          <nav aria-label={t("ntfyc.topics")} className="ntfyc-side">
            <ul>
              <li>
                <button type="button" aria-current={current === null} className={current === null ? "current" : undefined} onClick={() => setCurrent(null)}>
                  {t("ntfyc.all")}
                  {totalUnread > 0 && <span className="badge">{totalUnread}</span>}
                </button>
              </li>
              {state.subs.map((s) => (
                <li key={s.id}>
                  <button type="button" aria-current={current === s.id} className={current === s.id ? "current" : undefined} onClick={() => setCurrent(s.id)}>
                    {label(s)}
                    {s.muted && <span className="muted"> ({t("ntfyc.muted")})</span>}
                    {(state.unread[s.id] ?? 0) > 0 && <span className="badge">{state.unread[s.id]}</span>}
                  </button>
                </li>
              ))}
            </ul>
            <p>
              <Button onClick={() => setForm("topic")}>{t("ntfyc.addTopic")}</Button>
            </p>
            <h2>{t("ntfyc.servers")}</h2>
            <ul>
              {state.servers.map((s) => (
                <li key={s.id}>
                  {s.builtin ? (
                    <span title={t("ntfyc.builtinHelp")}>
                      {s.name || s.url} <span className="muted">({t("ntfyc.builtin")})</span>
                    </span>
                  ) : (
                    <button type="button" className="link" onClick={() => setForm(s)}>
                      {s.name || s.url}
                    </button>
                  )}
                </li>
              ))}
            </ul>
            <p>
              <Button onClick={() => setForm("server")}>{t("ntfyc.addServer")}</Button>
            </p>
          </nav>
          <section className="ntfyc-list" aria-label={sub ? label(sub) : t("ntfyc.all")}>
            {state.subs.length === 0 && <p className="muted">{t("ntfyc.noTopic")}</p>}
            <p className="ntfyc-actions">
              <Button onClick={() => void act(() => api.request("POST", `${API}/read`, current ? { sub: current } : { all: true }))}>
                {t("ntfyc.readAll")}
              </Button>{" "}
              <Button
                onClick={() =>
                  void act(async () => {
                    if (!(await confirm({ title: t("ntfyc.clear"), message: t("ntfyc.clearText"), confirm: t("ntfyc.clear"), danger: true }))) return;
                    await api.request("DELETE", `${API}/messages${current ? `?sub=${current}` : ""}`);
                  })
                }
              >
                {t("ntfyc.clear")}
              </Button>
              {sub && (
                <>
                  {" "}
                  <label className="ntfyc-prio">
                    {t("ntfyc.minPriority")}{" "}
                    <select
                      value={sub.min_priority ?? 1}
                      onChange={(e) =>
                        void act(() => api.request("PATCH", `${API}/subs/${sub.id}`, { min_priority: Number(e.target.value) }))
                      }
                    >
                      {PRIORITIES.map(([n, key]) => (
                        <option key={n} value={n}>
                          {t(key)}
                        </option>
                      ))}
                    </select>
                  </label>{" "}
                  <Button onClick={() => void act(() => api.request("PATCH", `${API}/subs/${sub.id}`, { muted: !sub.muted }))}>
                    {sub.muted ? t("ntfyc.unmute") : t("ntfyc.mute")}
                  </Button>{" "}
                  <Button
                    onClick={() =>
                      void act(async () => {
                        if (!(await confirm({ title: t("ntfyc.unsubscribe"), message: t("ntfyc.unsubscribeText"), confirm: t("ntfyc.unsubscribe") }))) return;
                        await api.request("DELETE", `${API}/subs/${sub.id}`);
                        setCurrent(null);
                      })
                    }
                  >
                    {t("ntfyc.unsubscribe")}
                  </Button>
                </>
              )}
            </p>
            {sub && !subServer?.builtin && <SendForm sub={sub} />}
            {items === null && <Spinner />}
            {items?.length === 0 && <p className="muted">{t("ntfyc.empty")}</p>}
            <ul className="ntfyc-messages">
              {items?.map((m) => {
                const link = safeLink(m.click);
                const from = state.subs.find((s) => s.id === m.sub_id);
                const below = m.priority < (from?.min_priority ?? 1);
                return (
                  <li key={m.id} className={`${m.read ? "" : "unread"} prio-${m.priority}${below ? " below" : ""}`}>
                    <div className="ntfyc-head">
                      <strong>{m.title || (from ? label(from) : m.topic)}</strong>
                      <span className="muted">
                        {fmt.dateTime(m.at)}
                        {!current && from && m.title ? ` · ${label(from)}` : ""}
                        {m.tags.length > 0 ? ` · ${m.tags.join(", ")}` : ""}
                      </span>
                    </div>
                    <p className="ntfyc-text">{m.message}</p>
                    <p>
                      {link && (
                        <a href={link} target="_blank" rel="noopener noreferrer">
                          {t("ntfyc.open")}
                        </a>
                      )}{" "}
                      {!m.read && (
                        <button type="button" className="link" onClick={() => void act(() => api.request("POST", `${API}/read`, { ids: [m.id] }))}>
                          {t("ntfyc.markRead")}
                        </button>
                      )}{" "}
                      <button type="button" className="link" onClick={() => void act(() => api.request("DELETE", `${API}/messages/${m.id}`))}>
                        {t("ntfyc.remove")}
                      </button>
                    </p>
                  </li>
                );
              })}
            </ul>
            {more && items && items.length > 0 && <Button onClick={() => loadItems(items[items.length - 1].at)}>{t("ntfyc.more")}</Button>}
          </section>
        </div>
      )}
    </main>
  );
}

function ServerForm({ server, onDone }: { server: Server | null; onDone: () => void }): JSX.Element {
  const [v, setV] = useState({ name: server?.name ?? "", url: server?.url ?? "", username: server?.username ?? "", password: "", token: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (server) await api.request("PUT", `${API}/servers/${server.id}`, v);
      else await api.request("POST", `${API}/servers`, v);
      onDone();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!server) return;
    if (!(await confirm({ title: t("ntfyc.removeServer"), message: t("ntfyc.removeServerText"), confirm: t("ntfyc.removeServer"), danger: true })))
      return;
    try {
      await api.request("DELETE", `${API}/servers/${server.id}`);
      onDone();
    } catch (err) {
      setError(errorText(err));
    }
  }

  const input = (k: keyof typeof v, label: string, type = "text", hint?: string) => (
    <Field label={label} hint={hint}>
      {(p) => <input {...p} type={type} value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })} autoComplete="off" />}
    </Field>
  );
  return (
    <form className="stack ntfyc-form" onSubmit={submit}>
      <h2>{server ? server.name || server.url : t("ntfyc.addServer")}</h2>
      {input("url", t("ntfyc.url"), "url")}
      {input("name", t("ntfyc.name"))}
      {input("username", t("ntfyc.username"))}
      {input("password", t("ntfyc.password"), "password", t("ntfyc.authHelp"))}
      {input("token", t("ntfyc.token"), "password")}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <p>
        <Button type="submit" disabled={busy}>
          {t("ntfyc.save")}
        </Button>{" "}
        <Button onClick={onDone}>{t("ntfyc.cancel")}</Button>{" "}
        {server && <Button onClick={() => void remove()}>{t("ntfyc.removeServer")}</Button>}
      </p>
    </form>
  );
}

function TopicForm({ servers, onDone }: { servers: Server[]; onDone: () => void }): JSX.Element {
  const [serverId, setServerId] = useState(servers[0]?.id ?? "");
  const [topic, setTopic] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      await api.request("POST", `${API}/subs`, { server_id: serverId, topic: topic.trim(), name });
      onDone();
    } catch (err) {
      setError(errorText(err));
    }
  }

  return (
    <form className="stack ntfyc-form" onSubmit={submit}>
      <h2>{t("ntfyc.addTopic")}</h2>
      <Field label={t("ntfyc.server")}>
        {(p) => (
          <select {...p} value={serverId} onChange={(e) => setServerId(e.target.value)}>
            {servers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name || s.url}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label={t("ntfyc.topic")}>{(p) => <input {...p} value={topic} onChange={(e) => setTopic(e.target.value)} required />}</Field>
      <Field label={t("ntfyc.name")}>{(p) => <input {...p} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <p>
        <Button type="submit">{t("ntfyc.addTopic")}</Button> <Button onClick={onDone}>{t("ntfyc.cancel")}</Button>
      </p>
    </form>
  );
}

function SendForm({ sub }: { sub: Sub }): JSX.Element {
  const [message, setMessage] = useState("");
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api.request("POST", `${API}/subs/${sub.id}/send`, { message, title });
      toast(t("ntfyc.sent"), { kind: "ok" });
      setMessage("");
      setTitle("");
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="ntfyc-send">
      <summary>{t("ntfyc.sendTitle", { topic: sub.topic })}</summary>
      <form className="stack" onSubmit={submit}>
        <Field label={t("ntfyc.subject")}>{(p) => <input {...p} value={title} onChange={(e) => setTitle(e.target.value)} />}</Field>
        <Field label={t("ntfyc.message")}>
          {(p) => <textarea {...p} rows={3} value={message} onChange={(e) => setMessage(e.target.value)} required />}
        </Field>
        <p>
          <Button type="submit" disabled={busy}>
            {t("ntfyc.send")}
          </Button>
        </p>
      </form>
    </details>
  );
}
