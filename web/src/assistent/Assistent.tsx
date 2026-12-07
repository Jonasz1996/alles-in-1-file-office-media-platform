// De AI-assistent (plugin assistent, docs/assistent.md): een knop linksonder en een chatpaneel
// dat meekijkt met de pagina en meehelpt. Een eigen chunk die alleen laadt als de plugin aan
// staat (App.tsx), dus uit = nul kost.
//
// Eén beurt: de vraag + de context van de pagina naar POST /api/v1/assistent/chat; het antwoord
// komt als stroom (wachtrij, nadenken, tekst). Vraagt het model een tool, dan voert het paneel
// die zelf uit met de sessie van de gebruiker (tools.ts), na Toestaan bij elke schrijfactie, en
// stuurt het resultaat terug voor de volgende ronde (hoogstens MAX_ROUNDS na elkaar).

import {
  type ClipboardEvent,
  type DragEvent,
  type JSX,
  type KeyboardEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { errorText, t } from "../i18n";
import { usePlugins } from "../plugins";
import { useLocation } from "../router";
import { Icon } from "../ui/Icon";
import { announce } from "../ui/toast";
import { collectContext, screenImage, shrinkImage, visibleVideo } from "./context";
import { Markdown } from "./Markdown";
import { forServer, load, pagePref, save, setPagePref } from "./store";
import { readEvents, visibleText } from "./stream";
import { describe, nameOf, type Preview, run, toolLabel } from "./tools";
import type { ChatImage, Msg, Status, ToolCall, ToolSpec } from "./types";
import "./assistent.css";

const BASE = "/api/v1/assistent";
const MAX_ROUNDS = 8;
const STATUS_MS = 30_000;
const MAX_ATTACH = 4;

type Phase =
  | { kind: "queue"; position: number }
  | { kind: "pause"; until: string }
  | { kind: "waiting"; since: number }
  | { kind: "thinking"; since: number }
  | { kind: "tool"; name: string };

interface Confirming {
  msgId: string;
  preview: Preview;
  resolve: (ok: boolean) => void;
}

let counter = 0;
function newId(): string {
  counter += 1;
  return `${Date.now().toString(36)}-${counter}`;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** De bovenste modale dialoog die open staat (de viewer van een foto of document), of null. Een
 * modale dialoog maakt de rest van de pagina inert: dan staan knop en paneel in die dialoog
 * (een portal), zodat de assistent ook meekijkt en bruikbaar blijft als er een foto open staat. */
function useModalHost(): Element | null {
  const [host, setHost] = useState<Element | null>(null);
  useEffect(() => {
    let frame = 0;
    const find = () => {
      frame = 0;
      const open = [...document.querySelectorAll("dialog[open]")].filter(
        (d) => d.matches(":modal") && !d.closest(".assistent"),
      );
      setHost(open[open.length - 1] ?? null);
    };
    const later = () => {
      if (!frame) frame = requestAnimationFrame(find);
    };
    const mo = new MutationObserver(later);
    mo.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["open"] });
    find();
    return () => {
      mo.disconnect();
      if (frame) cancelAnimationFrame(frame);
    };
  }, []);
  return host;
}

function InHost({ host, children }: { host: Element | null; children: ReactNode }): JSX.Element {
  return host ? createPortal(children, host) : <>{children}</>;
}

export default function AssistentSlot(): JSX.Element | null {
  const plugins = usePlugins();
  const user = useCurrentUser();
  const { path } = useLocation();
  if (!plugins?.has("assistent") || !user || user.role === "guest") return null;
  // De tv-weergave is schermvullend en met de afstandsbediening: daar geen knop
  if (path.startsWith("/tv")) return null;
  return <Assistent userId={user.id} />;
}

function Assistent({ userId }: { userId: string }): JSX.Element {
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<Status | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [msgs, setMsgsState] = useState<Msg[]>(() => load(userId));
  const msgsRef = useRef<Msg[]>(msgs);
  const [busy, setBusy] = useState(false);
  const [phase, setPhase] = useState<Phase | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<Confirming | null>(null);
  const [input, setInput] = useState("");
  const [attached, setAttached] = useState<ChatImage[]>([]);
  const [page, setPage] = useState(pagePref);
  const [, tick] = useState(0);
  const abortRef = useRef<AbortController | null>(null);
  const confirmRef = useRef<Confirming | null>(null);
  const statusRef = useRef<Status | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const { path } = useLocation();
  const host = useModalHost();

  const setMsgs = useCallback(
    (next: Msg[]) => {
      msgsRef.current = next;
      setMsgsState(next);
      save(userId, next);
    },
    [userId],
  );
  const patch = useCallback(
    (id: string, fn: (m: Msg) => Msg) => setMsgs(msgsRef.current.map((m) => (m.id === id ? fn(m) : m))),
    [setMsgs],
  );

  // --- status: welk model, kan het zien, welke tools ---
  const loadStatus = useCallback(async () => {
    try {
      const s = await api.request<Status>("GET", `${BASE}/status`);
      statusRef.current = s;
      setStatus(s);
      setStatusError(null);
    } catch (e) {
      setStatusError(errorText(e));
    }
  }, []);
  useEffect(() => {
    if (!open) return;
    void loadStatus();
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void loadStatus();
    }, STATUS_MS);
    return () => clearInterval(timer);
  }, [open, loadStatus]);

  // De seconden bij "wacht op de AI-server" en "denkt na"
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, [busy]);

  // Naar beneden scrollen bij nieuwe tekst, behalve als de gebruiker zelf omhoog scrolde
  const stick = useRef(true);
  useEffect(() => {
    const el = listRef.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  });

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  // Afbreken als het paneel helemaal weggaat (uitloggen, plugin uit)
  useEffect(() => () => abortRef.current?.abort(), []);

  // --- bevestigen ---
  const askConfirm = useCallback(
    async (msgId: string, spec: ToolSpec, args: Record<string, unknown>, signal: AbortSignal): Promise<boolean> => {
      const preview = await describe(spec, args);
      if (signal.aborted) return false;
      patch(msgId, (m) => ({ ...m, state: "pending" }));
      setOpen(true);
      announce(t("assistent.confirm.title"));
      const ok = await new Promise<boolean>((resolve) => {
        const c: Confirming = { msgId, preview, resolve };
        confirmRef.current = c;
        setConfirming(c);
        signal.addEventListener("abort", () => resolve(false), { once: true });
      });
      confirmRef.current = null;
      setConfirming(null);
      patch(msgId, (m) => ({ ...m, state: ok ? "running" : "denied" }));
      return ok;
    },
    [patch],
  );

  // --- het gesprek ---
  const converse = useCallback(async () => {
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setBusy(true);
    setError(null);
    let reply: Msg | null = null;
    try {
      for (let round = 0; round < MAX_ROUNDS; round++) {
        const ctx = collectContext(pagePref());
        if (ctx.bestand_id) ctx.bestand_naam = await nameOf(ctx.bestand_id);
        const history = forServer(msgsRef.current);
        const r: Msg = { id: newId(), role: "assistant", content: "" };
        reply = r;
        setMsgs([...msgsRef.current, r]);
        setPhase({ kind: "waiting", since: Date.now() });
        const res = await api.rawRequest(`${BASE}/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/x-ndjson" },
          body: JSON.stringify({ messages: history, context: ctx }),
          signal: ctrl.signal,
        });
        let calls: ToolCall[] = [];
        let failed = false;
        let text = "";
        for await (const ev of readEvents(res)) {
          if (ev.type === "queue") setPhase({ kind: "queue", position: ev.position });
          else if (ev.type === "pause") setPhase({ kind: "pause", until: ev.until });
          else if (ev.type === "start") setPhase({ kind: "waiting", since: Date.now() });
          else if (ev.type === "thinking") setPhase({ kind: "thinking", since: Date.now() });
          else if (ev.type === "delta") {
            text += ev.text;
            const shown = visibleText(text);
            setPhase(shown.thinking && !shown.text ? { kind: "thinking", since: Date.now() } : null);
            patch(r.id, (m) => ({ ...m, content: text }));
          } else if (ev.type === "tool_calls") calls = ev.calls;
          else if (ev.type === "error") {
            failed = true;
            const { code, message, type: _type, ...params } = ev;
            setError(errorText({ code: `assistent_${code}`, message, params }));
          }
        }
        const final = visibleText(text).text;
        if (!final && !calls.length) {
          setMsgs(msgsRef.current.filter((m) => m.id !== r.id));
          reply = null;
          if (!failed) setError(t("assistent.offline"));
          return;
        }
        patch(r.id, (m) => ({ ...m, content: final, tool_calls: calls.length ? calls : undefined }));
        reply = null;
        if (failed) return;
        if (!calls.length) {
          announce(final.slice(0, 300));
          return;
        }
        for (const call of calls) {
          if (ctrl.signal.aborted) return;
          const spec = statusRef.current?.tools.find((s) => s.name === call.name);
          const tool: Msg = {
            id: newId(),
            role: "tool",
            content: "",
            tool_name: call.name,
            tool_call_id: call.id,
            state: "running",
          };
          setMsgs([...msgsRef.current, tool]);
          if (!spec) {
            patch(tool.id, (m) => ({
              ...m,
              content: t("assistent.tool.unknown", { tool: call.name }),
              state: "error",
            }));
            continue;
          }
          setPhase({ kind: "tool", name: call.name });
          const outcome =
            spec.kind === "image" && !statusRef.current?.vision
              ? { content: t("assistent.noVision"), ok: false }
              : await run(spec, call.arguments ?? {}, () =>
                  askConfirm(tool.id, spec, call.arguments ?? {}, ctrl.signal),
                );
          patch(tool.id, (m) => ({
            ...m,
            content: outcome.content,
            images: "images" in outcome ? outcome.images : undefined,
            state: m.state === "denied" ? "denied" : outcome.ok ? "done" : "error",
          }));
          // Na een andere pagina even wachten: de volgende ronde leest de nieuwe pagina
          if (spec.kind === "navigate" && outcome.ok) await sleep(800);
        }
      }
      setMsgs([
        ...msgsRef.current,
        { id: newId(), role: "assistant", content: t("assistent.result.rounds", { count: MAX_ROUNDS }) },
      ]);
    } catch (e) {
      if (ctrl.signal.aborted) {
        const r = reply as Msg | null;
        if (r) patch(r.id, (m) => ({ ...m, content: visibleText(m.content).text || t("assistent.stopped") }));
      } else {
        const r = reply as Msg | null;
        if (r && !msgsRef.current.find((m) => m.id === r.id)?.content)
          setMsgs(msgsRef.current.filter((m) => m.id !== r.id));
        setError(errorText(e));
      }
    } finally {
      confirmRef.current?.resolve(false);
      abortRef.current = null;
      setBusy(false);
      setPhase(null);
    }
  }, [askConfirm, patch, setMsgs]);

  const send = useCallback(
    (text: string) => {
      const content = text.trim();
      if ((!content && !attached.length) || busy) return;
      setMsgs([
        ...msgsRef.current,
        { id: newId(), role: "user", content, images: attached.length ? attached : undefined },
      ]);
      setInput("");
      setAttached([]);
      stick.current = true;
      void converse();
    },
    [attached, busy, converse, setMsgs],
  );

  const stop = () => abortRef.current?.abort();

  const reset = () => {
    abortRef.current?.abort();
    setMsgs([]);
    setError(null);
    setAttached([]);
    inputRef.current?.focus();
  };

  const attach = (img: ChatImage) => setAttached((a) => [...a, img].slice(-MAX_ATTACH));

  const addFiles = async (files: Iterable<File>) => {
    for (const f of files) {
      if (!f.type.startsWith("image/")) continue;
      try {
        attach({ data: await shrinkImage(f), label: f.name || t("assistent.attach") });
      } catch {
        setError(t("assistent.imageTooBig"));
      }
    }
  };

  const onPaste = (e: ClipboardEvent<HTMLTextAreaElement>) => {
    const files = [...e.clipboardData.files].filter((f) => f.type.startsWith("image/"));
    if (files.length) {
      e.preventDefault();
      void addFiles(files);
    }
  };

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    const files = [...e.dataTransfer.files].filter((f) => f.type.startsWith("image/"));
    if (files.length) {
      e.preventDefault();
      void addFiles(files);
    }
  };

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send(input);
    }
  };

  const grabScreen = async () => {
    const ctx = collectContext(false);
    const img = screenImage(ctx, { video: t("assistent.screenVideo"), file: t("assistent.screenFile") });
    if (!img) return;
    if (img.file_id) img.label = await nameOf(img.file_id);
    attach(img);
  };

  const togglePage = (on: boolean) => {
    setPage(on);
    setPagePref(on);
  };

  const vision = !!status?.vision;
  // "Beeld meesturen" alleen als er iets te zien is: een open bestand of een video
  const canScreen = vision && (!!collectContextSafe(path).bestand_id || !!visibleVideoSafe());
  const seconds = (since: number) => Math.max(0, Math.round((Date.now() - since) / 1000));
  const phaseText =
    phase === null
      ? null
      : phase.kind === "queue"
        ? t("assistent.status.queue", { position: phase.position })
        : phase.kind === "pause"
          ? t("assistent.status.pause", { until: phase.until })
          : phase.kind === "waiting"
            ? t("assistent.status.waiting", { seconds: seconds(phase.since) })
            : phase.kind === "thinking"
              ? t("assistent.status.thinking", { seconds: seconds(phase.since) })
              : t("assistent.status.tool", { tool: toolLabel(phase.name) });
  const offline = status && (!status.reachable || status.error);

  if (!open) {
    return (
      <InHost host={host}>
        <div className="assistent">
          <button
            type="button"
            className={confirming ? "assistent-fab assistent-fab-ask" : "assistent-fab"}
            aria-label={t("assistent.open")}
            title={t("assistent.open")}
            onClick={() => setOpen(true)}
          >
            <Icon name="comment" size={24} />
            {busy && <span className="assistent-fab-dot" aria-hidden="true" />}
          </button>
        </div>
      </InHost>
    );
  }

  return (
    <InHost host={host}>
      <div className="assistent">
        <section
          className="assistent-panel"
          role="dialog"
          aria-modal="false"
          aria-labelledby="assistent-titel"
          onKeyDown={(e) => {
            if (e.key === "Escape" && !confirming) {
              // Niet ook de viewer eronder sluiten (een modale dialoog sluit op Escape)
              e.preventDefault();
              e.stopPropagation();
              setOpen(false);
            }
          }}
          onDragOver={(e) => {
            if (vision && [...e.dataTransfer.types].includes("Files")) e.preventDefault();
          }}
          onDrop={vision ? onDrop : undefined}
        >
          <header className="assistent-head">
            <h2 id="assistent-titel">{t("assistent.title")}</h2>
            <span className="assistent-model" title={status?.model ?? undefined}>
              {status?.model ? t("assistent.model", { model: status.model }) : status ? t("assistent.noModel") : ""}
            </span>
            <button type="button" className="assistent-link" onClick={reset} disabled={!msgs.length && !busy}>
              {t("assistent.newChat")}
            </button>
            <button
              type="button"
              className="icon-button"
              aria-label={t("assistent.close")}
              title={t("assistent.close")}
              onClick={() => setOpen(false)}
            >
              <Icon name="close" size={20} />
            </button>
          </header>

          {(offline || statusError) && (
            <p className="assistent-warn" role="status">
              <Icon name="warning" size={16} /> {statusError ?? status?.error?.message ?? t("assistent.offline")}
            </p>
          )}

          <div
            className="assistent-list"
            ref={listRef}
            onScroll={(e) => {
              const el = e.currentTarget;
              stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
            }}
          >
            {!msgs.length && (
              <div className="assistent-empty">
                <p>{t("assistent.empty")}</p>
                <ul>
                  {(["files", "find", "tidy", "look"] as const).map((k) => (
                    <li key={k}>
                      <button
                        type="button"
                        className="assistent-example"
                        onClick={() => send(t(`assistent.examples.${k}`))}
                        disabled={busy}
                      >
                        {t(`assistent.examples.${k}`)}
                      </button>
                    </li>
                  ))}
                </ul>
                <p className="assistent-note">{t("assistent.kept")}</p>
              </div>
            )}
            {msgs.map((m) => (
              <MessageView key={m.id} m={m} confirming={confirming?.msgId === m.id ? confirming : null} />
            ))}
            {phaseText && (
              <p className="assistent-phase" role="status">
                <span className="assistent-dots" aria-hidden="true" /> {phaseText}
              </p>
            )}
            {error && (
              <div className="assistent-error" role="alert">
                <p>{error}</p>
                {!busy && msgs.some((m) => m.role === "user") && (
                  <button type="button" className="assistent-link" onClick={() => void converse()}>
                    {t("assistent.retry")}
                  </button>
                )}
              </div>
            )}
          </div>

          {attached.length > 0 && (
            <ul className="assistent-attached">
              {attached.map((img, i) => (
                <li key={i}>
                  {img.data ? <img src={img.data} alt="" /> : <Icon name="image" size={16} />}
                  <span>{img.label}</span>
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={t("assistent.removeImage")}
                    title={t("assistent.removeImage")}
                    onClick={() => setAttached((a) => a.filter((_, j) => j !== i))}
                  >
                    <Icon name="close" size={16} />
                  </button>
                </li>
              ))}
            </ul>
          )}

          <form
            className="assistent-form"
            onSubmit={(e) => {
              e.preventDefault();
              send(input);
            }}
          >
            <textarea
              ref={inputRef}
              value={input}
              rows={2}
              placeholder={t("assistent.placeholder")}
              aria-label={t("assistent.placeholder")}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={onKey}
              onPaste={vision ? onPaste : undefined}
            />
            <div className="assistent-tools">
              <label className="assistent-check" title={t("assistent.pageHelp")}>
                <input type="checkbox" checked={page} onChange={(e) => togglePage(e.target.checked)} />{" "}
                {t("assistent.page")}
              </label>
              <span className="spacer" />
              {canScreen && (
                <button
                  type="button"
                  className="assistent-link"
                  onClick={() => void grabScreen()}
                  title={t("assistent.screenHelp")}
                >
                  {t("assistent.screen")}
                </button>
              )}
              {vision && (
                <>
                  <input
                    ref={fileRef}
                    type="file"
                    accept="image/*"
                    multiple
                    hidden
                    onChange={(e) => {
                      void addFiles(e.target.files ?? []);
                      e.target.value = "";
                    }}
                  />
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={t("assistent.attach")}
                    title={t("assistent.attach")}
                    onClick={() => fileRef.current?.click()}
                  >
                    <Icon name="image" size={20} />
                  </button>
                </>
              )}
              {busy ? (
                <button type="button" className="secondary" onClick={stop}>
                  {t("assistent.stop")}
                </button>
              ) : (
                <button type="submit" className="primary" disabled={!input.trim() && !attached.length}>
                  {t("assistent.send")}
                </button>
              )}
            </div>
          </form>
        </section>
      </div>
    </InHost>
  );
}

/** Het adres lezen zonder de DOM (voor de knop Beeld meesturen tijdens het renderen). */
function collectContextSafe(_path: string) {
  try {
    return collectContext(false);
  } catch {
    return { pad: "" };
  }
}

function visibleVideoSafe(): HTMLVideoElement | null {
  try {
    return visibleVideo();
  } catch {
    return null;
  }
}

function MessageView({ m, confirming }: { m: Msg; confirming: Confirming | null }): JSX.Element | null {
  if (m.role === "user") {
    return (
      <div className="assistent-msg assistent-user">
        <span className="sr-only">{t("assistent.you")}: </span>
        {m.content && <p>{m.content}</p>}
        {!!m.images?.length && (
          <ul className="assistent-images">
            {m.images.map((img, i) => (
              <li key={i}>
                {img.data ? <img src={img.data} alt={img.label ?? ""} /> : <Icon name="image" size={16} />} {img.label}
              </li>
            ))}
          </ul>
        )}
      </div>
    );
  }
  if (m.role === "assistant") {
    const shown = visibleText(m.content).text;
    if (!shown) return null;
    return (
      <div className="assistent-msg assistent-bot">
        <span className="sr-only">{t("assistent.assistant")}: </span>
        <Markdown text={shown} />
      </div>
    );
  }
  // Een tool: één regel, met de details uitklapbaar; een vraag om bevestiging als kaart
  const label = toolLabel(m.tool_name ?? "");
  const line =
    m.state === "denied"
      ? t("assistent.tool.denied", { tool: label })
      : m.state === "error"
        ? t("assistent.tool.failed", { tool: label, error: m.content.replace(/^Fout: /, "") })
        : m.state === "done"
          ? t("assistent.tool.done", { tool: label })
          : t("assistent.status.tool", { tool: label });
  return (
    <div className={`assistent-tool assistent-tool-${m.state ?? "done"}`}>
      {confirming ? (
        <div className="assistent-confirm" role="group" aria-labelledby={`bevestig-${m.id}`}>
          <p id={`bevestig-${m.id}`}>
            <strong>{t("assistent.confirm.title")}</strong>
          </p>
          <p className="assistent-confirm-what">{confirming.preview.title}</p>
          {confirming.preview.lines.map((l, i) => (
            <p key={i}>{l}</p>
          ))}
          {confirming.preview.text && (
            <>
              <p>{t("assistent.confirm.content")}</p>
              <pre>{confirming.preview.text}</pre>
            </>
          )}
          <div className="assistent-confirm-buttons">
            <button type="button" className="primary" onClick={() => confirming.resolve(true)} autoFocus>
              {t("assistent.confirm.allow")}
            </button>
            <button type="button" className="secondary" onClick={() => confirming.resolve(false)}>
              {t("assistent.confirm.deny")}
            </button>
          </div>
        </div>
      ) : m.content && m.state !== "running" && m.state !== "pending" ? (
        <details>
          <summary>
            <Icon name={m.state === "done" ? "check" : m.state === "denied" ? "close" : "warning"} size={16} /> {line}
          </summary>
          <pre>{m.content}</pre>
        </details>
      ) : (
        <p>
          <Icon name="settings" size={16} /> {line}
        </p>
      )}
    </div>
  );
}
