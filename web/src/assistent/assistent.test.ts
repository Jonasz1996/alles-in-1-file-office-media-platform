import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { loadAreas, resetI18nForTests } from "../i18n";
import nl from "../i18n/areas/assistent.nl";
import { navigate } from "../router";
import { describeData, pageData, record, resetCapture, toLines } from "./capture";
import { activeTabs, fromLocation, pageReport, selection, tidyText } from "./context";
import { blocks } from "./Markdown";
import { byName, norm, pageAt, pageList } from "./pages";
import { clockOf, loadPercent, secondsLeft } from "./progress";
import { Refs } from "./refs";
import { forServer, forStorage } from "./store";
import { LineSplitter, parseEvent, visibleText } from "./stream";
import {
  buildRequest,
  clip,
  compact,
  describe as preview,
  KNOWN_TOOLS,
  type RunEnv,
  run,
  safePath,
  shape,
  ToolError,
  whereTo,
} from "./tools";
import type { Msg, PageContext, ToolSpec } from "./types";

vi.mock("../router", async (orig) => ({ ...(await orig<typeof import("../router")>()), navigate: vi.fn() }));

const ID = "0b9f4a3e-6f0c-4c47-9a53-1c2d3e4f5a6b";

function spec(p: Partial<ToolSpec>): ToolSpec {
  return {
    name: "x",
    method: "GET",
    path: "",
    alt_path: "",
    query: [],
    body: [],
    raw_body: "",
    write: false,
    kind: "api",
    confirm: "",
    params: [],
    ...p,
  };
}

beforeAll(async () => {
  resetI18nForTests("nl");
  await loadAreas(["shell", "assistent"]);
});

describe("de stroom", () => {
  it("knipt in hele regels, ook over stukken heen", () => {
    const s = new LineSplitter();
    expect(s.push('{"type":"delta","text":"Hal')).toEqual([]);
    expect(s.push('lo"}\n{"type":"done"}\n{"ty')).toEqual(['{"type":"delta","text":"Hallo"}', '{"type":"done"}']);
    expect(s.push('pe":"queue","position":2}')).toEqual([]);
    expect(s.end()).toEqual(['{"type":"queue","position":2}']);
    expect(parseEvent("geen json")).toBeNull();
    expect(parseEvent('{"text":"zonder type"}')).toBeNull();
    expect(parseEvent('{"type":"done"}')).toEqual({ type: "done" });
  });

  it("verbergt het nadenken van het model", () => {
    expect(visibleText("<think>hmm")).toEqual({ text: "", thinking: true });
    expect(visibleText("<think>hmm</think>\n\nHallo")).toEqual({ text: "Hallo", thinking: false });
    expect(visibleText("Hallo")).toEqual({ text: "Hallo", thinking: false });
  });
});

describe("tools", () => {
  it("bouwt de aanvraag, met een uuid in elk pad", () => {
    const children = spec({ path: "/api/v1/files/{map_id}/children", alt_path: "/api/v1/files/root" });
    expect(buildRequest(children, {}).url).toBe("/api/v1/files/root");
    expect(buildRequest(children, { map_id: ID.toUpperCase() }).url).toBe(`/api/v1/files/${ID}/children`);
    // Geen uuid: nooit een ander adres ("../" zou naar een andere route gaan)
    expect(() => buildRequest(children, { map_id: "../admin" })).toThrow(ToolError);
    expect(() => buildRequest(spec({ path: "/api/v1/files/{id}" }), { id: "1 OR 1" })).toThrow(ToolError);
    const search = spec({ path: "/api/v1/search", query: ["q", "in"] });
    expect(buildRequest(search, { q: "zee & zon" }).url).toBe("/api/v1/search?q=zee+%26+zon");
    const move = spec({ method: "PATCH", path: "/api/v1/files/{id}", body: ["parent_id", "name"], write: true });
    expect(buildRequest(move, { id: ID, parent_id: ID, name: "" })).toEqual({
      method: "PATCH",
      url: `/api/v1/files/${ID}`,
      json: { parent_id: ID },
    });
    expect(() => buildRequest(move, { id: ID, parent_id: "map" })).toThrow(ToolError);
    const txt = spec({
      method: "PUT",
      path: "/api/v1/files/{map_id}/upload",
      query: ["name"],
      raw_body: "tekst",
      write: true,
    });
    expect(buildRequest(txt, { map_id: ID, name: "a.txt", tekst: "hoi" })).toEqual({
      method: "PUT",
      url: `/api/v1/files/${ID}/upload?name=a.txt`,
      text: "hoi",
    });
  });

  it("opent alleen een pagina van het platform", () => {
    expect(safePath("/map/x?bestand=y")).toBe("/map/x?bestand=y");
    expect(safePath("/fotos")).toBe("/fotos");
    for (const bad of [
      "https://evil.example",
      "//evil.example",
      "/\\evil",
      "javascript:alert(1)",
      "/api/v1/auth/logout",
      "/dav/x",
      3,
    ]) {
      expect(safePath(bad)).toBeNull();
    }
  });

  it("maakt antwoorden klein voor het model", () => {
    const big = {
      items: Array.from({ length: 50 }, (_, i) => ({ id: i, preview: { url: "x" }, name: "n".repeat(700) })),
    };
    const out = compact(big) as { items: unknown[] };
    expect(out.items).toHaveLength(41);
    expect(out.items[40]).toBe("… nog 10");
    expect(JSON.stringify(out.items[0])).not.toContain("preview");
    expect((out.items[0] as { name: string }).name.length).toBe(601);
    expect(clip("x".repeat(9000)).length).toBeLessThan(8100);
  });

  it("kent elke tool in het woordenboek", () => {
    expect([...KNOWN_TOOLS].sort()).toEqual(Object.keys(nl.tools).sort());
  });

  it("stuurt een parameter onder een andere naam, en een naam alleen als het veilig is", () => {
    const tasks = spec({ path: "/api/v1/taken/tasks", query: ["view", "list_id=list", "q"] });
    expect(buildRequest(tasks, { view: "list", list_id: ID }).url).toBe(`/api/v1/taken/tasks?view=list&list=${ID}`);
    expect(() => buildRequest(tasks, { list_id: "boodschappen" })).toThrow(ToolError);
    const ask = spec({ method: "POST", path: "/api/v1/arr/requests", body: ["kind", "tmdb=tmdb_id", "note"], write: true });
    // Een getal dat geen uuid is (TMDB), en de titel gaat niet mee (alleen voor de bevestiging)
    expect(buildRequest(ask, { kind: "movie", tmdb: 603, title: "The Matrix" }).json).toEqual({ kind: "movie", tmdb_id: 603 });
    const cam = spec({ path: "/api/v1/camera/cameras/{cam}/timeline", query: ["van=from", "tot=to"] });
    expect(buildRequest(cam, { cam: "voordeur", van: "2026-12-08T10:00:00+01:00" }).url).toBe(
      "/api/v1/camera/cameras/voordeur/timeline?from=2026-12-08T10%3A00%3A00%2B01%3A00",
    );
    for (const bad of ["../admin", "a/b", "", "voor deur"]) {
      expect(() => buildRequest(cam, { cam: bad })).toThrow(ToolError);
    }
  });

  it("houdt van een antwoord alleen wat de tool vraagt (pick)", () => {
    const weer = {
      location: { name: "Schendelbeke", lat: 50.8, province: "Oost-Vlaanderen" },
      current: { temp: 4, text: "Bewolkt", icon: "x" },
      hourly: Array.from({ length: 48 }, (_, i) => ({ time: `T${i}`, temp: i, icon: "y" })),
      daily: [],
      moon: "vol",
    };
    expect(shape(weer, ["location[name]", "hourly[time,temp]:2", "daily", "warnings"])).toEqual({
      location: { name: "Schendelbeke" },
      hourly: [
        { time: "T0", temp: 0 },
        { time: "T1", temp: 1 },
      ],
      daily: [],
    });
    // Een lege sleutel: het antwoord zelf (een lijst)
    const list = [
      { id: 1, title: "a", etag: "x" },
      { id: 2, title: "b", etag: "y" },
    ];
    expect(shape(list, ["[id,title]:1"])).toEqual([{ id: 1, title: "a" }]);
    expect(shape(list, undefined)).toBe(list);
    expect(shape("tekst", ["x"])).toBe("tekst");
  });

  it("de bevestiging toont namen: de titel van een taak, de lijst, afvinken", async () => {
    const spy = vi.spyOn(api, "request").mockImplementation(async (_m: string, url: string) => {
      if (url === `/api/v1/taken/tasks/${ID}`) return { id: ID, title: "Melk kopen" };
      if (url === "/api/v1/taken/overview") return { lists: [{ id: ID, name: "Boodschappen" }] };
      throw new Error(url);
    });
    const done = spec({ name: "taak_afvinken", path: "/api/v1/taken/tasks/{id}/done", lookup: "/api/v1/taken/tasks/{id}" });
    expect((await preview(done, { id: ID, done: true })).lines).toEqual(["Wat: Melk kopen", "Afvinken"]);
    const make = spec({ name: "taak_maken", path: "/api/v1/taken/tasks" });
    const p = await preview(make, { title: "Brood", list_id: ID, due: "2026-12-09", note: "volkoren" });
    expect(p.lines).toEqual(["Titel: Brood", "Lijst: Boodschappen", "Vervaldag: 2026-12-09"]);
    expect(p.text).toBe("volkoren");
    spy.mockRestore();
  });
});

describe("context", () => {
  it("leest de open map en het open bestand uit het adres", () => {
    expect(fromLocation(`/map/${ID}`, `?bestand=${ID.toUpperCase()}`)).toEqual({ map_id: ID, bestand_id: ID });
    expect(fromLocation(`/kijken/${ID}`, "")).toEqual({ bestand_id: ID });
    expect(fromLocation("/map/geen-id", "?bestand=x")).toEqual({});
  });

  it("maakt de tekst van de pagina compact", () => {
    expect(tidyText("  a  \n\n\n b\tc \nb c\n", 100)).toBe("a\nb c");
    expect(tidyText("x".repeat(50), 10)).toBe(`${"x".repeat(10)}…`);
  });
});

describe("opmaak", () => {
  it("herkent alinea's, lijstjes, koppen en code", () => {
    expect(blocks("Hallo\nwereld\n\n- a\n- b\n1. c\n## Kop\n```\ncode\n```")).toEqual([
      { kind: "p", text: "Hallo\nwereld" },
      { kind: "ul", items: ["a", "b"] },
      { kind: "ol", items: ["c"] },
      { kind: "h", text: "Kop" },
      { kind: "code", text: "code" },
    ]);
  });
});

describe("gesprek", () => {
  const msgs: Msg[] = [
    {
      id: "1",
      role: "user",
      content: "kijk",
      images: [
        { data: "data:image/jpeg;base64,AAAA", label: "a" },
        { file_id: ID, label: "b" },
      ],
    },
    {
      id: "2",
      role: "assistant",
      content: "",
      tool_calls: [
        { id: "c1", name: "zoeken", arguments: { q: "x" } },
        { id: "c2", name: "map_maken", arguments: {} },
      ],
    },
    { id: "3", role: "tool", content: "r".repeat(5000), tool_name: "zoeken", tool_call_id: "c1", state: "done" },
    { id: "4", role: "assistant", content: "" },
  ];

  it("stuurt alleen wat de server nodig heeft, en vult een afgebroken tool aan", () => {
    const wire = forServer(msgs);
    expect(wire[0]).toEqual({
      role: "user",
      content: "kijk",
      images: [{ data: "data:image/jpeg;base64,AAAA" }, { file_id: ID }],
    });
    expect(wire[1].tool_calls).toHaveLength(2);
    expect(wire.filter((m) => m.role === "tool")).toHaveLength(2);
    expect(wire.some((m) => m.content === "Afgebroken." && m.tool_name === "map_maken")).toBe(true);
    expect(wire).toHaveLength(4); // het lege antwoord valt weg
  });

  it("stuurt alleen de nieuwste schermafbeelding mee", () => {
    const shot = (n: string) => ({ data: `data:image/jpeg;base64,${n}`, label: "Schermafbeelding", scherm: true });
    const wire = forServer([
      { id: "a", role: "user", content: "een", images: [shot("A"), { file_id: ID }] },
      { id: "b", role: "assistant", content: "ok" },
      { id: "c", role: "user", content: "twee", images: [shot("B")] },
    ]);
    expect(wire[0].images).toEqual([{ file_id: ID }]);
    expect(wire[2].images).toEqual([{ data: "data:image/jpeg;base64,B" }]);
  });

  it("bewaart geen grote afbeeldingen en geen open bevestiging", () => {
    const kept = forStorage([...msgs, { id: "5", role: "tool", content: "", state: "pending" }]);
    expect(kept[0].images).toEqual([{ file_id: ID, label: "b" }]);
    expect(kept[2].content.length).toBeLessThan(4100);
    expect(kept[4].state).toBe("denied");
  });
});

describe("model laden: geschatte voortgang", () => {
  it("loopt gelijkmatig tot 90 % op de geschatte tijd", () => {
    expect(loadPercent(0, 20)).toBe(0);
    expect(loadPercent(10, 20)).toBe(45);
    expect(loadPercent(20, 20)).toBe(90);
  });

  it("daarna steeds trager, maar nooit vol voor het model er is", () => {
    const a = loadPercent(25, 20);
    const b = loadPercent(40, 20);
    const c = loadPercent(600, 20);
    expect(a).toBeGreaterThan(90);
    expect(b).toBeGreaterThan(a);
    expect(c).toBe(99);
  });

  it("geen schatting: geen voortgang (geen deling door nul)", () => {
    expect(loadPercent(5, 0)).toBe(0);
    expect(loadPercent(-1, 10)).toBe(0);
  });

  it("de seconden die nog over zijn", () => {
    expect(secondsLeft(3.2, 10)).toBe(7);
    expect(secondsLeft(10, 10)).toBeNull();
    expect(secondsLeft(12, 10)).toBeNull();
  });

  it("de klok rekent terug vanaf de seconden die de server meldt", () => {
    const clock = clockOf({ model: "qwen2.5vl:7b", elapsed: 4, expected: 27 }, 100_000);
    expect(clock).toEqual({ model: "qwen2.5vl:7b", since: 96_000, expected: 27 });
  });

  it("de stroom van het laden", () => {
    expect(parseEvent('{"type":"loading","model":"q","elapsed":1.5,"expected":20}')).toEqual({
      type: "loading",
      model: "q",
      elapsed: 1.5,
      expected: 20,
    });
    expect(parseEvent('{"type":"loaded","model":"q","seconds":8.1}')?.type).toBe("loaded");
  });
});

const ID2 = "1c2d3e4f-5a6b-4c47-9a53-0b9f4a3e6f0c";

describe("korte ids (refs)", () => {
  it("maakt van elk uuid een kort id en terug, ook na bewaren", () => {
    const refs = new Refs();
    expect(refs.short(`map ${ID} en /api/v1/files/${ID2.toUpperCase()}/children en weer ${ID}`)).toBe(
      "map n1 en /api/v1/files/n2/children en weer n1",
    );
    expect(refs.args({ id: "n1", parent_id: " n2 ", name: "n1", in: ID, pagina: "/map/n2?bestand=n1" })).toEqual({
      id: ID,
      parent_id: ID2,
      name: "n1", // een naam is geen id
      in: ID,
      pagina: `/map/${ID2}?bestand=${ID}`,
    });
    // Onbekend: blijft staan (de tool meldt het dan)
    expect(refs.args({ id: "n9" })).toEqual({ id: "n9" });
    const again = new Refs(refs.pairs());
    expect(again.id("n2")).toBe(ID2);
    expect(again.short(`nieuw ${"2".repeat(8)}-0000-4000-8000-000000000000`)).toContain("n3");
  });
});

describe("gegevens van de pagina (capture)", () => {
  it("toont Unix-seconden als tijdstip (camera's), andere getallen niet", () => {
    const at = Date.UTC(2026, 11, 8, 9, 30) / 1000;
    const out = toLines({ events: [{ id: 7, start: at, end: at + 60, score: 0.5 }], count: 1765186200 });
    const d = new Date(at * 1000);
    const pad = (x: number) => String(x).padStart(2, "0");
    expect(out).toContain(`start=2026-12-${pad(d.getDate())} ${pad(d.getHours())}:30`);
    expect(out).toContain("count=1765186200");
  });

  beforeEach(() => resetCapture());

  it("maakt korte regels van een antwoord, zonder ruis en geheimen", () => {
    const listing = {
      total: 2,
      items: [
        { id: ID, name: "Vakantie", kind: "dir", preview_url: "/x", etag: "e", owner: { name: "Jonas", id: 1 } },
        { id: ID2, name: "rapport.pdf", kind: "file", size: 2_202_009, token: "geheim", modified_at: "2026-12-03" },
      ],
    };
    const text = toLines(listing);
    expect(text).toBe(
      `total=2\nitems (2):\n- id=${ID} name=Vakantie kind=dir owner.id=1 owner.name=Jonas\n` +
        `- id=${ID2} name=rapport.pdf kind=file size=2.1 MB modified_at=2026-12-03`,
    );
    expect(text).not.toContain("geheim");
    // Geneste objecten met lijsten (zoals het weer) en losse lijsten
    expect(toLines({ daily: { time: ["2026-12-08", "2026-12-09"], max: [7, 9] }, unit: "C" })).toBe(
      "unit=C\ndaily.time: 2026-12-08, 2026-12-09\ndaily.max: 7, 9",
    );
    expect(toLines([1, 2])).toBe("lijst: 1, 2");
    expect(toLines(null)).toBe("");
    // Wat in elke rij hetzelfde is, staat er één keer
    const rows = ["a", "b", "c"].map((name) => ({ id: name, name, permission: "owner", owner: { name: "Jonas" } }));
    expect(toLines({ children: rows })).toBe(
      "children (3), allemaal permission=owner owner.name=Jonas:\n- id=a name=a\n- id=b name=b\n- id=c name=c",
    );
  });

  it("onthoudt per pagina, niet wat de schil overal vraagt", () => {
    record("/api/v1/plugins", { on: [] }, "/agenda");
    record("/api/v1/agenda/events?start=a", { events: [{ id: ID, summary: "Tandarts" }] }, "/agenda");
    record("/api/v1/files/root/children", { items: [{ id: ID2, name: "Foto's" }] }, "/");
    expect(pageData("/agenda").map((d) => d.path)).toEqual(["/api/v1/agenda/events?start=a"]);
    // Een adres dat op drie pagina's opduikt, is van de schil
    for (const page of ["/", "/agenda", "/taken"]) record("/api/v1/teller", { n: 1 }, page);
    expect(pageData("/").map((d) => d.path)).toEqual(["/api/v1/files/root/children"]);
    expect(describeData("/agenda", 1000)).toBe(
      `[/api/v1/agenda/events?start=a]\nevents (1):\n- id=${ID} summary=Tandarts`,
    );
    expect(describeData("/onbekend", 1000)).toBe("");
    // Een lijst gaat voor wat later kwam maar geen lijst is (de inhoud van de map voor een status)
    record("/api/v1/status", { ok: true }, "/");
    expect(describeData("/", 1000).startsWith("[/api/v1/files/root/children]")).toBe(true);
  });
});

describe("routekaart (pages)", () => {
  const who = { guest: false, admin: false, media: true, plugins: new Set(["agenda", "taken"]) };

  it("kent de onderdelen van deze gebruiker, met het juiste adres", () => {
    const pages = pageList(who, "user");
    const files = pages.find((p) => p.app === "bestanden");
    expect(files).toEqual({ name: "Bestanden", to: "/", app: "bestanden" });
    expect(pages.some((p) => p.to === "/agenda")).toBe(true);
    expect(pages.some((p) => p.to === "/zoeken")).toBe(true);
    // Geen plugin, geen beheer: niet in de lijst
    expect(pages.some((p) => p.to === "/budget" || p.to.startsWith("/beheer"))).toBe(false);
    expect(pageList({ ...who, admin: true }, "admin").some((p) => p.to === "/beheer/plugins")).toBe(true);
  });

  it("vindt een pagina bij haar naam", () => {
    const pages = pageList(who, "user");
    expect(norm("Foto's  & Video")).toBe("fotos video");
    expect(byName(pages, "bestanden")?.to).toBe("/");
    expect(byName(pages, "Foto's")?.to).toBe("/fotos");
    expect(byName(pages, "fotos")?.to).toBe("/fotos");
    expect(byName(pages, "instellingen")?.to).toBe("/account");
    expect(byName(pages, "prullenb")?.to).toBe("/prullenbak");
    expect(byName(pages, "iets dat niet bestaat")).toBeNull();
    expect(pageAt(pages, "/map/x")?.app).toBe("bestanden");
    expect(pageAt(pages, "/agenda")?.app).toBe("agenda");
  });

  it("ga_naar: een naam, een adres, en nooit een verzonnen adres", async () => {
    const pages = pageList(who, "user");
    expect(await whereTo("Agenda", pages, "user")).toEqual({ to: "/agenda", name: "Agenda" });
    expect(await whereTo("/zoeken?q=zee", pages, "user")).toEqual({ to: "/zoeken?q=zee", name: "Zoeken" });
    // /bestanden bestaat niet: dat is de naam van Bestanden ("/")
    expect(await whereTo("/bestanden", pages, "user")).toEqual({ to: "/", name: "Bestanden" });
    const bad = await whereTo("/geheim", pages, "user");
    expect("error" in bad && bad.error).toContain("Bestanden, ");
    expect("error" in (await whereTo("https://evil.example", pages, "user"))).toBe(true);
    const spy = vi.spyOn(api, "request").mockResolvedValue({ id: ID, kind: "file", name: "a.pdf", parent_id: ID2 });
    expect(await whereTo(ID, pages, "user")).toEqual({ to: `/map/${ID2}?bestand=${ID}`, name: "a.pdf" });
    spy.mockRestore();
  });
});

describe("de pagina voor het model", () => {
  // Nep-elementen: alleen wat selection() en activeTabs() gebruiken
  function el(p: { role?: string; text: string; id?: string; inPanel?: boolean }) {
    return {
      innerText: p.text,
      getAttribute: (a: string) => (a === "role" ? (p.role ?? null) : null),
      closest: (sel: string) =>
        sel === ".assistent" ? (p.inPanel ? {} : null) : sel === "[data-id]" && p.id ? { dataset: { id: p.id } } : null,
      querySelector: () => null,
    };
  }
  const root = (els: ReturnType<typeof el>[]) => ({ querySelectorAll: () => els }) as unknown as ParentNode;

  it("een tabblad is geen selectie; een rij geeft haar id mee", () => {
    const tab = el({ role: "tab", text: "Mijn bestanden" });
    const row = el({ role: "row", text: "foto.jpg\n2 MB", id: ID });
    const mine = el({ text: "in het paneel", inPanel: true });
    expect(selection(root([tab, row, mine]))).toEqual([{ naam: "foto.jpg", id: ID }]);
    expect(activeTabs(root([tab]))).toBe("Mijn bestanden");
  });

  it("huidige_pagina: alles, maar binnen de grens; de gegevens krijgen de meeste plaats", () => {
    const ctx: PageContext = {
      pad: "/map/n1",
      onderdeel: "Bestanden",
      tabblad: "Mijn bestanden",
      map_id: "n1",
      map_naam: "Vakantie",
      selectie: [{ naam: "a.jpg", id: "n2" }],
      gegevens: `items (1):\n- id=n2 name=a.jpg${"d".repeat(3000)}`,
      tekst: "t".repeat(3000),
    };
    const out = pageReport(ctx, 2000);
    expect(out.length).toBeLessThanOrEqual(2000);
    expect(out).toContain("Onderdeel: Bestanden (adres /map/n1), tabblad: Mijn bestanden");
    expect(out).toContain("Open map: Vakantie (n1)");
    expect(out).toContain("Geselecteerd (1): a.jpg (n2)");
    expect(out.split("d").length).toBeGreaterThan(out.split("t").length);
    expect(pageReport({ pad: "/x", uit: true }, 500)).toContain("Pagina meesturen staat uit");
  });

  it("run: huidige_pagina, onbekende ids en ga_naar", async () => {
    const refs = new Refs();
    const env: RunEnv = {
      page: async () => ({ pad: "/agenda", onderdeel: "Agenda" }),
      pages: pageList({ guest: false, admin: false, media: false, plugins: new Set(["agenda"]) }, "user"),
      role: "user",
      refs,
      max: 2000,
    };
    const no = async () => false;
    const page = await run(spec({ kind: "page", name: "huidige_pagina" }), {}, no, env);
    expect(page).toEqual({ content: "Onderdeel: Agenda (adres /agenda)", ok: true });
    const map = spec({ name: "map_inhoud", path: "/api/v1/files/{map_id}/children", alt_path: "/api/v1/files/root" });
    const unknown = await run(map, { map_id: "n7" }, no, env);
    expect(unknown.ok).toBe(false);
    expect(unknown.content).toContain("n7");
    const go = await run(spec({ kind: "navigate", name: "ga_naar" }), { pagina: "/bestanden" }, no, env);
    expect(go).toEqual({ content: "Pagina geopend: Bestanden (/)", ok: true });
    expect(navigate).toHaveBeenLastCalledWith("/");
    // Het antwoord van een tool: korte ids en korte regels
    const spy = vi.spyOn(api, "request").mockResolvedValue({ items: [{ id: ID, name: "Vakantie", url: "/x" }] });
    const list = await run(map, {}, no, env);
    expect(list).toEqual({ content: "items (1):\n- id=n1 name=Vakantie", ok: true });
    spy.mockRestore();
  });
});

describe("assistent meteen open (auto-launcher)", () => {
  it("alleen met ?assistent=1", async () => {
    const { openFromUrl } = await import("./Assistent");
    expect(openFromUrl("?assistent=1")).toBe(true);
    expect(openFromUrl("?x=2&assistent=1")).toBe(true);
    expect(openFromUrl("")).toBe(false);
    expect(openFromUrl("?assistent=0")).toBe(false);
  });
});
