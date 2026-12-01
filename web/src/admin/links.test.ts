import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { linkNotes } from "./LinksBlock";

beforeAll(async () => {
  resetI18nForTests("nl");
  await loadAreas(["admin"]);
});

describe("linkNotes", () => {
  it("noemt wachtwoord en verlopen", () => {
    expect(linkNotes({ has_password: false, expired: false })).toEqual([]);
    expect(linkNotes({ has_password: true, expired: true })).toEqual(["met wachtwoord", "verlopen"]);
  });
});
