import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { missingText, percent, sourceName, sourceText } from "./SubtitlesBlock";

beforeAll(async () => {
  resetI18nForTests("nl");
  await loadAreas(["admin"]);
});

describe("ondertitels in de doeltaal (Beheer → Media)", () => {
  it("de stand van een bron", () => {
    const base = { name: "opensubtitles", paused_until: null, error: null, found_today: 3, remaining: 17 };
    expect(sourceText(base)).toBe("vandaag 3 gevonden · nog 17 downloads vandaag");
    const paused = sourceText({ ...base, remaining: null, paused_until: "2030-01-01T00:00:00Z", error: "x" });
    expect(paused).toContain("gepauzeerd tot");
    expect(paused).not.toContain(" · x");
    expect(sourceText({ ...base, remaining: null, error: "Podnapisi antwoordt 500" })).toContain(
      "Podnapisi antwoordt 500",
    );
    expect(sourceName("gestdown")).toBe("Addic7ed (Gestdown)");
    expect(sourceName("iets")).toBe("iets");
  });

  it("de stand van een video zonder ondertitel", () => {
    const m = { node_id: "1", label: "Film", kind: "movie", search: null, tries: 0, whisper: null };
    expect(missingText(m)).toBe("nog niet gezocht");
    expect(missingText({ ...m, search: "none", tries: 2 })).toBe("gezocht, niets gevonden (2×)");
    expect(missingText({ ...m, search: "none", whisper: "queued" })).toBe("Whisper: wacht op het venster");
  });

  it("percentage zonder delen door nul", () => {
    expect(percent(1, 3)).toBe(33);
    expect(percent(0, 0)).toBe(0);
  });
});
