import { describe, expect, it } from "vitest";
import { docToFb2, docToMarkdown, docxXmlToBlocks, epubToDoc, fb2ToDoc, formatOf, htmlToBlocks, readDoc, writeDoc, type Doc } from "./ebook";
import { readZip, writeZip } from "./zip";

const enc = new TextEncoder();
const dec = new TextDecoder();

const DOC: Doc = {
  title: "Mijn boek",
  author: "Jonas Voorbeeld",
  blocks: [
    { kind: "h1", runs: [{ text: "Hoofdstuk 1" }] },
    { kind: "p", runs: [{ text: "Een " }, { text: "vette", b: true }, { text: " en " }, { text: "schuine", i: true }, { text: " zin." }] },
    { kind: "li", runs: [{ text: "een" }] },
    { kind: "li", runs: [{ text: "twee" }] },
    { kind: "h1", runs: [{ text: "Hoofdstuk 2" }] },
    { kind: "quote", runs: [{ text: "Een citaat & meer" }] },
  ],
};

const strip = (d: Doc) => d.blocks.map((b) => [b.kind, b.runs.map((r) => `${r.b ? "B:" : ""}${r.i ? "I:" : ""}${r.text}`).join("")]);

describe("zip", () => {
  it("schrijft en leest, ook ongecomprimeerd", async () => {
    const z = await writeZip([
      { name: "mimetype", data: enc.encode("application/epub+zip"), store: true },
      { name: "map/ä.txt", data: enc.encode("hallo ".repeat(100)) },
    ]);
    expect(dec.decode(z.subarray(30, 38))).toBe("mimetype");
    const files = await readZip(z);
    expect(dec.decode(files.get("map/ä.txt")!)).toBe("hallo ".repeat(100));
  });
});

describe("e-books en documenten", () => {
  it("HTML lezen: koppen, nadruk, lijsten, citaten, entiteiten", () => {
    const b = htmlToBlocks('<html><head><title>x</title><style>p{}</style></head><body><h2>Kop</h2><p>Een <b>vet</b> &amp; <a href="https://a.be">link</a></p><ol><li>a</li></ol><blockquote><p>wijs</p></blockquote><table><tr><td>1</td><td>2</td></tr></table></body></html>');
    expect(b.map((x) => [x.kind, x.runs.map((r) => r.text).join("")])).toEqual([
      ["h2", "Kop"],
      ["p", "Een vet & link"],
      ["oli", "a"],
      ["quote", "wijs"],
      ["p", "1 | 2"],
    ]);
    expect(b[1].runs.find((r) => r.href)?.href).toBe("https://a.be");
  });

  it("EPUB heen en terug", async () => {
    const bytes = await writeDoc(DOC, "epub");
    const back = await epubToDoc(bytes);
    expect(back.title).toBe("Mijn boek");
    expect(back.author).toBe("Jonas Voorbeeld");
    expect(strip(back)).toEqual(strip(DOC));
    const files = await readZip(bytes);
    expect([...files.keys()]).toContain("OEBPS/nav.xhtml");
  });

  it("Word heen en terug", async () => {
    const back = await readDoc("docx", await writeDoc(DOC, "docx"), "x.docx");
    expect(back.title).toBe("Mijn boek");
    expect(strip(back).map(([k, t]) => [k, t.replace(/^•\t/, "")])).toEqual(strip(DOC));
    expect(docxXmlToBlocks('<w:p><w:pPr><w:pStyle w:val="Kop2"/></w:pPr><w:r><w:rPr><w:b w:val="0"/></w:rPr><w:t>A</w:t></w:r></w:p>')).toEqual([{ kind: "h2", runs: [{ text: "A" }] }]);
  });

  it("FB2 heen en terug, Markdown en het formaat volgens de naam", async () => {
    const back = fb2ToDoc(docToFb2(DOC));
    expect(back.title).toBe("Mijn boek");
    expect(back.author).toBe("Jonas Voorbeeld");
    expect(back.blocks[0]).toEqual({ kind: "h1", runs: [{ text: "Hoofdstuk 1" }] });
    expect(docToMarkdown(DOC)).toBe("# Hoofdstuk 1\n\nEen **vette** en *schuine* zin.\n\n- een\n- twee\n\n# Hoofdstuk 2\n\n> Een citaat & meer\n");
    const md = await readDoc("md", enc.encode("# Titel\n\nTekst met **vet**."), "a.md");
    expect(md.title).toBe("Titel");
    expect(formatOf("Boek.EPUB")).toBe("epub");
    expect(formatOf("x.htm")).toBe("html");
    expect(formatOf("x.pdf")).toBeNull();
  });
});
