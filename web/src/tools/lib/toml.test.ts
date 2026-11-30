import { describe, expect, it } from "vitest";
import { parseToml, TomlError, toToml } from "./toml";

const SAMPLE = `# Een voorbeeld
title = "TOML \\"voorbeeld\\""
pad = 'C:\\temp'

[owner]
name = "Jonas"
dob = 1979-05-27T07:32:00-08:00

[database]
enabled = true
ports = [ 8000, 8001, 0x1F, 1_000 ]
data = [ ["delta", "phi"], [3.14] ]
temp_targets = { cpu = 79.5, case = 72.0 }

[servers.alpha]
ip = "10.0.0.1"

[[products]]
name = "Hamer"
sku = 738594937

[[products]]
name = "Spijker"
color = "grijs"

[tekst]
lang = """
Regel een
Regel \\
  twee"""
letterlijk = '''
geen \\n escape'''
"a.b" = 1
x.y.z = -inf
`;

describe("TOML lezen", () => {
  it("leest de gewone vormen", () => {
    const got = parseToml(SAMPLE);
    expect(got.title).toBe('TOML "voorbeeld"');
    expect(got.pad).toBe("C:\\temp");
    expect(got.owner).toEqual({ name: "Jonas", dob: "1979-05-27T07:32:00-08:00" });
    expect(got.database).toEqual({
      enabled: true,
      ports: [8000, 8001, 31, 1000],
      data: [["delta", "phi"], [3.14]],
      temp_targets: { cpu: 79.5, case: 72 },
    });
    expect(got.servers).toEqual({ alpha: { ip: "10.0.0.1" } });
    expect(got.products).toEqual([
      { name: "Hamer", sku: 738594937 },
      { name: "Spijker", color: "grijs" },
    ]);
    expect(got.tekst).toEqual({ lang: "Regel een\nRegel twee", letterlijk: "geen \\n escape", "a.b": 1, x: { y: { z: -Infinity } } });
  });

  it("geeft een fout met het regelnummer", () => {
    expect(() => parseToml("a = 1\na = 2")).toThrow(/twee keer \(regel 2\)/);
    expect(() => parseToml("[t]\n[t]")).toThrow(TomlError);
    expect(() => parseToml('a = "open')).toThrow(/aanhalingsteken/);
    expect(() => parseToml("a = 01")).toThrow(/Ongeldige waarde/);
    expect(() => parseToml("a = 1 b = 2")).toThrow(/einde van de regel/);
  });
});

describe("TOML schrijven", () => {
  it("schrijft tabellen en arrays van tabellen, en leest het terug", () => {
    const data = { title: "x", owner: { name: "J", "met spatie": true }, list: [1, 2], items: [{ a: 1 }, { a: 2 }], deep: { inner: { v: "y" } } };
    const text = toToml(data);
    expect(text).toContain('[owner]\nname = "J"\n"met spatie" = true');
    expect(text).toContain("[[items]]\na = 1");
    expect(text).toContain('[deep.inner]\nv = "y"');
    expect(text).not.toContain("[deep]\n");
    expect(parseToml(text)).toEqual(data);
  });

  it("weigert null en een lijst bovenaan", () => {
    expect(() => toToml({ a: null })).toThrow(/null \(a\)/);
    expect(() => toToml([1])).toThrow(TomlError);
  });
});
