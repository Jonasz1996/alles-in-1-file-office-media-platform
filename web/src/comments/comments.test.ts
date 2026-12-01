import { describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { type Notice, noticeText } from "../notify/api";
import { MAX_TEXT, postable } from "./api";

describe("opmerkingen", () => {
  it("wat er te plaatsen valt", () => {
    expect(postable("  hallo \n")).toBe("hallo");
    expect(postable("   ")).toBeNull();
    expect(postable("x".repeat(MAX_TEXT))).toHaveLength(MAX_TEXT);
    expect(postable("x".repeat(MAX_TEXT + 1))).toBeNull();
  });

  it("de melding bij een nieuwe opmerking", async () => {
    resetI18nForTests("nl");
    await loadAreas(["common", "notify"]);
    const n: Notice = {
      id: "1",
      at: "2026-11-30T10:00:00Z",
      kind: "comment",
      params: { by: "Eva", name: "foto.jpg", text: "Mooi!" },
      link: "/map/x",
      read: false,
    };
    expect(noticeText(n)).toBe("Eva schreef bij “foto.jpg”: Mooi!");
  });
});
