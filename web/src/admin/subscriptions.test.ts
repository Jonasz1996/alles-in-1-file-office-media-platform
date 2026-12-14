import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { subscriptionSource, subscriptionState } from "./SubscriptionsBlock";

beforeAll(async () => {
  resetI18nForTests("nl");
  await loadAreas(["admin"]);
});

describe("subscriptionState (punt 40)", () => {
  it("noemt de fout, nog niet, of wanneer", () => {
    expect(subscriptionState({ refreshed_at: "2026-11-30T20:00:00Z", refresh_error: "Het adres gaf 404" })).toBe(
      "Fout: Het adres gaf 404",
    );
    expect(subscriptionState({ refreshed_at: null, refresh_error: null })).toBe("Nog niet");
    expect(subscriptionState({ refreshed_at: "2026-11-30T20:00:00Z", refresh_error: null })).toMatch(/2026/);
  });
});

describe("bugfixronde 1 van 8/12: afvalkalender en mislukte pogingen", () => {
  it("toont de bron in gewone taal en zegt het bij een mislukte poging", () => {
    expect(subscriptionSource({ url: "afval:recycleapp?zip=1&street=2&nr=3", plugin: "afval" })).toBe(
      "Afvalkalender (recycleapp.be)",
    );
    expect(subscriptionSource({ url: "iets:x", plugin: "iets" })).toBe("Bron van de plugin iets");
    expect(subscriptionSource({ url: "https://x.org/a.ics", plugin: null })).toBe("https://x.org/a.ics");
    expect(subscriptionState({ refreshed_at: null, refresh_error: "recycleapp.be gaf 400", stale: true })).toBe(
      "Fout: recycleapp.be gaf 400. Dit abonnement haalde nog nooit iets op (een mislukte poging).",
    );
  });
});
