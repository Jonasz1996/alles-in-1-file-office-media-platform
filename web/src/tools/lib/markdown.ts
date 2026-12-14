// Een kleine Markdown-omzetter (CommonMark-achtig, met tabellen zoals GitHub): koppen, alinea's,
// nadruk, code, codeblokken, lijsten (ook genest), citaten, links, afbeeldingen, lijnen en
// tabellen. Alle tekst wordt ge-escaped en alleen bekende tags komen eruit; links en afbeeldingen
// alleen met http(s), mailto of een relatief adres. Zo is het resultaat veilig om te tonen.

export function escapeHtml(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function safeUrl(url: string): string | null {
  const u = url.trim();
  if (/^(https?:|mailto:)/i.test(u) || /^[./#?]/.test(u) || /^[\w-]+(\/|$|\.)/.test(u)) return escapeHtml(u);
  return null;
}

/** De inline-opmaak van één stuk tekst. */
export function inline(text: string): string {
  const codes: string[] = [];
  // Eerst code: daarin geldt niets
  let s = text.replace(/`([^`]+)`/g, (_, c: string) => {
    codes.push(`<code>${escapeHtml(c)}</code>`);
    return `\u0000${codes.length - 1}\u0000`;
  });
  s = escapeHtml(s);
  s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (m, alt: string, url: string) => {
    const u = safeUrl(url.replace(/&amp;/g, "&"));
    return u ? `<img src="${u}" alt="${alt}">` : m;
  });
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, label: string, url: string) => {
    const u = safeUrl(url.replace(/&amp;/g, "&"));
    return u ? `<a href="${u}">${label}</a>` : m;
  });
  s = s.replace(/(^|[\s(])(https?:\/\/[^\s<]+[^\s<.,;:!?)])/g, (_, pre: string, url: string) => `${pre}<a href="${url}">${url}</a>`);
  s = s.replace(/\*\*(.+?)\*\*|__(.+?)__/g, (_, a?: string, b?: string) => `<strong>${a ?? b}</strong>`);
  s = s.replace(/(^|[^*\w])\*(?!\s)(.+?)\*(?!\w)|(^|[^_\w])_(?!\s)(.+?)_(?!\w)/g, (_, p1?: string, a?: string, p2?: string, b?: string) =>
    a !== undefined ? `${p1}<em>${a}</em>` : `${p2}<em>${b}</em>`,
  );
  s = s.replace(/~~(.+?)~~/g, "<del>$1</del>");
  s = s.replace(/ {2,}\n|\\\n/g, "<br>\n");
  return s.replace(/\u0000(\d+)\u0000/g, (_, i: string) => codes[Number(i)]);
}

type Item = { indent: number; ordered: boolean; text: string[] };

function list(items: Item[], at: number): [string, number] {
  const base = items[at].indent;
  const ordered = items[at].ordered;
  const out: string[] = [];
  let i = at;
  while (i < items.length && items[i].indent >= base) {
    if (items[i].indent > base) {
      const [inner, next] = list(items, i);
      out[out.length - 1] = out[out.length - 1].replace(/<\/li>$/, `${inner}</li>`);
      i = next;
      continue;
    }
    out.push(`<li>${inline(items[i].text.join("\n"))}</li>`);
    i++;
  }
  const tag = ordered ? "ol" : "ul";
  return [`<${tag}>${out.join("")}</${tag}>`, i];
}

function cells(row: string): string[] {
  return row
    .trim()
    .replace(/^\||\|$/g, "")
    .split(/(?<!\\)\|/)
    .map((c) => c.trim().replace(/\\\|/g, "|"));
}

/** Markdown naar HTML. */
export function markdownToHtml(md: string): string {
  const lines = md.replace(/\r\n?/g, "\n").split("\n");
  const out: string[] = [];
  let i = 0;
  const para: string[] = [];
  const flush = () => {
    if (para.length) out.push(`<p>${inline(para.join("\n"))}</p>`);
    para.length = 0;
  };
  while (i < lines.length) {
    const line = lines[i];
    const fence = /^(`{3,}|~{3,})\s*([\w+-]*)/.exec(line);
    if (fence) {
      flush();
      const body: string[] = [];
      i++;
      while (i < lines.length && !lines[i].startsWith(fence[1])) body.push(lines[i++]);
      i++;
      const cls = fence[2] ? ` class="language-${escapeHtml(fence[2])}"` : "";
      out.push(`<pre><code${cls}>${escapeHtml(body.join("\n"))}</code></pre>`);
      continue;
    }
    if (!line.trim()) {
      flush();
      i++;
      continue;
    }
    const heading = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line);
    if (heading) {
      flush();
      const n = heading[1].length;
      out.push(`<h${n}>${inline(heading[2])}</h${n}>`);
      i++;
      continue;
    }
    if (/^ {0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) {
      flush();
      out.push("<hr>");
      i++;
      continue;
    }
    if (/^\s*>/.test(line)) {
      flush();
      const body: string[] = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) body.push(lines[i++].replace(/^\s*> ?/, ""));
      out.push(`<blockquote>${markdownToHtml(body.join("\n"))}</blockquote>`);
      continue;
    }
    if (/^\s*([-*+]|\d+[.)])\s+/.test(line)) {
      flush();
      const items: Item[] = [];
      while (i < lines.length && lines[i].trim()) {
        const m = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/.exec(lines[i]);
        if (m) items.push({ indent: m[1].length, ordered: /\d/.test(m[2]), text: [m[3]] });
        else if (items.length) items[items.length - 1].text.push(lines[i].trim());
        i++;
      }
      out.push(list(items, 0)[0]);
      continue;
    }
    if (line.includes("|") && i + 1 < lines.length && /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(lines[i + 1])) {
      flush();
      const head = cells(line);
      const align = cells(lines[i + 1]).map((c) => (c.startsWith(":") && c.endsWith(":") ? "center" : c.endsWith(":") ? "right" : c.startsWith(":") ? "left" : ""));
      const style = (k: number) => (align[k] ? ` style="text-align:${align[k]}"` : "");
      i += 2;
      const rows: string[] = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        rows.push(`<tr>${cells(lines[i]).map((c, k) => `<td${style(k)}>${inline(c)}</td>`).join("")}</tr>`);
        i++;
      }
      out.push(`<table><thead><tr>${head.map((c, k) => `<th${style(k)}>${inline(c)}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table>`);
      continue;
    }
    para.push(line.trim() === line ? line : line.replace(/^\s+/, ""));
    i++;
  }
  flush();
  return out.join("\n");
}
