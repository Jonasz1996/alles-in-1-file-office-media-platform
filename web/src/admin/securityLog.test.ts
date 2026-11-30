import { describe, expect, it } from "vitest";
import { eventsQuery, isAlarm, KINDS } from "./SecurityLogBlock";

describe("beveiligingslog", () => {
  it("bouwt de querystring", () => {
    expect(eventsQuery("", null)).toBe("");
    expect(eventsQuery("login_failed", null)).toBe("?kind=login_failed");
    expect(eventsQuery("", "2026-11-30T10:00:00Z")).toBe("?before=2026-11-30T10%3A00%3A00Z");
  });
  it("markeert wat aandacht vraagt", () => {
    expect(isAlarm("login_failed")).toBe(true);
    expect(isAlarm("login_ok")).toBe(false);
    expect(new Set(KINDS).size).toBe(KINDS.length);
  });
});
