import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { subscriptionState } from "./SubscriptionsBlock";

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
