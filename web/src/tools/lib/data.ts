// Dataformaten (IT-Tools en ConvertX/Dasel-achtig): YAML lezen, XML lezen en schrijven, en alles
// naar alles omzetten tussen JSON, YAML, TOML, XML en CSV. Zelf gebouwd, zonder bibliotheken.

import { csvToJson, jsonToCsv } from "./conv";
import { toYaml } from "./more";
import { parseToml, toToml } from "./toml";
import { say } from "./say";

// --- YAML (blokstijl, de gangbare deelverzameling) ------------------------------------------

interface Line {
  indent: number;
  text: string;
  no: number;
}

class YamlError extends Error {}

function stripComment(text: string): string {
  let quote = "";
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quote) {
      if (c === "\\" && quote === '"') i++;
      else if (c === quote) quote = "";
    } else if (c === '"' || c === "'") quote = c;
    else if (c === "#" && (i === 0 || /\s/.test(text[i - 1]))) return text.slice(0, i).trimEnd();
  }
  return text.trimEnd();
}

function unquote(s: string): string {
  if (s.startsWith('"')) return JSON.parse(s.replace(/\\x([0-9a-fA-F]{2})/g, "\\u00$1").replace(/\t/g, "\\t"));
  return s.slice(1, -1).replace(/''/g, "'");
}

/** Een scalair: null, ja/nee, getal, of tekst. */
function scalar(raw: string): unknown {
  const s = raw.trim();
  if (s === "" || s === "~" || s === "null" || s === "Null" || s === "NULL") return null;
  if (/^(true|True|TRUE)$/.test(s)) return true;
  if (/^(false|False|FALSE)$/.test(s)) return false;
  if (/^[-+]?(0|[1-9][0-9_]*)$/.test(s)) return Number(s.replace(/_/g, ""));
  if (/^0x[0-9a-fA-F]+$/.test(s)) return parseInt(s, 16);
  if (/^0o[0-7]+$/.test(s)) return parseInt(s.slice(2), 8);
  if (/^[-+]?(\d[\d_]*)?\.\d+([eE][-+]?\d+)?$|^[-+]?\d[\d_]*(\.\d*)?[eE][-+]?\d+$|^[-+]?\d[\d_]*\.$/.test(s)) return Number(s.replace(/_/g, ""));
  if (/^[-+]?\.(inf|Inf|INF)$/.test(s)) return s.startsWith("-") ? -Infinity : Infinity;
  if (/^\.(nan|NaN|NAN)$/.test(s)) return NaN;
  if ((s.startsWith('"') && s.endsWith('"') && s.length > 1) || (s.startsWith("'") && s.endsWith("'") && s.length > 1)) return unquote(s);
  if (s.startsWith("[") || s.startsWith("{")) return flow(s);
  return s;
}

/** Flowstijl: [a, b] en {a: 1, b: [2]}. */
function flow(text: string): unknown {
  let i = 0;
  const ws = () => {
    while (i < text.length && /\s/.test(text[i])) i++;
  };
  function item(stop: string): unknown {
    ws();
    const c = text[i];
    if (c === "[") {
      i++;
      const out: unknown[] = [];
      ws();
      if (text[i] === "]") {
        i++;
        return out;
      }
      for (;;) {
        out.push(item(",]"));
        ws();
        if (text[i] === ",") i++;
        else if (text[i] === "]") {
          i++;
          return out;
        } else throw new YamlError(say("flow: ] verwacht", "flow: ] expected"));
      }
    }
    if (c === "{") {
      i++;
      const out: Record<string, unknown> = {};
      ws();
      if (text[i] === "}") {
        i++;
        return out;
      }
      for (;;) {
        const key = String(item(":,}"));
        ws();
        let value: unknown = null;
        if (text[i] === ":") {
          i++;
          value = item(",}");
        }
        out[key] = value;
        ws();
        if (text[i] === ",") i++;
        else if (text[i] === "}") {
          i++;
          return out;
        } else throw new YamlError(say("flow: } verwacht", "flow: } expected"));
      }
    }
    if (c === '"' || c === "'") {
      let j = i + 1;
      while (j < text.length && text[j] !== c) j += text[j] === "\\" && c === '"' ? 2 : 1;
      const s = text.slice(i, j + 1);
      i = j + 1;
      return unquote(s);
    }
    let j = i;
    while (j < text.length && !stop.includes(text[j])) j++;
    const s = text.slice(i, j);
    i = j;
    return scalar(s);
  }
  const v = item("");
  ws();
  if (i < text.length) throw new YamlError(say("flow: tekst na het einde", "flow: text after the end"));
  return v;
}

/** Waar de dubbele punt van een sleutel staat (buiten aanhalingstekens), of -1. */
function keyColon(text: string): number {
  let quote = "";
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quote) {
      if (c === quote) quote = "";
      continue;
    }
    if ((c === '"' || c === "'") && i === 0) quote = c;
    else if (c === ":" && (i + 1 === text.length || text[i + 1] === " ")) return i;
    else if (c === "[" || c === "{") return -1;
  }
  return -1;
}

export function parseYaml(source: string): unknown {
  const raw = source.replace(/\r\n?/g, "\n").split("\n");
  const lines: Line[] = [];
  for (let n = 0; n < raw.length; n++) {
    const full = raw[n];
    if (/^(---|\.\.\.)\s*$/.test(full) && lines.length) break;
    if (/^(---|%)/.test(full)) continue;
    const indent = full.length - full.trimStart().length;
    if (full.slice(0, indent).includes("\t")) throw new YamlError(say(`regel ${n + 1}: tab als inspringing`, `line ${n + 1}: tab used for indentation`));
    const text = stripComment(full.trim());
    if (!text) continue;
    // Blokscalars (| en >) houden hun regels ruw: we bewaren die met een markering
    lines.push({ indent, text, no: n });
  }
  let pos = 0;

  function blockScalar(header: string, parentIndent: number): string {
    const fold = header.startsWith(">");
    const chomp = header.includes("-") ? "strip" : header.includes("+") ? "keep" : "clip";
    const start = lines[pos - 1].no + 1;
    const body: string[] = [];
    let n = start;
    let indent = -1;
    for (; n < raw.length; n++) {
      const r = raw[n];
      if (!r.trim()) {
        body.push("");
        continue;
      }
      const ind = r.length - r.trimStart().length;
      if (indent < 0) indent = ind;
      if (ind <= parentIndent || ind < indent) break;
      body.push(r.slice(indent));
    }
    while (pos < lines.length && lines[pos].no < n) pos++;
    let trailing = 0;
    while (body.length && body[body.length - 1] === "") {
      body.pop();
      trailing++;
    }
    let text = fold ? body.reduce((acc, l, i) => (i === 0 ? l : l === "" || body[i - 1] === "" ? `${acc}\n${l}` : `${acc} ${l}`), "") : body.join("\n");
    if (chomp === "clip" && body.length) text += "\n";
    if (chomp === "keep") text += "\n".repeat(trailing + 1);
    return text;
  }

  function value(rest: string, indent: number): unknown {
    if (rest === "") {
      // Een genest blok, of null
      if (pos < lines.length && (lines[pos].indent > indent || (lines[pos].indent === indent && lines[pos].text.startsWith("- ")) || (lines[pos].indent === indent && lines[pos].text === "-")))
        return block(lines[pos].indent);
      return null;
    }
    if (/^[|>][-+]?\d*$/.test(rest)) return blockScalar(rest, indent);
    return scalar(rest);
  }

  function block(indent: number): unknown {
    const first = lines[pos];
    if (first.text === "-" || first.text.startsWith("- ")) {
      const out: unknown[] = [];
      while (pos < lines.length && lines[pos].indent === indent && (lines[pos].text === "-" || lines[pos].text.startsWith("- "))) {
        const line = lines[pos];
        const rest = line.text === "-" ? "" : line.text.slice(2).trim();
        pos++;
        if (rest && keyColon(rest) > 0 && !rest.startsWith("[") && !rest.startsWith("{")) {
          // "- sleutel: waarde": een map die op de inspringing van de sleutel verdergaat
          const inner = indent + (line.text.length - line.text.slice(1).trimStart().length);
          lines.splice(pos, 0, { indent: inner, text: rest, no: line.no });
          out.push(block(inner));
        } else out.push(value(rest, indent));
      }
      return out;
    }
    const out: Record<string, unknown> = {};
    while (pos < lines.length && lines[pos].indent === indent) {
      const line = lines[pos];
      if (line.text.startsWith("- ")) break;
      const at = keyColon(line.text);
      if (at < 0) throw new YamlError(say(`regel ${line.no + 1}: "sleutel: waarde" verwacht`, `line ${line.no + 1}: "key: value" expected`));
      let key = line.text.slice(0, at).trim();
      if ((key.startsWith('"') || key.startsWith("'")) && key.length > 1) key = unquote(key);
      pos++;
      out[key] = value(line.text.slice(at + 1).trim(), indent);
    }
    if (pos < lines.length && lines[pos].indent > indent) throw new YamlError(say(`regel ${lines[pos].no + 1}: onverwachte inspringing`, `line ${lines[pos].no + 1}: unexpected indentation`));
    return out;
  }

  if (!lines.length) return null;
  if (lines.length === 1 && keyColon(lines[0].text) < 0 && !lines[0].text.startsWith("- ")) return scalar(lines[0].text);
  const result = block(lines[0].indent);
  if (pos < lines.length) throw new YamlError(say(`regel ${lines[pos].no + 1}: onverwachte inspringing`, `line ${lines[pos].no + 1}: unexpected indentation`));
  return result;
}

// --- XML ------------------------------------------------------------------------------------

const ENTITIES: Record<string, string> = { lt: "<", gt: ">", amp: "&", quot: '"', apos: "'" };

function decodeXml(s: string): string {
  return s.replace(/&(#x[0-9a-fA-F]+|#\d+|\w+);/g, (m, e: string) =>
    e.startsWith("#x") ? String.fromCodePoint(parseInt(e.slice(2), 16)) : e.startsWith("#") ? String.fromCodePoint(Number(e.slice(1))) : (ENTITIES[e] ?? m),
  );
}

function encodeXml(s: string, attr = false): string {
  const out = s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  return attr ? out.replace(/"/g, "&quot;") : out;
}

/** XML naar JSON: attributen als "@naam", tekst naast kinderen of attributen als "#text",
 * herhaalde elementen als lijst. Het hoofdelement wordt de enige sleutel. */
export function xmlToJson(xml: string): unknown {
  let i = 0;
  const src = xml;
  function skip(): void {
    for (;;) {
      while (i < src.length && /\s/.test(src[i])) i++;
      if (src.startsWith("<?", i)) i = src.indexOf("?>", i) + 2;
      else if (src.startsWith("<!--", i)) i = src.indexOf("-->", i) + 3;
      else if (src.startsWith("<!DOCTYPE", i) || src.startsWith("<!doctype", i)) i = src.indexOf(">", i) + 1;
      else return;
      if (i <= 1) throw new Error(say("XML: niet afgesloten", "XML: not closed"));
    }
  }
  function element(): [string, unknown] {
    if (src[i] !== "<") throw new Error(say(`XML: < verwacht op positie ${i}`, `XML: < expected at position ${i}`));
    i++;
    const nameMatch = /^[^\s/>]+/.exec(src.slice(i));
    if (!nameMatch) throw new Error(say("XML: naam verwacht", "XML: name expected"));
    const name = nameMatch[0];
    i += name.length;
    const node: Record<string, unknown> = {};
    const attrRe = /^\s+([^\s=/>]+)\s*=\s*("([^"]*)"|'([^']*)')/;
    for (;;) {
      const m = attrRe.exec(src.slice(i));
      if (!m) break;
      node[`@${m[1]}`] = decodeXml(m[3] ?? m[4] ?? "");
      i += m[0].length;
    }
    while (/\s/.test(src[i])) i++;
    if (src.startsWith("/>", i)) {
      i += 2;
      return [name, Object.keys(node).length ? node : null];
    }
    if (src[i] !== ">") throw new Error(say(`XML: > verwacht bij <${name}>`, `XML: > expected at <${name}>`));
    i++;
    let text = "";
    let children = 0;
    for (;;) {
      if (i >= src.length) throw new Error(say(`XML: </${name}> ontbreekt`, `XML: </${name}> is missing`));
      if (src.startsWith("</", i)) {
        const end = src.indexOf(">", i);
        const closing = src.slice(i + 2, end).trim();
        if (closing !== name) throw new Error(say(`XML: </${name}> verwacht, </${closing}> gevonden`, `XML: </${name}> expected, </${closing}> found`));
        i = end + 1;
        break;
      }
      if (src.startsWith("<!--", i)) {
        i = src.indexOf("-->", i) + 3;
        continue;
      }
      if (src.startsWith("<![CDATA[", i)) {
        const end = src.indexOf("]]>", i);
        text += src.slice(i + 9, end);
        i = end + 3;
        continue;
      }
      if (src.startsWith("<?", i)) {
        i = src.indexOf("?>", i) + 2;
        continue;
      }
      if (src[i] === "<") {
        const [k, v] = element();
        children++;
        if (k in node) {
          const prev = node[k];
          node[k] = Array.isArray(prev) && (prev as { __many?: boolean }).__many ? [...prev, v] : [prev, v];
          Object.defineProperty(node[k], "__many", { value: true, enumerable: false });
        } else node[k] = v;
        continue;
      }
      const next = src.indexOf("<", i);
      text += decodeXml(src.slice(i, next < 0 ? src.length : next));
      i = next < 0 ? src.length : next;
    }
    const trimmed = text.trim();
    if (!children && !Object.keys(node).length) return [name, trimmed === "" ? null : trimmed];
    if (trimmed) node["#text"] = trimmed;
    return [name, node];
  }
  skip();
  const [name, value] = element();
  skip();
  if (i < src.length) throw new Error(say("XML: tekst na het hoofdelement", "XML: text after the root element"));
  return { [name]: value };
}

function xmlName(key: string): string {
  const k = key.replace(/[^A-Za-z0-9_.:-]/g, "_");
  return /^[A-Za-z_]/.test(k) ? k : `_${k}`;
}

/** JSON naar XML (het omgekeerde van xmlToJson). Zonder één hoofdsleutel komt er <root> omheen. */
export function jsonToXml(value: unknown, indent = 2): string {
  const pad = (d: number) => " ".repeat(d * indent);
  function el(name: string, v: unknown, d: number): string {
    const tag = xmlName(name);
    if (Array.isArray(v)) return v.map((x) => el(name, x, d)).join("");
    if (v === null || v === undefined) return `${pad(d)}<${tag}/>\n`;
    if (typeof v !== "object") return `${pad(d)}<${tag}>${encodeXml(String(v))}</${tag}>\n`;
    const obj = v as Record<string, unknown>;
    const attrs = Object.entries(obj)
      .filter(([k]) => k.startsWith("@"))
      .map(([k, x]) => ` ${xmlName(k.slice(1))}="${encodeXml(String(x), true)}"`)
      .join("");
    const kids = Object.entries(obj).filter(([k]) => !k.startsWith("@") && k !== "#text");
    const text = obj["#text"] === undefined ? "" : encodeXml(String(obj["#text"]));
    if (!kids.length) return text ? `${pad(d)}<${tag}${attrs}>${text}</${tag}>\n` : `${pad(d)}<${tag}${attrs}/>\n`;
    return `${pad(d)}<${tag}${attrs}>\n${text ? `${pad(d + 1)}${text}\n` : ""}${kids.map(([k, x]) => el(k, x, d + 1)).join("")}${pad(d)}</${tag}>\n`;
  }
  const keys = value && typeof value === "object" && !Array.isArray(value) ? Object.keys(value) : [];
  const body = keys.length === 1 ? el(keys[0], (value as Record<string, unknown>)[keys[0]], 0) : el("root", value, 0);
  return `<?xml version="1.0" encoding="UTF-8"?>\n${body}`;
}

// --- Alles naar alles -----------------------------------------------------------------------

export type DataFormat = "json" | "yaml" | "toml" | "xml" | "csv";
export const DATA_FORMATS: readonly DataFormat[] = ["json", "yaml", "toml", "xml", "csv"];

export function parseData(text: string, from: DataFormat): unknown {
  switch (from) {
    case "json":
      return JSON.parse(text);
    case "yaml":
      return parseYaml(text);
    case "toml":
      return parseToml(text);
    case "xml":
      return xmlToJson(text);
    case "csv":
      return JSON.parse(csvToJson(text));
  }
}

export function writeData(value: unknown, to: DataFormat, indent = 2): string {
  switch (to) {
    case "json":
      return JSON.stringify(value, null, indent);
    case "yaml":
      return toYaml(value);
    case "toml":
      if (!value || typeof value !== "object" || Array.isArray(value)) return toToml({ items: value });
      return toToml(value);
    case "xml":
      return jsonToXml(value, indent);
    case "csv": {
      // Een lijst van objecten; een object met één lijst erin mag ook
      let rows = value;
      if (rows && typeof rows === "object" && !Array.isArray(rows)) {
        const lists = Object.values(rows).filter(Array.isArray);
        rows = lists.length === 1 ? lists[0] : [rows];
      }
      return jsonToCsv(JSON.stringify(rows));
    }
  }
}

export function convertData(text: string, from: DataFormat, to: DataFormat): string {
  return writeData(parseData(text, from), to);
}

/** Het formaat bij een bestandsnaam, of null. */
export function formatOfName(name: string): DataFormat | null {
  const ext = /\.([^.]+)$/.exec(name.toLowerCase())?.[1] ?? "";
  if (ext === "yml") return "yaml";
  return (DATA_FORMATS as readonly string[]).includes(ext) ? (ext as DataFormat) : null;
}

// --- vCard (contacten, ConvertX "VCF to CSV") -------------------------------------------------

const VCARD_FIELDS = ["naam", "voornaam", "achternaam", "organisatie", "functie", "e-mail", "telefoon", "adres", "website", "verjaardag", "notitie"] as const;

function vcardValue(v: string): string {
  return v.replace(/\\n/gi, "\n").replace(/\\([,;\\])/g, "$1");
}

/** vCard-bestand (.vcf, 2.1/3.0/4.0) naar rijen; meerdere e-mails of nummers met " | ". */
export function parseVcards(text: string): Record<(typeof VCARD_FIELDS)[number], string>[] {
  const unfolded = text.replace(/\r\n?/g, "\n").replace(/\n[ \t]/g, "");
  const cards: Record<string, string>[] = [];
  let card: Record<string, string> | null = null;
  const add = (k: string, v: string) => {
    if (!card || !v) return;
    card[k] = card[k] ? `${card[k]} | ${v}` : v;
  };
  for (const line of unfolded.split("\n")) {
    const m = /^(?:[\w-]+\.)?([A-Za-z-]+)((?:;[^:]*)?):(.*)$/.exec(line.trim());
    if (!m) continue;
    const key = m[1].toUpperCase();
    const value = m[3];
    if (key === "BEGIN" && value.toUpperCase() === "VCARD") card = {};
    else if (key === "END" && card) {
      cards.push(card);
      card = null;
    } else if (key === "FN") add("naam", vcardValue(value));
    else if (key === "N") {
      const [last, first] = value.split(";");
      add("achternaam", vcardValue(last ?? ""));
      add("voornaam", vcardValue(first ?? ""));
    } else if (key === "ORG") add("organisatie", vcardValue(value.replace(/;/g, " ").trim()));
    else if (key === "TITLE") add("functie", vcardValue(value));
    else if (key === "EMAIL") add("e-mail", value.trim());
    else if (key === "TEL") add("telefoon", value.replace(/^tel:/i, "").trim());
    else if (key === "ADR") add("adres", vcardValue(value.split(";").filter(Boolean).join(", ")));
    else if (key === "URL") add("website", value.trim());
    else if (key === "BDAY") add("verjaardag", value.trim());
    else if (key === "NOTE") add("notitie", vcardValue(value));
  }
  return cards.map((c) => Object.fromEntries(VCARD_FIELDS.map((f) => [f, c[f] ?? ""])) as Record<(typeof VCARD_FIELDS)[number], string>);
}

export function vcardsToCsv(text: string): string {
  return jsonToCsv(JSON.stringify(parseVcards(text)));
}
