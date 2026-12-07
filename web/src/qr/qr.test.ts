import { describe, expect, it } from "vitest";
import { build, escV, escWifi, fileStem, icsTime, normalizeUrl } from "./content";
import { contrast, DEFAULT_STYLE, inEye, logoBox, toSvg } from "./render";

describe("inhoud van een QR-code (plugin qr-codes)", () => {
  it("link: zonder schema komt er https:// voor", () => {
    expect(normalizeUrl("media.jbogaert.be")).toBe("https://media.jbogaert.be");
    expect(build("url", { url: "mailto:a@b.be" })).toBe("mailto:a@b.be");
    expect(build("url", { url: "  " })).toBe("");
  });

  it("wifi: tekens escapen, open netwerk zonder wachtwoord, verborgen", () => {
    expect(escWifi('a;b,c:d"e\\')).toBe(String.raw`a\;b\,c\:d\"e\\`);
    expect(build("wifi", { ssid: "Thuis;5G", pass: "p:w", sec: "WPA" })).toBe(String.raw`WIFI:T:WPA;S:Thuis\;5G;P:p\:w;;`);
    expect(build("wifi", { ssid: "Gast", pass: "x", sec: "nopass", hidden: "1" })).toBe("WIFI:T:nopass;S:Gast;H:true;;");
    expect(build("wifi", { ssid: "" })).toBe("");
  });

  it("contact: vCard 3.0 met CRLF en escapes", () => {
    const v = build("contact", { first: "Jan", last: "Peeters", org: "Bogaert, BV", mobile: "+32 470 12 34 56", email: "jan@ex.be", city: "Gent" });
    const lines = v.split("\r\n");
    expect(lines[0]).toBe("BEGIN:VCARD");
    expect(lines).toContain("N:Peeters;Jan;;;");
    expect(lines).toContain("FN:Jan Peeters");
    expect(lines).toContain("ORG:Bogaert\\, BV");
    expect(lines).toContain("TEL;TYPE=CELL:+32470123456");
    expect(lines).toContain("ADR;TYPE=WORK:;;;Gent;;;");
    expect(lines.at(-1)).toBe("END:VCARD");
    expect(build("contact", {})).toBe("");
    expect(escV("a\nb;c")).toBe(String.raw`a\nb\;c`);
  });

  it("e-mail, sms, telefoon, locatie", () => {
    expect(build("email", { to: "a@b.be", subject: "Hallo daar", body: "x&y" })).toBe("mailto:a@b.be?subject=Hallo%20daar&body=x%26y");
    expect(build("sms", { number: "0470 11 22 33", message: "Hoi" })).toBe("SMSTO:0470112233:Hoi");
    expect(build("phone", { number: "+32 9 123 45 67" })).toBe("tel:+3291234567");
    expect(build("geo", { lat: "51,05", lon: "3.72" })).toBe("geo:51.05,3.72");
    expect(build("geo", { lat: "95", lon: "3" })).toBe("");
  });

  it("afspraak: VEVENT met lokale tijd", () => {
    expect(icsTime("2026-12-24T18:30")).toBe("20261224T183000");
    expect(icsTime("2026-12-24")).toBe("20261224");
    const e = build("event", { title: "Kerst", start: "2026-12-24T18:30", end: "2026-12-24T23:00", location: "Gent" });
    expect(e.split("\r\n")).toEqual(["BEGIN:VEVENT", "SUMMARY:Kerst", "DTSTART:20261224T183000", "DTEND:20261224T230000", "LOCATION:Gent", "END:VEVENT"]);
    expect(build("event", { title: "x" })).toBe("");
  });

  it("bestandsnaam", () => {
    expect(fileStem("url", { url: "https://Média.be/x" })).toBe("qr-url-media-be-x");
    expect(fileStem("sms", {})).toBe("qr-sms");
  });
});

describe("tekenen (render.ts)", () => {
  const rows = Array.from({ length: 21 }, (_, y) => Array.from({ length: 21 }, (_, x) => ((x + y) % 2 ? "1" : "0")).join(""));

  it("ogen en logovlak", () => {
    expect(inEye(0, 0, 21) && inEye(20, 6, 21) && inEye(6, 20, 21)).toBe(true);
    expect(inEye(20, 20, 21)).toBe(false);
    expect(logoBox(21, 0.22)).toEqual({ from: 8, to: 13 });
    expect(logoBox(25, 0.5)).toEqual({ from: 8, to: 17 });
  });

  it("SVG: maat, rand in de viewBox, doorzichtig zonder achtergrond", () => {
    const svg = toSvg(rows, DEFAULT_STYLE, 1024);
    expect(svg).toContain('width="1024" height="1024" viewBox="0 0 29 29"');
    expect(svg).toContain('<rect width="29" height="29" fill="#ffffff"/>');
    const clear = toSvg(rows, { ...DEFAULT_STYLE, bg: "", margin: 0 }, 100);
    expect(clear).toContain('viewBox="0 0 21 21"');
    expect(clear).not.toContain('fill="#ffffff"');
  });

  it("geen modules onder het logo; een slechte kleur wordt zwart", () => {
    const withLogo = toSvg(rows, { ...DEFAULT_STYLE, logo: "data:image/png;base64,AAAA", fg: "red;x" }, 512);
    expect(withLogo).toContain("<image href=\"data:image/png;base64,AAAA\"");
    expect(withLogo).not.toContain("M10 10h1v1h-1Z");
    expect(withLogo).toContain('fill="#000000"');
    expect(toSvg(rows, DEFAULT_STYLE)).toContain("M10 11h1v1h-1Z");
  });

  it("stijlen: rondjes en afgerond tekenen bogen", () => {
    expect(toSvg(rows, { ...DEFAULT_STYLE, dots: "dots" })).toContain("a0.42 0.42");
    expect(toSvg(rows, { ...DEFAULT_STYLE, dots: "rounded", eyes: "circle" })).toContain("<circle");
  });

  it("contrast", () => {
    expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 0);
    expect(contrast("#777777", "#888888")).toBeLessThan(3);
  });
});
