import { describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { statsText } from "./NasBlock";

describe("NAS-sync op /beheer", () => {
  it("vat de tellers van de laatste ronde samen", async () => {
    resetI18nForTests("nl");
    await loadAreas(["admin"]);
    expect(statsText(null)).toBe("");
    expect(statsText({ bestanden: 10 })).toBe("");
    expect(statsText({ naar_nas: 3, naar_platform: 1, fouten: 0 })).toBe("3 naar de NAS, 1 naar het platform");
  });
});
