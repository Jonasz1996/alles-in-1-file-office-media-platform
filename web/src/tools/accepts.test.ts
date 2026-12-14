import { describe, expect, it } from "vitest";
import { accepts } from "./parts";

const file = (name: string, type: string) => new File(["x"], name, { type });

describe("bestanden slepen: past het bij accept?", () => {
  it("extensies, mime en image/*", () => {
    expect(accepts(file("a.PDF", ""), ".pdf,application/pdf")).toBe(true);
    expect(accepts(file("a.bin", "application/pdf"), ".pdf,application/pdf")).toBe(true);
    expect(accepts(file("foto.heic", ""), "image/*,.heic,.heif")).toBe(true);
    expect(accepts(file("foto.jpg", "image/jpeg"), "image/*,.heic")).toBe(true);
    expect(accepts(file("tekst.txt", "text/plain"), ".pdf,application/pdf")).toBe(false);
    expect(accepts(file("wat.dan", ""), undefined)).toBe(true);
  });
});
