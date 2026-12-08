import { describe, expect, it } from "vitest";
import { applyFilter, byMenu, type Filterable, matches, menuOf, NO_FILTER, pluginFromHash } from "./pluginFilter";

function plugin(id: string, name: string, extra: Partial<Filterable> = {}): Filterable {
  return {
    id,
    name,
    name_en: name,
    description: "",
    description_en: "",
    installed: true,
    enabled: true,
    active: true,
    ...extra,
  };
}

const list: Filterable[] = [
  plugin("websites", "Websites volgen", { menu: "werkplaats", description: "Werkt met changedetection.io" }),
  plugin("budget", "Budget", { menu: "thuis" }),
  plugin("camera", "Camera's", { menu: "media", enabled: false, active: false }),
  plugin("thuis-recepten", "Recepten", { menu: "thuis", installed: false, enabled: false, active: false }),
  plugin("taken", "Taken", { menu: "start", active: false }), // aan, wacht op agenda
  plugin("oud", "Zonder menu"),
];
const name = (p: Filterable) => p.name;

describe("Beheer → Plugins: zoeken, filteren en sorteren (testronde 8/12)", () => {
  it("zoekt in naam, beschrijving en id, zonder accenten", () => {
    expect(matches(list[0], "changedetection")).toBe(true);
    expect(matches(list[0], "WEBSITES volg")).toBe(true);
    expect(matches(list[3], "thuis recept")).toBe(true);
    expect(matches(plugin("x", "Geïnstalleerd"), "geinstalleerd")).toBe(true);
    expect(matches(list[1], "camera")).toBe(false);
  });

  it("filtert op stand en categorie", () => {
    const on = applyFilter(list, { ...NO_FILTER, state: "on" }, name).map((p) => p.id);
    expect(on).toEqual(["taken", "budget", "websites", "oud"]);
    const off = applyFilter(list, { ...NO_FILTER, state: "off" }, name).map((p) => p.id);
    expect(off).toEqual(["camera", "thuis-recepten"]);
    expect(applyFilter(list, { ...NO_FILTER, menu: "thuis" }, name).map((p) => p.id)).toEqual(["budget", "thuis-recepten"]);
  });

  it("sorteert per categorie, op naam of aan eerst", () => {
    expect(applyFilter(list, NO_FILTER, name).map((p) => p.id)).toEqual([
      "taken",
      "camera",
      "budget",
      "thuis-recepten",
      "websites",
      "oud",
    ]);
    expect(applyFilter(list, { ...NO_FILTER, sort: "name" }, name)[0].id).toBe("budget");
    expect(applyFilter(list, { ...NO_FILTER, sort: "state" }, name).map((p) => p.id)).toEqual([
      "budget",
      "websites",
      "oud",
      "taken",
      "camera",
      "thuis-recepten",
    ]);
  });

  it("groepeert per categorie in de volgorde van het menu; zonder menu bij Systeem", () => {
    expect(menuOf(list[5])).toBe("systeem");
    expect(byMenu(applyFilter(list, NO_FILTER, name)).map(([m, l]) => [m, l.length])).toEqual([
      ["start", 1],
      ["media", 1],
      ["thuis", 2],
      ["werkplaats", 1],
      ["systeem", 1],
    ]);
  });

  it("leest de plugin uit het adres van Ga naar → Plugin", () => {
    expect(pluginFromHash("#plugin-websites")).toBe("websites");
    expect(pluginFromHash("#plugin-thuis-recepten")).toBe("thuis-recepten");
    expect(pluginFromHash("#iets")).toBeNull();
    expect(pluginFromHash("")).toBeNull();
  });
});
