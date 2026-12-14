import { describe, expect, it } from "vitest";
import { writeZip } from "../tools/lib/zip";
import { attr, bookCss, cssImports, entities, navToc, ncxToc, openEpub, percentOf, resolvePath, rewriteCss, splitHref, stripHandlers } from "./epub";

const enc = new TextEncoder();

const OPF = `<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>Mort &amp; meer</dc:title><dc:creator id="a">Terry Pratchett</dc:creator><dc:language>en</dc:language>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item href="Text/ch%201.xhtml" id="c1" media-type="application/xhtml+xml"/>
    <item id="c2" href="Text/ch2.xhtml" media-type="application/xhtml+xml"/>
    <item id="css" href="Styles/book.css" media-type="text/css"/>
    <item id="img" href="Images/cover.jpg" media-type="image/jpeg"/>
    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
  </manifest>
  <spine toc="ncx"><itemref idref="c1"/><itemref idref="css"/><itemref idref="c2" linear="yes"/><itemref idref="weg"/></spine>
</package>`;

const NAV = `<html xmlns:epub="http://www.idpf.org/2007/ops"><body>
<nav epub:type="landmarks"><ol><li><a href="Text/ch2.xhtml">Niet dit</a></li></ol></nav>
<nav epub:type="toc" id="toc"><h1>Inhoud</h1><ol>
  <li><a href="Text/ch%201.xhtml">Hoofdstuk <span>1</span></a>
    <ol><li><a href="Text/ch%201.xhtml#deel">Deel 1.1</a></li></ol></li>
  <li><a href="Text/ch2.xhtml">Hoofdstuk 2 &#8211; slot</a></li>
</ol></nav></body></html>`;

const NCX = `<ncx><docTitle><text>Mort</text></docTitle><navMap>
<navPoint id="n1"><navLabel><text>Een</text></navLabel><content src="Text/ch%201.xhtml"/>
  <navPoint id="n2"><navLabel><text>Een.1</text></navLabel><content src="Text/ch%201.xhtml#x"/></navPoint>
</navPoint>
<navPoint id="n3"><navLabel><text>Twee</text></navLabel><content src="Text/ch2.xhtml"/></navPoint>
</navMap></ncx>`;

async function epub(nav = true): Promise<Uint8Array> {
  const files: Record<string, string> = {
    mimetype: "application/epub+zip",
    "META-INF/container.xml": `<container><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>`,
    "OEBPS/content.opf": nav ? OPF : OPF.replace(' properties="nav"', ""),
    "OEBPS/nav.xhtml": NAV,
    "OEBPS/toc.ncx": NCX,
    "OEBPS/Text/ch 1.xhtml": `<html><body><h1>Een</h1><p>${"tekst ".repeat(50)}</p></body></html>`,
    "OEBPS/Text/ch2.xhtml": `<html><body><h1>Twee</h1></body></html>`,
    "OEBPS/Styles/book.css": "p { color: black }",
    "OEBPS/Images/cover.jpg": "jpg",
  };
  return writeZip(Object.entries(files).map(([name, data]) => ({ name, data: enc.encode(data), store: name === "mimetype" })));
}

describe("EPUB lezen (Boeken, 13-12)", () => {
  it("opent het pakket: metadata, spine (alleen hoofdstukken) en de nav van EPUB 3", async () => {
    const book = await openEpub(await epub());
    expect([book.title, book.author, book.language]).toEqual(["Mort & meer", "Terry Pratchett", "en"]);
    expect(book.spine.map((c) => c.path)).toEqual(["OEBPS/Text/ch 1.xhtml", "OEBPS/Text/ch2.xhtml"]);
    expect(book.toc).toEqual([
      { label: "Hoofdstuk 1", chapter: 0, hash: "", depth: 0 },
      { label: "Deel 1.1", chapter: 0, hash: "deel", depth: 1 },
      { label: "Hoofdstuk 2 – slot", chapter: 1, hash: "", depth: 0 },
    ]);
  });

  it("valt terug op de NCX van EPUB 2", async () => {
    const book = await openEpub(await epub(false));
    expect(book.toc.map((x) => [x.label, x.chapter, x.hash, x.depth])).toEqual([
      ["Een", 0, "", 0],
      ["Een.1", 0, "x", 1],
      ["Twee", 1, "", 0],
    ]);
  });

  it("weigert iets dat geen EPUB is", async () => {
    const zip = await writeZip([{ name: "a.txt", data: enc.encode("x") }]);
    await expect(openEpub(zip)).rejects.toThrow(/EPUB/);
  });

  it("lost paden op binnen de zip, niet erbuiten", () => {
    expect(resolvePath("OEBPS/Text/", "../Images/a%20b.png#x")).toBe("OEBPS/Images/a b.png");
    expect(resolvePath("OEBPS/Text/", "/OEBPS/x.css")).toBe("OEBPS/x.css");
    expect(resolvePath("OEBPS/", "../../../etc/passwd")).toBeNull();
    for (const href of ["https://example.com/a.png", "javascript:alert(1)", "data:image/png;base64,AA", "//cdn/x", ""]) {
      expect(resolvePath("OEBPS/", href)).toBeNull();
    }
    expect(splitHref("ch.xhtml?x=1#deel")).toEqual({ path: "ch.xhtml", hash: "deel" });
    expect(attr(`<item href='a.xhtml' id="x"/>`, "href")).toBe("a.xhtml");
    expect(entities("&lt;b&gt; &#233; &#xE9; &onbekend;")).toBe("<b> é é &onbekend;");
  });

  it("herschrijft CSS: eigen plaatjes, geen @import, @font-face of adressen van buiten", () => {
    const css = `@import url("other.css");
@font-face { font-family: X; src: url(../Fonts/x.ttf); }
/* url(commentaar.png) */
.a { background: url('../Images/a.png') no-repeat; }
.b { background: url(https://tracker.example/x.gif); }
.c { background: url(data:image/png;base64,AAAA); }`;
    const out = rewriteCss(css, "OEBPS/Styles/", (p) => (p === "OEBPS/Images/a.png" ? "blob:a" : null));
    expect(out).not.toMatch(/@import|@font-face|tracker|commentaar/);
    expect(out).toContain('url("blob:a") no-repeat');
    expect(out).toContain("background: none;");
    expect(out).toContain("url(data:image/png;base64,AAAA)");
  });

  it("rekent het percentage op de grootte van de hoofdstukken", () => {
    const spine = [
      { path: "a", size: 100 },
      { path: "b", size: 300 },
    ];
    expect(percentOf(spine, 0, 0)).toBe(0);
    expect(percentOf(spine, 0, 1)).toBe(25);
    expect(percentOf(spine, 1, 0.5)).toBe(62.5);
    expect(percentOf(spine, 1, 1)).toBe(100);
    expect(percentOf(spine, 9, 2)).toBe(100);
    expect(percentOf([], 0, 0.5)).toBe(0);
  });

  it("leest een inhoudsopgave los", () => {
    expect(navToc("<nav epub:type='toc'><ol><li><a href='a.xhtml'>A</a></li></ol></nav>")).toEqual([{ href: "a.xhtml", label: "A", depth: 0 }]);
    expect(ncxToc(NCX).length).toBe(3);
  });

  it("haalt @import binnen: eerst wat geïmporteerd wordt, elk bestand één keer, niet eindeloos", () => {
    const files: Record<string, string> = {
      "OEBPS/Styles/main.css": `@import url("base.css");\n@import 'more/extra.css' screen;\n.main { color: red; }`,
      "OEBPS/Styles/base.css": `@import "main.css"; .base { background: url(../Images/a.png); }`,
      "OEBPS/Styles/more/extra.css": ".extra { margin: 0; }",
    };
    expect(cssImports(files["OEBPS/Styles/main.css"], "OEBPS/Styles/")).toEqual(["OEBPS/Styles/base.css", "OEBPS/Styles/more/extra.css"]);
    const out = bookCss(
      files["OEBPS/Styles/main.css"],
      "OEBPS/Styles/",
      (p) => files[p] ?? null,
      (p) => (p === "OEBPS/Images/a.png" ? "blob:a" : null),
      new Set(["OEBPS/Styles/main.css"]),
    );
    expect(out).not.toContain("@import");
    expect(out.indexOf(".base")).toBeLessThan(out.indexOf(".extra"));
    expect(out.indexOf(".extra")).toBeLessThan(out.indexOf(".main"));
    expect(out).toContain('url("blob:a")');
    expect(out.match(/\.main/g)?.length).toBe(1);
  });

  it("haalt event-attributen uit de tags, niet uit de tekst", () => {
    const html = `<p class="a" onclick="x()" ONMOUSEOVER='y()' onload=z>De sonate onder="ja" bleef</p><img src="a.png" onerror="w()"/>`;
    expect(stripHandlers(html)).toBe(`<p class="a">De sonate onder="ja" bleef</p><img src="a.png"/>`);
    expect(stripHandlers("<svg:a xlink:href='#x' onfocus=\"q()\">x</svg:a>")).toBe("<svg:a xlink:href='#x'>x</svg:a>");
  });
});
