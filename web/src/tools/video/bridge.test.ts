import { describe, expect, it } from "vitest";
import { type Doc, parseMessage, SaveTarget, safeName } from "./bridge";

describe("video monteren: de berichten van de editor", () => {
  it("leest alleen wat de editor stuurt", () => {
    expect(parseMessage(null)).toBeNull();
    expect(parseMessage({ type: "iets" })).toBeNull();
    expect(parseMessage({ type: "filmcraft:ready", version: "1" })).toEqual({ type: "filmcraft:ready", version: "1", appVersion: undefined });
    expect(parseMessage({ type: "filmcraft:dirty", dirty: true })).toEqual({ type: "filmcraft:dirty", dirty: true });
    expect(parseMessage({ type: "filmcraft:save", name: "x.mp4", bytes: "nee" })).toBeNull();
    const bytes = new ArrayBuffer(3);
    expect(parseMessage({ type: "filmcraft:save", name: "../a/b.mp4", saveAs: 1, bytes })).toEqual({
      type: "filmcraft:save",
      name: "b.mp4",
      saveAs: false,
      bytes,
    });
  });

  it("maakt een veilige naam", () => {
    expect(safeName("map\\film.fcproj")).toBe("film.fcproj");
    expect(safeName("..")).toBe("video");
    expect(safeName(" a\u0001b.mp4 ")).toBe("ab.mp4");
  });
});

describe("video monteren: opslaan in Bestanden", () => {
  function deps() {
    const calls: string[] = [];
    let n = 0;
    return {
      calls,
      overwrite: async (doc: Doc) => {
        calls.push(`overwrite ${doc.id} ${doc.etag ?? "-"}`);
        return `e${++n}`;
      },
      create: async (folder: string, name: string): Promise<Doc> => {
        calls.push(`create ${folder} ${name}`);
        return { id: `id${++n}`, name, etag: "e0" };
      },
    };
  }

  it("een video openen: het project en de exports worden nieuwe bestanden in die map", async () => {
    const d = deps();
    const target = new SaveTarget("map1");
    await target.save({ name: "clip.fcproj", saveAs: true, bytes: new ArrayBuffer(1) }, d);
    expect(target.doc?.name).toBe("clip.fcproj");
    // Daarna is gewoon opslaan het project overschrijven
    await target.save({ name: "clip.fcproj", saveAs: false, bytes: new ArrayBuffer(1) }, d);
    // Een export wordt nooit het project
    await target.save({ name: "clip.mp4", saveAs: false, bytes: new ArrayBuffer(1) }, d);
    expect(d.calls).toEqual(["create map1 clip.fcproj", "overwrite id1 e0", "create map1 clip.mp4"]);
    expect(target.doc).toEqual({ id: "id1", name: "clip.fcproj", etag: "e2" });
  });

  it("een project openen en opslaan overschrijft het; opslaan als maakt een nieuw", async () => {
    const d = deps();
    const target = new SaveTarget("map1", { id: "p", name: "a.fcproj", etag: "x" });
    await target.save({ name: "a.fcproj", saveAs: false, bytes: new ArrayBuffer(1) }, d);
    await target.save({ name: "b.fcproj", saveAs: true, bytes: new ArrayBuffer(1) }, d);
    expect(d.calls).toEqual(["overwrite p x", "create map1 b.fcproj"]);
    expect(target.doc?.name).toBe("b.fcproj");
  });
});
