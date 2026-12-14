import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { repairText } from "./DamagedBlock";

beforeAll(async () => {
  resetI18nForTests("nl");
  await loadAreas(["admin"]);
});

describe("beschadigde bestanden (bugfixronde 1 van 8/12)", () => {
  it("de uitkomst van een herstel als zin", () => {
    expect(repairText({ result: "searching", reason: null })).toBe("nieuwe kopie wordt gezocht");
    expect(repairText({ result: "readable", reason: null })).toBe("toch weer leesbaar");
    expect(repairText({ result: "manual", reason: "no_tmdb" })).toBe("met de hand: geen TMDB-id: koppel de titel eerst");
    expect(repairText({ result: "manual", reason: "onbekend" })).toBe("met de hand");
    expect(repairText({ result: "iets nieuws", reason: null })).toBe("met de hand");
  });
});
