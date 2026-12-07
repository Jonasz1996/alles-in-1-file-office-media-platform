// De geschatte voortgang van het laden van het model (docs/assistent.md, "Model laden"). Ollama
// meldt zelf geen voortgang: de server geeft hoe lang het al bezig is en hoe lang het ongeveer
// duurt (de vorige keer, of uit de grootte van het model). Tot de geschatte tijd loopt de balk
// gelijkmatig naar 90 %, daarna steeds trager naar 99 %: hij staat nooit stil en is nooit vol
// voordat het model echt geladen is.

import type { Loading } from "./types";

/** Een laadbeurt in de browser: vanaf wanneer (ms, Date.now) en hoe lang ongeveer (s). */
export interface LoadClock {
  model: string;
  since: number;
  expected: number;
}

export function clockOf(l: Loading, now = Date.now()): LoadClock {
  return { model: l.model, since: now - l.elapsed * 1000, expected: l.expected };
}

/** 0 tot 99 */
export function loadPercent(elapsed: number, expected: number): number {
  if (!(expected > 0) || !(elapsed > 0)) return 0;
  if (elapsed <= expected) return Math.round((90 * elapsed) / expected);
  return Math.min(99, Math.round(90 + 9 * (1 - Math.exp(-(elapsed - expected) / expected))));
}

/** De geschatte seconden die nog over zijn, of null als de schatting voorbij is. */
export function secondsLeft(elapsed: number, expected: number): number | null {
  const left = Math.ceil(expected - elapsed);
  return left > 0 ? left : null;
}
