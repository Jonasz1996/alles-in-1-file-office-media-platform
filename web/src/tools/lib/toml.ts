// TOML naar JSON en terug (TOML 1.0): een eigen kleine lezer en schrijver, geen bibliotheek.
// Datums en tijden blijven tekst (JSON kent geen datum). Fouten geven het regelnummer.

import { say } from "./say";

type Value = string | number | boolean | Value[] | Table;
interface Table {
  [key: string]: Value;
}

export class TomlError extends Error {
  constructor(
    message: string,
    readonly line: number,
  ) {
    super(`${message} (${say("regel", "line")} ${line})`);
  }
}

const BARE = /^[A-Za-z0-9_-]+$/;
const DATE = /^\d{4}-\d{2}-\d{2}([Tt ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?([Zz]|[+-]\d{2}:\d{2})?|^\d{2}:\d{2}:\d{2}(\.\d+)?/;

const isTable = (v: unknown): v is Table => typeof v === "object" && v !== null && !Array.isArray(v);

class Reader {
  i = 0;
  // Tabellen die met [kop] of als waarde al vastliggen, en arrays van [[kop]]
  private defined = new Set<Table>();
  private inline = new Set<Table>();
  private tableArrays = new Set<Value[]>();

  constructor(private readonly s: string) {}

  get line(): number {
    return this.s.slice(0, this.i).split("\n").length;
  }

  fail(msg: string): never {
    throw new TomlError(msg, this.line);
  }

  peek(n = 0): string {
    return this.s[this.i + n] ?? "";
  }

  spaces(): void {
    while (this.peek() === " " || this.peek() === "\t") this.i++;
  }

  /** Spaties, commentaar en nieuwe regels (binnen arrays). */
  blank(): void {
    for (;;) {
      this.spaces();
      if (this.peek() === "#") while (this.i < this.s.length && this.peek() !== "\n") this.i++;
      if (this.peek() === "\n" || (this.peek() === "\r" && this.peek(1) === "\n")) {
        this.i += this.peek() === "\r" ? 2 : 1;
        continue;
      }
      return;
    }
  }

  endOfLine(): void {
    this.spaces();
    if (this.peek() === "#") while (this.i < this.s.length && this.peek() !== "\n") this.i++;
    if (this.peek() === "\r") this.i++;
    if (this.i < this.s.length && this.peek() !== "\n") this.fail(say("Verwacht het einde van de regel", "Expected the end of the line"));
    this.i++;
  }

  parse(): Table {
    const root: Table = {};
    let current = root;
    for (;;) {
      this.blank();
      if (this.i >= this.s.length) return root;
      if (this.peek() === "[") {
        const array = this.peek(1) === "[";
        this.i += array ? 2 : 1;
        this.spaces();
        const path = this.key();
        this.spaces();
        if (this.s.slice(this.i, this.i + (array ? 2 : 1)) !== (array ? "]]" : "]")) this.fail(say("Verwacht ]", "Expected ]"));
        this.i += array ? 2 : 1;
        this.endOfLine();
        current = array ? this.arrayTable(root, path) : this.table(root, path);
      } else {
        const path = this.key();
        this.spaces();
        if (this.peek() !== "=") this.fail(say("Verwacht =", "Expected ="));
        this.i++;
        this.spaces();
        const value = this.value();
        this.assign(current, path, value);
        this.endOfLine();
      }
    }
  }

  private descend(t: Table, k: string): Table {
    const v = t[k];
    if (v === undefined) {
      const fresh: Table = {};
      t[k] = fresh;
      return fresh;
    }
    if (Array.isArray(v) && this.tableArrays.has(v)) return v[v.length - 1] as Table;
    if (!isTable(v) || this.inline.has(v)) this.fail(say(`"${k}" bestaat al`, `"${k}" already exists`));
    return v;
  }

  private table(root: Table, path: string[]): Table {
    let t = root;
    for (const k of path) t = this.descend(t, k);
    if (this.defined.has(t)) this.fail(say(`Tabel [${path.join(".")}] staat er twee keer`, `Table [${path.join(".")}] is defined twice`));
    this.defined.add(t);
    return t;
  }

  private arrayTable(root: Table, path: string[]): Table {
    let t = root;
    for (const k of path.slice(0, -1)) t = this.descend(t, k);
    const last = path[path.length - 1];
    let arr = t[last];
    if (arr === undefined) {
      arr = [];
      t[last] = arr;
      this.tableArrays.add(arr);
    }
    if (!Array.isArray(arr) || !this.tableArrays.has(arr)) this.fail(say(`"${last}" is geen array van tabellen`, `"${last}" is not an array of tables`));
    const fresh: Table = {};
    arr.push(fresh);
    return fresh;
  }

  private assign(t: Table, path: string[], value: Value): void {
    let cur = t;
    for (const k of path.slice(0, -1)) {
      cur = this.descend(cur, k);
      this.defined.add(cur);
    }
    const last = path[path.length - 1];
    if (last in cur) this.fail(say(`"${path.join(".")}" staat er twee keer`, `"${path.join(".")}" is defined twice`));
    cur[last] = value;
    if (isTable(value)) this.defined.add(value);
  }

  key(): string[] {
    const parts: string[] = [];
    for (;;) {
      this.spaces();
      const c = this.peek();
      if (c === '"') parts.push(this.basic());
      else if (c === "'") parts.push(this.literal());
      else {
        const start = this.i;
        while (/[A-Za-z0-9_-]/.test(this.peek())) this.i++;
        if (start === this.i) this.fail(say("Verwacht een sleutel", "Expected a key"));
        parts.push(this.s.slice(start, this.i));
      }
      this.spaces();
      if (this.peek() !== ".") return parts;
      this.i++;
    }
  }

  private basic(): string {
    if (this.s.startsWith('"""', this.i)) return this.multiBasic();
    this.i++;
    let out = "";
    for (;;) {
      const c = this.peek();
      if (c === "" || c === "\n") this.fail(say("Tekst zonder sluitend aanhalingsteken", "String without a closing quote"));
      this.i++;
      if (c === '"') return out;
      out += c === "\\" ? this.escape() : c;
    }
  }

  private escape(): string {
    const c = this.peek();
    this.i++;
    const simple: Record<string, string> = { b: "\b", t: "\t", n: "\n", f: "\f", r: "\r", '"': '"', "\\": "\\" };
    if (c in simple) return simple[c];
    if (c === "u" || c === "U") {
      const n = c === "u" ? 4 : 8;
      const hex = this.s.slice(this.i, this.i + n);
      if (!/^[0-9a-fA-F]+$/.test(hex) || hex.length !== n) this.fail(say("Ongeldige \\u-code", "Invalid \\u code"));
      this.i += n;
      const code = Number.parseInt(hex, 16);
      if (code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff)) this.fail(say("Ongeldige \\u-code", "Invalid \\u code"));
      return String.fromCodePoint(code);
    }
    return this.fail(say(`Ongeldige escape \\${c}`, `Invalid escape \\${c}`));
  }

  private multiBasic(): string {
    this.i += 3;
    if (this.peek() === "\n") this.i++;
    else if (this.peek() === "\r" && this.peek(1) === "\n") this.i += 2;
    let out = "";
    for (;;) {
      if (this.i >= this.s.length) this.fail(say('Tekst zonder sluitende """', 'String without closing """'));
      if (this.s.startsWith('"""', this.i)) {
        let extra = 0; // tot twee aanhalingstekens vlak voor het einde horen bij de tekst
        while (this.peek(3 + extra) === '"' && extra < 2) extra++;
        out += '"'.repeat(extra);
        this.i += 3 + extra;
        return out;
      }
      const c = this.peek();
      this.i++;
      if (c !== "\\") {
        out += c;
        continue;
      }
      // Een \ aan het einde van een regel: de witruimte erna valt weg
      let j = this.i;
      while (this.s[j] === " " || this.s[j] === "\t") j++;
      if (this.s[j] === "\n" || (this.s[j] === "\r" && this.s[j + 1] === "\n")) {
        this.i = j;
        while (/[ \t\r\n]/.test(this.peek())) this.i++;
        continue;
      }
      out += this.escape();
    }
  }

  private literal(): string {
    if (this.s.startsWith("'''", this.i)) {
      this.i += 3;
      if (this.peek() === "\n") this.i++;
      else if (this.peek() === "\r" && this.peek(1) === "\n") this.i += 2;
      const end = this.s.indexOf("'''", this.i);
      if (end < 0) this.fail(say("Tekst zonder sluitende '''", "String without closing '''"));
      let stop = end;
      while (this.s[stop + 3] === "'" && stop - end < 2) stop++;
      const out = this.s.slice(this.i, stop);
      this.i = stop + 3;
      return out;
    }
    this.i++;
    const end = this.s.indexOf("'", this.i);
    const nl = this.s.indexOf("\n", this.i);
    if (end < 0 || (nl >= 0 && nl < end)) this.fail(say("Tekst zonder sluitend aanhalingsteken", "String without a closing quote"));
    const out = this.s.slice(this.i, end);
    this.i = end + 1;
    return out;
  }

  value(): Value {
    const c = this.peek();
    if (c === '"') return this.basic();
    if (c === "'") return this.literal();
    if (c === "[") return this.array();
    if (c === "{") return this.inlineTable();
    const rest = this.s.slice(this.i);
    if (rest.startsWith("true") && !/[A-Za-z0-9_]/.test(rest[4] ?? "")) {
      this.i += 4;
      return true;
    }
    if (rest.startsWith("false") && !/[A-Za-z0-9_]/.test(rest[5] ?? "")) {
      this.i += 5;
      return false;
    }
    const date = DATE.exec(rest);
    if (date && /^\d{4}-|^\d{2}:/.test(rest)) {
      this.i += date[0].length;
      return date[0];
    }
    const m = /^[+-]?[0-9A-Za-z_.+-]+/.exec(rest);
    if (!m) this.fail(say("Verwacht een waarde", "Expected a value"));
    this.i += m[0].length;
    return this.number(m[0]);
  }

  private number(raw: string): number {
    if (/^[+-]?(inf|nan)$/.test(raw)) {
      return raw.endsWith("nan") ? Number.NaN : raw.startsWith("-") ? -Infinity : Infinity;
    }
    const based = /^0([xob])([0-9a-fA-F_]+)$/.exec(raw);
    if (based) {
      const digits = based[2];
      if (/^_|_$|__/.test(digits)) this.fail(say(`Ongeldig getal ${raw}`, `Invalid number ${raw}`));
      const radix = { x: 16, o: 8, b: 2 }[based[1] as "x" | "o" | "b"];
      const clean = digits.replaceAll("_", "");
      const valid = { 16: /^[0-9a-fA-F]+$/, 8: /^[0-7]+$/, 2: /^[01]+$/ }[radix];
      if (!valid?.test(clean)) this.fail(say(`Ongeldig getal ${raw}`, `Invalid number ${raw}`));
      return Number.parseInt(clean, radix);
    }
    if (!/^[+-]?(0|[1-9](_?\d)*)(\.\d(_?\d)*)?([eE][+-]?\d(_?\d)*)?$/.test(raw)) this.fail(say(`Ongeldige waarde ${raw}`, `Invalid value ${raw}`));
    return Number(raw.replaceAll("_", ""));
  }

  private array(): Value[] {
    this.i++;
    const out: Value[] = [];
    for (;;) {
      this.blank();
      if (this.peek() === "]") {
        this.i++;
        return out;
      }
      out.push(this.value());
      this.blank();
      if (this.peek() === ",") this.i++;
      else if (this.peek() !== "]") this.fail(say("Verwacht , of ]", "Expected , or ]"));
    }
  }

  private inlineTable(): Table {
    this.i++;
    const t: Table = {};
    this.spaces();
    if (this.peek() === "}") {
      this.i++;
      this.inline.add(t);
      return t;
    }
    for (;;) {
      const path = this.key();
      this.spaces();
      if (this.peek() !== "=") this.fail(say("Verwacht =", "Expected ="));
      this.i++;
      this.spaces();
      this.assign(t, path, this.value());
      this.spaces();
      if (this.peek() === ",") {
        this.i++;
        this.spaces();
        continue;
      }
      if (this.peek() === "}") {
        this.i++;
        this.inline.add(t);
        return t;
      }
      this.fail(say("Verwacht , of }", "Expected , or }"));
    }
  }
}

export function parseToml(text: string): Table {
  return new Reader(text.replace(/^﻿/, "")).parse();
}

// --- schrijven ---

const quoteKey = (k: string) => (BARE.test(k) ? k : JSON.stringify(k));

function scalar(v: unknown, path: string): string {
  if (typeof v === "string") return JSON.stringify(v).replaceAll("\x7f", "\\u007F");
  if (typeof v === "boolean") return String(v);
  if (typeof v === "number") {
    if (Number.isNaN(v)) return "nan";
    if (!Number.isFinite(v)) return v > 0 ? "inf" : "-inf";
    return String(v);
  }
  if (Array.isArray(v)) return `[${v.map((x, i) => scalar(x, `${path}[${i}]`)).join(", ")}]`;
  if (isTable(v)) return `{ ${Object.entries(v).map(([k, x]) => `${quoteKey(k)} = ${scalar(x, `${path}.${k}`)}`).join(", ")} }`;
  throw new TomlError(say(`TOML kent geen null (${path || "de hele invoer"})`, `TOML has no null (${path || "the whole input"})`), 0);
}

const tableArray = (v: unknown): v is Table[] => Array.isArray(v) && v.length > 0 && v.every(isTable);

function writeTable(t: Table, path: string[], out: string[]): void {
  const simple = Object.entries(t).filter(([, v]) => !isTable(v) && !tableArray(v));
  const nested = Object.entries(t).filter(([, v]) => isTable(v) || tableArray(v));
  for (const [k, v] of simple) out.push(`${quoteKey(k)} = ${scalar(v, [...path, k].join("."))}`);
  for (const [k, v] of nested) {
    const p = [...path, k];
    const head = p.map(quoteKey).join(".");
    if (tableArray(v)) {
      for (const item of v) {
        out.push("", `[[${head}]]`);
        writeTable(item, p, out);
      }
    } else {
      const sub = v as Table;
      const hasSimple = Object.values(sub).some((x) => !isTable(x) && !tableArray(x));
      if (hasSimple || !Object.keys(sub).length) out.push("", `[${head}]`);
      writeTable(sub, p, out);
    }
  }
}

export function toToml(value: unknown): string {
  if (!isTable(value)) throw new TomlError(say("TOML begint altijd met een object ({ … })", "TOML always starts with an object ({ … })"), 0);
  const out: string[] = [];
  writeTable(value as Table, [], out);
  return `${out.join("\n").replace(/^\n+/, "")}\n`;
}
