import { describe, expect, it, vi } from "vitest";
import type { AgendaEvent, Task } from "../agenda/api";
import type { Notice } from "../notify/api";
import { newComments, todayRange, todaysEvents, todaysTasks } from "./TodayPage";

const task = (over: Partial<Task>): Task => ({ id: "1", calendar_id: "c", summary: "x", due: null, done: false, etag: "e", ...over });
const notice = (over: Partial<Notice>): Notice => ({ id: "1", at: "2026-11-30T10:00:00Z", kind: "comment", params: {}, link: null, read: false, ...over });

describe("Vandaag (punt 46)", () => {
  const now = new Date(2026, 10, 30, 14, 0);

  it("vandaag van middernacht tot middernacht, lokaal", () => {
    const { start, end } = todayRange(now);
    expect(new Date(start).getHours()).toBe(0);
    expect(new Date(end).getTime() - new Date(start).getTime()).toBe(24 * 3600 * 1000);
  });

  it("taken van vandaag en te laat, open", () => {
    const list = [
      task({ id: "a", due: "2026-11-30" }),
      task({ id: "b", due: "2026-11-29" }),
      task({ id: "c", due: "2026-12-01" }),
      task({ id: "d", due: null }),
      task({ id: "e", due: "2026-11-30", done: true }),
    ];
    expect(todaysTasks(list, now).map((x) => x.id)).toEqual(["a", "b"]);
  });

  it("alleen ongelezen opmerkingen, hooguit vijf", () => {
    const list = [notice({ id: "1" }), notice({ id: "2", read: true }), notice({ id: "3", kind: "share" }), ...Array.from({ length: 6 }, (_, i) => notice({ id: `n${i}` }))];
    expect(newComments(list).map((n) => n.id)).toEqual(["1", "n0", "n1", "n2", "n3"]);
  });

  it("de startpagina in de browser", async () => {
    const store = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
      removeItem: (k: string) => void store.delete(k),
    });
    const { startPage, setStartPage } = await import("./start");
    expect(startPage()).toBeNull();
    setStartPage("/vandaag");
    expect(startPage()).toBe("/vandaag");
    setStartPage(null);
    expect(startPage()).toBeNull();
    vi.unstubAllGlobals();
    expect(startPage()).toBeNull();
  });
});

describe("verjaardagen op Vandaag (punt 51)", () => {
  it("alleen die van vandaag, gewone afspraken altijd", () => {
    const ev = (id: string, component: string, starts_at: string): AgendaEvent => ({
      id, calendar_id: "c", component, summary: id, starts_at, ends_at: starts_at, all_day: component === "BDAY", repeats: false,
    });
    const now = new Date(2026, 6, 7, 10, 0);
    const list = [ev("gisteren", "BDAY", "2026-07-06T00:00:00Z"), ev("eva", "BDAY", "2026-07-07T00:00:00Z"), ev("vergadering", "VEVENT", "2026-07-06T23:30:00Z")];
    expect(todaysEvents(list, now).map((e) => e.id)).toEqual(["eva", "vergadering"]);
  });
});
