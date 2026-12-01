import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HOLD_MS, LongPress } from "./press";

describe("lang drukken", () => {
  let log: string[];
  let p: LongPress;
  beforeEach(() => {
    vi.useFakeTimers();
    log = [];
    p = new LongPress(
      () => log.push("2x"),
      () => log.push("terug"),
    );
  });
  afterEach(() => vi.useRealTimers());

  it("na de wachttijd 2×, bij loslaten terug, en dat is geen tik", () => {
    p.down(100, 100);
    vi.advanceTimersByTime(HOLD_MS - 1);
    expect(log).toEqual([]);
    vi.advanceTimersByTime(1);
    expect(log).toEqual(["2x"]);
    p.move(140, 100); // tijdens 2× mag de vinger bewegen
    expect(p.up()).toBe(true);
    expect(log).toEqual(["2x", "terug"]);
  });

  it("kort drukken is een gewone tik", () => {
    p.down(100, 100);
    vi.advanceTimersByTime(100);
    expect(p.up()).toBe(false);
    vi.advanceTimersByTime(HOLD_MS);
    expect(log).toEqual([]);
  });

  it("schuiven is geen lange druk", () => {
    p.down(100, 100);
    p.move(100, 130);
    vi.advanceTimersByTime(HOLD_MS * 2);
    expect(log).toEqual([]);
    expect(p.up()).toBe(false);
  });

  it("cancel (pointercancel) zet de snelheid terug", () => {
    p.down(0, 0);
    vi.advanceTimersByTime(HOLD_MS);
    p.cancel();
    expect(log).toEqual(["2x", "terug"]);
  });
});
