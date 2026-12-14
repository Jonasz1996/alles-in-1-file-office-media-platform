import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import type { Overview, Task } from "./api";
import {
  addDays,
  belongs,
  catColor,
  dayLabel,
  dueState,
  exportName,
  groupPlanned,
  laterToday,
  newTaskFor,
  nextMonday,
  parseRule,
  pathOf,
  plannedGroup,
  presetOf,
  reorder,
  repeatLabel,
  ruleText,
  sidebarGroups,
  smartViews,
  sortTasks,
  splitDone,
  viewKey,
  where,
} from "./model";

beforeAll(async () => {
  resetI18nForTests("nl");
  await loadAreas(["taken"]);
});

function task(over: Partial<Task>): Task {
  return {
    id: "t",
    list_id: "l1",
    etag: "e",
    title: "Taak",
    note: "",
    done: false,
    completed_at: null,
    important: false,
    due: null,
    due_time: null,
    reminder: null,
    repeat: null,
    categories: [],
    steps: [],
    files: [],
    assignee: null,
    myday: false,
    created_at: "2026-12-01T10:00:00Z",
    order: null,
    writable: true,
    ...over,
  };
}

function overview(over: Partial<Overview> = {}): Overview {
  return {
    today: "2026-12-07",
    me: { id: "me", name: "Jonas" },
    lists: [
      { id: "l1", name: "Taken", color: null, group: null, open: 2, total: 3, permission: "owner", owner_name: null, is_default: true, calendar: false },
      { id: "l2", name: "Werk", color: "#2563eb", group: "Thuis en werk", open: 1, total: 1, permission: "owner", owner_name: null, is_default: false, calendar: false },
      { id: "l3", name: "Boodschappen", color: null, group: null, open: 0, total: 0, permission: "read", owner_name: "Ines", is_default: false, calendar: false },
    ],
    default_list: "l1",
    counts: { myday: 1, important: 0, planned: 2, assigned: 0, all: 3, completed: 1 },
    prefs: {
      smart: { important: true, planned: true, assigned: true, all: false, completed: false },
      new_on_top: true,
      starred_on_top: false,
      myday_due_today: false,
      confirm_delete: true,
      hide_empty_smart: false,
      sort: {},
      hide_done: {},
    },
    groups: ["Thuis en werk"],
    ...over,
  };
}

describe("taken: adressen en weergaven", () => {
  it("leest en maakt adressen", () => {
    expect(where(undefined)).toEqual({ view: "myday", list: null });
    expect(where("belangrijk")).toEqual({ view: "important", list: null });
    expect(where("abc")).toEqual({ view: "list", list: "abc" });
    expect(pathOf({ view: "planned", list: null })).toBe("/taken/gepland");
    expect(pathOf({ view: "list", list: "abc" }, "t1")).toBe("/taken/abc/t1");
    expect(viewKey({ view: "list", list: "abc" })).toBe("abc");
    expect(viewKey({ view: "myday", list: null })).toBe("myday");
  });

  it("toont de slimme lijsten zoals ingesteld", () => {
    const o = overview();
    expect(smartViews(o, "myday")).toEqual(["myday", "important", "planned", "assigned"]);
    // De lijst waar je nu bent, blijft staan
    expect(smartViews(o, "completed")).toContain("completed");
    const empty = overview({ prefs: { ...o.prefs, hide_empty_smart: true } });
    expect(smartViews(empty, "myday")).toEqual(["myday", "planned"]);
  });

  it("zet lijsten per groep", () => {
    const groups = sidebarGroups(overview());
    expect(groups.map((g) => g.group)).toEqual([null, "Thuis en werk"]);
    expect(groups[0].lists.map((l) => l.id)).toEqual(["l3"]);
    expect(groups[1].lists.map((l) => l.id)).toEqual(["l2"]);
  });

  it("weet wat een nieuwe taak meekrijgt en waar ze hoort", () => {
    expect(newTaskFor({ view: "myday", list: null }, "2026-12-07")).toEqual({ myday: true });
    expect(newTaskFor({ view: "planned", list: null }, "2026-12-07")).toEqual({ due: "2026-12-07" });
    expect(newTaskFor({ view: "completed", list: null }, "2026-12-07")).toBeNull();
    expect(newTaskFor({ view: "list", list: "l2" }, "2026-12-07")).toEqual({ list_id: "l2" });
    const late = task({ due: "2026-12-06" });
    expect(belongs(late, { view: "myday", list: null }, "2026-12-07", "me", false)).toBe(false);
    expect(belongs(late, { view: "myday", list: null }, "2026-12-07", "me", true)).toBe(true);
    expect(belongs(task({ assignee: { id: "me", name: "J" } }), { view: "assigned", list: null }, "2026-12-07", "me", false)).toBe(true);
  });
});

describe("taken: sorteren en groeperen", () => {
  const a = task({ id: "a", title: "Brood", created_at: "2026-12-01T10:00:00Z" });
  const b = task({ id: "b", title: "appels", created_at: "2026-12-03T10:00:00Z", important: true, due: "2026-12-09" });
  const c = task({ id: "c", title: "Citroen", created_at: "2026-12-02T10:00:00Z", due: "2026-12-08" });

  it("sorteert zoals To Do", () => {
    const opts = { starredOnTop: false, newOnTop: true };
    expect(sortTasks([a, b, c], "custom", opts).map((x) => x.id)).toEqual(["b", "c", "a"]);
    expect(sortTasks([a, b, c], "custom", { ...opts, newOnTop: false }).map((x) => x.id)).toEqual(["a", "c", "b"]);
    expect(sortTasks([a, b, c], "title", opts).map((x) => x.id)).toEqual(["b", "a", "c"]);
    expect(sortTasks([a, b, c], "due", opts).map((x) => x.id)).toEqual(["c", "b", "a"]);
    expect(sortTasks([a, b, c], "important", opts)[0].id).toBe("b");
    // Met een eigen volgorde (X-APPLE-SORT-ORDER) gaat die voor
    const ordered = [{ ...a, order: 2000 }, { ...c, order: 1000 }, b];
    expect(sortTasks(ordered, "custom", opts).map((x) => x.id)).toEqual(["c", "a", "b"]);
    expect(sortTasks([a, c, b], "title", { ...opts, starredOnTop: true })[0].id).toBe("b");
  });

  it("zet voltooide apart, de laatste eerst", () => {
    const d1 = task({ id: "d1", done: true, completed_at: "2026-12-05T10:00:00Z" });
    const d2 = task({ id: "d2", done: true, completed_at: "2026-12-06T10:00:00Z" });
    const { open, done } = splitDone([a, d1, d2]);
    expect(open.map((x) => x.id)).toEqual(["a"]);
    expect(done.map((x) => x.id)).toEqual(["d2", "d1"]);
  });

  it("verplaatst bij slepen", () => {
    expect(reorder(["a", "b", "c"], "c", "a")).toEqual(["c", "a", "b"]);
    expect(reorder(["a", "b", "c"], "a", null)).toEqual(["b", "c", "a"]);
  });

  it("groepeert Gepland", () => {
    // maandag 7 december 2026
    expect(plannedGroup("2026-12-06", "2026-12-07")).toBe("earlier");
    expect(plannedGroup("2026-12-07", "2026-12-07")).toBe("today");
    expect(plannedGroup("2026-12-08", "2026-12-07")).toBe("tomorrow");
    expect(plannedGroup("2026-12-13", "2026-12-07")).toBe("week");
    expect(plannedGroup("2026-12-14", "2026-12-07")).toBe("later");
    const r = task({ id: "r", reminder: "2026-12-07T15:00:00Z" });
    const groups = groupPlanned([c, b, r], "2026-12-07");
    expect(groups.map((g) => [g.id, g.tasks.map((x) => x.id)])).toEqual([
      ["today", ["r"]],
      ["tomorrow", ["c"]],
      ["week", ["b"]],
    ]);
  });
});

describe("taken: datums", () => {
  it("rekent met dagen", () => {
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
    expect(nextMonday("2026-12-07")).toBe("2026-12-14");
    expect(nextMonday("2026-12-13")).toBe("2026-12-14");
    expect(dueState(task({ due: "2026-12-06" }), "2026-12-07")).toBe("overdue");
    expect(dueState(task({ due: "2026-12-07" }), "2026-12-07")).toBe("today");
    expect(dueState(task({ due: "2026-12-06", done: true }), "2026-12-07")).toBeNull();
  });

  it("noemt de dag", () => {
    expect(dayLabel("2026-12-07", "2026-12-07")).toBe("Vandaag");
    expect(dayLabel("2026-12-08", "2026-12-07")).toBe("Morgen");
    expect(dayLabel("2026-12-06", "2026-12-07")).toBe("Gisteren");
    expect(dayLabel("2026-12-10", "2026-12-07")).toMatch(/10 dec/);
    expect(dayLabel("2027-01-10", "2026-12-07")).toMatch(/2027/);
  });

  it("kiest later vandaag op het hele uur, niet meer 's avonds", () => {
    const d = laterToday(new Date(2026, 11, 7, 13, 20));
    expect(d?.getHours()).toBe(17);
    expect(d?.getMinutes()).toBe(0);
    expect(laterToday(new Date(2026, 11, 7, 20, 30))).toBeNull();
  });
});

describe("taken: herhalen", () => {
  it("leest en schrijft een RRULE", () => {
    const rule = parseRule("FREQ=WEEKLY;INTERVAL=2;BYDAY=TH,MO;COUNT=3");
    expect(rule).toMatchObject({ freq: "WEEKLY", interval: 2, days: ["TH", "MO"], count: 3 });
    expect(ruleText(rule!)).toBe("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TH;COUNT=3");
    // Wat we niet beheren, blijft staan (To Do: de eerste maandag van de maand)
    expect(ruleText(parseRule("FREQ=MONTHLY;BYDAY=1MO")!)).toBe("FREQ=MONTHLY;BYDAY=1MO");
    expect(parseRule("FREQ=HOURLY")).toBeNull();
    expect(presetOf("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR")).toBe("weekdays");
    expect(presetOf("FREQ=DAILY")).toBe("daily");
    expect(presetOf("FREQ=DAILY;INTERVAL=2")).toBeNull();
  });

  it("zegt de herhaling in woorden", () => {
    expect(repeatLabel("FREQ=DAILY")).toBe("Dagelijks");
    expect(repeatLabel("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR")).toBe("Werkdagen");
    expect(repeatLabel("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TH")).toBe("Om de 2 weken op ma, do");
    expect(repeatLabel("FREQ=MONTHLY;COUNT=3")).toBe("Maandelijks, nog 3 keer");
    expect(repeatLabel("FREQ=YEARLY;UNTIL=20301231T235959Z")).toMatch(/^Jaarlijks, tot 31 dec/);
    expect(repeatLabel("iets")).toBe("Herhaalt");
  });
});

describe("taken: kleine hulpjes", () => {
  it("geeft een vaste kleur en een bestandsnaam", () => {
    expect(catColor("Werk")).toBe(catColor("werk"));
    expect(catColor("Werk")).toBeGreaterThanOrEqual(1);
    expect(catColor("Werk")).toBeLessThanOrEqual(7);
    expect(exportName("Thuis / klusjes!", "csv")).toBe("Thuis-klusjes.csv");
    expect(exportName("***", "json")).toBe("taken.json");
  });
});
