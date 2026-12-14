import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { libraryCopiesText } from "./Storage";

// Bestanden per bibliotheek op /beheer/opslag (bugfixronde 1 van 8/12, punt 4): hoeveel kopieën
// en waarom (api/app/libstorage.py).
describe("opslag per bibliotheek", () => {
  beforeAll(async () => {
    resetI18nForTests("nl");
    await loadAreas(["admin"]);
  });

  it("zegt hoeveel kopieën en waarom", () => {
    expect(libraryCopiesText({ copies: 2, source: "library" })).toBe("2 kopieën (eigen keuze)");
    expect(libraryCopiesText({ copies: 3, source: "default" })).toBe("3 kopieën (standaard)");
    expect(libraryCopiesText({ copies: 1, source: "nas" })).toBe("1 kopie, op de NAS");
    expect(libraryCopiesText({ copies: 1, source: "single" })).toBe("1 kopie (één server)");
    expect(libraryCopiesText({ copies: null, source: "storage" })).toBe("zoals de opslag van het cluster");
  });
});
