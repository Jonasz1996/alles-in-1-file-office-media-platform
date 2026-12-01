import { describe, expect, it } from "vitest";
import { autoNextAllowed, minutesLeft, SLEEP_CHOICES, sleepDeadline } from "./sleep";

describe("slaaptimer", () => {
  it("de keuzes", () => {
    expect(SLEEP_CHOICES).toEqual(["off", "episode", 15, 30, 45, 60]);
  });

  it("een deadline alleen voor minuten", () => {
    expect(sleepDeadline(30, 1000)).toBe(1000 + 30 * 60_000);
    expect(sleepDeadline("off", 1000)).toBeNull();
    expect(sleepDeadline("episode", 1000)).toBeNull();
  });

  it("resterende minuten, naar boven afgerond", () => {
    const d = sleepDeadline(15, 0) ?? 0;
    expect(minutesLeft(d, 0)).toBe(15);
    expect(minutesLeft(d, 60_001)).toBe(14);
    expect(minutesLeft(d, d + 5)).toBe(0);
  });

  it("na deze aflevering: niet vanzelf verder", () => {
    expect(autoNextAllowed(true, "episode")).toBe(false);
    expect(autoNextAllowed(true, 30)).toBe(true);
    expect(autoNextAllowed(true, "off")).toBe(true);
    expect(autoNextAllowed(false, "off")).toBe(false);
  });
});
