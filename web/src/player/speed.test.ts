import { describe, expect, it } from "vitest";
import { applySpeed, SPEEDS, speedLabel, stepSpeed, validSpeed } from "./speed";

describe("afspeelsnelheid", () => {
  it("de lijst loopt van 0,5× tot 2× met 1× erin", () => {
    expect(SPEEDS[0]).toBe(0.5);
    expect(SPEEDS[SPEEDS.length - 1]).toBe(2);
    expect(SPEEDS).toContain(1);
  });

  it("label per taal", () => {
    expect(speedLabel(1.25, "nl")).toBe("1,25×");
    expect(speedLabel(1.25, "en")).toBe("1.25×");
    expect(speedLabel(2, "nl")).toBe("2×");
  });

  it("sneller en trager met een toets, binnen 0,5×–2×", () => {
    expect(stepSpeed(1, 1)).toBe(1.25);
    expect(stepSpeed(1, -1)).toBe(0.75);
    expect(stepSpeed(2, 1)).toBe(2);
    expect(stepSpeed(0.5, -1)).toBe(0.5);
    expect(stepSpeed(3, 1)).toBe(1.25);
  });

  it("alleen snelheden uit de lijst", () => {
    expect(validSpeed(1.5)).toBe(1.5);
    expect(validSpeed(16)).toBe(1);
    expect(validSpeed("2")).toBe(1);
  });

  it("zet playbackRate en defaultPlaybackRate, en een fout van de browser breekt niets", () => {
    const v = { playbackRate: 1, defaultPlaybackRate: 1 };
    expect(applySpeed(v, 1.5)).toBe(true);
    expect(v).toEqual({ playbackRate: 1.5, defaultPlaybackRate: 1.5 });
    expect(applySpeed(v, 1.5)).toBe(false);
    const bad = {
      get playbackRate() {
        return 1;
      },
      set playbackRate(_r: number) {
        throw new DOMException("nee", "NotSupportedError");
      },
      defaultPlaybackRate: 1,
    };
    expect(() => applySpeed(bad, 2)).not.toThrow();
  });
});
