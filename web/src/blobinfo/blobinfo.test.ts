import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas } from "../i18n";
import { copiesText, hue } from "./BlobInfoDialog";
import { arrange, byName, dropAt, move, OUTSIDE, toggle } from "./layout";
import { factsOf, kindText, librariesCopiesText, type OwnLibraries, sectionOrder, totalText } from "./LibrarySections";

describe("blobinfo", () => {
  beforeAll(async () => {
    await loadAreas(["blobinfo"]);
  });

  it("geeft dezelfde inhoud altijd dezelfde kleur", () => {
    expect(hue("00ff00aa")).toBe(hue("00ff00bb"));
    expect(hue("ffffff00")).toBe(0xffffff % 360);
  });

  it("toont kopieën, verhuizing, NAS en onbekend", () => {
    expect(copiesText({ place: "blobs-r2", copies: 2, target: 2, nas: false })).toBe("2×");
    expect(copiesText({ place: "blobs", copies: 2, target: 3, nas: false })).toBe("2× → 3×");
    expect(copiesText({ place: "blobs", copies: 1, target: null, nas: true })).toBe("1× (op de NAS)");
    expect(copiesText({ place: "blobs", copies: null, target: null, nas: false })).toBe("onbekend");
    expect(copiesText({ place: "", copies: 0, target: null, nas: false })).toBe("niet gevonden");
  });

  it("zegt per bibliotheek hoeveel kopieën en waarom", () => {
    expect(librariesCopiesText({ copies: 2, source: "library" })).toBe("2 kopieën (eigen keuze)");
    expect(librariesCopiesText({ copies: 3, source: "default" })).toBe("3 kopieën (standaard)");
    expect(librariesCopiesText({ copies: 1, source: "nas" })).toBe("1 kopie, op de NAS");
    expect(librariesCopiesText({ copies: 1, source: "single" })).toBe("1 kopie (één server)");
    expect(librariesCopiesText({ copies: null, source: "storage" })).toBe("zoals de opslag van het cluster");
    expect(kindText("shows")).toBe("Series");
    expect(kindText("iets")).toBe("iets");
  });

  it("zet de blokken in jouw volgorde, nieuwe achteraan", () => {
    expect(arrange(["outside", "a", "b", "c"], ["c", "weg", "outside", "c"])).toEqual(["c", "outside", "a", "b"]);
    expect(arrange(["outside", "a"], [])).toEqual(["outside", "a"]);
  });

  it("schuift een blok omhoog, omlaag en naar waar je het loslaat", () => {
    const order = ["outside", "a", "b", "c"];
    expect(move(order, "b", -1)).toEqual(["outside", "b", "a", "c"]);
    expect(move(order, "c", 1)).toEqual(order);
    expect(move(order, "outside", -1)).toEqual(order);
    expect(dropAt(order, "c", "outside", false)).toEqual(["c", "outside", "a", "b"]);
    expect(dropAt(order, "outside", "b", true)).toEqual(["a", "b", "outside", "c"]);
    expect(dropAt(order, "a", "a", true)).toEqual(order);
    expect(dropAt(order, "x", "a", true)).toEqual(order);
    expect(toggle(["a"], "a")).toEqual([]);
    expect(toggle(["a"], "b")).toEqual(["a", "b"]);
    expect(byName([{ name: "seizoen 10" }, { name: "Seizoen 2" }, { name: "anders" }]).map((f) => f.name)).toEqual([
      "anders",
      "Seizoen 2",
      "seizoen 10",
    ]);
  });

  it("maakt van het antwoord de cijfers per sectie en een totaalregel", () => {
    const data: OwnLibraries = {
      libraries: [
        {
          id: "lib",
          name: "series",
          kind: "shows",
          root_id: "r1",
          files: 1035,
          logical: 258_700_000_000,
          unique: 258_700_000_000,
          copies: 2,
          source: "library",
          nas: false,
          stored: 517_400_000_000,
          counted_at: "",
        },
      ],
      outside_files: 58_442,
      outside_bytes: 285_200_000_000,
      split: true,
      default_copies: 3,
      counted_at: "",
      total_files: 59_477,
      total_bytes: 543_900_000_000,
      free_bytes: 1_200_000_000_000,
      outside: { unique: 280_000_000_000, copies: 3, source: "default", stored: 840_000_000_000, root_id: "root" },
    };
    const facts = factsOf(data);
    expect(facts.get(OUTSIDE)).toEqual({ logical: 285_200_000_000, files: 58_442, copies: 3, source: "default" });
    expect(librariesCopiesText(facts.get(OUTSIDE)!)).toBe("3 kopieën (standaard)");
    expect(librariesCopiesText(facts.get("lib")!)).toBe("2 kopieën (eigen keuze)");
    expect(factsOf({ ...data, outside: null }).get(OUTSIDE)?.source).toBe("storage");
    const line = totalText(data);
    expect(line).toContain("59.477 bestanden");
    expect(line).toContain("vrij");
    expect(totalText({ ...data, free_bytes: null, total_files: null })).not.toContain("vrij");
  });

  it("zet Bestanden en de bibliotheken in jouw volgorde, nieuwe achteraan", () => {
    const sections = [
      { id: "a", name: "Games", kind: "games", root_id: "ra" },
      { id: "b", name: "boeken", kind: "books", root_id: "rb" },
    ];
    expect(sectionOrder({ sections, layout: { order: [], closed: [] } })).toEqual([OUTSIDE, "a", "b"]);
    expect(sectionOrder({ sections, layout: { order: ["b", OUTSIDE, "weg"], closed: [] } })).toEqual([
      "b",
      OUTSIDE,
      "a",
    ]);
  });
});
