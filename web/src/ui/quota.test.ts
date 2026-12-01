import { describe, expect, it } from "vitest";
import { quotaFull } from "./quota";

describe("quotaFull", () => {
  it("waarschuwt vanaf 90 % van een limiet", () => {
    expect(quotaFull(89, 100)).toBe(false);
    expect(quotaFull(90, 100)).toBe(true);
    expect(quotaFull(120, 100)).toBe(true);
  });
  it("zonder limiet nooit", () => {
    expect(quotaFull(10 ** 12, 0)).toBe(false);
  });
});
