import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas } from "../i18n";
import { attemptText, dateOfId } from "./VaultxPage";

beforeAll(async () => {
  await loadAreas(["vaultx"]);
});

describe("VaultX", () => {
  it("leest het tijdstip uit de id", () => {
    expect(dateOfId("20261208T051000Z")?.toISOString()).toBe("2026-12-08T05:10:00.000Z");
    expect(dateOfId("kapot")).toBeNull();
  });

  it("toont de laatste poging, ook een geweigerde met de reden (bugfixronde 8/12 punt 12)", () => {
    const at = "2026-12-08T05:10:00+00:00";
    const fout = attemptText({ at, ok: false, what: "snapshot 20261208T051000Z", error: "ongeldig token" });
    expect(fout).toContain("geweigerd (ongeldig token)");
    expect(fout).toContain("snapshot 20261208T051000Z");
    expect(attemptText({ at, ok: true, what: "snapshot x (12 bytes)", error: null })).toContain("gelukt");
  });
});
