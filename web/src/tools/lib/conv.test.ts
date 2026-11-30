import { describe, expect, it } from "vitest";
import {
  chmod,
  contrast,
  contrastRatio,
  convertCase,
  csvToJson,
  decodeBase64,
  decodeEntities,
  decodeJwt,
  diffLines,
  diffWords,
  encodeBase64,
  encodeEntities,
  jsonToCsv,
  parseBig,
  parseChmod,
  parseColor,
  password,
  processLines,
  rgbToHsl,
  subnet,
  toHex,
  ulid,
  uuid4,
  uuid7,
  wcag,
} from "./conv";

describe("tools: de rekenkern", () => {
  it("base64 met utf-8 en url-veilig", () => {
    expect(encodeBase64("héllo")).toBe("aMOpbGxv");
    expect(decodeBase64("aMOpbGxv")).toBe("héllo");
    expect(encodeBase64("??>", true)).toBe("Pz8-");
    expect(decodeBase64("Pz8-")).toBe("??>");
    expect(() => decodeBase64("!!")).toThrow();
  });

  it("entities", () => {
    expect(encodeEntities('<a href="x">&</a>')).toBe("&lt;a href=&quot;x&quot;&gt;&amp;&lt;/a&gt;");
    expect(encodeEntities("é", true)).toBe("&#233;");
    expect(decodeEntities("&lt;&#233;&#x41;&eacute;&onbekend;")).toBe("<éAé&onbekend;");
  });

  it("schrijfwijzen", () => {
    expect(convertCase("Hallo mooie wereld", "camel")).toBe("halloMooieWereld");
    expect(convertCase("halloMooieWereld", "snake")).toBe("hallo_mooie_wereld");
    expect(convertCase("Één café, twee", "slug")).toBe("een-cafe-twee");
    expect(convertCase("hello world. bye", "sentence")).toBe("Hello world. Bye");
  });

  it("regels", () => {
    const o = { trim: true, unique: true, sort: "natural" as const, reverse: false, dropEmpty: true };
    expect(processLines("b10\n b2\n\nb2", o)).toBe("b2\nb10");
  });

  it("csv en json", () => {
    const json = csvToJson('naam,stad\n"De Smet, Jan",Gent\nEva,"Zei ""hoi"""');
    expect(JSON.parse(json)).toEqual([
      { naam: "De Smet, Jan", stad: "Gent" },
      { naam: "Eva", stad: 'Zei "hoi"' },
    ]);
    expect(jsonToCsv(json)).toBe('naam,stad\n"De Smet, Jan",Gent\nEva,"Zei ""hoi"""');
  });

  it("uuid, ulid en wachtwoorden", () => {
    expect(uuid4()).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    expect(uuid7(0x0123456789ab)).toMatch(/^01234567-89ab-7/);
    expect(ulid(0)).toMatch(/^0000000000[0-9A-Z]{16}$/);
    const p = password({ length: 40, lower: false, upper: false, digits: true, symbols: false, noLookalikes: true });
    expect(p).toMatch(/^[2-9]{40}$/);
  });

  it("jwt", () => {
    const tok = `${encodeBase64('{"alg":"HS256"}', true)}.${encodeBase64('{"sub":"1"}', true)}.sig`;
    expect(decodeJwt(tok)).toEqual({ header: { alg: "HS256" }, payload: { sub: "1" }, signature: "sig" });
  });

  it("talstelsels", () => {
    expect(parseBig("ff", 16)).toBe(255n);
    expect(parseBig("-1010", 2)).toBe(-10n);
    expect(() => parseBig("12", 2)).toThrow();
  });

  it("subnetten", () => {
    const s = subnet("192.168.10.146/24");
    expect(s).toMatchObject({ network: "192.168.10.0", broadcast: "192.168.10.255", hosts: 254, private: true });
    expect(subnet("10.0.0.1 255.255.255.252")).toMatchObject({ prefix: 30, first: "10.0.0.1", last: "10.0.0.2" });
    expect(() => subnet("300.1.1.1/24")).toThrow();
  });

  it("chmod", () => {
    expect(chmod(parseChmod("754")!)).toEqual({ octal: "754", symbolic: "rwxr-xr--" });
    expect(parseChmod("rw-r--r--")).toEqual(parseChmod("644"));
  });

  it("kleuren", () => {
    const c = parseColor("#1d5fd1")!;
    expect(c).toEqual({ r: 29, g: 95, b: 209, a: 1 });
    expect(toHex(parseColor("rgb(29, 95, 209)")!)).toBe("#1d5fd1");
    expect(rgbToHsl(parseColor("hsl(120, 100%, 50%)")!)).toEqual({ h: 120, s: 100, l: 50 });
    expect(contrast(parseColor("#000")!, parseColor("#fff")!)).toBe(21);
    // #777 op wit: 4,48 (afgerond), en het oordeel gebruikt het echte getal
    const grey = contrastRatio(parseColor("#777")!, parseColor("#fff")!);
    expect(grey).toBeLessThan(4.5);
    expect(wcag(grey)).toEqual({ aa: false, aaa: false, aaLarge: true, aaaLarge: false, ui: true });
    expect(wcag(7)).toEqual({ aa: true, aaa: true, aaLarge: true, aaaLarge: true, ui: true });
  });

  it("verschil per regel", () => {
    expect(diffLines("a\nb\nc", "a\nx\nc")).toEqual([
      { kind: "same", text: "a" },
      { kind: "del", text: "b" },
      { kind: "add", text: "x" },
      { kind: "same", text: "c" },
    ]);
  });
});

describe("diffWords", () => {
  it("geeft de verschillen per woord, samengevoegd", () => {
    expect(diffWords("De kat zit op de mat.", "De hond zit op de mat!")).toEqual([
      { kind: "same", text: "De " },
      { kind: "del", text: "kat" },
      { kind: "add", text: "hond" },
      { kind: "same", text: " zit op de mat" },
      { kind: "del", text: "." },
      { kind: "add", text: "!" },
    ]);
    expect(diffWords("één twee", "één twee")).toEqual([{ kind: "same", text: "één twee" }]);
  });
});
