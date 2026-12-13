// Spraak vinden in de microfoon (VAD) en in stukken knippen: zelf gebouwd, zonder model. Per frame
// van 20 ms de energie in dB; de ruisvloer past zich traag aan (stil huis of draaiende tv). Spraak
// = een paar frames na elkaar duidelijk boven de vloer. Een stuk eindigt na een stilte (`hangMs`)
// of na `maxMs`. Puur, getest in jarvis.test.ts.

import { FRAME, RATE } from "./wav";

export interface VadOptions {
  /** Zo lang stil = einde van het stuk */
  hangMs: number;
  /** Hoogstens zo lang (dan wordt het stuk afgeknipt) */
  maxMs: number;
  /** Korter = geen spraak (een klik, een kuch) */
  minMs: number;
}

export const WAKE: VadOptions = { hangMs: 450, maxMs: 4000, minMs: 250 };
export const ASK: VadOptions = { hangMs: 1000, maxMs: 20_000, minMs: 300 };

const MS = 1000 / (RATE / FRAME); // 20 ms per frame
const PRE_ROLL = 15; // 300 ms vóór het begin meenemen (de eerste klank)
const START = 3; // 60 ms boven de drempel = begin
const MARGIN_DB = 9; // zoveel boven de ruisvloer
const MIN_DB = -55; // nooit gevoeliger dan dit (stilte, uitgeschakelde microfoon)

export function frameDb(frame: Float32Array): number {
  let sum = 0;
  for (let i = 0; i < frame.length; i++) sum += frame[i] * frame[i];
  const rms = Math.sqrt(sum / Math.max(1, frame.length));
  return 20 * Math.log10(rms + 1e-9);
}

export class Segmenter {
  floor = -60;
  level = -100;
  private pending = new Float32Array(0);
  private pre: Float32Array[] = [];
  private speech: Float32Array[] | null = null;
  private loud = 0;
  private quiet = 0;
  private voiced = 0;
  private levels: number[] = [];

  constructor(public opts: VadOptions = WAKE) {}

  /** Bezig met een stuk spraak? */
  get active(): boolean {
    return this.speech !== null;
  }

  reset(opts?: VadOptions): void {
    if (opts) this.opts = opts;
    this.pending = new Float32Array(0);
    this.pre = [];
    this.speech = null;
    this.loud = this.quiet = this.voiced = 0;
    this.levels = [];
  }

  /** Nieuwe stalen (16 kHz); geeft de stukken spraak die daarmee klaar zijn. */
  push(samples: Float32Array): Float32Array[] {
    const all = new Float32Array(this.pending.length + samples.length);
    all.set(this.pending);
    all.set(samples, this.pending.length);
    const out: Float32Array[] = [];
    let off = 0;
    for (; off + FRAME <= all.length; off += FRAME) {
      const seg = this.frame(all.slice(off, off + FRAME));
      if (seg) out.push(seg);
    }
    this.pending = all.slice(off);
    return out;
  }

  private frame(frame: Float32Array): Float32Array | null {
    const db = frameDb(frame);
    this.level = db;
    const threshold = Math.max(MIN_DB, this.floor + MARGIN_DB);
    const loud = db > threshold;
    // De vloer: snel omlaag, heel traag omhoog, en niet tijdens spraak
    if (!this.speech) {
      this.floor = db < this.floor ? this.floor * 0.7 + db * 0.3 : this.floor * 0.995 + db * 0.005;
    }
    if (!this.speech) {
      this.pre.push(frame);
      if (this.pre.length > PRE_ROLL) this.pre.shift();
      this.loud = loud ? this.loud + 1 : 0;
      if (this.loud >= START) {
        this.speech = [...this.pre];
        this.levels = [];
        this.pre = [];
        this.voiced = this.loud;
        this.quiet = 0;
      }
      return null;
    }
    this.speech.push(frame);
    this.levels.push(db);
    if (loud) {
      this.voiced++;
      this.quiet = 0;
    } else this.quiet++;
    const ms = this.speech.length * MS;
    if (this.quiet * MS >= this.opts.hangMs || ms >= this.opts.maxMs) {
      const frames = this.speech;
      const voicedMs = this.voiced * MS;
      // Afgeknipt omdat het niet stopte: waarschijnlijk een geluid dat blijft (tv, afzuigkap).
      // Dat wordt de vloer, anders gaat elk stuk van 4 s naar de spraakdienst
      if (ms >= this.opts.maxMs && this.levels.length) {
        const sorted = [...this.levels].sort((a, b) => a - b);
        this.floor = Math.max(this.floor, sorted[Math.floor(sorted.length / 2)] - 3);
      }
      this.speech = null;
      this.loud = this.quiet = this.voiced = 0;
      this.levels = [];
      if (voicedMs < this.opts.minMs) return null;
      // De stilte op het einde eraf (op 200 ms na)
      const keep = Math.max(1, frames.length - Math.max(0, this.quietTail(frames) - 10));
      const out = new Float32Array(keep * FRAME);
      for (let i = 0; i < keep; i++) out.set(frames[i], i * FRAME);
      return out;
    }
    return null;
  }

  private quietTail(frames: Float32Array[]): number {
    const threshold = Math.max(MIN_DB, this.floor + MARGIN_DB);
    let n = 0;
    for (let i = frames.length - 1; i >= 0 && frameDb(frames[i]) <= threshold; i--) n++;
    return n;
  }
}
