// Jarvis zelf (plugin jarvis, docs/jarvis.md): de microfoon, het wekwoord, de vraag, het antwoord
// voorlezen en ja/nee bij een bevestiging. Eén Jarvis per tabblad, ook als je van pagina wisselt
// (de balk bovenaan en het tabblad Jarvis tonen dezelfde). Het gesprek zelf is dat van de
// AI-assistent (assistent/bridge.ts).
//
//   uit ──(aan)──▶ slaapt ──"Jarvis"──▶ luistert ──vraag──▶ verstaat ──▶ denkt ──▶ spreekt ─┐
//                    ▲                       ▲                                              │
//                    └──── na de stilte ─────┴────── nog even luisteren (opvolgen_s) ◀──────┘
//
// "slaapt": korte stukjes spraak (VAD) gaan naar de spraakdienst; alleen als de naam vooraan staat,
// wordt Jarvis wakker. Er wordt niets bewaard, niet hier en niet op de server.

import { ApiError, api } from "../api";
import { errorText } from "../i18n";
import { type Assist, assist, type BridgeEvent, listen, onAssist } from "../assistent/bridge";
import { Mic } from "./mic";
import { chime, Speaker } from "./speaker";
import { ASK, Segmenter, WAKE } from "./vad";
import { encodeWav } from "./wav";
import { isNoise, isStop, type Lang, SAY, wake, yesNo } from "./words";

const BASE = "/api/v1/jarvis";
const PREF = "jarvis.handsfree";
const SPEAK_PREF = "jarvis.voorlezen";
// Na het wekwoord: zo lang wachten op het begin van de vraag
const ASK_START_MS = 7000;
// Na het voorlezen nog even niet luisteren (de echo van de laatste klank)
const ECHO_MS = 350;

export type JarvisState =
  | "uit"
  | "start"
  | "slaapt"
  | "luistert"
  | "verstaat"
  | "denkt"
  | "spreekt"
  | "bevestigt"
  | "fout";

export interface JarvisStatus {
  naam: string;
  talen: Lang[];
  opvolgen_s: number;
  voorlezen_server: boolean;
  stt: boolean;
  model: string | null;
  error?: { code: string; message: string };
}

export interface Snapshot {
  state: JarvisState;
  /** Handsfree: luisteren naar het wekwoord */
  handsfree: boolean;
  /** Antwoorden voorlezen */
  speak: boolean;
  /** Wat Jarvis het laatst verstond */
  heard: string;
  /** De fout (of waarom Jarvis niet kan luisteren) */
  error: string | null;
  /** Het geluidsniveau van de microfoon, 0..1 (voor de bol) */
  level: number;
  /** De browser wacht op een klik voor het geluid */
  needsClick: boolean;
  status: JarvisStatus | null;
  /** De assistent is er (plugin aan, niet op /tv) */
  ready: boolean;
}

function readPref(key: string, fallback: boolean): boolean {
  try {
    const v = localStorage.getItem(key);
    return v === null ? fallback : v === "1";
  } catch {
    return fallback;
  }
}

function writePref(key: string, on: boolean): void {
  try {
    localStorage.setItem(key, on ? "1" : "0");
  } catch {
    // privévenster: alleen voor nu
  }
}

class Engine {
  private snap: Snapshot = {
    state: "uit",
    handsfree: readPref(PREF, false),
    speak: readPref(SPEAK_PREF, true),
    heard: "",
    error: null,
    level: 0,
    needsClick: false,
    status: null,
    ready: !!assist(),
  };
  private subs = new Set<() => void>();
  private seg = new Segmenter(WAKE);
  private mic = new Mic((s) => this.samples(s));
  private speaker = new Speaker((on) => this.onSpeaking(on));
  private inflight = false; // een stukje voor het wekwoord is onderweg
  private askTimer: ReturnType<typeof setTimeout> | null = null;
  private echoUntil = 0;
  /** Deze beurt is van Jarvis (gesproken): het antwoord voorlezen */
  private turn = false;
  private lang: Lang = "nl";
  /** Na deze beurt de microfoon weer uit (eenmalig spreken, zonder handsfree) */
  private once = false;
  private confirmTries = 0;
  private users = 0;
  private levelAt = 0;

  constructor() {
    listen((ev) => this.onBridge(ev));
    onAssist(() => this.set({ ready: !!assist() }));
    // De autoplay-regels: bij de eerste klik of toets het geluid hervatten
    const wake = () => {
      this.mic.resume();
      this.speaker.audio();
      if (this.snap.needsClick) this.set({ needsClick: false });
    };
    window.addEventListener("pointerdown", wake, { capture: true });
    window.addEventListener("keydown", wake, { capture: true });
  }

  // --- voor React (useSyncExternalStore) ---
  subscribe = (fn: () => void): (() => void) => {
    this.subs.add(fn);
    return () => this.subs.delete(fn);
  };
  get = (): Snapshot => this.snap;

  private set(patch: Partial<Snapshot>): void {
    this.snap = { ...this.snap, ...patch };
    for (const fn of this.subs) fn();
  }

  /** Een onderdeel dat Jarvis toont (de balk, het tabblad) is er: de status ophalen en, als
   * handsfree aan stond, beginnen met luisteren. */
  attach(): () => void {
    this.users++;
    if (this.users === 1) {
      void this.loadStatus().then(() => {
        if (this.snap.handsfree && this.snap.state === "uit") void this.listenForWake();
      });
    }
    return () => {
      this.users--;
    };
  }

  async loadStatus(): Promise<void> {
    try {
      const status = await api.request<JarvisStatus>("GET", `${BASE}/status`);
      this.speaker.server = status.voorlezen_server;
      this.set({ status });
    } catch (e) {
      this.set({ error: errorText(e) });
    }
  }

  // --- aan/uit ---

  async setHandsfree(on: boolean): Promise<void> {
    writePref(PREF, on);
    this.set({ handsfree: on, error: null });
    this.speaker.audio(); // bij een klik: het geluid mag
    if (on) {
      if (this.snap.state === "uit" || this.snap.state === "fout") await this.listenForWake();
    } else if (["slaapt", "start", "fout"].includes(this.snap.state)) {
      this.off();
    }
  }

  setSpeak(on: boolean): void {
    writePref(SPEAK_PREF, on);
    this.set({ speak: on });
    if (!on) this.speaker.stop();
  }

  /** De knop "Spreek": meteen een vraag, zonder wekwoord. */
  async talk(): Promise<void> {
    const st = this.snap.state;
    if (st === "spreekt") {
      this.speaker.stop();
      return;
    }
    if (st === "luistert" || st === "verstaat" || st === "denkt") {
      this.cancel();
      return;
    }
    this.speaker.audio();
    this.once = !this.snap.handsfree;
    if (!(await this.ensureMic())) return;
    chime(this.speaker.audio(), true);
    this.startAsk(ASK_START_MS);
  }

  /** Stoppen met wat Jarvis nu doet (voorlezen, luisteren, het antwoord). */
  cancel(): void {
    this.speaker.stop();
    if (this.turn) assist()?.stop();
    this.turn = false;
    this.afterTurn(false);
  }

  private off(): void {
    this.clearAskTimer();
    this.mic.stop();
    this.seg.reset(WAKE);
    this.set({ state: "uit", level: 0 });
  }

  private async ensureMic(): Promise<boolean> {
    if (this.mic.running) return true;
    this.set({ state: "start", error: null });
    try {
      await this.mic.start();
      this.set({ needsClick: this.mic.suspended });
      return true;
    } catch (e) {
      const denied = e instanceof DOMException && (e.name === "NotAllowedError" || e.name === "SecurityError");
      this.set({ state: "fout", error: denied ? "mic_denied" : "mic_missing" });
      if (denied) {
        writePref(PREF, false);
        this.set({ handsfree: false });
      }
      return false;
    }
  }

  private async listenForWake(): Promise<void> {
    if (!(await this.ensureMic())) return;
    this.clearAskTimer();
    this.seg.reset(WAKE);
    this.set({ state: "slaapt" });
  }

  private startAsk(waitMs: number): void {
    this.seg.reset(ASK);
    this.set({ state: "luistert", heard: "" });
    this.clearAskTimer();
    this.askTimer = setTimeout(() => {
      // Niets gezegd (of nog bezig met praten: dan wacht de VAD zelf op het einde)
      if (this.snap.state === "luistert" && !this.seg.active) this.backToSleep(true);
    }, waitMs);
  }

  private clearAskTimer(): void {
    if (this.askTimer) clearTimeout(this.askTimer);
    this.askTimer = null;
  }

  private backToSleep(tone: boolean): void {
    this.clearAskTimer();
    if (tone && this.mic.running) chime(this.speaker.audio(), false);
    if (this.snap.handsfree) {
      this.seg.reset(WAKE);
      this.set({ state: "slaapt" });
    } else this.off();
  }

  // --- de microfoon ---

  private samples(s: Float32Array): void {
    const st = this.snap.state;
    if (st === "spreekt" || performance.now() < this.echoUntil) {
      this.seg.reset();
      return;
    }
    if (st !== "slaapt" && st !== "luistert" && st !== "bevestigt") return;
    for (const piece of this.seg.push(s)) void this.piece(piece, st);
    // Het niveau voor de bol: hoogstens 15 keer per seconde
    const now = performance.now();
    if (now - this.levelAt > 66) {
      this.levelAt = now;
      const level = Math.max(0, Math.min(1, (this.seg.level - this.seg.floor) / 40));
      if (Math.abs(level - this.snap.level) > 0.03) this.set({ level });
    }
  }

  private async stt(piece: Float32Array, wakeWord: boolean): Promise<{ text: string; language: Lang } | null> {
    try {
      const res = await api.rawRequest(`${BASE}/stt?doel=${wakeWord ? "wek" : "vraag"}`, {
        method: "POST",
        headers: { "Content-Type": "audio/wav" },
        body: encodeWav(piece),
      });
      const out = (await res.json()) as { text: string; language: Lang };
      return out;
    } catch (e) {
      if (e instanceof ApiError && e.status === 429) return null; // bezet: het volgende stukje
      if (!wakeWord) this.set({ error: errorText(e) });
      else if (!this.snap.error) this.set({ error: errorText(e) });
      return null;
    }
  }

  private async piece(piece: Float32Array, st: JarvisState): Promise<void> {
    if (st === "slaapt") {
      if (this.inflight) return;
      this.inflight = true;
      try {
        const out = await this.stt(piece, true);
        if (!out || this.snap.state !== "slaapt" || isNoise(out.text)) return;
        if (this.snap.error) this.set({ error: null });
        const w = wake(out.text, this.snap.status?.naam ?? "Jarvis");
        if (!w.woke) return;
        this.lang = out.language;
        if (w.rest.split(/\s+/).filter(Boolean).length >= 2 && !isStop(w.rest)) {
          // "Jarvis, wat is het weer?" in één adem
          chime(this.speaker.audio(), true);
          await this.question(w.rest, out.language);
        } else {
          chime(this.speaker.audio(), true);
          this.startAsk(ASK_START_MS);
        }
      } finally {
        this.inflight = false;
      }
      return;
    }
    if (st === "luistert") {
      this.clearAskTimer();
      this.set({ state: "verstaat" });
      const out = await this.stt(piece, false);
      if (this.snap.state !== "verstaat") return;
      if (!out || isNoise(out.text)) {
        this.backToSleep(true);
        return;
      }
      if (isStop(out.text)) {
        this.set({ heard: out.text });
        this.backToSleep(true);
        return;
      }
      await this.question(out.text, out.language);
      return;
    }
    if (st === "bevestigt") {
      this.clearAskTimer();
      const out = await this.stt(piece, false);
      if (this.snap.state !== "bevestigt") return;
      const answer = out ? yesNo(out.text) : null;
      if (out) this.set({ heard: out.text });
      const a = assist();
      if (answer && a) {
        a.confirm(answer === "ja");
        this.set({ state: "denkt" });
      } else if (this.confirmTries++ < 1) {
        this.sayThen(SAY[this.lang].again, () => this.listenConfirm());
      } else {
        // Twee keer niet verstaan: de knoppen in het paneel blijven staan
        a?.open();
        this.set({ state: "denkt" });
      }
    }
  }

  private async question(text: string, lang: Lang): Promise<void> {
    const a = assist();
    this.set({ heard: text, error: null });
    if (!a) {
      this.set({ state: "fout", error: "no_assistant" });
      return;
    }
    this.lang = lang;
    this.speaker.lang = lang;
    this.speaker.round();
    this.turn = true;
    this.confirmTries = 0;
    this.set({ state: "denkt" });
    const ok = await a.ask(text, { stem: lang });
    if (!ok) {
      this.turn = false;
      this.set({ error: "busy" });
      this.backToSleep(true);
    }
  }

  // --- het gesprek (assistent/bridge.ts) ---

  private onBridge(ev: BridgeEvent): void {
    if (!this.turn) return;
    const voice = this.snap.speak;
    switch (ev.type) {
      case "round":
        this.speaker.round();
        break;
      case "delta":
        if (voice) this.speaker.feed(ev.text);
        break;
      case "confirm":
        // Eerst uitlezen wat er al geschreven is, dan de vraag, dan luisteren naar ja/nee
        this.speaker.feed("", true);
        this.confirmTries = 0;
        this.sayThen(`${ev.title}. ${ev.lines.join(". ")} ${SAY[this.lang].confirm}`, () => this.listenConfirm());
        break;
      case "confirmed":
        if (this.snap.state === "bevestigt") {
          this.clearAskTimer();
          this.set({ state: "denkt" });
        }
        break;
      case "end": {
        this.turn = false;
        if (ev.error && voice) this.speaker.say(ev.error);
        else if (voice) this.speaker.feed(lastText(), true);
        if (ev.error) this.set({ error: ev.error });
        void this.speaker.done().then(() => this.afterTurn(true));
        break;
      }
      default:
        break;
    }
  }

  private sayThen(text: string, then: () => void): void {
    if (!this.snap.speak) {
      then();
      return;
    }
    this.speaker.say(text);
    void this.speaker.done().then(then);
  }

  private listenConfirm(): void {
    this.seg.reset(ASK);
    this.set({ state: "bevestigt" });
    this.clearAskTimer();
    this.askTimer = setTimeout(() => {
      if (this.snap.state === "bevestigt" && !this.seg.active) {
        assist()?.open(); // geen antwoord: de knoppen in het paneel
        this.set({ state: "denkt" });
      }
    }, ASK_START_MS);
  }

  private afterTurn(follow: boolean): void {
    if (this.snap.state === "uit") return;
    const followS = this.snap.status?.opvolgen_s ?? 8;
    if (this.once) {
      this.once = false;
      this.off();
      return;
    }
    if (!this.snap.handsfree) {
      this.off();
      return;
    }
    if (follow && followS > 0) {
      // Nog even verder praten zonder de naam
      this.startAsk(followS * 1000);
    } else this.backToSleep(false);
  }

  private onSpeaking(on: boolean): void {
    if (on) {
      if (this.snap.state !== "spreekt") this.set({ state: "spreekt" });
    } else {
      this.echoUntil = performance.now() + ECHO_MS;
      // Na de laatste zin zet wat volgt (opvolgen, ja/nee, slapen) de toestand; midden in een
      // beurt (een tool, de volgende ronde) is Jarvis weer aan het denken
      if (this.snap.state === "spreekt" && this.turn) this.set({ state: "denkt" });
    }
  }
}

/** De tekst van het laatste antwoord (wat het model het laatst schreef). */
function lastText(): string {
  const msgs = assist()?.msgs() ?? [];
  for (let i = msgs.length - 1; i >= 0; i--) {
    const m = msgs[i];
    if (m.role === "user") break;
    if (m.role === "assistant" && m.content) return m.content;
  }
  return "";
}

let engine: Engine | null = null;

export function jarvis(): Engine {
  engine ??= new Engine();
  return engine;
}

export type { Assist, Engine };
