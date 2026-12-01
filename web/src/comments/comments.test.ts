import { describe, expect, it } from "vitest";
import { loadAreas, resetI18nForTests } from "../i18n";
import { type Notice, noticeText } from "../notify/api";
import { insertMention, MAX_TEXT, mentionQuery, postable, splitMentions, suggestions } from "./api";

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

describe("@vermelden (punt 49)", () => {
  const people = [
    { id: "1", name: "Eva" },
    { id: "2", name: "Eva Peeters" },
    { id: "3", name: "Jonas" },
  ];

  it("ziet een @ die je typt", () => {
    expect(mentionQuery("Hoi @Ev", 7)).toBe("Ev");
    expect(mentionQuery("@", 1)).toBe("");
    expect(mentionQuery("Hoi @Eva Pe", 11)).toBe("Eva Pe");
    expect(mentionQuery("mail@bram", 9)).toBeNull();
    expect(mentionQuery("@Eva\nnieuw", 10)).toBeNull();
    expect(mentionQuery("geen", 4)).toBeNull();
  });

  it("stelt namen voor, zonder jezelf", () => {
    expect(suggestions(people, "ev", "3").map((p) => p.name)).toEqual(["Eva", "Eva Peeters"]);
    expect(suggestions(people, "pee", null).map((p) => p.name)).toEqual(["Eva Peeters"]);
    expect(suggestions(people, "", "3")).toHaveLength(2);
  });

  it("zet de naam op de plaats van wat je typte", () => {
    expect(insertMention("Hoi @Ev, kijk", 7, "Eva Peeters")).toEqual({ text: "Hoi @Eva Peeters, kijk", caret: 16 });
    expect(insertMention("@J", 2, "Jonas")).toEqual({ text: "@Jonas ", caret: 7 });
  });

  it("kleurt @Naam in de tekst, de langste naam eerst", () => {
    const names = people.map((p) => p.name);
    expect(splitMentions("Hoi @Eva Peeters en @jonas!", names)).toEqual([
      { text: "Hoi ", mention: false },
      { text: "@Eva Peeters", mention: true },
      { text: " en ", mention: false },
      { text: "@jonas", mention: true },
      { text: "!", mention: false },
    ]);
    expect(splitMentions("@Evan en mail@Eva", names)).toEqual([{ text: "@Evan en mail@Eva", mention: false }]);
    expect(splitMentions("niets", [])).toEqual([{ text: "niets", mention: false }]);
  });

  it("de melding als je genoemd bent", async () => {
    resetI18nForTests("nl");
    await loadAreas(["common", "notify"]);
    const n: Notice = { id: "2", at: "2026-11-30T10:00:00Z", kind: "mention", params: { by: "Jonas", name: "Gezin", text: "@Eva kijk" }, link: "/map/x", read: false };
    expect(noticeText(n)).toBe("Jonas noemde je bij “Gezin”: @Eva kijk");
  });
});
