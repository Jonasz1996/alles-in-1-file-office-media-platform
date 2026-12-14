import { describe, expect, it } from "vitest";
import { allowed, collapseSame, type Context, defaults, make, move, parseLinks, visible } from "./layout";

const user: Context = { plugins: new Set(["agenda"]), admin: false, guest: false, media: true };

describe("dashboard", () => {
  it("toont alleen wat mag", () => {
    expect(allowed("system", user)).toBe(false);
    expect(allowed("system", { ...user, admin: true })).toBe(true);
    expect(allowed("agenda", { ...user, plugins: new Set() })).toBe(false);
    expect(allowed("recent", { ...user, guest: true })).toBe(false);
    expect(allowed("continue", { ...user, media: false })).toBe(false);
    expect(allowed("bestaatniet", user)).toBe(false);
  });

  it("standaard en zichtbaar", () => {
    const d = defaults(user).map((w) => w.type);
    expect(d).toContain("clock");
    expect(d).not.toContain("system");
    expect(visible([make("note"), make("onbekend")], user).map((w) => w.type)).toEqual(["note"]);
  });

  it("verschuift binnen de grenzen", () => {
    const [a, b] = [make("clock"), make("note")];
    expect(move([a, b], b.id, -1).map((w) => w.id)).toEqual([b.id, a.id]);
    expect(move([a, b], a.id, -1).map((w) => w.id)).toEqual([a.id, b.id]);
  });

  it("leest snelkoppelingen veilig", () => {
    expect(parseLinks("NAS | http://nas.lan\n/media\njavascript:alert(1)\nZoek | https://x.y/z q")).toEqual([
      { label: "NAS", href: "http://nas.lan" },
      { label: "/media", href: "/media" },
    ]);
  });

  it("gelijke meldingen als één regel met hoe vaak (testronde 8-12)", () => {
    const list = [
      { id: "1", text: "Veel mislukte taken is weer normaal (19)" },
      { id: "2", text: "Reservekopie van de database gelukt" },
      { id: "3", text: "Veel mislukte taken is weer normaal (19)" },
    ];
    expect(collapseSame(list, (x) => x.text)).toEqual([
      { item: list[0], count: 2 },
      { item: list[1], count: 1 },
    ]);
  });
});
