import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DOUBLE_MS, STREAK_MS, type TapAction, Taps, zoneOf } from "./taps";

const W = 300;
const LEFT = 20;
const MID = 150;
const RIGHT = 280;

describe("dubbeltik", () => {
  let got: TapAction[];
  let taps: Taps;
  beforeEach(() => {
    vi.useFakeTimers();
    got = [];
    taps = new Taps((a) => got.push(a));
  });
  afterEach(() => vi.useRealTimers());

  it("zones: links, midden, rechts", () => {
    expect(zoneOf(10, W)).toBe("left");
    expect(zoneOf(150, W)).toBe("middle");
    expect(zoneOf(290, W)).toBe("right");
    expect(zoneOf(10, 0)).toBe("middle");
  });

  it("één tik: spelen/pauze, na de wachttijd", () => {
    taps.tap(MID, W, 0);
    expect(got).toEqual([]);
    vi.advanceTimersByTime(DOUBLE_MS);
    expect(got).toEqual([{ kind: "single" }]);
  });

  it("dubbeltik links en rechts: 10 s terug en vooruit, geen pauze", () => {
    taps.tap(LEFT, W, 0);
    taps.tap(LEFT, W, 200);
    taps.tap(RIGHT, W, 2000);
    taps.tap(RIGHT, W, 2100);
    vi.advanceTimersByTime(1000);
    expect(got).toEqual([
      { kind: "seek", by: -10, zone: "left" },
      { kind: "seek", by: 10, zone: "right" },
    ]);
  });

  it("verder tikken op dezelfde kant telt telkens 10 s bij", () => {
    taps.tap(RIGHT, W, 0);
    taps.tap(RIGHT, W, 150);
    taps.tap(RIGHT, W, 500);
    taps.tap(RIGHT, W, 900);
    expect(got.map((a) => (a.kind === "seek" ? a.by : a.kind))).toEqual([10, 10, 10]);
    // Na de reeks: een tik is weer gewoon een tik
    taps.tap(RIGHT, W, 900 + STREAK_MS + 1);
    vi.advanceTimersByTime(DOUBLE_MS);
    expect(got.at(-1)).toEqual({ kind: "single" });
  });

  it("dubbeltik in het midden: volledig scherm", () => {
    taps.tap(MID, W, 0);
    taps.tap(MID, W, 100);
    vi.advanceTimersByTime(1000);
    expect(got).toEqual([{ kind: "full" }]);
  });

  it("twee tikken op verschillende kanten of te traag: twee keer één tik", () => {
    taps.tap(LEFT, W, 0);
    taps.tap(RIGHT, W, 100);
    vi.advanceTimersByTime(DOUBLE_MS);
    expect(got).toEqual([{ kind: "single" }]);
    got = [];
    taps.tap(LEFT, W, 1000);
    vi.advanceTimersByTime(DOUBLE_MS + 1);
    taps.tap(LEFT, W, 1000 + DOUBLE_MS + 50);
    vi.advanceTimersByTime(DOUBLE_MS);
    expect(got).toEqual([{ kind: "single" }, { kind: "single" }]);
  });
});
