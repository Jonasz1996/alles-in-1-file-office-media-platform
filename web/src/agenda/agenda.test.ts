import { describe, expect, it, vi } from "vitest";
import { type AgendaEvent, bodyOf, byDay, dayKey, type EventDetail, formOf, fullUrl, monthRange, linesOf, newForm, nextDay } from "./api";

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

describe("agenda: afspraken maken en wijzigen (punt 17)", () => {
  const detail = (over: Partial<EventDetail>): EventDetail => ({
    id: "e1",
    calendar_id: "c1",
    component: "VEVENT",
    summary: "Feest",
    starts_at: "2026-12-05T00:00:00Z",
    ends_at: "2026-12-07T00:00:00Z",
    all_day: true,
    repeats: false,
    location: "Gent",
    description: "",
    etag: "x",
    editable: true,
    ...over,
  });

  it("een hele dag: einde inclusief in het formulier, exclusief naar de server", () => {
    const form = formOf(detail({}));
    expect([form.startDate, form.endDate, form.allDay]).toEqual(["2026-12-05", "2026-12-06", true]);
    expect(bodyOf(form)).toMatchObject({ start: "2026-12-05T00:00:00Z", end: "2026-12-07T00:00:00Z", all_day: true });
    expect(bodyOf({ ...form, endDate: "2026-12-04" })).toBeNull();
  });

  it("met tijden: heen en terug in de tijdzone van de browser", () => {
    const start = new Date(2026, 11, 5, 19, 30);
    const end = new Date(2026, 11, 5, 23, 0);
    const form = formOf(detail({ all_day: false, starts_at: start.toISOString(), ends_at: end.toISOString() }));
    expect([form.startDate, form.startTime, form.endTime]).toEqual(["2026-12-05", "19:30", "23:00"]);
    expect(bodyOf(form)).toMatchObject({ start: start.toISOString(), end: end.toISOString(), all_day: false });
    expect(bodyOf({ ...form, endTime: "18:00" })).toBeNull();
  });

  it("nieuw formulier en de dag erna over een maand heen", () => {
    expect(newForm("c1", "2026-12-31")).toMatchObject({ startDate: "2026-12-31", startTime: "09:00", endTime: "10:00" });
    expect(nextDay("2026-12-31")).toBe("2027-01-01");
    expect(nextDay("2026-03-01", -1)).toBe("2026-02-28");
  });
});

describe("agenda: contacten (punt 18)", () => {
  it("één adres per regel, lege regels tellen niet, hoogstens 10", () => {
    expect(linesOf(" a@x.be \n\n b@x.be\r\n")).toEqual(["a@x.be", "b@x.be"]);
    expect(linesOf(Array.from({ length: 12 }, (_, i) => `${i}`).join("\n"))).toHaveLength(10);
  });
});

describe("fileNameOf (BACKLOG punt 27)", () => {
  it("haalt de naam uit Content-Disposition", async () => {
    const { fileNameOf } = await import("./api");
    expect(fileNameOf('attachment; filename="Persoonlijk.ics"', "x.ics")).toBe("Persoonlijk.ics");
    expect(fileNameOf(null, "x.vcf")).toBe("x.vcf");
  });
});

describe("overdue (BACKLOG punt 28)", () => {
  it("een open taak met een datum vóór vandaag", async () => {
    const { overdue } = await import("./api");
    const now = new Date(2026, 11, 5, 10);
    expect(overdue({ due: "2026-12-04", done: false }, now)).toBe(true);
    expect(overdue({ due: "2026-12-05", done: false }, now)).toBe(false);
    expect(overdue({ due: "2026-12-04", done: true }, now)).toBe(false);
    expect(overdue({ due: null, done: false }, now)).toBe(false);
    expect(overdue({ due: "2026-12-04T08:00:00+00:00", done: false }, now)).toBe(true);
  });
});

describe("abonnementen (BACKLOG punt 34)", () => {
  it("in een abonnement zet je zelf niets", async () => {
    const { writable } = await import("./api");
    const c = (id: string, source_url: string | null = null) => ({ id, kind: "calendar" as const, name: id, color: null, items: 0, source_url });
    expect(writable([c("a"), c("b", "https://x.org/a.ics"), c("c")]).map((x) => x.id)).toEqual(["a", "c"]);
    // Een agenda die iemand met je deelde om te lezen ook niet (BACKLOG punt 14)
    expect(writable([{ ...c("d"), permission: "read" }, { ...c("e"), permission: "write" }]).map((x) => x.id)).toEqual(["e"]);
  });
});

describe("verjaardagen aan of uit (punt 51)", () => {
  it("staan standaard aan en de keuze blijft", async () => {
    const { showBirthdays, setShowBirthdays } = await import("./api");
    // Zonder opslag (privévenster): gewoon aan
    expect(showBirthdays()).toBe(true);
    const store = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
    });
    expect(showBirthdays()).toBe(true);
    setShowBirthdays(false);
    expect(showBirthdays()).toBe(false);
    setShowBirthdays(true);
    expect(showBirthdays()).toBe(true);
    vi.unstubAllGlobals();
  });
});
