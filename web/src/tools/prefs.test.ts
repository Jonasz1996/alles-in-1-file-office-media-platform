import { beforeEach, describe, expect, it } from "vitest";
import { _resetPrefs, pushRecent, readPrefs, toggleFavorite } from "./prefs";

// Geen DOM in vitest: een eenvoudige localStorage
const store = new Map<string, string>();
Object.assign(globalThis, {
  localStorage: {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    clear: () => store.clear(),
  },
});

describe("tools/prefs", () => {
  beforeEach(() => {
    localStorage.clear();
    _resetPrefs();
  });

  it("zet een favoriet aan en weer uit, en bewaart hem", () => {
    toggleFavorite("hash");
    toggleFavorite("qr");
    expect(readPrefs().favorites).toEqual(["hash", "qr"]);
    _resetPrefs();
    expect(readPrefs().favorites).toEqual(["hash", "qr"]);
    toggleFavorite("hash");
    expect(readPrefs().favorites).toEqual(["qr"]);
  });

  it("houdt de laatste zes tools bij, nieuwste eerst, zonder dubbels", () => {
    for (const id of ["a", "b", "c", "d", "e", "f", "g", "c"]) pushRecent(id);
    expect(readPrefs().recent).toEqual(["c", "g", "f", "e", "d", "b"]);
  });

  it("negeert rommel in localStorage", () => {
    localStorage.setItem("platform.tools.prefs", '{"favorites":[1,"ok",null],"recent":"x"}');
    expect(readPrefs()).toEqual({ favorites: ["ok"], recent: [] });
    localStorage.setItem("platform.tools.prefs", "{kapot");
    _resetPrefs();
    expect(readPrefs()).toEqual({ favorites: [], recent: [] });
  });
});
