import { describe, expect, it } from "vitest";
import { asciiArt, benchmark, convertList, decodeSafelink, eta, ipv4Forms, LIST_DEFAULTS, metaTags, normalizeEmail, parsePhone, parseUrl, randomPort, rangeToCidrs, svgPlaceholder } from "./more4";

describe("more4", () => {
  it("lijst omzetten", () => {
    expect(convertList(" b\na\n\na\n", { ...LIST_DEFAULTS, unique: true, sort: "asc", wrap: "'" })).toBe("'a', 'b'");
    expect(convertList("x,y", { ...LIST_DEFAULTS, splitOn: ",", separator: "\\n", prefix: "- " })).toBe("- x\n- y");
  });
  it("url en safelink", () => {
    const u = parseUrl("https://jan:geheim@voorbeeld.be:8443/pad%20x?a=1&b=2#top");
    expect(u).toMatchObject({ hostname: "voorbeeld.be", port: "8443", pathname: "/pad x", username: "jan", hash: "#top" });
    expect(u.params).toEqual([["a", "1"], ["b", "2"]]);
    expect(decodeSafelink("https://eur01.safelinks.protection.outlook.com/?url=https%3A%2F%2Fvoorbeeld.be%2Fx&data=1")).toBe("https://voorbeeld.be/x");
    expect(decodeSafelink("https://voorbeeld.be")).toBeNull();
  });
  it("e-mail", () => {
    expect(normalizeEmail("J.Anssens+nieuws@GoogleMail.com")).toBe("janssens@gmail.com");
    expect(normalizeEmail("a+b@telenet.be")).toBe("a+b@telenet.be");
    expect(normalizeEmail("geen")).toBeNull();
  });
  it("poort", () => {
    const p = randomPort(() => 0.5);
    expect(p).toBeGreaterThanOrEqual(1024);
    expect(randomPort(() => 0, true)).toBe(49152);
  });
  it("ipv4", () => {
    expect(ipv4Forms("192.168.10.146")).toMatchObject({ decimal: "3232238226", hex: "0xC0A80A92", ipv6: "::ffff:c0a8:0a92" });
    expect(ipv4Forms("3232238226").dotted).toBe("192.168.10.146");
    expect(rangeToCidrs("192.168.0.0", "192.168.0.255")).toEqual(["192.168.0.0/24"]);
    expect(rangeToCidrs("10.0.0.1", "10.0.0.6")).toEqual(["10.0.0.1/32", "10.0.0.2/31", "10.0.0.4/31", "10.0.0.6/32"]);
  });
  it("eta", () => {
    const r = eta(100, 25, 60, new Date(0));
    expect(r?.leftS).toBe(180);
    expect(eta(100, 0, 10)).toBeNull();
  });
  it("telefoon", () => {
    expect(parsePhone("0470 12 34 56")).toMatchObject({ e164: "+32470123456", international: "+32 470 12 34 56", mobile: true, valid: true });
    expect(parsePhone("+31 6 12345678")).toMatchObject({ country: "NL", national: "06 12 34 56 78", valid: true });
    expect(parsePhone("003222345678").international).toBe("+32 2 234 56 78");
  });
  it("svg, metatags, ascii, benchmark", () => {
    expect(svgPlaceholder({ width: 300, height: 150, bg: "#ccc", fg: "#333", text: "", fontSize: 20 })).toContain("300×150");
    expect(metaTags({ title: "T", description: "", url: "", image: "x.png", siteName: "", type: "website", twitter: "jonas", themeColor: "" })).toContain('content="@jonas"');
    expect(asciiArt("Hi").split("\n")).toHaveLength(5);
    const b = benchmark([{ name: "a", values: "10 12 14" }, { name: "b", values: "5,5,5" }]);
    expect(b[0].name).toBe("b");
    expect(b[1].vsBest).toBeCloseTo(2.4);
  });
});
