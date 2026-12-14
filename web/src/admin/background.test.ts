import { describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { roundName } from "./BackgroundBlock";

describe("achtergrondwerk op /beheer (punt 55)", () => {
  it("bekende rondes in gewone taal, de rest zoals ze heten", async () => {
    resetI18nForTests("nl");
    await loadAreas(["admin"]);
    expect(roundName("agenda-herinneringen")).toBe("Herinneringen bij afspraken");
    expect(roundName("iets-nieuws")).toBe("iets-nieuws");
  });
});
