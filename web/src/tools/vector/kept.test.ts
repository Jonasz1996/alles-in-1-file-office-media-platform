import { describe, expect, it } from "vitest";
import type { Doc } from "../video/bridge";
import { fnv, type Kept, KeptWatcher } from "./kept";

function fake() {
  const files = new Map<string, Uint8Array>();
  const kept: Kept = {
    files: () => [...files].map(([path, b]) => ({ path, size: b.length })),
    readFile: (name) => files.get(name) as Uint8Array,
  };
  // Opnieuw opslaan zet het achteraan, zoals in de editor
  const keep = (name: string, text: string) => {
    files.delete(name);
    files.set(name, new TextEncoder().encode(text));
  };
  const calls: string[] = [];
  let n = 0;
  const deps = {
    overwrite: async (doc: Doc) => {
      calls.push(`overwrite ${doc.id}`);
      return `e${++n}`;
    },
    create: async (folder: string, name: string): Promise<Doc> => {
      calls.push(`create ${folder} ${name}`);
      return { id: `id${++n}`, name };
    },
  };
  return { kept, keep, calls, deps };
}

describe("tekenen: opslaan uit de editor naar Bestanden", () => {
  it("nieuw wordt een bestand, opnieuw opslaan overschrijft, ook met dezelfde grootte", async () => {
    const f = fake();
    const w = new KeptWatcher("map1", { id: "o", name: "logo.svg", etag: "x" });
    expect(await w.poll(f.kept, f.deps)).toEqual([]);
    f.keep("logo.svg", "aaa");
    f.keep("logo.png", "png");
    await w.poll(f.kept, f.deps);
    expect(f.calls).toEqual(["overwrite o", "create map1 logo.png"]);
    // Niets veranderd: niets
    await w.poll(f.kept, f.deps);
    expect(f.calls).toHaveLength(2);
    // logo.svg opnieuw, even groot maar anders
    f.keep("logo.svg", "bbb");
    await w.poll(f.kept, f.deps);
    expect(f.calls).toEqual(["overwrite o", "create map1 logo.png", "overwrite o"]);
  });

  it("de hash ziet een andere inhoud", () => {
    const e = new TextEncoder();
    expect(fnv(e.encode("aaa"))).not.toBe(fnv(e.encode("bbb")));
  });
});
