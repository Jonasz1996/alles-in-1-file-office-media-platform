import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { appAt, APPS, CATEGORIES, currentApp, HUBS, sections, SUBGROUPS, visibleApps, type Who } from "./apps";
import { MAX_FAVORITES, noteRecent, recentApps, setFavoritesForTests, setLauncher, toggleFavorite } from "./favorites";

const ALL = new Set(APPS.flatMap((a) => a.plugins ?? []));
const ids = (who: Partial<Who>) =>
  visibleApps({ guest: false, admin: false, media: false, plugins: new Set(), ...who }).map((a) => a.id);

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  setFavoritesForTests(null);
  setLauncher(false);
});

describe("de apps van het menu (tabbladbalk, testronde 8/12)", () => {
  it("elke app staat in een categorie en onder een kop die bestaat (of zonder kop bovenaan)", () => {
    expect(new Set(APPS.map((a) => a.id)).size).toBe(APPS.length);
    for (const a of APPS) {
      expect(CATEGORIES).toContain(a.cat);
      if (a.sub) expect(SUBGROUPS[a.cat]).toContain(a.sub);
      if (a.insteadOf) expect(APPS.map((b) => b.id)).toContain(a.insteadOf);
    }
    // Jonas 8-12: geen Werkplaats meer; Studio, Tools en Browser zijn eigen tabbladen. 13-12: Jarvis ook
    expect(CATEGORIES).toEqual(["start", "bestanden", "communicatie", "media", "camera", "thuis", "studio", "tools", "browser", "jarvis"]);
  });

  it("een plugin die uit staat, staat nergens; zonder plugins de vaste apps", () => {
    expect(ids({})).toEqual(["vandaag", "bestanden", "fotos", "studio", "tools"]);
    expect(ids({ plugins: new Set(["budget"]) })).toContain("budget");
    expect(ids({ plugins: null })).not.toContain("budget");
  });

  it("de gast: alleen Gedeeld met mij en wat voor iedereen is", () => {
    expect(ids({ guest: true, media: true, plugins: ALL })).toEqual([
      "dashboard", "gedeeld", "films", "series", "live", "muziek", "boeken", "games", "tools",
    ]);
  });

  it("Browser en OPNsense alleen voor de beheerder; media alleen als media aan staat", () => {
    expect(ids({ plugins: ALL })).not.toContain("browser");
    expect(ids({ plugins: ALL, admin: true })).toEqual(expect.arrayContaining(["browser", "opnsense"]));
    expect(ids({ plugins: ALL })).not.toContain("films");
    expect(ids({ plugins: ALL, media: true })).toEqual(expect.arrayContaining(["films", "series", "muziek"]));
  });

  it("Sport zonder de plugin sport maar met workouts: meteen naar Workouts", () => {
    const app = (plugins: string[]) => visibleApps({ guest: false, admin: false, media: false, plugins: new Set(plugins) }).find((a) => a.id === "sport");
    expect(app(["sport", "workouts"])?.href).toBe("/sport");
    expect(app(["workouts"])?.href).toBe("/sport/workouts");
    expect(app(["voeding"])?.href).toBe("/sport/workouts"); // die stuurt door naar Voeding
    expect(app([])).toBeUndefined();
  });

  it("Thuis, Studio en Tools met koppen in vaste volgorde; een lege kop valt weg", () => {
    const apps = visibleApps({ guest: false, admin: true, media: true, plugins: ALL });
    expect(sections(apps, "thuis").map((s) => s.sub)).toEqual([null, "huishouden", "keuken", "geld"]);
    // Home Assistant (bugfixronde 8/12 punt 18) zonder kop bovenaan
    expect(sections(apps, "thuis")[0].apps.map((a) => a.id)).toEqual(["home-assistant"]);
    expect(sections(apps, "start")).toEqual([{ sub: null, apps: apps.filter((a) => a.cat === "start") }]);
    const few = visibleApps({ guest: false, admin: false, media: false, plugins: new Set(["budget"]) });
    expect(sections(few, "thuis").map((s) => s.sub)).toEqual(["geld"]);
    expect(sections(few, "communicatie")).toEqual([]);
  });

  it("Studio: alle editors bovenaan, dan de editors per soort; Tools: Netwerk & systemen en Web", () => {
    const apps = visibleApps({ guest: false, admin: true, media: true, plugins: ALL });
    const parts = (cat: "studio" | "tools" | "browser") => sections(apps, cat).map((s) => [s.sub, s.apps.map((a) => a.id)]);
    expect(parts("studio")).toEqual([
      [null, ["studio"]],
      ["document", ["doc-edit", "sheet-edit", "slides-edit", "pdf-edit", "layout-edit", "diagrammen"]],
      ["image", ["photo-edit", "raw-edit", "vector-edit", "ui-design"]],
      ["video", ["video-edit", "effects-edit", "audio-edit"]],
      ["3d", ["cad-edit", "material-edit", "texture-paint"]],
    ]);
    expect(parts("tools")).toEqual([
      [null, ["tools", "qr"]],
      ["netwerk", ["netwerk", "opnsense", "op-afstand", "printers", "toestel", "vaultx"]],
      ["web", ["websites", "webscraper"]],
    ]);
    expect(parts("browser")).toEqual([[null, ["browser"]]]);
    // Zonder editors: alleen Studio en Diagrammen
    const plain = visibleApps({ guest: false, admin: false, media: false, plugins: new Set(["diagrammen"]) });
    expect(sections(plain, "studio").map((s) => s.sub)).toEqual([null, "document"]);
    // Inzichten staat niet meer in het menu (Beheer → Inzichten)
    expect(apps.map((a) => a.id)).not.toContain("inzichten");
  });

  it("Gaming zit in Games (Media); zonder Games staat Gaming er zelf", () => {
    const shown = (who: Partial<Who>) => ids({ plugins: new Set(["games", "gaming"]), ...who });
    expect(shown({ media: true })).toContain("games");
    expect(shown({ media: true })).not.toContain("gaming");
    // Geen media voor jou, of de plugin games uit: Gaming als eigen onderdeel van Media
    expect(shown({})).toContain("gaming");
    expect(ids({ media: true, plugins: new Set(["gaming"]) })).toContain("gaming");
    const apps = visibleApps({ guest: false, admin: false, media: true, plugins: new Set(["games", "gaming"]) });
    expect(currentApp(apps, "games", "/gaming")?.id).toBe("games");
    expect(apps.find((a) => a.id === "games")?.cat).toBe("media");
  });

  it("welke app open is: de markering, en bij een gedeelde markering het langste adres", () => {
    const apps = visibleApps({ guest: false, admin: false, media: false, plugins: ALL });
    expect(currentApp(apps, "budget", "/budget")?.id).toBe("budget");
    expect(currentApp(apps, "files", "/map/x")?.id).toBe("bestanden");
    expect(currentApp(apps, "files", "/sync")?.id).toBe("sync");
    expect(currentApp(apps, "messages", "/pushmeldingen")?.id).toBe("meldingen");
    expect(currentApp(apps, "messages", "/mail/inbox")?.id).toBe("mail");
    expect(currentApp(apps, null, "/account")).toBeNull();
  });

  it("de app bij een pad (Recent gebruikt)", () => {
    const apps = visibleApps({ guest: false, admin: false, media: false, plugins: ALL });
    expect(appAt(apps, "/thuis/planten/3")?.id).toBe("planten");
    expect(appAt(apps, "/thuis")?.id).toBe("thuis");
    expect(appAt(apps, "/studio/diagram-edit")?.id).toBe("diagrammen");
    expect(appAt(apps, "/map/abc")?.id).toBe("bestanden");
    expect(appAt(apps, "/account")).toBeNull();
  });
});

describe("favorieten en Recent gebruikt", () => {
  it("pinnen bewaart meteen, hooguit zes; een favoriet die je niet meer ziet, telt niet mee", async () => {
    const request = vi.spyOn(api, "request").mockResolvedValue({});
    setFavoritesForTests(["a", "b", "c", "d", "e", "weg"]);
    const shown = new Set(["a", "b", "c", "d", "e", "f", "g"]);
    expect(await toggleFavorite("f", shown)).toBe(true);
    expect(request).toHaveBeenLastCalledWith("PUT", "/api/v1/menu", { favorites: ["a", "b", "c", "d", "e", "f"] });
    expect(await toggleFavorite("g", shown)).toBe(false);
    expect(request).toHaveBeenCalledTimes(1);
    expect(MAX_FAVORITES).toBe(6);
    expect(await toggleFavorite("a", shown)).toBe(true);
    expect(request).toHaveBeenLastCalledWith("PUT", "/api/v1/menu", { favorites: ["b", "c", "d", "e", "f"] });
  });

  it("lukt bewaren niet, dan terug zoals het was", async () => {
    vi.spyOn(api, "request").mockRejectedValue(new Error("offline"));
    setFavoritesForTests(["a"]);
    await expect(toggleFavorite("b", new Set(["a", "b"]))).rejects.toThrow("offline");
    vi.spyOn(api, "request").mockResolvedValue({});
    await toggleFavorite("c", new Set(["a", "b", "c"]));
    expect(api.request).toHaveBeenLastCalledWith("PUT", "/api/v1/menu", { favorites: ["a", "c"] });
  });

  it("Recent gebruikt: per gebruiker, de nieuwste eerst, hooguit acht", () => {
    const store = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
    });
    for (const id of ["a", "b", "c", "a"]) noteRecent("u1", id);
    expect(recentApps("u1")).toEqual(["a", "c", "b"]);
    expect(recentApps("u2")).toEqual([]);
    for (let i = 0; i < 10; i++) noteRecent("u1", `x${i}`);
    expect(recentApps("u1")).toHaveLength(8);
    store.set("platform.recentApps.u3", "{kapot");
    expect(recentApps("u3")).toEqual([]);
  });
});

describe("zoeken in de launcher", () => {
  it("op naam, categorie of kop, zonder accenten; elk woord moet passen", async () => {
    const { findApps } = await import("./Launcher");
    const apps = visibleApps({ guest: false, admin: true, media: true, plugins: ALL });
    const found = (q: string) => findApps(apps, q).map((a) => a.id);
    expect(found("bud")).toEqual(["budget"]);
    expect(found("keuken")).toEqual(["recepten", "boodschappen"]);
    expect(found("FOTO")).toEqual(["fotos", "photo-edit"]);
    expect(found("tools web")).toEqual(["websites", "webscraper"]);
    expect(found("studio foto")).toEqual(["photo-edit"]);
    expect(found("")).toHaveLength(apps.length);
    expect(found("bestaatniet")).toEqual([]);
  });
});

describe("typen voor de launcher er staat", () => {
  it("komt in het zoekveld, niet op de pagina; Escape sluit hem; na 3 s weer gewoon", async () => {
    vi.useFakeTimers();
    const handlers: ((e: KeyboardEvent) => void)[] = [];
    vi.stubGlobal("document", {
      addEventListener: (_t: string, h: (e: KeyboardEvent) => void) => handlers.push(h),
      removeEventListener: (_t: string, h: (e: KeyboardEvent) => void) => handlers.splice(handlers.indexOf(h), 1),
    });
    const { launcherShown, typedSoFar } = await import("./favorites");
    const press = (key: string, extra: { ctrlKey?: boolean } = {}) => {
      const prevent = vi.fn();
      const e = { key, ctrlKey: false, metaKey: false, altKey: false, preventDefault: prevent, stopPropagation: vi.fn(), ...extra };
      for (const h of [...handlers]) h(e as unknown as KeyboardEvent);
      return prevent.mock.calls.length > 0;
    };
    setLauncher(true);
    expect(press("b")).toBe(true);
    press("x");
    press("Backspace");
    press("u");
    expect(press("c", { ctrlKey: true })).toBe(false);
    expect(typedSoFar()).toBe("bu");
    expect(launcherShown()).toBe("bu");
    expect(handlers).toHaveLength(0);
    expect(press("d")).toBe(false);

    setLauncher(false);
    setLauncher(true);
    press("Escape");
    expect(handlers).toHaveLength(0);
    expect(launcherShown()).toBe("");

    setLauncher(false);
    setLauncher(true);
    vi.advanceTimersByTime(3000);
    expect(handlers).toHaveLength(0);
    vi.useRealTimers();
  });
});

describe("Jonas 8-12: Camera's, Films en Series, Tools als één link", () => {
  it("Camera's is een eigen categorie; Video werd Films en Series", () => {
    const apps = visibleApps({ guest: false, admin: true, media: true, plugins: ALL });
    expect(sections(apps, "camera")).toEqual([{ sub: null, apps: apps.filter((a) => a.id === "camera") }]);
    expect(sections(apps, "media")[0].apps.map((a) => a.id).slice(0, 2)).toEqual(["films", "series"]);
    expect(APPS.find((a) => a.id === "films")?.to).toBe("/media/films");
    expect(APPS.find((a) => a.id === "series")?.to).toBe("/media/series");
    expect(APPS.some((a) => a.id === "video")).toBe(false);
  });

  it("Tools is een hub: de app tools bestaat, de rest staat er als tabblad", () => {
    expect(HUBS).toEqual({ tools: "tools" });
    for (const [cat, id] of Object.entries(HUBS)) expect(APPS.find((a) => a.id === id)?.cat).toBe(cat);
  });

});
