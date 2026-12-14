import { describe, expect, it } from "vitest";
import { byDay } from "./api";

const hit = (at: string) => ({ node: { modified_at: at } });

describe("recent: per dag", () => {
  it("groepeert op de lokale dag, in de volgorde van de lijst", () => {
    const now = new Date(2026, 10, 30, 18, 0);
    const groups = byDay(
      [
        hit(new Date(2026, 10, 30, 17, 0).toISOString()),
        hit(new Date(2026, 10, 30, 9, 0).toISOString()),
        hit(new Date(2026, 10, 29, 23, 0).toISOString()),
        hit(new Date(2026, 10, 2, 8, 0).toISOString()),
      ],
      now,
    );
    expect(groups.map((g) => [g.day, g.offset, g.hits.length])).toEqual([
      ["2026-11-30", 0, 2],
      ["2026-11-29", 1, 1],
      ["2026-11-02", 28, 1],
    ]);
  });

  it("lege lijst", () => {
    expect(byDay([])).toEqual([]);
  });
});
