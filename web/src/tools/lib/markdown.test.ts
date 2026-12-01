import { describe, expect, it } from "vitest";
import { markdownToHtml } from "./markdown";

describe("markdownToHtml", () => {
  it("koppen, alinea's en nadruk", () => {
    expect(markdownToHtml("# Titel\n\nEen **vette** en *schuine* tekst met `code <b>`.\nZelfde alinea.")).toBe(
      "<h1>Titel</h1>\n<p>Een <strong>vette</strong> en <em>schuine</em> tekst met <code>code &lt;b&gt;</code>.\nZelfde alinea.</p>",
    );
  });

  it("lijsten, ook genest en genummerd", () => {
    expect(markdownToHtml("- een\n- twee\n  - twee.a\n- drie")).toBe("<ul><li>een</li><li>twee<ul><li>twee.a</li></ul></li><li>drie</li></ul>");
    expect(markdownToHtml("1. a\n2. b")).toBe("<ol><li>a</li><li>b</li></ol>");
  });

  it("codeblok, citaat, lijn en tabel", () => {
    expect(markdownToHtml("```js\nlet x = 1 < 2;\n```")).toBe('<pre><code class="language-js">let x = 1 &lt; 2;</code></pre>');
    expect(markdownToHtml("> geciteerd\n> verder")).toBe("<blockquote><p>geciteerd\nverder</p></blockquote>");
    expect(markdownToHtml("---")).toBe("<hr>");
    expect(markdownToHtml("| a | b |\n|---|--:|\n| 1 | 2 |")).toBe(
      '<table><thead><tr><th>a</th><th style="text-align:right">b</th></tr></thead><tbody><tr><td>1</td><td style="text-align:right">2</td></tr></tbody></table>',
    );
  });

  it("links veilig, en geen HTML erdoor", () => {
    expect(markdownToHtml("[site](https://example.be?a=1&b=2) en [x](javascript:alert(1))")).toBe(
      '<p><a href="https://example.be?a=1&amp;b=2">site</a> en [x](javascript:alert(1))</p>',
    );
    expect(markdownToHtml('<script>alert("x")</script>')).toBe("<p>&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;</p>");
    expect(markdownToHtml("![logo](img/logo.png)")).toBe('<p><img src="img/logo.png" alt="logo"></p>');
    expect(markdownToHtml("zie https://example.be.")).toBe('<p>zie <a href="https://example.be">https://example.be</a>.</p>');
  });
});
