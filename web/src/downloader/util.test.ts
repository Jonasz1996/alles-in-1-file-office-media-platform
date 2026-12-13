import { describe, expect, it } from "vitest";
import { busy, errorKey, findLinks, newlyReady, type Package, pct } from "./util";

function pkg(target: "cloud" | "pc", states: string[]): Package {
  return {
    id: "p",
    name: "x",
    target,
    folder_id: null,
    folder_name: null,
    scan: false,
    extract: false,
    created_at: "",
    items: states.map((state, n) => ({
      id: `i${n}`,
      url: "https://x.test/a",
      kind: "http",
      mode: "video",
      name: "a",
      size: 100,
      done_bytes: 50,
      speed: 0,
      parts: 1,
      state: state as Package["items"][number]["state"],
      error: null,
      virus: null,
      attempts: 0,
      node_id: null,
      torrent_id: null,
      file: state === "done",
      created_at: "",
      done_at: null,
    })),
  };
}

describe("downloader", () => {
  it("vindt links in tekst, zonder dubbele", () => {
    const text = "zie https://a.test/x.zip, en (ftp://f.test/b) magnet:?xt=urn:btih:abc https://a.test/x.zip";
    expect(findLinks(text)).toEqual(["https://a.test/x.zip", "ftp://f.test/b", "magnet:?xt=urn:btih:abc"]);
    expect(findLinks("niets")).toEqual([]);
  });

  it("maakt van een reden een sleutel", () => {
    expect(errorKey("status_404")).toEqual({ key: "downloader.error.status", vars: { code: "404" }, detail: "" });
    expect(errorKey("network: ReadTimeout")).toEqual({ key: "downloader.error.network", detail: "ReadTimeout" });
    expect(errorKey("iets van qBittorrent")).toEqual({ text: "iets van qBittorrent" });
  });

  it("ziet wat bezig is en wat net klaar is voor de pc", () => {
    expect(busy([pkg("pc", ["done", "queued"])])).toBe(true);
    expect(busy([pkg("pc", ["done", "failed"])])).toBe(false);
    expect(newlyReady([pkg("pc", ["done", "active"])], new Set(["i0", "i1"]))).toEqual(["i0"]);
    expect(newlyReady([pkg("cloud", ["done"])], new Set(["i0"]))).toEqual([]);
    expect(pct(pkg("pc", ["active"]).items[0])).toBe(50);
  });
});
