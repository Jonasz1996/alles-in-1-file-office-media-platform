// De stroom van POST /api/v1/assistent/chat: één JSON-object per regel (NDJSON).

import type { StreamEvent } from "./types";

/** Knipt binnenkomende stukken in hele regels; een halve regel wacht op de rest. */
export class LineSplitter {
  private rest = "";

  push(chunk: string): string[] {
    this.rest += chunk;
    const lines = this.rest.split("\n");
    this.rest = lines.pop() ?? "";
    return lines.filter((l) => l.trim() !== "");
  }

  end(): string[] {
    const last = this.rest.trim();
    this.rest = "";
    return last ? [last] : [];
  }
}

/** Eén regel als gebeurtenis; wat geen geldige JSON of geen bekend type is, valt weg. */
export function parseEvent(line: string): StreamEvent | null {
  try {
    const v = JSON.parse(line) as { type?: unknown };
    return v && typeof v === "object" && typeof v.type === "string" ? (v as StreamEvent) : null;
  } catch {
    return null;
  }
}

/** Leest de body van een antwoord als gebeurtenissen, tot het einde of tot afbreken. */
export async function* readEvents(res: Response): AsyncGenerator<StreamEvent> {
  const body = res.body;
  if (!body) return;
  const reader = body.getReader();
  const decoder = new TextDecoder();
  const split = new LineSplitter();
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      for (const line of split.push(decoder.decode(value, { stream: true }))) {
        const ev = parseEvent(line);
        if (ev) yield ev;
      }
    }
    for (const line of split.end()) {
      const ev = parseEvent(line);
      if (ev) yield ev;
    }
  } finally {
    reader.releaseLock();
  }
}

/** Haalt een <think>…</think>-blok weg (een model dat zijn nadenken in de tekst zet). Staat het
 * blok nog open, dan is er nog niets te tonen. */
export function visibleText(text: string): { text: string; thinking: boolean } {
  const open = text.indexOf("<think>");
  if (open < 0) return { text, thinking: false };
  const close = text.indexOf("</think>", open);
  if (close < 0) return { text: text.slice(0, open).trimEnd(), thinking: true };
  return visibleText(text.slice(0, open) + text.slice(close + "</think>".length).replace(/^\s+/, ""));
}
