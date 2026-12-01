import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { badge, type Notice, noticeText } from "./api";

function n(kind: string, params: Record<string, unknown>): Notice {
  return { id: "1", at: "2026-11-30T18:00:00Z", kind, params, link: null, read: false };
}

beforeAll(async () => {
  resetI18nForTests("nl");
  await loadAreas(["notify"]);
});

describe("meldingen", () => {
  it("maakt de zin bij elke soort", () => {
    expect(noticeText(n("share", { by: "Ines", name: "Vakantie" }))).toBe("Ines deelde “Vakantie” met je");
    expect(noticeText(n("quota", { percent: 95 }))).toBe("Je opslag is voor 95% vol");
    expect(noticeText(n("request", { state: "declined", title: "Inception", reason: "Al gezien" }))).toBe(
      "Je verzoek “Inception” is afgewezen (Al gezien)",
    );
    expect(noticeText(n("request", { state: "available", title: "Inception" }))).toBe("“Inception” staat klaar om te kijken");
    expect(noticeText(n("insight", { name: "Geheugen bijna vol", node: "n1", value: "97%", state: "firing" }))).toBe(
      "Inzichten: Geheugen bijna vol op n1 (97%)",
    );
    expect(noticeText(n("insight", { name: "Wachtrij", node: "", value: "3", state: "resolved" }))).toBe(
      "Inzichten: Wachtrij is weer normaal (3)",
    );
    expect(noticeText(n("virus", { name: "a.exe", signature: "Eicar-Test-Signature", moved: true }))).toBe(
      "Virus gevonden in “a.exe”: Eicar-Test-Signature. Het bestand staat nu in de prullenbak.",
    );
    expect(noticeText(n("disk", { node: "jbogaertmedia", percent: 85 }))).toBe("De datadisk van jbogaertmedia is voor 85% vol");
    expect(noticeText(n("task", { task: "whisper", state: "done", title: "Inception.en.whisper.srt" }))).toBe(
      "Ondertitels klaar: “Inception.en.whisper.srt”",
    );
    expect(noticeText(n("task", { task: "upscale", state: "failed", title: "Inception.mkv", reason: "CUDA" }))).toBe(
      "Upscaling mislukt: “Inception.mkv” (CUDA)",
    );
    expect(noticeText(n("reminder", { title: "Tandarts", at: "2026-12-10T18:00:00Z", calendar: "Persoonlijk" }))).toMatch(
      /^Herinnering: Tandarts, .*2026.* \(Persoonlijk\)$/,
    );
    expect(noticeText(n("iets-nieuws", {}))).toBe("Melding");
  });

  it("het getal op het belletje", () => {
    expect(badge(0)).toBe("");
    expect(badge(3)).toBe("3");
    expect(badge(12)).toBe("9+");
  });
});
