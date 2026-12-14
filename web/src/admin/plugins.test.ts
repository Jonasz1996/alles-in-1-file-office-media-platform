import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas } from "../i18n";
import { type AdminPlugin, changedOptions, type PluginOption, stateText } from "./PluginsTab";

function plugin(p: Partial<AdminPlugin>): AdminPlugin {
  return {
    id: "x",
    category: "functie",
    name: "X",
    description: "",
    name_en: "X",
    description_en: "",
    builtin: true,
    installed: true,
    enabled: true,
    active: true,
    requires: [],
    state: "ok",
    error: null,
    version: null,
    available_version: null,
    size: null,
    installed_at: null,
    progress: null,
    permissions: [],
    failure: null,
    options: [],
    ...p,
  };
}

describe("de stand van een plugin in /beheer", () => {
  beforeAll(() => loadAreas(["admin"]));

  it("aan, uit, niet geïnstalleerd, bezig, wacht op een andere", () => {
    expect(stateText(plugin({}), [])).toBe("Aan");
    expect(stateText(plugin({ enabled: false, active: false }), [])).toBe("Uit");
    expect(stateText(plugin({ installed: false, enabled: false, active: false }), [])).toBe("Niet geïnstalleerd");
    expect(stateText(plugin({ state: "installing", installed: false }), [])).toBe("Bezig met installeren…");
    const basis = plugin({ id: "basis", name: "Basis", enabled: false, active: false });
    const extra = plugin({ id: "extra", requires: ["basis"], active: false });
    expect(stateText(extra, [basis, extra])).toBe("Aan, maar wacht op Basis");
  });
});

describe("changedOptions", () => {
  const opt = (o: Partial<PluginOption>): PluginOption => ({
    key: "url",
    label: "",
    label_en: "",
    kind: "url",
    help: "",
    help_en: "",
    value: "https://apibay.org",
    filled: true,
    ...o,
  });
  it("stuurt alleen wat anders is, nooit een leeg geheim, getallen als getal", () => {
    const options = [opt({}), opt({ key: "pw", kind: "secret", value: null }), opt({ key: "port", kind: "number", value: 22 })];
    expect(changedOptions(options, {})).toEqual({});
    expect(changedOptions(options, { url: "https://apibay.org", pw: "" })).toEqual({});
    expect(changedOptions(options, { url: "https://spiegel.example", pw: "x", port: "2222" })).toEqual({
      url: "https://spiegel.example",
      pw: "x",
      port: 2222,
    });
  });
});
