import { describe, expect, it } from "vitest";
import { asCss, palette } from "./palette";

function pixels(list: [number, number, number, number, number][]): Uint8ClampedArray {
  const out: number[] = [];
  for (const [r, g, b, a, times] of list) for (let i = 0; i < times; i++) out.push(r, g, b, a);
  return new Uint8ClampedArray(out);
}

describe("kleuren uit een afbeelding", () => {
  it("geeft de grootste kleuren eerst, met hun aandeel", () => {
    const got = palette(pixels([[255, 0, 0, 255, 60], [0, 0, 255, 255, 30], [230, 20, 20, 255, 10], [0, 255, 0, 0, 50]]));
    expect(got.map((s) => s.hex)).toEqual(["#ff0000", "#0000ff"]);
    expect(got[0].share).toBeCloseTo(0.7); // de bijna-rode tint telt mee, doorzichtig niet
    expect(got[1].share).toBeCloseTo(0.3);
  });

  it("houdt zich aan het aantal en werkt op een leeg beeld", () => {
    const many = pixels([[0, 0, 0, 255, 5], [255, 255, 255, 255, 4], [255, 0, 0, 255, 3], [0, 0, 255, 255, 2]]);
    expect(palette(many, 2)).toHaveLength(2);
    expect(palette(new Uint8ClampedArray())).toEqual([]);
    expect(asCss(palette(many, 1))).toBe(":root {\n  --kleur-1: #000000;\n}");
  });
});
