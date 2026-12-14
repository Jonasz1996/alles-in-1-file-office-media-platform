import { describe, expect, it } from "vitest";
import nl from "../i18n/areas/uitleg.nl";
import { lines, ordered, TOPIC_IDS, topicFor } from "./topics";

describe("uitleg", () => {
  it("koppelt pagina's aan het juiste onderwerp", () => {
    expect(topicFor("/media/verzoeken")?.id).toBe("verzoeken");
    expect(topicFor("/media/torrents")?.id).toBe("torrents");
    expect(topicFor("/media/bibliotheek/1")?.id).toBe("media");
    expect(topicFor("/map/abc")?.id).toBe("bestanden");
    expect(topicFor("/")?.id).toBe("bestanden");
    expect(topicFor("/beheer/plugins")?.id).toBe("cluster");
    expect(topicFor("/over")).toBeNull();
  });

  it("heeft voor elk onderwerp een tekst en geen dubbele", () => {
    expect(ordered().map((tp) => tp.id)).toEqual([...TOPIC_IDS]);
    for (const id of TOPIC_IDS) {
      const tp = nl.topics[id];
      expect(tp.title).toBeTruthy();
      expect(lines(tp.how).length).toBeGreaterThan(0);
      expect(lines(tp.trouble).length).toBeGreaterThan(0);
    }
  });

  it("splitst regels zonder lege", () => {
    expect(lines("a\n\n b \n")).toEqual(["a", "b"]);
  });
});
