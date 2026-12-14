// Voorlezen: zin per zin, zodat Jarvis begint te praten terwijl het model nog schrijft. Met de
// spraakdienst (Piper, dezelfde stem op elk toestel; de volgende zin wordt al gemaakt terwijl de
// vorige speelt) of, als die er niet is, met de stem van de browser of de telefoon zelf.

import { api } from "../api";
import { type Lang, sentences, speakable } from "./words";

const TTS = "/api/v1/jarvis/tts";

/** Een korte toon: omhoog = ik luister, omlaag = ik stop met luisteren. */
export function chime(ctx: AudioContext, up: boolean): void {
  const now = ctx.currentTime;
  const tones = up ? [660, 990] : [990, 560];
  tones.forEach((f, i) => {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.value = f;
    const t0 = now + i * 0.09;
    gain.gain.setValueAtTime(0, t0);
    gain.gain.linearRampToValueAtTime(0.18, t0 + 0.015);
    gain.gain.exponentialRampToValueAtTime(0.001, t0 + 0.16);
    osc.connect(gain).connect(ctx.destination);
    osc.start(t0);
    osc.stop(t0 + 0.18);
  });
}

/** De browserstem voor een taal: Belgisch Nederlands eerst, dan Nederlands; Brits Engels eerst. */
export function pickVoice(voices: readonly SpeechSynthesisVoice[], lang: Lang): SpeechSynthesisVoice | null {
  const order = lang === "nl" ? ["nl-BE", "nl-NL", "nl"] : ["en-GB", "en-US", "en"];
  for (const want of order) {
    const v = voices.find((x) => x.lang.replace("_", "-").toLowerCase().startsWith(want.toLowerCase()));
    if (v) return v;
  }
  return null;
}

interface Item {
  text: string;
  audio: Promise<AudioBuffer | null> | null;
}

export class Speaker {
  /** false: de spraakdienst leest niet voor (uit, geen stem, offline): de browser doet het */
  server = true;
  private ctx: AudioContext | null = null;
  private queue: Item[] = [];
  private playing = false;
  private source: AudioBufferSourceNode | null = null;
  private seen = 0; // tot waar de tekst van deze ronde al in de rij staat
  private gen = 0; // telt op bij stop(): wat daarna nog binnenkomt, valt weg
  private idle: (() => void)[] = [];
  lang: Lang = "nl";

  constructor(private readonly onChange: (speaking: boolean) => void) {}

  get speaking(): boolean {
    return this.playing || this.queue.length > 0;
  }

  /** De AudioContext om af te spelen (en voor de tonen). Moet bij een klik of toets ontstaan of
   * hervat worden. */
  audio(): AudioContext {
    this.ctx ??= new AudioContext();
    if (this.ctx.state === "suspended") void this.ctx.resume().catch(() => undefined);
    return this.ctx;
  }

  /** Een nieuwe ronde tekst van het model (na een tool begint de tekst opnieuw). */
  round(): void {
    this.seen = 0;
  }

  /** De tekst van deze ronde tot nu toe: de zinnen die klaar zijn gaan in de rij. */
  feed(text: string, final = false): void {
    const fresh = text.slice(this.seen);
    const { done, rest } = sentences(fresh);
    let used = fresh.length - rest.length;
    const parts = [...done];
    if (final && rest.trim()) {
      parts.push(rest);
      used = fresh.length;
    }
    this.seen += used;
    for (const p of parts) this.say(p);
  }

  /** Iets in de rij om voor te lezen (zonder opmaak). */
  say(text: string): void {
    const clean = speakable(text);
    if (!clean) return;
    this.queue.push({ text: clean, audio: this.server ? this.fetch(clean, this.lang) : null });
    this.onChange(true);
    if (!this.playing) void this.next(this.gen);
  }

  /** Wacht tot alles voorgelezen is. */
  done(): Promise<void> {
    if (!this.speaking) return Promise.resolve();
    return new Promise((r) => this.idle.push(r));
  }

  stop(): void {
    this.gen++;
    this.queue = [];
    try {
      this.source?.stop();
    } catch {
      // al gestopt
    }
    this.source = null;
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    this.playing = false;
    this.seen = 0;
    this.settle();
  }

  private settle(): void {
    this.onChange(this.speaking);
    if (!this.speaking) for (const r of this.idle.splice(0)) r();
  }

  private async fetch(text: string, lang: Lang): Promise<AudioBuffer | null> {
    try {
      const res = await api.rawRequest(TTS, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, lang }),
      });
      return await this.audio().decodeAudioData(await res.arrayBuffer());
    } catch {
      // Geen stem op de dienst (404), offline, of niet te lezen: vanaf nu de browser
      this.server = false;
      return null;
    }
  }

  private async next(gen: number): Promise<void> {
    const item = this.queue.shift();
    if (!item || gen !== this.gen) {
      this.playing = false;
      this.settle();
      return;
    }
    this.playing = true;
    const buffer = item.audio ? await item.audio : null;
    if (gen !== this.gen) return;
    if (buffer) await this.play(buffer);
    else await this.browser(item.text);
    if (gen !== this.gen) return;
    void this.next(gen);
  }

  private play(buffer: AudioBuffer): Promise<void> {
    return new Promise((resolve) => {
      const ctx = this.audio();
      const src = ctx.createBufferSource();
      src.buffer = buffer;
      src.connect(ctx.destination);
      src.onended = () => resolve();
      this.source = src;
      src.start();
    });
  }

  private browser(text: string): Promise<void> {
    if (!("speechSynthesis" in window)) return Promise.resolve();
    return new Promise((resolve) => {
      const u = new SpeechSynthesisUtterance(text);
      u.lang = this.lang === "nl" ? "nl-BE" : "en-GB";
      const v = pickVoice(window.speechSynthesis.getVoices(), this.lang);
      if (v) u.voice = v;
      u.rate = 1.05;
      // Sommige browsers geven nooit "end": na een ruime tijd toch verder
      const guard = setTimeout(resolve, 2000 + text.length * 120);
      u.onend = u.onerror = () => {
        clearTimeout(guard);
        resolve();
      };
      window.speechSynthesis.speak(u);
    });
  }
}
