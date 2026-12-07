import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { errorLabel, fileName, intervalLabel, namedFields, safeUrl, shortUrl, show, statusLabel, urlLines } from "./api";

beforeAll(async () => {
  resetI18nForTests("nl");
  await loadAreas(["webscraper"]);
});

describe("webscraper", () => {
  it("toont de planning", () => {
    expect(intervalLabel(null)).toBe("Alleen met de hand");
    expect(intervalLabel(60)).toBe("Elk uur");
    expect(intervalLabel(1440)).toBe("Elke dag");
    expect(intervalLabel(90)).toBe("Elke 90 minuten");
  });

  it("maakt van een foutcode een zin", () => {
    expect(errorLabel("status_404")).toBe("De website antwoordt met fout 404");
    expect(errorLabel("webhook_status_500")).toBe("De webhook lukte niet (500)");
    expect(errorLabel("webhook_unreachable")).toBe("De webhook lukte niet");
    expect(errorLabel("empty")).toBe("De items-selector vond niets op de pagina");
    expect(errorLabel("iets")).toBe("Fout bij het ophalen");
    expect(statusLabel("partial")).toBe("Deels gelukt");
  });

  it("toont waarden en adressen", () => {
    expect(show(["a", "b"])).toBe("a, b");
    expect(show(undefined)).toBe("");
    expect(safeUrl("javascript:alert(1)")).toBeNull();
    expect(safeUrl("https://x.test/a")).toBe("https://x.test/a");
    expect(shortUrl("https://www.voorbeeld.test/")).toBe("www.voorbeeld.test");
    expect(shortUrl("https://x.test/" + "a".repeat(80)).length).toBe(48);
  });

  it("leest het formulier", () => {
    expect(urlLines(" https://a.test \n\nhttps://b.test/{page}\n")).toEqual(["https://a.test", "https://b.test/{page}"]);
    const fields = [
      { name: " prijs ", selector: ".p", attr: "text", regex: "", all: false, key: false },
      { name: "", selector: "", attr: "text", regex: "", all: false, key: false },
    ];
    expect(namedFields(fields).map((f) => f.name)).toEqual(["prijs"]);
    expect(fileName("Fietsen / koopjes!", "csv")).toBe("Fietsen-koopjes.csv");
    expect(fileName("***", "json")).toBe("webscraper.json");
  });
});
