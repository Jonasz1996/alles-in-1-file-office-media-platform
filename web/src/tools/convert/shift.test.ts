import { describe, expect, it } from "vitest";
import { shiftMinutes } from "./ImageConvert";

describe("shiftMinutes", () => {
  it("telt dagen, uren en minuten op, ook negatief", () => {
    expect(shiftMinutes({ shiftDays: 0, shiftHours: 0, shiftMinutes: 0 })).toBe(0);
    expect(shiftMinutes({ shiftDays: 1, shiftHours: 2, shiftMinutes: 3 })).toBe(1440 + 120 + 3);
    expect(shiftMinutes({ shiftDays: 0, shiftHours: -1, shiftMinutes: 30 })).toBe(-30);
  });
});
