import { describe, expect, it } from "vitest";
import { DEFAULT_SUB_STYLE, isSubStyle, nextOf, SUB_BACKS, SUB_SIZES } from "./substyle";

describe("stijl van de ondertitels", () => {
  it("de rij loopt rond", () => {
    expect(nextOf(SUB_SIZES, "m")).toBe("l");
    expect(nextOf(SUB_SIZES, "xl")).toBe("s");
    expect(nextOf(SUB_BACKS, "solid")).toBe("none");
  });

  it("alleen een geldige opgeslagen stijl", () => {
    expect(isSubStyle(DEFAULT_SUB_STYLE)).toBe(true);
    expect(isSubStyle({ size: "xxl", back: "half" })).toBe(false);
    expect(isSubStyle({ size: "s" })).toBe(false);
    expect(isSubStyle(null)).toBe(false);
    expect(isSubStyle("m")).toBe(false);
  });
});
