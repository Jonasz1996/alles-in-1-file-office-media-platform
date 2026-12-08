// Wat een geplakte tekst in Muziek → YouTube is (youtubeLinks.ts): een afspeellijst, een kanaal
// of gewoon een zoekterm.

import { describe, expect, it } from "vitest";
import { linkKind } from "./youtubeLinks";

const UC = "UC" + "a".repeat(22);

describe("linkKind", () => {
  it("herkent een afspeellijst aan zijn link of zijn id", () => {
    expect(linkKind("https://www.youtube.com/playlist?list=PLabcdefghij12")).toBe("list");
    expect(linkKind("https://music.youtube.com/playlist?list=OLAK5uy_abcdefghijklmnop")).toBe("list");
    expect(linkKind("https://www.youtube.com/watch?v=abcdefghijk&list=PLabcdefghij12&index=3")).toBe("list");
    expect(linkKind("  PLabcdefghij12  ")).toBe("list");
  });

  it("een Mix naast een video is die video", () => {
    expect(linkKind("https://www.youtube.com/watch?v=abcdefghijk&list=RDabcdefghijk")).toBeNull();
    expect(linkKind("https://www.youtube.com/playlist?list=RDabcdefghijk")).toBe("list");
  });

  it("herkent een kanaal", () => {
    expect(linkKind(`https://www.youtube.com/channel/${UC}`)).toBe("channel");
    expect(linkKind(`https://www.youtube.com/channel/${UC}/playlists`)).toBe("channel");
    expect(linkKind(UC)).toBe("channel");
    expect(linkKind("https://www.youtube.com/@nightlovell")).toBe("channel");
    expect(linkKind("@nightlovell")).toBe("channel");
  });

  it("al de rest is gewoon zoeken", () => {
    expect(linkKind("night lovell")).toBeNull();
    expect(linkKind("night lovell @ live")).toBeNull();
    expect(linkKind("https://www.youtube.com/watch?v=abcdefghijk")).toBeNull();
    expect(linkKind("playlist")).toBeNull();
  });
});
