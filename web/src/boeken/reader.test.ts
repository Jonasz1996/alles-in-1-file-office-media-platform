import { describe, expect, it } from "vitest";
import type { Listen, Mine, MyBook } from "./api";
import { byStatus, listenQueue, parseView, pickEpub, readable, readerPath } from "./model";
import { parseSettings, placeKey, stepSize, themeCss } from "./reader";

const file = (id: string, format: string, kind: "ebook" | "audiobook" = "ebook") => ({ id, format, kind, name: `${id}.${format}`, size: 1 });

describe("de lezer (Boeken deel 2, 13-12)", () => {
  it("leest de bewaarde instellingen, met standaarden voor wat niet klopt", () => {
    expect(parseSettings(null, false)).toEqual({ size: 100, theme: "light", font: "serif" });
    expect(parseSettings(null, true).theme).toBe("dark");
    expect(parseSettings("{kapot", false).size).toBe(100);
    expect(parseSettings(JSON.stringify({ size: 150, theme: "sepia", font: "sans" }), false)).toEqual({ size: 150, theme: "sepia", font: "sans" });
    expect(parseSettings(JSON.stringify({ size: 1000, theme: "neon", font: "comic" }), true)).toEqual({ size: 100, theme: "dark", font: "serif" });
  });

  it("maakt de letters een stap groter of kleiner, binnen de grenzen", () => {
    expect(stepSize(100, 1)).toBe(110);
    expect(stepSize(100, -1)).toBe(90);
    expect(stepSize(200, 1)).toBe(200);
    expect(stepSize(70, -1)).toBe(70);
    expect(stepSize(123, 1)).toBe(110);
  });

  it("de eigen opmaak: grootte, kleuren en lettertype; donker kleurt de tekst van het boek mee", () => {
    const light = themeCss({ size: 120, theme: "light", font: "serif" });
    expect(light).toContain("font-size: 120% !important");
    expect(light).toContain("Georgia");
    expect(light).not.toContain("color: inherit !important");
    const dark = themeCss({ size: 100, theme: "dark", font: "sans" });
    expect(dark).toContain("color: inherit !important");
    expect(dark).toContain("system-ui");
    expect(dark).not.toMatch(/url\(|@import/);
  });

  it("bewaart een plek pas als die echt verandert", () => {
    expect(placeKey(2, 0.5)).toBe(placeKey(2, 0.5004));
    expect(placeKey(2, 0.5)).not.toBe(placeKey(2, 0.51));
    expect(placeKey(2, 0.5)).not.toBe(placeKey(3, 0.5));
  });

  it("kiest het EPUB: gevraagd, waar je was, of het eerste", () => {
    const files = [file("p", "pdf"), file("a", "epub"), file("b", "EPUB"), file("m", "mp3", "audiobook")];
    expect(pickEpub(files, "b", null)?.id).toBe("b");
    expect(pickEpub(files, "p", "b")?.id).toBe("b");
    expect(pickEpub(files, null, null)?.id).toBe("a");
    expect(pickEpub([file("p", "pdf")], null, null)).toBeNull();
    expect(readable(files)).toEqual({ epub: files[1], pdf: files[0] });
  });

  it("adressen van de lezer", () => {
    expect(readerPath("boek 1")).toBe("/boeken/lezen/boek%201");
    expect(readerPath("b", "n/1")).toBe("/boeken/lezen/b?bestand=n%2F1");
    expect(parseView("lezen")).toBe("lezen");
    expect(parseView("mijn")).toBe("mijn");
  });
});

describe("Mijn boeken en luisteren", () => {
  const mine = (status: Mine["status"], updated: string): Mine => ({
    status,
    stars: null,
    started_on: null,
    finished_on: null,
    percent: 0,
    note: null,
    place: null,
    updated_at: updated,
  });
  const book = (id: string, m: Mine): MyBook => ({
    book_id: id,
    library_id: "l",
    title: id,
    author: "",
    author_id: "a",
    year: null,
    series: null,
    series_pos: null,
    pages: null,
    cover: null,
    have: [],
    mine: m,
  });

  it("per status, het laatst bijgewerkt eerst", () => {
    const books = [book("a", mine("read", "2026-01-01")), book("b", mine("read", "2026-03-01")), book("c", mine("want", "2026-02-01"))];
    expect(byStatus(books, "read").map((b) => b.book_id)).toEqual(["b", "a"]);
    expect(byStatus(books, "stopped")).toEqual([]);
  });

  it("een luisterboek als rij voor de muziekspeler (gesproken woord)", () => {
    const l: Listen = {
      title: "Mythos",
      author: "Stephen Fry",
      cover: null,
      index: 1,
      position_ms: 5000,
      tracks: [
        { node_id: "1", name: "01 - Begin.mp3", size: 1, format: "mp3", position_ms: 0, duration_ms: 60000, watched: true },
        { node_id: "2", name: "02 - Slot.m4b", size: 1, format: "m4b", position_ms: 5000, duration_ms: 0, watched: false },
      ],
    };
    expect(listenQueue(l)).toEqual([
      { node_id: "1", title: "01 - Begin", artist: "Stephen Fry", album: "Mythos", album_id: null, duration_ms: 60000, cover: null, spoken: true },
      { node_id: "2", title: "02 - Slot", artist: "Stephen Fry", album: "Mythos", album_id: null, duration_ms: null, cover: null, spoken: true },
    ]);
  });
});
