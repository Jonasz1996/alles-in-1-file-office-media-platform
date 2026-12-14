// Twee teksten regel voor regel vergelijken (BACKLOG punt 44), zonder bibliotheek: het
// algoritme van Myers (O((N+M)·D)), met een grens op het aantal regels en verschillen zodat
// een groot bestand de browser niet ophoudt. Zonder DOM, zodat het te testen is.

/** Groter vergelijkt de dialoog niet. */
export const MAX_LINES = 20_000;
/** Meer verschillen dan dit: "te veel om te tonen" in plaats van een lange berekening. */
export const MAX_EDITS = 4_000;

export type Op = { kind: "same" | "del" | "add"; text: string };

/** De regels van een tekst (\r\n en \r worden \n; een laatste lege regel telt niet). */
export function lines(text: string): string[] {
  const all = text.replace(/\r\n?/g, "\n").split("\n");
  if (all.length > 0 && all[all.length - 1] === "") all.pop();
  return all;
}

/** De stappen van a naar b, of null als het te groot is of te veel verschilt. */
export function diffLines(a: string[], b: string[], maxEdits = MAX_EDITS): Op[] | null {
  if (a.length > MAX_LINES || b.length > MAX_LINES) return null;
  // Gelijk begin en einde eraf: dat is meestal het grootste deel
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start++;
  let endA = a.length;
  let endB = b.length;
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
    endA--;
    endB--;
  }
  const middle = myers(a.slice(start, endA), b.slice(start, endB), maxEdits);
  if (middle === null) return null;
  return [
    ...a.slice(0, start).map((text): Op => ({ kind: "same", text })),
    ...middle,
    ...a.slice(endA).map((text): Op => ({ kind: "same", text })),
  ];
}

function myers(a: string[], b: string[], maxEdits: number): Op[] | null {
  const n = a.length;
  const m = b.length;
  const max = Math.min(n + m, maxEdits);
  const offset = max + 1;
  let v = new Int32Array(2 * max + 3);
  const trace: Int32Array[] = [];
  for (let d = 0; d <= max; d++) {
    trace.push(v.slice());
    const next = v.slice();
    for (let k = -d; k <= d; k += 2) {
      let x =
        k === -d || (k !== d && v[offset + k - 1] < v[offset + k + 1]) ? v[offset + k + 1] : v[offset + k - 1] + 1;
      let y = x - k;
      while (x < n && y < m && a[x] === b[y]) {
        x++;
        y++;
      }
      next[offset + k] = x;
      if (x >= n && y >= m) {
        trace.push(next);
        return backtrack(trace, a, b, offset);
      }
    }
    v = next;
  }
  return null;
}

function backtrack(trace: Int32Array[], a: string[], b: string[], offset: number): Op[] {
  const ops: Op[] = [];
  let x = a.length;
  let y = b.length;
  for (let d = trace.length - 2; d >= 0; d--) {
    const v = trace[d];
    const k = x - y;
    const prevK = k === -d || (k !== d && v[offset + k - 1] < v[offset + k + 1]) ? k + 1 : k - 1;
    const prevX = d === 0 ? 0 : v[offset + prevK];
    const prevY = prevX - prevK;
    while (x > prevX && y > prevY) {
      ops.push({ kind: "same", text: a[--x] });
      y--;
    }
    if (d === 0) break;
    if (x === prevX) ops.push({ kind: "add", text: b[--y] });
    else ops.push({ kind: "del", text: a[--x] });
  }
  while (x > 0 && y > 0) {
    ops.push({ kind: "same", text: a[--x] });
    y--;
  }
  return ops.reverse();
}

/** Een rij naast elkaar: links de oude regel, rechts de nieuwe (of leeg). */
export interface Row {
  left: { n: number; text: string; kind: "same" | "del" } | null;
  right: { n: number; text: string; kind: "same" | "add" } | null;
}

/** De stappen als rijen naast elkaar: wat weg ging en wat erbij kwam op dezelfde hoogte. */
export function sideBySide(ops: Op[]): Row[] {
  const rows: Row[] = [];
  let l = 0;
  let r = 0;
  let i = 0;
  while (i < ops.length) {
    if (ops[i].kind === "same") {
      rows.push({ left: { n: ++l, text: ops[i].text, kind: "same" }, right: { n: ++r, text: ops[i].text, kind: "same" } });
      i++;
      continue;
    }
    const dels: string[] = [];
    const adds: string[] = [];
    while (i < ops.length && ops[i].kind !== "same") {
      (ops[i].kind === "del" ? dels : adds).push(ops[i].text);
      i++;
    }
    for (let j = 0; j < Math.max(dels.length, adds.length); j++) {
      rows.push({
        left: j < dels.length ? { n: ++l, text: dels[j], kind: "del" } : null,
        right: j < adds.length ? { n: ++r, text: adds[j], kind: "add" } : null,
      });
    }
  }
  return rows;
}

/** Hoeveel regels erbij en eraf. */
export function counts(ops: Op[]): { added: number; removed: number } {
  return {
    added: ops.filter((o) => o.kind === "add").length,
    removed: ops.filter((o) => o.kind === "del").length,
  };
}
