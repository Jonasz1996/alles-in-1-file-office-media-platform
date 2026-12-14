import { describe, expect, it } from "vitest";
import { followFullscreen, wantsLandscape, type OrientationEnv } from "./orientation";

function env(touch: boolean, fail = false) {
  const calls: string[] = [];
  const e: OrientationEnv = {
    orientation: {
      lock: async (o) => {
        calls.push(`lock ${o}`);
        if (fail) throw new DOMException("nee", "NotSupportedError");
      },
      unlock: () => {
        calls.push("unlock");
      },
    },
    touch: () => touch,
  };
  return { e, calls };
}

const wide = { width: 1920, height: 1080 };
const tall = { width: 1080, height: 1920 };

describe("liggend in volledig scherm", () => {
  it("draait op een aanraakscherm met een liggende video, en laat los bij uitgaan", async () => {
    const { e, calls } = env(true);
    const locked = await followFullscreen(e, true, wide, false);
    expect(locked).toBe(true);
    expect(await followFullscreen(e, false, wide, locked)).toBe(false);
    expect(calls).toEqual(["lock landscape", "unlock"]);
  });

  it("niet op de desktop, niet bij een staande video, niet zonder beeld", () => {
    expect(wantsLandscape(env(false).e, wide)).toBe(false);
    expect(wantsLandscape(env(true).e, tall)).toBe(false);
    expect(wantsLandscape(env(true).e, null)).toBe(false);
    expect(wantsLandscape({ orientation: null, touch: () => true }, wide)).toBe(false);
  });

  it("een weigering is geen fout en er wordt dan niets losgelaten", async () => {
    const { e, calls } = env(true, true);
    const locked = await followFullscreen(e, true, wide, false);
    expect(locked).toBe(false);
    await followFullscreen(e, false, wide, locked);
    expect(calls).toEqual(["lock landscape"]);
  });
});
