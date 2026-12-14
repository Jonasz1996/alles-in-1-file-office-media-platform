// De eigen QR-encoder van Overdracht, vergeleken met python-qrcode (referentie, 13-12): de
// volledige code van "hallo" en een vingerafdruk van grotere versies, ook het gekozen masker.
import { describe, expect, it } from "vitest";
import { qrRows } from "./qrcode";

const HALLO = ["111111100011001111111", "100000100011101000001", "101110101101101011101", "101110101101101011101", "101110101110101011101", "100000101011001000001", "111111101010101111111", "000000001100000000000", "101111100011001111100", "111001001111111000101", "110011100010101101110", "000110010001111001100", "111000101100100100001", "000000001010100101001", "111111100011010010110", "100000101010000111110", "101110101101010010010", "101110101111111101000", "101110101100101100100", "100000100011111011100", "111111101000100010010"];

/** FNV-1a (32 bits) over de UTF-8 van de rijen: een korte vingerafdruk. */
function print(rows: string[]): string {
  let h = 0x811c9dc5;
  for (const b of new TextEncoder().encode(rows.join("\n"))) h = Math.imul(h ^ b, 0x01000193) >>> 0;
  return h.toString(16).padStart(8, "0");
}

describe("qrRows", () => {
  it("geeft dezelfde code als de referentie", () => {
    expect(qrRows("hallo")).toEqual(HALLO);
  });

  it.each([
    ["https://media.example.org/o/abcdefghijklmnopqrstuvwxyz012345#k=Zm9vYmFyYmF6cXV4cXV1eHh4eXl5enp6MTIzNDU2Nzg5MA", 7, "726c1e63"],
    ["x".repeat(300), 13, "c2fa8c19"],
    ["é€漢字".repeat(40), 16, "375d3d2c"],
    ["y".repeat(1200), 29, "0002049b"],
    ["z".repeat(2300), 40, "49e88a2c"],
  ])("versie %#", (text, version, hash) => {
    const rows = qrRows(text);
    expect(rows.length).toBe(version * 4 + 17);
    expect(print(rows)).toBe(hash);
  });

  it("weigert te lange tekst", () => {
    expect(() => qrRows("q".repeat(3000))).toThrow();
  });
});
