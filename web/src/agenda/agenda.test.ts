import { describe, expect, it } from "vitest";
import { type AgendaEvent, byDay, dayKey, fullUrl, monthRange } from "./api";

function ev(starts_at: string, all_day = false, id = starts_at): AgendaEvent {
  return { id, calendar_id: "c", component: "VEVENT", summary: id, starts_at, ends_at: starts_at, all_day, repeats: false };
}

describe("agenda", () => {
  it("een maand loopt van de eerste tot de eerste van de volgende", () => {
    const { start, end } = monthRange(2026, 11);
    expect(new Date(start).getTime()).toBe(new Date(2026, 11, 1).getTime());
    expect(new Date(end).getTime()).toBe(new Date(2027, 0, 1).getTime());
  });

  it("een hele dag blijft op zijn datum, ook in een andere tijdzone", () => {
    expect(dayKey(ev("2026-12-25T00:00:00Z", true))).toBe("2026-12-25");
  });

  it("per dag, eerst de hele dagen en dan op tijd", () => {
    const later = new Date(2026, 11, 3, 15).toISOString();
    const early = new Date(2026, 11, 3, 9).toISOString();
    const groups = byDay([ev(later, false, "laat"), ev("2026-12-03T00:00:00Z", true, "dag"), ev(early, false, "vroeg")]);
    expect(groups.map(([k, es]) => [k, es.map((e) => e.id)])).toEqual([["2026-12-03", ["dag", "vroeg", "laat"]]]);
  });

  it("het adres voor een app", () => {
    expect(fullUrl("https://media.example/", "/remote.php/dav/calendars/a@b/")).toBe(
      "https://media.example/remote.php/dav/calendars/a@b/",
    );
  });
});
