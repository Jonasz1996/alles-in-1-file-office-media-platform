import { describe, expect, it } from "vitest";
import { BarcodeError, C128, code128, code128Values, ean13, eanCheck, toSvg } from "./barcode";

const bits = (m: boolean[]) => m.map((b) => (b ? "1" : "0")).join("");

describe("Code 128", () => {
  it("heeft een geldige tabel", () => {
    expect(C128).toHaveLength(107);
    expect(new Set(C128).size).toBe(107);
    for (const p of C128.slice(0, 106)) expect([...p].reduce((s, c) => s + Number(c), 0)).toBe(11);
  });

  it("geeft dezelfde balken als een bekende encoder", () => {
    // Vergeleken met python-barcode
    expect(bits(code128("x"))).toBe("1101001000011110010010110110111101100011101011");
    expect(bits(code128("1234567890"))).toBe(
      "110100111001011001110010001011000111000101101100001010011011110110100111100101100011101011",
    );
  });

  it("kiest set C voor cijferreeksen", () => {
    expect(code128Values("123456")[0]).toBe(105);
    expect(code128Values("AB12345678")).toContain(99);
    expect(code128Values("A12")).not.toContain(99);
  });

  it("weigert lege of niet-afdrukbare tekst", () => {
    expect(() => code128("")).toThrow(BarcodeError);
    expect(() => code128("a\tb")).toThrow(BarcodeError);
    expect(() => code128("é")).toThrow(BarcodeError);
  });
});

describe("EAN-13", () => {
  it("rekent het controlecijfer uit en controleert het", () => {
    expect(eanCheck("400638133393")).toBe(1);
    expect(ean13("400638133393").digits).toBe("4006381333931");
    expect(ean13("4006381333931").modules).toHaveLength(95);
    expect(() => ean13("4006381333932")).toThrow(BarcodeError);
    expect(() => ean13("12345")).toThrow(BarcodeError);
  });

  it("geeft dezelfde balken als een bekende encoder", () => {
    expect(bits(ean13("400638133393").modules)).toBe(
      "10100011010100111010111101111010001001011001101010100001010000101000010111010010000101100110101",
    );
  });
});

describe("SVG", () => {
  it("maakt één rechthoek per balk en ontsnapt de tekst", () => {
    const svg = toSvg([true, true, false, true], "<a&b>");
    expect(svg.match(/<rect x=/g)).toHaveLength(2);
    expect(svg).toContain("&lt;a&amp;b&gt;");
  });
});
