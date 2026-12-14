import { describe, expect, it } from "vitest";
import { addMonths, kindKey, parseAmount } from "./api";
import { barPath, ticks } from "./Reports";

describe("budget", () => {
  it("leest bedragen zoals je ze typt", () => {
    expect(parseAmount("12,50")).toBe(1250);
    expect(parseAmount("12.5")).toBe(1250);
    expect(parseAmount("-1.234,56")).toBe(-123456);
    expect(parseAmount("1,234.56")).toBe(123456);
    expect(parseAmount("1.234")).toBe(123400);
    expect(parseAmount("€ 7")).toBe(700);
    expect(parseAmount("(7,10)")).toBe(-710);
    expect(parseAmount("100+25,5")).toBe(12550);
    expect(parseAmount("100-25")).toBe(7500);
    expect(parseAmount("")).toBe(0);
    expect(parseAmount("abc")).toBeNull();
    expect(parseAmount("1,2,3,4")).toBe(123400);
  });

  it("rekent met maanden over de jaargrens", () => {
    expect(addMonths("2026-12", 1)).toBe("2027-01");
    expect(addMonths("2026-01", -1)).toBe("2025-12");
    expect(addMonths("2026-05", -11)).toBe("2025-06");
  });

  it("geeft de soort rekening een sleutel die geen meervoud is", () => {
    expect(kindKey("other")).toBe("overig");
    expect(kindKey("savings")).toBe("savings");
    expect(kindKey("raar")).toBe("overig");
  });

  it("maakt ronde stappen met 0 erin, ook onder nul", () => {
    expect(ticks(0, 1000)).toEqual([0, 250, 500, 750, 1000]);
    const tk = ticks(-300, 900);
    expect(tk[0]).toBeLessThanOrEqual(-300);
    expect(tk).toContain(0);
    expect(tk[tk.length - 1]).toBeGreaterThanOrEqual(900);
  });

  it("tekent een staaf met een ronde kop, ook naar beneden", () => {
    expect(barPath(10, 20, 100, 100)).toBe("");
    expect(barPath(10, 20, 100, 40)).toBe("M10 100V44Q10 40 14 40H26Q30 40 30 44V100Z");
    expect(barPath(10, 20, 100, 160)).toBe("M10 100V156Q10 160 14 160H26Q30 160 30 156V100Z");
  });
});
