// De encoder tegen een vaste lijst van python-barcode 0.16 (barcode.fixture.json): beide codes
// lezen we terug met een eigen decoder. Onze code moet de tekst geven en mag niet langer zijn;
// python-barcode zelf maakt van "99" in set C iets kapots, die gevallen staan apart.
import { describe, expect, it } from "vitest";
import { C128, code128, ean13 } from "./barcode";
import fixture from "./barcode.fixture.json";

const bits = (m: boolean[]) => m.map((b) => (b ? "1" : "0")).join("");

const PATTERNS = new Map(
  C128.map((w, v) => {
    let p = "";
    for (let k = 0; k < w.length; k++) p += (k % 2 === 0 ? "1" : "0").repeat(Number(w[k]));
    return [p, v] as const;
  }),
);

/** Code 128 (sets B en C) terug naar tekst; null bij een fout symbool of controlegetal. */
function decode(code: string): string | null {
  if (!code.endsWith("1100011101011") || (code.length - 13) % 11 !== 0) return null;
  const vals: number[] = [];
  for (let i = 0; i < code.length - 13; i += 11) {
    const v = PATTERNS.get(code.slice(i, i + 11));
    if (v === undefined) return null;
    vals.push(v);
  }
  const check = vals.pop();
  let sum = vals[0];
  for (let k = 1; k < vals.length; k++) sum += k * vals[k];
  if (check !== sum % 103) return null;
  let set = vals[0] === 105 ? "C" : vals[0] === 104 ? "B" : null;
  if (!set) return null;
  let out = "";
  for (const v of vals.slice(1)) {
    if (set === "C" && v === 100) set = "B";
    else if (set === "B" && v === 99) set = "C";
    else if (set === "C" && v < 100) out += String(v).padStart(2, "0");
    else if (set === "B" && v < 95) out += String.fromCharCode(v + 32);
    else return null;
  }
  return out;
}

// Teksten waarvoor python-barcode 0.16 een onleesbare code geeft (een paar "99" in set C)
const BROKEN_REFERENCE = ["99", "999999999999"];

describe("Code 128 tegen python-barcode", () => {
  it("heeft 50 teksten", () => {
    expect(fixture.code128).toHaveLength(50);
  });

  it.each(fixture.code128)("%j", (text, reference) => {
    const ours = bits(code128(text));
    expect(decode(ours)).toBe(text);
    if (BROKEN_REFERENCE.includes(text)) {
      expect(decode(reference)).not.toBe(text);
      return;
    }
    expect(decode(reference)).toBe(text);
    expect(ours.length).toBeLessThanOrEqual(reference.length);
  });
});

describe("EAN-13 tegen python-barcode", () => {
  it.each(fixture.ean13)("%s", (digits, full, reference) => {
    const code = ean13(digits);
    expect(code.digits).toBe(full);
    expect(bits(code.modules)).toBe(reference);
  });
});
