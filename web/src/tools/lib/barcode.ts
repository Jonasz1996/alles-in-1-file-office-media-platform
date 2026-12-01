// Streepjescodes zonder bibliotheek: Code 128 (sets B en C) en EAN-13, als rij modules
// (true = zwart) en als SVG. Code 128 kiest zelf set C voor lange reeksen cijfers.

/** Breedtes (balk, ruimte, balk, ...) van de 107 Code 128-symbolen; 106 is de stop. */
export const C128 = [
  "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312", "132212", "221213",
  "221312", "231212", "112232", "122132", "122231", "113222", "123122", "123221", "223211", "221132",
  "221231", "213212", "223112", "312131", "311222", "321122", "321221", "312212", "322112", "322211",
  "212123", "212321", "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
  "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121", "313121", "211331",
  "231131", "213113", "213311", "213131", "311123", "311321", "331121", "312113", "312311", "332111",
  "314111", "221411", "431111", "111224", "111422", "121124", "121421", "141122", "141221", "112214",
  "112412", "122114", "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
  "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112", "421211", "212141",
  "214121", "412121", "111143", "111341", "131141", "114113", "114311", "411113", "411311", "113141",
  "114131", "311141", "411131", "211412", "211214", "211232", "2331112",
] as const;

const START_B = 104;
const START_C = 105;
const TO_B = 100; // in set C
const TO_C = 99; // in set B
const STOP = 106;

export class BarcodeError extends Error {
  constructor(public code: "empty" | "chars" | "digits" | "check" | "long") {
    super(code);
  }
}

const isDigit = (c: string) => c >= "0" && c <= "9";

/** Hoeveel cijfers er vanaf i op een rij staan. */
function digitRun(s: string, i: number): number {
  let n = 0;
  while (i + n < s.length && isDigit(s[i + n])) n++;
  return n;
}

/** De symboolwaarden van een Code 128-code, met start, controlegetal en stop. */
export function code128Values(text: string): number[] {
  if (!text) throw new BarcodeError("empty");
  if (text.length > 80) throw new BarcodeError("long");
  for (const c of text) {
    const v = c.charCodeAt(0);
    if (v < 32 || v > 126) throw new BarcodeError("chars");
  }
  const out: number[] = [];
  const first = digitRun(text, 0);
  // Begint met 4+ cijfers (een oneven laatste cijfer gaat daarna in B), of alleen een even
  // aantal cijfers: dan meteen in C
  let set: "B" | "C" = (first >= 4 && first < text.length) || (first === text.length && first % 2 === 0) ? "C" : "B";
  out.push(set === "C" ? START_C : START_B);
  let i = 0;
  while (i < text.length) {
    const run = digitRun(text, i);
    if (set === "B" && run >= 4 && (run >= 6 || i === 0 || i + run === text.length)) {
      // Oneven reeks: het eerste cijfer nog in B, de rest per twee in C
      if (run % 2 === 1) {
        out.push(text.charCodeAt(i) - 32);
        i++;
      }
      out.push(TO_C);
      set = "C";
      continue;
    }
    if (set === "C") {
      if (run >= 2) {
        out.push(Number(text.slice(i, i + 2)));
        i += 2;
        continue;
      }
      out.push(TO_B);
      set = "B";
      continue;
    }
    out.push(text.charCodeAt(i) - 32);
    i++;
  }
  let sum = out[0];
  for (let k = 1; k < out.length; k++) sum += k * out[k];
  out.push(sum % 103, STOP);
  return out;
}

function widthsToModules(widths: string, into: boolean[]): void {
  for (let k = 0; k < widths.length; k++) {
    const bar = k % 2 === 0;
    for (let n = Number(widths[k]); n > 0; n--) into.push(bar);
  }
}

export function code128(text: string): boolean[] {
  const mods: boolean[] = [];
  for (const v of code128Values(text)) widthsToModules(C128[v], mods);
  return mods;
}

const L = ["0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011"];
const R = L.map((p) => [...p].map((b) => (b === "1" ? "0" : "1")).join(""));
const G = R.map((p) => [...p].reverse().join(""));
const PARITY = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"];

/** Het controlecijfer van de eerste 12 cijfers. */
export function eanCheck(twelve: string): number {
  let sum = 0;
  for (let k = 0; k < 12; k++) sum += Number(twelve[k]) * (k % 2 === 0 ? 1 : 3);
  return (10 - (sum % 10)) % 10;
}

/** 12 cijfers (controlecijfer erbij) of 13 (controlecijfer wordt nagekeken) naar 13 cijfers. */
export function eanDigits(input: string): string {
  const s = input.replace(/[\s-]/g, "");
  if (!/^\d{12,13}$/.test(s)) throw new BarcodeError("digits");
  const check = eanCheck(s);
  if (s.length === 13 && Number(s[12]) !== check) throw new BarcodeError("check");
  return s.slice(0, 12) + check;
}

export function ean13(input: string): { modules: boolean[]; digits: string } {
  const d = eanDigits(input);
  let bits = "101";
  const parity = PARITY[Number(d[0])];
  for (let k = 1; k <= 6; k++) bits += (parity[k - 1] === "L" ? L : G)[Number(d[k])];
  bits += "01010";
  for (let k = 7; k <= 12; k++) bits += R[Number(d[k])];
  bits += "101";
  return { modules: [...bits].map((b) => b === "1"), digits: d };
}

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/** Modules naar SVG: aaneengesloten balken worden één rechthoek, met stille zone en tekst eronder. */
export function toSvg(modules: boolean[], label: string, opts: { module?: number; height?: number; text?: boolean } = {}): string {
  const m = opts.module ?? 2;
  const h = opts.height ?? 80;
  const quiet = 10 * m;
  const textH = opts.text === false ? 0 : 18;
  const width = modules.length * m + 2 * quiet;
  const rects: string[] = [];
  for (let k = 0; k < modules.length; ) {
    if (!modules[k]) {
      k++;
      continue;
    }
    let n = 1;
    while (modules[k + n]) n++;
    rects.push(`<rect x="${quiet + k * m}" y="${quiet / 2}" width="${n * m}" height="${h}"/>`);
    k += n;
  }
  const height = h + quiet + textH;
  const caption = textH
    ? `<text x="${width / 2}" y="${quiet / 2 + h + 15}" font-family="monospace" font-size="14" text-anchor="middle">${esc(label)}</text>`
    : "";
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}"><rect width="100%" height="100%" fill="#fff"/><g fill="#000">${rects.join("")}${caption}</g></svg>`;
}
