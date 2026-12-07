import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import nl from "../i18n/areas/assistent.nl";
import { fromLocation, tidyText } from "./context";
import { blocks } from "./Markdown";
import { clockOf, loadPercent, secondsLeft } from "./progress";
import { forServer, forStorage } from "./store";
import { LineSplitter, parseEvent, visibleText } from "./stream";
import { buildRequest, clip, compact, KNOWN_TOOLS, safePath, ToolError } from "./tools";
import type { Msg, ToolSpec } from "./types";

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
  await loadAreas(["assistent"]);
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
