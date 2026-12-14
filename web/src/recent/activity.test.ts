import { describe, expect, it, vi } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { actionText, whoText } from "./ActivityPage";
import { type ActivityItem, byDay } from "./api";

const item = (over: Partial<ActivityItem>): ActivityItem => ({
  id: "1",
  at: "2026-11-30T10:00:00Z",
  action: "created",
  name: "plan.txt",
  kind: "file",
  node_id: "n",
  place: "Werk",
  detail: null,
  actor_id: "a",
  actor_name: "Eva",
  mine: false,
  open: "w",
  ...over,
});

async function nl() {
  resetI18nForTests("nl");
  await loadAreas(["common", "recent"]);
}

describe("activiteit", () => {
  it("wie het deed", async () => {
    await nl();
    expect(whoText(item({ mine: true }))).toBe("Jij");
    expect(whoText(item({}))).toBe("Eva");
    expect(whoText(item({ actor_id: null, actor_name: null }))).toBe("Iemand via een link of het systeem");
  });

  it("wat er gebeurde", async () => {
    await nl();
    expect(actionText(item({ action: "renamed", detail: "oud.txt" }))).toBe("hernoemd (was oud.txt)");
    expect(actionText(item({ action: "moved", place: "Archief" }))).toBe("verplaatst naar Archief");
    expect(actionText(item({ action: "shared", detail: "Gezin" }))).toBe("gedeeld met Gezin");
  });

  it("per dag op het moment van de regel", () => {
    const now = new Date(2026, 10, 30, 18, 0);
    const at = (h: number, d = 30) => item({ at: new Date(2026, 10, d, h).toISOString() });
    const groups = byDay([at(9), at(8), at(20, 29)], now, (i) => i.at);
    expect(groups.map((g) => [g.offset, g.hits.length])).toEqual([
      [0, 2],
      [1, 1],
    ]);
  });
});

describe("activiteit: filters (punt 39)", () => {
  it("onthoudt de keuze en negeert iets vreemds", async () => {
    const store = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
    });
    const { savedFilter, saveFilter, NO_FILTER, ACTIVITY_KINDS } = await import("./api");
    expect(savedFilter()).toEqual(NO_FILTER);
    saveFilter({ who: "others", kind: "shared" });
    expect(savedFilter()).toEqual({ who: "others", kind: "shared" });
    localStorage.setItem("activiteit-filter", '{"who":"x","kind":"deleted"}');
    expect(savedFilter()).toEqual({ who: "all", kind: "deleted" });
    localStorage.setItem("activiteit-filter", "{kapot");
    expect(savedFilter()).toEqual(NO_FILTER);
    expect(Object.values(ACTIVITY_KINDS).flat().sort()).toEqual(
      ["created", "deleted", "linked", "moved", "renamed", "restored", "shared", "updated"],
    );
  });
});
