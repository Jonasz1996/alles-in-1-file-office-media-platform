// De AI-assistent (plugin assistent, docs/assistent.md): een knop rechtsboven in de balk, naast de
// meldingen (Jonas, 7-12), en een chatpaneel eronder dat meekijkt met de pagina en meehelpt. Een
// eigen chunk die alleen laadt als de plugin aan staat (App.tsx), dus uit = nul kost.
//
// Staat er geen model geladen, dan laadt de knop "Model laden" in het paneel hetzelfde model
// (POST /api/v1/assistent/load), met een geschatte voortgang (progress.ts).
//
// Eén beurt: de vraag + de context van de pagina naar POST /api/v1/assistent/chat; het antwoord
// komt als stroom (wachtrij, nadenken, tekst). Vraagt het model een tool, dan voert het paneel
// die zelf uit met de sessie van de gebruiker (tools.ts), na Toestaan bij elke schrijfactie, en
// stuurt het resultaat terug voor de volgende ronde (hoogstens MAX_ROUNDS na elkaar).

import {
  type ClipboardEvent,
  type CSSProperties,
  type DragEvent,
  type JSX,
  type KeyboardEvent,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { errorText, t } from "../i18n";
import { showMediaNav, useMediaStatus } from "../media";
import type { Who } from "../nav/apps";
import { usePlugins } from "../plugins";
import { useLocation } from "../router";
import { Icon } from "../ui/Icon";
import { announce } from "../ui/toast";
import { lastSeen, startCapture } from "./capture";
import { collectContext, type Role, screenImage, shrinkImage, visibleVideo } from "./context";
import { emit, register, type Stem } from "./bridge";
import { Markdown } from "./Markdown";
import { type Page, pageList } from "./pages";
import { clockOf, type LoadClock, loadPercent, secondsLeft } from "./progress";
import { Refs } from "./refs";
import {
  canShare,
  onSharing,
  ShareError,
  screenPref,
  screenshot,
  setScreenPref,
  sharing,
  startSharing,
  stopSharing,
} from "./screen";
import { forServer, load, loadRefs, pagePref, save, saveRefs, setPagePref } from "./store";
import { readEvents, visibleText } from "./stream";
import { describe, nameOf, type Preview, run, toolLabel } from "./tools";
import type { ChatImage, LoadOffer, Msg, PageContext, Status, ToolCall, ToolSpec } from "./types";
import "./assistent.css";

const BASE = "/api/v1/assistent";
const MAX_ROUNDS = 8;
const STATUS_MS = 30_000;
const MAX_ATTACH = 4;

type Phase =
  | { kind: "loading"; clock: LoadClock }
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
/** Zo lang mag het antwoord van een tool zijn als de status het (nog) niet zegt */
const RESULT_CHARS = 2400;

/** Na ga_naar: wachten tot de nieuwe pagina haar gegevens heeft (stil op het netwerk), zodat de
 * volgende ronde die meekrijgt. Hoogstens 3 s. */
async function settle(): Promise<void> {
  const start = Date.now();
  await sleep(500);
  for (;;) {
    const now = Date.now();
    const quiet = now - lastSeen() >= 400;
    if (now - start > 3000 || (quiet && (lastSeen() > start || now - start > 1500))) return;
    await sleep(100);
  }
}

/** De pagina nu, met de namen van de open map en het open bestand. */
async function pageNow(share: boolean, pages: readonly Page[], role: Role): Promise<PageContext> {
  const ctx = collectContext(share, pages, role);
  if (share && ctx.bestand_id) ctx.bestand_naam = await nameOf(ctx.bestand_id);
  if (share && ctx.map_id) ctx.map_naam = await nameOf(ctx.map_id);
  return ctx;
}

/** De tekst bij een tabblad dat niet gedeeld werd (screen.ts). */
function shareText(e: unknown): string {
  return e instanceof ShareError && e.code === "surface" ? t("assistent.screenSurface") : t("assistent.screenDenied");
}

/** Wat het model van de pagina ziet: met korte ids (refs.ts). */
function forModel(ctx: PageContext, refs: Refs): PageContext {
  return JSON.parse(refs.short(JSON.stringify(ctx))) as PageContext;
}

/** De bovenste modale dialoog die open staat (de viewer van een foto of document), of null. Een
 * modale dialoog maakt de rest van de pagina inert (ook de balk bovenaan): dan staan een eigen
 * knop en het paneel in die dialoog (een portal), zodat de assistent ook meekijkt en bruikbaar
 * blijft als er een foto open staat. */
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

export default function AssistentSlot(): JSX.Element | null {
  const plugins = usePlugins();
  const user = useCurrentUser();
  const { path } = useLocation();
  if (!plugins?.has("assistent") || !user || user.role === "guest") return null;
  // De tv-weergave is schermvullend en met de afstandsbediening: daar geen knop
  if (path.startsWith("/tv")) return null;
  return <Assistent userId={user.id} admin={user.role === "admin"} />;
}

/** Meteen open met ?assistent=1 (de auto-launcher van de Android-app, 0.7.0). Puur, getest. */
export function openFromUrl(search: string): boolean {
  return new URLSearchParams(search).get("assistent") === "1";
}

function Assistent({ userId, admin }: { userId: string; admin: boolean }): JSX.Element {
  const [open, setOpen] = useState(() => openFromUrl(window.location.search));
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
  // Scherm meesturen (screen.ts): de keuze, en of het tabblad nu gedeeld wordt
  const [screenOn, setScreenOn] = useState(screenPref);
  const screenRef = useRef(screenOn);
  screenRef.current = screenOn;
  const [shared, setShared] = useState(sharing);
  const panelRef = useRef<HTMLElement>(null);
  const sendingRef = useRef(false);
  // Jarvis (plugin jarvis, bridge.ts): de taal van een gesproken vraag; het antwoord wordt voorgelezen
  const voiceRef = useRef<Stem | null>(null);
  const [, tick] = useState(0);
  const abortRef = useRef<AbortController | null>(null);
  const confirmRef = useRef<Confirming | null>(null);
  const statusRef = useRef<Status | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const { path } = useLocation();
  const host = useModalHost();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const [top, setTop] = useState(64);
  // Het laden van het model: de eigen laadbeurt (de knop) of die van iemand anders (de status)
  const [loadClock, setLoadClock] = useState<LoadClock | null>(null);
  const [ownLoad, setOwnLoad] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const loadAbort = useRef<AbortController | null>(null);
  // De korte ids van dit gesprek (refs.ts) en welke pagina's deze gebruiker heeft (pages.ts)
  const refsRef = useRef<Refs | null>(null);
  if (!refsRef.current) refsRef.current = loadRefs(userId);
  const plugins = usePlugins();
  const media = showMediaNav(useMediaStatus(), false);
  const who = useMemo<Who>(() => ({ guest: false, admin, media, plugins }), [admin, media, plugins]);
  const whoRef = useRef(who);
  whoRef.current = who;
  const role: Role = admin ? "admin" : "user";

  // Meekijken met wat de pagina's van de server laden (capture.ts): vanaf nu, en wat er bij het
  // opstarten al binnenkwam
  useEffect(() => startCapture(), []);
  // Het delen start of stopt: het vinkje bijwerken. Stopt het (ook via "Stoppen met delen" in de
  // balk van de browser), dan gaat het vinkje uit: anders vraagt de browser het bij de volgende
  // vraag meteen opnieuw
  useEffect(
    () =>
      onSharing(() => {
        const on = sharing();
        setShared(on);
        if (!on && screenRef.current) {
          setScreenOn(false);
          setScreenPref(false);
        }
      }),
    [],
  );
  // Weg (uitloggen, plugin uit): niet blijven delen
  useEffect(() => () => stopSharing(), []);

  /** Het paneel even verbergen voor een schermafbeelding (screen.ts). */
  const hidePanel = useCallback(() => {
    const el = panelRef.current;
    const before = el?.style.visibility ?? "";
    if (el) el.style.visibility = "hidden";
    return () => {
      if (el) el.style.visibility = before;
    };
  }, []);

  /** Een schermafbeelding van het tabblad, als Scherm meesturen aan staat en het model kan zien. */
  const shotNow = useCallback(async (): Promise<ChatImage | null> => {
    if (!screenRef.current || !statusRef.current?.vision || !sharing()) return null;
    const data = await screenshot(hidePanel);
    return data ? { data, label: t("assistent.screenShot"), scherm: true } : null;
  }, [hidePanel]);

  const setMsgs = useCallback(
    (next: Msg[]) => {
      msgsRef.current = next;
      setMsgsState(next);
      save(userId, next);
      emit({ type: "msgs" });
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
      if (!loadAbort.current) setLoadClock(s.loading ? clockOf(s.loading) : null);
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

  // Laadt iemand anders het model (een andere gebruiker, of een vraag): elke seconde kijken
  const following = open && !!loadClock && !ownLoad;
  useEffect(() => {
    if (!following) return;
    const timer = setInterval(() => void loadStatus(), 1000);
    return () => clearInterval(timer);
  }, [following, loadStatus]);

  // Het paneel net onder de balk bovenaan, rechts (in een open dialoog: linksonder, zie css)
  useLayoutEffect(() => {
    if (!open) return;
    const place = () => {
      const bar = buttonRef.current?.closest(".topbar") ?? buttonRef.current;
      const r = bar?.getBoundingClientRect();
      if (r) setTop(Math.max(8, Math.round(r.bottom + 8)));
    };
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [open]);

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

  // Afbreken als het paneel helemaal weggaat (uitloggen, plugin uit). Het laden van het model
  // loopt op de server gewoon door.
  useEffect(
    () => () => {
      abortRef.current?.abort();
      loadAbort.current?.abort();
    },
    [],
  );

  // --- het model laden (POST /load: voortgang als stroom) ---
  const startLoad = useCallback(
    async (model: string | null) => {
      if (loadAbort.current) return;
      const ctrl = new AbortController();
      loadAbort.current = ctrl;
      setOwnLoad(true);
      setLoadError(null);
      const offer = statusRef.current?.load;
      const name = model ?? offer?.model ?? "";
      setLoadClock({ model: name, since: Date.now(), expected: offer?.expected ?? 20 });
      announce(t("assistent.load.busy", { model: name }));
      try {
        const res = await api.rawRequest(`${BASE}/load`, {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/x-ndjson" },
          body: JSON.stringify(model ? { model } : {}),
          signal: ctrl.signal,
        });
        for await (const ev of readEvents(res)) {
          if (ev.type === "loading") setLoadClock(clockOf(ev));
          else if (ev.type === "loaded") announce(t("assistent.load.done", { model: ev.model }));
          else if (ev.type === "error") {
            const { code, message, type: _type, ...params } = ev;
            setLoadError(errorText({ code: `assistent_${code}`, message, params }));
          }
        }
      } catch (e) {
        if (!ctrl.signal.aborted) setLoadError(errorText(e));
      } finally {
        loadAbort.current = null;
        setOwnLoad(false);
        setLoadClock(null);
        if (!ctrl.signal.aborted) void loadStatus();
      }
    },
    [loadStatus],
  );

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
        emit({ type: "confirm", title: preview.title, lines: preview.lines });
        signal.addEventListener("abort", () => resolve(false), { once: true });
      });
      confirmRef.current = null;
      setConfirming(null);
      emit({ type: "confirmed", ok });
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
    // Voor Jarvis: hoe het gesprek eindigde (bridge.ts)
    let ended: string | null = null;
    const failWith = (text: string) => {
      ended = text;
      setError(text);
    };
    try {
      const refs = refsRef.current ?? new Refs();
      for (let round = 0; round < MAX_ROUNDS; round++) {
        const pages = pageList(whoRef.current, role);
        const ctx = forModel(await pageNow(pagePref(), pages, role), refs);
        saveRefs(userId, refs);
        const history = forServer(msgsRef.current);
        const r: Msg = { id: newId(), role: "assistant", content: "" };
        reply = r;
        setMsgs([...msgsRef.current, r]);
        setPhase({ kind: "waiting", since: Date.now() });
        emit({ type: "round" });
        const res = await api.rawRequest(`${BASE}/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/x-ndjson" },
          body: JSON.stringify({ messages: history, context: ctx, stem: voiceRef.current ?? undefined }),
          signal: ctrl.signal,
        });
        let calls: ToolCall[] = [];
        let failed = false;
        let text = "";
        let sawLoading = false;
        for await (const ev of readEvents(res)) {
          if (ev.type === "loading") {
            // Het model laadt eerst (de knop, of vanzelf): dezelfde balk als bij de knop
            sawLoading = true;
            setPhase({ kind: "loading", clock: clockOf(ev) });
            continue;
          }
          if (sawLoading && ev.type !== "error") {
            sawLoading = false;
            void loadStatus(); // het model staat er nu: naam en mogelijkheden opnieuw lezen
          }
          if (ev.type === "queue") setPhase({ kind: "queue", position: ev.position });
          else if (ev.type === "pause") setPhase({ kind: "pause", until: ev.until });
          else if (ev.type === "start") setPhase({ kind: "waiting", since: Date.now() });
          else if (ev.type === "thinking") setPhase({ kind: "thinking", since: Date.now() });
          else if (ev.type === "delta") {
            text += ev.text;
            const shown = visibleText(text);
            setPhase(shown.thinking && !shown.text ? { kind: "thinking", since: Date.now() } : null);
            patch(r.id, (m) => ({ ...m, content: text }));
            emit({ type: "delta", text: shown.text });
          } else if (ev.type === "tool_calls") calls = ev.calls;
          else if (ev.type === "error") {
            failed = true;
            const { code, message, type: _type, ...params } = ev;
            failWith(errorText({ code: `assistent_${code}`, message, params }));
          }
        }
        const final = visibleText(text).text;
        if (!final && !calls.length) {
          setMsgs(msgsRef.current.filter((m) => m.id !== r.id));
          reply = null;
          if (!failed) failWith(t("assistent.offline"));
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
              : await run(spec, call.arguments ?? {}, (args) => askConfirm(tool.id, spec, args, ctrl.signal), {
                  page: async () => forModel(await pageNow(pagePref(), pageList(whoRef.current, role), role), refs),
                  pages,
                  role,
                  refs,
                  max: statusRef.current?.result_chars ?? RESULT_CHARS,
                });
          saveRefs(userId, refs);
          patch(tool.id, (m) => ({
            ...m,
            content: outcome.content,
            images: "images" in outcome ? outcome.images : undefined,
            state: m.state === "denied" ? "denied" : outcome.ok ? "done" : "error",
          }));
          // Na een andere pagina even wachten: de volgende ronde leest de nieuwe pagina (en ziet
          // haar, met Scherm meesturen)
          if (spec.kind === "navigate" && outcome.ok) {
            await settle();
            const shot = await shotNow();
            if (shot) patch(tool.id, (m) => ({ ...m, images: [shot] }));
          }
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
        failWith(errorText(e));
        void loadStatus(); // bv. geen model geladen: dan toont het paneel de knop Model laden
      }
    } finally {
      confirmRef.current?.resolve(false);
      abortRef.current = null;
      voiceRef.current = null;
      setBusy(false);
      setPhase(null);
      emit({ type: "end", error: ended });
    }
  }, [askConfirm, loadStatus, patch, setMsgs, role, userId, shotNow]);

  const send = useCallback(
    async (text: string) => {
      const content = text.trim();
      if ((!content && !attached.length) || busy || sendingRef.current) return;
      sendingRef.current = true;
      try {
        const images = [...attached];
        // Scherm meesturen: bij de eerste vraag van een sessie vraagt de browser het delen (dit
        // gebeurt bij een klik of toets, dat moet); daarna gaat er vanzelf een afbeelding mee
        // (Een gesproken vraag vraagt het delen nooit: dat moet bij een klik)
        if (screenRef.current && statusRef.current?.vision && canShare() && (!voiceRef.current || sharing())) {
          try {
            if (!sharing()) await startSharing();
            const shot = await shotNow();
            if (shot) images.push(shot);
          } catch (e) {
            // Niet gedeeld: uitzetten, anders vraagt de browser het bij elke vraag opnieuw
            setScreenOn(false);
            setScreenPref(false);
            setError(shareText(e));
          }
        }
        setMsgs([
          ...msgsRef.current,
          { id: newId(), role: "user", content, images: images.length ? images : undefined },
        ]);
        setInput("");
        setAttached([]);
        stick.current = true;
        void converse();
      } finally {
        sendingRef.current = false;
      }
    },
    [attached, busy, converse, setMsgs, shotNow],
  );

  const stop = () => abortRef.current?.abort();

  const reset = () => {
    abortRef.current?.abort();
    refsRef.current = new Refs();
    saveRefs(userId, refsRef.current);
    setMsgs([]);
    setError(null);
    setAttached([]);
    inputRef.current?.focus();
  };

  // Jarvis (bridge.ts): vragen stellen, stoppen en bevestigen zonder het paneel
  const busyRef = useRef(busy);
  busyRef.current = busy;
  const sendRef = useRef(send);
  sendRef.current = send;
  const resetRef = useRef(reset);
  resetRef.current = reset;
  useEffect(
    () =>
      register({
        ask: async (text, opts) => {
          if (busyRef.current || sendingRef.current || !text.trim()) return false;
          voiceRef.current = opts?.stem ?? null;
          busyRef.current = true;
          await sendRef.current(text);
          return true;
        },
        stop: () => abortRef.current?.abort(),
        confirm: (ok) => confirmRef.current?.resolve(ok),
        open: () => setOpen(true),
        busy: () => busyRef.current || sendingRef.current,
        msgs: () => msgsRef.current,
        reset: () => resetRef.current(),
      }),
    [],
  );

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
      void send(input);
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

  const toggleScreen = async (on: boolean) => {
    setScreenOn(on);
    setScreenPref(on);
    setError(null);
    if (!on) {
      stopSharing();
      return;
    }
    try {
      await startSharing();
    } catch (e) {
      setScreenOn(false);
      setScreenPref(false);
      setError(shareText(e));
    }
  };

  const vision = !!status?.vision;
  // Scherm meesturen: een model dat kan zien, en een browser die een tabblad kan delen (computer)
  const canShareScreen = vision && canShare();
  // "Beeld meesturen" alleen als er iets te zien is: een open bestand of een video
  const canScreen = vision && (!!collectContextSafe(path).bestand_id || !!visibleVideoSafe());
  const seconds = (since: number) => Math.max(0, Math.round((Date.now() - since) / 1000));
  const phaseText =
    phase === null || phase.kind === "loading"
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
  // Niets geladen: dat zegt het vak "Model laden"; andere problemen een regel bovenaan
  const offer = status?.error?.code === "not_loaded" ? status.load : null;
  const statusProblem =
    statusError ??
    (status && !offer
      ? status.error
        ? errorText({
            code: `assistent_${status.error.code}`,
            message: status.error.message,
            params: status.error,
          })
        : !status.reachable
          ? t("assistent.offline")
          : null
      : null);
  // Het model laadt nu: de balk staat bovenaan (de knop, iemand anders) of in het gesprek (een vraag)
  const chatLoad = phase?.kind === "loading" && !loadClock ? phase.clock : null;
  const loading = !!loadClock || !!chatLoad;

  const close = () => {
    setOpen(false);
    if (!host) buttonRef.current?.focus();
  };

  const buttonContent = (
    <>
      <Icon name="comment" size={host ? 24 : 20} />
      {(busy || loading) && <span className="assistent-dot" aria-hidden="true" />}
    </>
  );
  const ask = confirming ? " assistent-ask" : "";

  const panel = (
    <div className="assistent">
      <section
        ref={panelRef}
        id="assistent-paneel"
        className={host ? "assistent-panel assistent-in-dialog" : "assistent-panel"}
        style={{ "--assistent-top": `${top}px` } as CSSProperties}
        role="dialog"
        aria-modal="false"
        aria-labelledby="assistent-titel"
        onKeyDown={(e) => {
          if (e.key === "Escape" && !confirming) {
            // Niet ook de viewer eronder sluiten (een modale dialoog sluit op Escape)
            e.preventDefault();
            e.stopPropagation();
            close();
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
            onClick={close}
          >
            <Icon name="close" size={20} />
          </button>
        </header>

        {statusProblem && (
          <p className="assistent-warn" role="status">
            <Icon name="warning" size={16} /> {statusProblem}
          </p>
        )}

        {loadClock ? (
          <div className="assistent-load">
            <LoadProgress clock={loadClock} />
          </div>
        ) : offer ? (
          <LoadOfferBox offer={offer} error={loadError} onLoad={(m) => void startLoad(m)} />
        ) : (
          loadError && (
            <p className="assistent-warn" role="alert">
              <Icon name="warning" size={16} /> {loadError}
            </p>
          )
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
                      onClick={() => void send(t(`assistent.examples.${k}`))}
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
          {chatLoad && (
            <div className="assistent-load assistent-load-chat">
              <LoadProgress clock={chatLoad} />
            </div>
          )}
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
            void send(input);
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
            {canShareScreen && (
              <label className="assistent-check" title={t("assistent.screenShareHelp")}>
                <input
                  type="checkbox"
                  checked={screenOn}
                  onChange={(e) => void toggleScreen(e.target.checked)}
                />{" "}
                {screenOn && shared ? t("assistent.screenShared") : t("assistent.screenShare")}
              </label>
            )}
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
  );

  return (
    <>
      {/* De knop in de balk bovenaan, links van het belletje */}
      <span className="assistent-slot">
        <button
          ref={buttonRef}
          type="button"
          className={`icon-button assistent-button${ask}`}
          aria-label={t("assistent.open")}
          title={t("assistent.open")}
          aria-expanded={open}
          aria-controls={open ? "assistent-paneel" : undefined}
          onClick={() => (open ? close() : setOpen(true))}
        >
          {buttonContent}
        </button>
      </span>
      {/* Staat er een viewer open (een modale dialoog), dan is de balk onbruikbaar: een eigen
          knop in die dialoog */}
      {host &&
        !open &&
        createPortal(
          <div className="assistent">
            <button
              type="button"
              className={`assistent-fab${ask}`}
              aria-label={t("assistent.open")}
              title={t("assistent.open")}
              onClick={() => setOpen(true)}
            >
              {buttonContent}
            </button>
          </div>,
          host,
        )}
      {open && createPortal(panel, host ?? document.body)}
    </>
  );
}

/** De balk tijdens het laden: een schatting (progress.ts), elke halve seconde bijgewerkt. */
function LoadProgress({ clock }: { clock: LoadClock }): JSX.Element {
  const [, tick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => tick((n) => n + 1), 500);
    return () => clearInterval(timer);
  }, []);
  const elapsed = (Date.now() - clock.since) / 1000;
  const left = secondsLeft(elapsed, clock.expected);
  return (
    <>
      <p className="assistent-load-title">
        <span className="assistent-dots" aria-hidden="true" /> {t("assistent.load.busy", { model: clock.model })}
      </p>
      <progress
        className="assistent-progress"
        max={100}
        value={loadPercent(elapsed, clock.expected)}
        aria-label={t("assistent.load.progress")}
        title={t("assistent.load.help")}
      />
      <p className="assistent-note" title={t("assistent.load.help")}>
        {left !== null ? t("assistent.load.left", { seconds: left }) : t("assistent.load.late")}
      </p>
    </>
  );
}

/** Niets geladen: de knop "Model laden" (hetzelfde model), of de keuze voor een beheerder. */
function LoadOfferBox({
  offer,
  error,
  onLoad,
}: {
  offer: LoadOffer;
  error: string | null;
  onLoad: (model: string | null) => void;
}): JSX.Element {
  const [pick, setPick] = useState(offer.choices[0] ?? "");
  const paused = !!offer.until;
  return (
    <div className="assistent-load">
      <p className="assistent-load-title">
        <Icon name="info" size={16} /> {t("assistent.load.none")}
      </p>
      {offer.model && offer.missing && <p className="assistent-note">{t("assistent.load.missing", { model: offer.model })}</p>}
      {offer.model && !offer.missing && (
        <div className="assistent-load-row">
          <button type="button" className="primary" disabled={paused} onClick={() => onLoad(null)}>
            {t("assistent.load.button", { model: offer.model })}
          </button>
          {offer.expected !== null && (
            <span className="assistent-note">{t("assistent.load.about", { seconds: Math.round(offer.expected) })}</span>
          )}
        </div>
      )}
      {!offer.model && offer.choices.length > 0 && (
        <form
          className="assistent-load-row"
          onSubmit={(e) => {
            e.preventDefault();
            if (pick) onLoad(pick);
          }}
        >
          <label>
            {t("assistent.load.choose")}{" "}
            <select value={pick} onChange={(e) => setPick(e.target.value)}>
              {offer.choices.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" className="primary" disabled={paused || !pick}>
            {t("assistent.load.go")}
          </button>
        </form>
      )}
      {!offer.model && !offer.choices.length && <p className="assistent-note">{t("assistent.load.noTarget")}</p>}
      {offer.until && <p className="assistent-note">{t("assistent.load.paused", { until: offer.until })}</p>}
      {error && (
        <p className="assistent-load-error" role="alert">
          {error}
        </p>
      )}
    </div>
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
