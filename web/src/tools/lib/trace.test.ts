import { describe, expect, it } from "vitest";
import { area, contours, despeckle, pathOf, quantize, simplify, trace, TRACE_DEFAULTS } from "./trace";

function image(w: number, h: number, at: (x: number, y: number) => [number, number, number, number]): Uint8ClampedArray {
  const d = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) d.set(at(x, y), (y * w + x) * 4);
  return d;
}

describe("foto naar SVG", () => {
  it("een vierkant met een gat: buitenrand met de klok mee, het gat ertegenin", () => {
    const w = 6;
    const mask = new Uint8Array(36);
    for (let y = 1; y < 5; y++) for (let x = 1; x < 5; x++) mask[y * w + x] = x === 2 && y === 2 ? 0 : 1;
    const loops = contours(mask, w, 6);
    expect(loops).toHaveLength(2);
    const areas = loops.map(area).sort((a, b) => a - b);
    expect(areas).toEqual([-1, 16]);
    const outer = loops.find((l) => area(l) === 16)!;
    expect(simplify(outer, 0.5)).toHaveLength(4);
  });

  it("twee vlakken die alleen diagonaal raken blijven twee lussen", () => {
    const mask = new Uint8Array([1, 0, 0, 1]);
    expect(contours(mask, 2, 2)).toHaveLength(2);
  });

  it("k-means vindt de twee kleuren en eilandjes verdwijnen", () => {
    const d = image(10, 10, (x) => (x < 5 ? [250, 0, 0, 255] : [0, 0, 250, 255]));
    const pal = quantize(d, 2).map((c) => c.join(","));
    expect(pal.sort()).toEqual(["0,0,250", "250,0,0"]);
    const lab = new Int16Array(100).fill(0);
    lab[55] = 1;
    despeckle(lab, 10, 10, 4);
    expect(lab[55]).toBe(0);
  });

  it("maakt een geldige SVG met een pad per kleur, ook zwart-wit en zonder bochten", () => {
    const d = image(20, 10, (x, y) => (x < 10 ? [255, 255, 255, 255] : y < 5 ? [0, 0, 0, 255] : [0, 0, 0, 0]));
    const r = trace(d, 20, 10, { ...TRACE_DEFAULTS, colors: 2 }, 200, 100);
    expect(r.svg).toMatch(/^<svg [^>]*width="200" height="100" viewBox="0 0 20 10">/);
    expect(r.paths).toBe(2);
    expect(r.colors.sort()).toEqual(["#000000", "#ffffff"]);
    const bw = trace(d, 20, 10, { ...TRACE_DEFAULTS, colors: 1, smooth: false });
    expect(bw.paths).toBe(1);
    expect(bw.svg).toContain('d="M10 0L20 0L20 5L10 5Z"');
    expect(pathOf([[0, 0], [2, 0], [2, 2]], true)).toMatch(/^M1 1Q0 0 1 0/);
  });
});
