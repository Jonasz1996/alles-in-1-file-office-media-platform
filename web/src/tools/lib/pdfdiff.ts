// PDF's vergelijken: de tekst van twee PDF's (van /api/v1/tools/pdf/text, pagina's gescheiden
// door een form feed) als regels met een kop per pagina, en van de verschillen alleen de stukken
// die anders zijn, met een paar regels eromheen.
import { type DiffLine, diffLines } from "./conv";

/** De tekst van /tools/pdf/text met per pagina een kopregel "<marker> n". */
export function withPages(text: string, marker: string): string {
  return text
    .split("\f")
    .map((page, i) => `${marker} ${i + 1}\n${page.replace(/^\n+|\n+$/g, "")}`)
    .join("\n");
}

export interface Hunk {
  lines: DiffLine[];
  /** De laatste paginakop vóór dit stuk (in de eerste PDF), of null. */
  page: string | null;
}

/** Alleen de stukken met verschillen, met context regels eromheen; null als het te groot is. */
export function hunks(a: string, b: string, marker: string, context = 2): Hunk[] | null {
  let lines: DiffLine[];
  try {
    lines = diffLines(a, b);
  } catch {
    return null;
  }
  const keep = new Uint8Array(lines.length);
  lines.forEach((l, i) => {
    if (l.kind !== "same") for (let k = Math.max(0, i - context); k <= Math.min(lines.length - 1, i + context); k++) keep[k] = 1;
  });
  const out: Hunk[] = [];
  let page: string | null = null;
  let current: Hunk | null = null;
  lines.forEach((l, i) => {
    if (l.kind !== "add" && l.text.startsWith(`${marker} `)) page = l.text;
    if (!keep[i]) {
      current = null;
      return;
    }
    if (!current) {
      current = { lines: [], page };
      out.push(current);
    }
    current.lines.push(l);
  });
  return out;
}
