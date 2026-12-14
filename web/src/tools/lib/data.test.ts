import { describe, expect, it } from "vitest";
import { convertData, formatOfName, jsonToXml, parseYaml, xmlToJson } from "./data";

describe("parseYaml", () => {
  it("maps, lijsten, scalairen en commentaar", () => {
    const y = `# compose
version: "3.8"
services:
  web:
    image: nginx:1.27 # vast
    ports:
      - "80:80"
      - 443
    environment:
      - A=1
    deploy: {replicas: 2, labels: [a, b]}
  db:
    image: postgres
    healthy: true
    ratio: 0.5
    leeg: ~
lijst:
- naam: a
  waarde: 1
- naam: b
`;
    expect(parseYaml(y)).toEqual({
      version: "3.8",
      services: {
        web: { image: "nginx:1.27", ports: ["80:80", 443], environment: ["A=1"], deploy: { replicas: 2, labels: ["a", "b"] } },
        db: { image: "postgres", healthy: true, ratio: 0.5, leeg: null },
      },
      lijst: [{ naam: "a", waarde: 1 }, { naam: "b" }],
    });
  });
  it("blokscalars", () => {
    expect(parseYaml("a: |\n  regel 1\n  regel 2\nb: >-\n  een\n  zin\n")).toEqual({ a: "regel 1\nregel 2\n", b: "een zin" });
  });
  it("fouten met regelnummer", () => {
    expect(() => parseYaml("a: 1\n   b: 2\n")).toThrow(/regel 2/);
  });
});

describe("XML", () => {
  it("heen en terug", () => {
    const x = '<?xml version="1.0"?><boek id="7"><titel>Één &amp; twee</titel><auteur>A</auteur><auteur>B</auteur><leeg/></boek>';
    const j = xmlToJson(x);
    expect(j).toEqual({ boek: { "@id": "7", titel: "Één & twee", auteur: ["A", "B"], leeg: null } });
    expect(xmlToJson(jsonToXml(j))).toEqual(j);
  });
  it("fouten", () => {
    expect(() => xmlToJson("<a><b></a>")).toThrow(/<\/b>/);
  });
});

describe("convertData", () => {
  it("alles naar alles", () => {
    expect(convertData('{"a": 1, "b": [1, 2]}', "json", "yaml")).toContain("a: 1");
    expect(JSON.parse(convertData("a = 1\n[t]\nx = 'y'\n", "toml", "json"))).toEqual({ a: 1, t: { x: "y" } });
    expect(convertData('[{"n": "a", "v": 1}]', "json", "csv").split(/\r?\n/)[0]).toBe("n,v");
    expect(JSON.parse(convertData("a: 1\n", "yaml", "json"))).toEqual({ a: 1 });
    expect(formatOfName("x.YML")).toBe("yaml");
  });
});

import { parseVcards, vcardsToCsv } from "./data";

describe("vCard", () => {
  it("naar rijen en CSV", () => {
    const v = "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Jan Peeters\r\nN:Peeters;Jan;;;\r\nTEL;TYPE=CELL:+32 470 12 34 56\r\nTEL;TYPE=HOME:02 123 45 67\r\nEMAIL:jan@voorbeeld.be\r\nNOTE:regel 1\\nregel 2\r\nEND:VCARD\r\n";
    const rows = parseVcards(v);
    expect(rows[0]).toMatchObject({ naam: "Jan Peeters", voornaam: "Jan", achternaam: "Peeters", telefoon: "+32 470 12 34 56 | 02 123 45 67", notitie: "regel 1\nregel 2" });
    expect(vcardsToCsv(v).split(/\r?\n/)[0]).toContain("naam,voornaam");
  });
});
