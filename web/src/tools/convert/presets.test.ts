import { describe, expect, it } from "vitest";
import { cleanOpts, MAX_NAME, MAX_PRESETS, parsePresets, presetName, withoutPreset, withPreset } from "./presets";

const TEMPLATE = { format: "", quality: 85, gray: false, crop: { x: 0 } };

describe("eigen voorinstellingen", () => {
  it("houdt alleen bekende sleutels met het juiste soort waarde", () => {
    expect(cleanOpts({ format: "webp", quality: "x", gray: true, crop: { x: 1 }, evil: 1 }, TEMPLATE)).toEqual({ format: "webp", gray: true });
    expect(cleanOpts({ quality: Number.NaN }, TEMPLATE)).toEqual({});
    expect(cleanOpts({ format: "a".repeat(201) }, TEMPLATE)).toEqual({});
    expect(cleanOpts({ quality: 70 }, TEMPLATE, ["quality"])).toEqual({});
    expect(cleanOpts(null, TEMPLATE)).toEqual({});
    expect(cleanOpts([1], TEMPLATE)).toEqual({});
  });

  it("bewaart onder een naam; dezelfde naam vervangt, hooguit MAX_PRESETS", () => {
    let list = withPreset([], "  Mijn   web ", { format: "webp" });
    expect(list).toEqual([{ name: "Mijn web", opts: { format: "webp" } }]);
    list = withPreset(list, "mijn WEB", { format: "jpg" });
    expect(list).toEqual([{ name: "mijn WEB", opts: { format: "jpg" } }]);
    expect(withPreset(list, "   ", {})).toBe(list);
    for (let i = 0; i < 20; i++) list = withPreset(list, `p${i}`, {});
    expect(list).toHaveLength(MAX_PRESETS);
    expect(list.at(-1)?.name).toBe("p19");
    expect(withoutPreset(list, "p19").some((p) => p.name === "p19")).toBe(false);
    expect(presetName("x".repeat(100))).toHaveLength(MAX_NAME);
  });

  it("leest wat in localStorage staat, ook als het rommel is", () => {
    expect(parsePresets(null, TEMPLATE)).toEqual([]);
    expect(parsePresets("{kapot", TEMPLATE)).toEqual([]);
    expect(parsePresets('{"a":1}', TEMPLATE)).toEqual([]);
    const text = JSON.stringify([{ name: "A", opts: { quality: 60, x: 1 } }, { name: "A", opts: {} }, { name: 3 }, null]);
    expect(parsePresets(text, TEMPLATE)).toEqual([{ name: "A", opts: { quality: 60 } }]);
  });
});
