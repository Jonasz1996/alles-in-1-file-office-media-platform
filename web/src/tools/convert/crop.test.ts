import { describe, expect, it } from "vitest";
import { boxOf, FULL, setPart } from "./CropBox";

describe("bijsnijden", () => {
  it("maakt een vak uit twee hoeken, in elke richting en binnen het beeld", () => {
    const b = boxOf(0.8, 0.6, 0.2, 0.1);
    expect([b.x, b.y, b.w, b.h].map((v) => Math.round(v * 100))).toEqual([20, 10, 60, 50]);
    expect(boxOf(-1, -1, 2, 2)).toEqual(FULL);
    expect(boxOf(0.5, 0.5, 0.5, 0.5).w).toBe(0.01);
  });

  it("houdt het vak binnen het beeld bij invoer", () => {
    const c = setPart(FULL, "x", 40);
    expect(c).toEqual({ x: 0.4, y: 0, w: 0.6, h: 1 });
    expect(setPart(c, "w", 100).w).toBe(0.6);
    expect(setPart(c, "h", 0).h).toBe(0.01);
  });
});
