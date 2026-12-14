import { describe, expect, it } from "vitest";
import {
  base32Decode,
  base32Encode,
  basicAuth,
  calc,
  convertUnit,
  dateDiff,
  dockerRunToCompose,
  formatMac,
  formatXml,
  fromRoman,
  ipv6Compress,
  ipv6Expand,
  ipv6Kind,
  isoWeek,
  nato,
  nextRuns,
  parseCron,
  parseIpv6,
  parseMac,
  randomUla,
  shellWords,
  textFrom,
  textTo,
  toRoman,
  totp,
  toYaml,
} from "./more";

describe("tools: meer hulpjes", () => {
  it("TOTP volgens RFC 6238 (SHA-1)", () => {
    // Het geheim van de RFC is "12345678901234567890" in ASCII
    const secret = base32Encode(new TextEncoder().encode("12345678901234567890"));
    expect(secret).toBe("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ");
    expect(totp(secret, 59_000, 8)).toBe("94287082");
    expect(totp(secret, 1_111_111_109_000, 8)).toBe("07081804");
    expect(totp(secret, 2_000_000_000_000, 8)).toBe("69279037");
    expect([...base32Decode("mzxw 6ytb-oi======")]).toEqual([...new TextEncoder().encode("foobar")]);
    expect(() => base32Decode("1!")).toThrow();
  });

  it("Basic-auth", () => {
    expect(basicAuth("Aladdin", "open sesame")).toBe("Basic QWxhZGRpbjpvcGVuIHNlc2FtZQ==");
    expect(basicAuth("jé", "x")).toBe("Basic asOpOng=");
  });

  it("cron: velden en de volgende keren", () => {
    const c = parseCron("*/15 9-17 * * mon-fri");
    expect([...c.minutes]).toEqual([0, 15, 30, 45]);
    expect([...c.weekdays]).toEqual([1, 2, 3, 4, 5]);
    const from = new Date(2026, 10, 28, 12, 0); // zaterdag 28 november 2026
    const runs = nextRuns("*/15 9-17 * * mon-fri", from, 2);
    expect(runs.map((d) => [d.getDate(), d.getHours(), d.getMinutes()])).toEqual([
      [30, 9, 0],
      [30, 9, 15],
    ]);
    expect(nextRuns("@daily", new Date(2026, 0, 1, 10, 0), 1)[0].getDate()).toBe(2);
    expect(nextRuns("0 0 30 2 *", new Date(2026, 0, 1), 1)).toEqual([]);
    expect(() => parseCron("* * *")).toThrow();
    expect(() => parseCron("61 * * * *")).toThrow();
  });

  it("datums", () => {
    const d = dateDiff(new Date(2024, 0, 31), new Date(2024, 2, 1));
    expect([d.years, d.months, d.days, d.totalDays]).toEqual([0, 1, 1, 30]);
    expect(dateDiff(new Date(2026, 10, 30), new Date(2026, 11, 7)).workdays).toBe(5);
    expect(dateDiff(new Date(2026, 1, 1), new Date(2025, 1, 1)).negative).toBe(true);
    expect(isoWeek(new Date(2026, 0, 1))).toEqual({ year: 2026, week: 1 });
    expect(isoWeek(new Date(2027, 0, 1))).toEqual({ year: 2026, week: 53 });
  });

  it("eenheden", () => {
    expect(convertUnit("length", 1, "mi", "km")).toBeCloseTo(1.609344);
    expect(convertUnit("temperature", 100, "C", "F")).toBeCloseTo(212);
    expect(convertUnit("temperature", 0, "K", "C")).toBeCloseTo(-273.15);
    expect(convertUnit("data", 1, "GiB", "MB")).toBeCloseTo(1073.741824);
    expect(() => convertUnit("mass", 1, "kg", "m")).toThrow();
  });

  it("Romeinse cijfers", () => {
    expect(toRoman(1994)).toBe("MCMXCIV");
    expect(fromRoman("mmxxvi")).toBe(2026);
    expect(() => fromRoman("IIII")).toThrow();
    expect(() => toRoman(0)).toThrow();
  });

  it("NATO-alfabet", () => {
    expect(nato("Jé 1")).toBe("Juliett Echo · One");
  });

  it("tekst als bits, hex en codepunten", () => {
    expect(textTo("binary", "Hi")).toBe("01001000 01101001");
    expect(textTo("hex", "é")).toBe("c3 a9");
    expect(textTo("unicode", "a😀")).toBe("U+0061 U+1F600");
    expect(textFrom("hex", "48656c6c6f")).toBe("Hello");
    expect(textFrom("binary", "01001000 01101001")).toBe("Hi");
    expect(textFrom("decimal", "72, 105")).toBe("Hi");
    expect(textFrom("unicode", "U+1F600 0x61")).toBe("😀a");
    expect(() => textFrom("hex", "zz")).toThrow();
    expect(() => textFrom("hex", "ff")).toThrow(); // geen geldige utf-8
  });

  it("JSON naar YAML", () => {
    expect(toYaml({ a: 1, b: [1, { c: "x y", d: true }], e: {}, f: "yes", g: "a: b", h: null })).toBe(
      ["a: 1", "b:", "- 1", "- c: x y", "  d: true", "e: {}", 'f: "yes"', 'g: "a: b"', "h: null"].join("\n"),
    );
    expect(toYaml({ s: { t: [] } })).toBe("s:\n  t: []");
  });

  it("XML inspringen", () => {
    expect(formatXml('<?xml version="1.0"?><a><b x="1">tekst</b><c/><d></d></a>')).toBe(
      ['<?xml version="1.0"?>', "<a>", '  <b x="1">tekst</b>', "  <c/>", "  <d></d>", "</a>"].join("\n"),
    );
    expect(formatXml("<a>\n  <b>1</b>\n</a>", 0)).toBe("<a><b>1</b></a>");
    expect(() => formatXml("<a><b></a>")).toThrow();
  });

  it("docker run naar compose", () => {
    expect(shellWords(`a "b c" 'd e' f\\ g`)).toEqual(["a", "b c", "d e", "f g"]);
    const r = dockerRunToCompose(
      'docker run -d --name web --restart unless-stopped -p 8080:80 -p8443:443 -v /data:/usr/share/nginx/html:ro -e "TZ=Europe/Brussels" --network proxy --foo bar nginx:1.27 nginx -g "daemon off;"',
    );
    expect(r.yaml).toBe(
      [
        "services:",
        "  web:",
        "    image: nginx:1.27",
        "    container_name: web",
        "    restart: unless-stopped",
        "    ports:",
        '    - "8080:80"',
        '    - "8443:443"',
        "    volumes:",
        "    - /data:/usr/share/nginx/html:ro",
        "    environment:",
        "    - TZ=Europe/Brussels",
        "    networks:",
        "    - proxy",
        "    command:",
        "    - nginx",
        '    - "-g"',
        "    - daemon off;",
        "networks:",
        "  proxy:",
        "    external: true",
        "# Niet omgezet: --foo bar",
      ].join("\n"),
    );
    expect(r.skipped).toEqual(["--foo bar"]);
    expect(() => dockerRunToCompose("ls -la")).toThrow();
  });

  it("IPv6", () => {
    const g = parseIpv6("2001:db8::1");
    expect(ipv6Expand(g)).toBe("2001:0db8:0000:0000:0000:0000:0000:0001");
    expect(ipv6Compress(parseIpv6("2001:0db8:0:0:1:0:0:1"))).toBe("2001:db8::1:0:0:1");
    expect(ipv6Compress(parseIpv6("::ffff:192.168.1.1"))).toBe("::ffff:c0a8:101");
    expect(ipv6Kind(parseIpv6("fe80::1"))).toBe("linkLocal");
    expect(ipv6Kind(parseIpv6("::1"))).toBe("loopback");
    expect(() => parseIpv6("1::2::3")).toThrow();
    expect(randomUla(() => new Uint8Array([1, 2, 3, 4, 5]))).toBe("fd01:203:405::/48");
  });

  it("MAC-adressen", () => {
    const b = parseMac("AA-bb-cc-00-11-22");
    expect(formatMac(b)).toBe("aa:bb:cc:00:11:22");
    expect(formatMac(b, "dot", true)).toBe("AABB.CC00.1122");
    expect(() => parseMac("aa:bb")).toThrow();
  });

  it("rekenmachine", () => {
    expect(calc("2 + 3 * 4")).toBe(14);
    expect(calc("(2 + 3) * 4")).toBe(20);
    expect(calc("2^3^2")).toBe(512);
    expect(calc("-2^2")).toBe(-4);
    expect(calc("2,5 × 4")).toBe(10);
    expect(calc("sqrt(16) + 50%")).toBe(4.5);
    expect(calc("10 % 4")).toBe(2);
    expect(calc("pi")).toBeCloseTo(Math.PI);
    expect(() => calc("2 +")).toThrow();
    expect(() => calc("alert(1)")).toThrow();
  });
});
