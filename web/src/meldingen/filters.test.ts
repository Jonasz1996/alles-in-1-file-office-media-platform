import { describe, expect, it } from "vitest";
import { filterQuery, safeLink } from "./filters";
import type { Probleem } from "./MeldingenPage";

const base = {
  kanaal: null,
  levels: [],
  staat: "alle",
  ongelezen: false,
  sort: "tijd",
} as const;

describe("meldingen: filters", () => {
  it("zonder filters een lege query", () => {
    expect(filterQuery({ ...base, levels: [] })).toBe("");
  });
  it("kanaal, niveaus (ernstigste eerst), open, ongelezen en sorteren", () => {
    const q = new URLSearchParams(
      filterQuery({
        kanaal: "media",
        levels: [3, 5],
        staat: "open",
        ongelezen: true,
        sort: "prio",
      }),
    );
    expect(Object.fromEntries(q)).toEqual({
      kanaal: "media",
      prio: "5,3",
      staat: "open",
      ongelezen: "1",
      sort: "prio",
    });
  });
  it("meer laden: op tijd vanaf de laatste, op ernst met offset", () => {
    const items = [
      { last_at: "2026-12-08T07:00:00+00:00" },
      { last_at: "2026-12-08T06:00:00+00:00" },
    ] as Probleem[];
    expect(
      new URLSearchParams(filterQuery({ ...base, levels: [] }, items)).get(
        "before",
      ),
    ).toBe("2026-12-08T06:00:00+00:00");
    expect(
      new URLSearchParams(
        filterQuery({ ...base, levels: [], sort: "prio" }, items),
      ).get("offset"),
    ).toBe("2");
  });
  it("alleen http(s)-links", () => {
    expect(safeLink("javascript:alert(1)")).toBeNull();
    expect(safeLink("https://media.test/beheer")).toBe(
      "https://media.test/beheer",
    );
  });
});
