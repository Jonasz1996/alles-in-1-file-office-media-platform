import { describe, expect, it } from "vitest";
import { crc32, dpiOf, drawStroke, EXPORT_MAX_H, EXPORT_W, exportPlan, inkBounds, type Ink, rasterSize, type Stroke, whiteToAlpha, widthAt, withDpi } from "./pad";
import { clampBox, forServer, moveBox, newBox, resizeBox } from "./place";
import { createWebEid, type Host, LIBRARY_VERSION, missingFrom, WebEidError } from "./webeid";

// --- Web eID ------------------------------------------------------------------------------------

interface FakeHost extends Host {
  sent: Record<string, unknown>[];
  /** Een antwoord zoals de extensie het in het venster zet */
  reply(data: unknown, from?: { source?: unknown; origin?: string }): void;
  /** De klok vooruit */
  tick(ms: number): void;
}

function fakeHost(secure = true): FakeHost {
  let listener: ((e: MessageEvent) => void) | null = null;
  let now = 0;
  let timers: { at: number; fn: () => void; id: number }[] = [];
  let nextId = 1;
  const host: FakeHost = {
    isSecureContext: secure,
    location: { origin: "https://media.example" },
    sent: [],
    postMessage(message) {
      host.sent.push(message as Record<string, unknown>);
    },
    addEventListener(_type, fn) {
      listener = fn;
    },
    removeEventListener() {
      listener = null;
    },
    setTimeout(fn, ms) {
      const id = nextId++;
      timers.push({ at: now + ms, fn, id });
      return id;
    },
    clearTimeout(id) {
      timers = timers.filter((t) => t.id !== id);
    },
    reply(data, from) {
      listener?.({ data, source: from && "source" in from ? from.source : host, origin: from?.origin ?? host.location.origin } as unknown as MessageEvent);
    },
    tick(ms) {
      now += ms;
      for (;;) {
        const due = timers.filter((t) => t.at <= now).sort((a, b) => a.at - b.at)[0];
        if (!due) break;
        timers = timers.filter((t) => t !== due);
        due.fn();
      }
    },
  };
  return host;
}

/** Een client die al lang geladen is (de seconde voor de extensie is voorbij). */
function loaded(host: Host) {
  let clock = 0;
  const client = createWebEid(host, () => clock);
  clock = 10_000;
  return client;
}

/** Wacht tot de beloftes van de client verder kunnen (microtaken). */
const flush = () => new Promise((r) => setTimeout(r, 0));

describe("Web eID zonder hun bibliotheek (ondertekenen/webeid.ts)", () => {
  it("status: wacht een seconde op de extensie, stuurt de versie mee en leest het antwoord", async () => {
    const host = fakeHost();
    let clock = 0;
    const client = createWebEid(host, () => clock);
    const p = client.status();
    await flush();
    expect(host.sent).toEqual([]); // eerst de seconde om te laden
    clock = 1000;
    host.tick(1000);
    await flush();
    expect(host.sent).toEqual([{ action: "web-eid:status", libraryVersion: LIBRARY_VERSION }]);
    host.reply({ action: "web-eid:status-ack" });
    host.tick(3000); // na de ack geen "extensie ontbreekt" meer
    host.reply({ action: "web-eid:status-success", library: LIBRARY_VERSION, extension: "2.6.0", nativeApp: "2.7.0" });
    await expect(p).resolves.toEqual({ library: LIBRARY_VERSION, extension: "2.6.0", nativeApp: "2.7.0" });
  });

  it("status twee keer na elkaar: één vraag aan de extensie, hetzelfde antwoord", async () => {
    const host = fakeHost();
    const client = loaded(host);
    const a = client.status();
    const b = client.status();
    await flush();
    expect(host.sent).toHaveLength(1);
    host.tick(1000);
    await expect(a).rejects.toMatchObject({ code: "ERR_WEBEID_EXTENSION_UNAVAILABLE" });
    await expect(b).rejects.toMatchObject({ code: "ERR_WEBEID_EXTENSION_UNAVAILABLE" });
    // Daarna een nieuwe vraag
    const c = client.status();
    await flush();
    expect(host.sent).toHaveLength(2);
    host.reply({ action: "web-eid:status-ack" });
    host.reply({ action: "web-eid:status-success", extension: "2.6.0", nativeApp: "2.7.0" });
    await expect(c).resolves.toMatchObject({ nativeApp: "2.7.0" });
  });

  it("geen ack binnen een seconde: de extensie ontbreekt", async () => {
    const host = fakeHost();
    const client = loaded(host);
    const p = client.status();
    await flush();
    host.tick(1000);
    const e = await p.catch((x: unknown) => x);
    expect(e).toBeInstanceOf(WebEidError);
    expect((e as WebEidError).code).toBe("ERR_WEBEID_EXTENSION_UNAVAILABLE");
    expect(missingFrom(e)).toBe("extension");
  });

  it("de app ontbreekt, verouderd, kaart onleesbaar, geen https: wat de melding toont", async () => {
    const host = fakeHost();
    const client = loaded(host);
    const p = client.status();
    await flush();
    host.reply({ action: "web-eid:status-ack" });
    host.reply({ action: "web-eid:status-failure", error: { code: "ERR_WEBEID_NATIVE_UNAVAILABLE", message: "no app" } });
    const e = await p.catch((x: unknown) => x);
    expect((e as WebEidError).code).toBe("ERR_WEBEID_NATIVE_UNAVAILABLE");
    expect(missingFrom(e)).toBe("app");
    expect(missingFrom(new WebEidError("ERR_WEBEID_VERSION_MISMATCH", "", { nativeApp: true }))).toBe("update");
    expect(new WebEidError("ERR_WEBEID_VERSION_MISMATCH", "", { nativeApp: true }).requiresUpdate).toEqual({ extension: false, nativeApp: true });
    expect(missingFrom(new WebEidError("ERR_WEBEID_NATIVE_FATAL"))).toBe("card");
    expect(missingFrom(new WebEidError("ERR_WEBEID_USER_CANCELLED"))).toBeNull();
    expect(new WebEidError("iets anders").code).toBe("ERR_WEBEID_UNKNOWN_ERROR");
    expect(missingFrom(new Error("x"))).toBeNull();

    const insecure = loaded(fakeHost(false));
    const i = await insecure.status().catch((x: unknown) => x);
    expect((i as WebEidError).code).toBe("ERR_WEBEID_CONTEXT_INSECURE");
    expect(missingFrom(i)).toBe("https");
  });

  it("antwoorden van een ander venster of een andere oorsprong tellen niet", async () => {
    const host = fakeHost();
    const client = loaded(host);
    const p = client.getSigningCertificate({ lang: "nl" });
    await flush();
    expect(host.sent[0]).toEqual({ action: "web-eid:get-signing-certificate", options: { lang: "nl" }, libraryVersion: LIBRARY_VERSION });
    host.reply({ action: "web-eid:get-signing-certificate-ack" });
    host.reply({ action: "web-eid:get-signing-certificate-success", certificate: "NEP" }, { source: {} });
    host.reply({ action: "web-eid:get-signing-certificate-success", certificate: "NEP" }, { origin: "https://evil.example" });
    host.reply({ action: "other:get-signing-certificate-success", certificate: "NEP" });
    host.reply({
      action: "web-eid:get-signing-certificate-success",
      certificate: "ECHT",
      supportedSignatureAlgorithms: [{ cryptoAlgorithm: "ECC", hashFunction: "SHA-384", paddingScheme: "NONE" }],
    });
    await expect(p).resolves.toEqual({
      certificate: "ECHT",
      supportedSignatureAlgorithms: [{ cryptoAlgorithm: "ECC", hashFunction: "SHA-384", paddingScheme: "NONE" }],
    });
  });

  it("sign: het certificaat, de hash en de hashfunctie gaan mee; twee tegelijk mag niet; de gebruiker breekt af", async () => {
    const host = fakeHost();
    const client = loaded(host);
    await expect(client.sign("", "aGFzaA==", "SHA-256")).rejects.toMatchObject({ code: "ERR_WEBEID_MISSING_PARAMETER" });
    const p = client.sign("Q0VSVA==", "aGFzaA==", "SHA-384", { lang: "nl" });
    await flush();
    expect(host.sent[0]).toEqual({
      action: "web-eid:sign",
      certificate: "Q0VSVA==",
      hash: "aGFzaA==",
      hashFunction: "SHA-384",
      options: { lang: "nl" },
      libraryVersion: LIBRARY_VERSION,
    });
    host.reply({ action: "web-eid:sign-ack" });
    await expect(client.sign("Q0VSVA==", "aGFzaA==", "SHA-384")).rejects.toMatchObject({ code: "ERR_WEBEID_ACTION_PENDING" });
    host.reply({ action: "web-eid:sign-failure", error: { code: "ERR_WEBEID_USER_CANCELLED" } });
    await expect(p).rejects.toMatchObject({ code: "ERR_WEBEID_USER_CANCELLED" });

    // Daarna kan het weer, en de tijdgrens is 1 + 5 s + 2 × de tijd voor de pincode
    const q = client.sign("Q0VSVA==", "aGFzaA==", "SHA-256", { userInteractionTimeout: 10_000 });
    await flush();
    host.reply({ action: "web-eid:sign-ack" });
    host.tick(1000 + 5000 + 2 * 10_000 - 1);
    host.reply({ action: "web-eid:warning", warnings: ["oud"] });
    host.tick(1);
    await expect(q).rejects.toMatchObject({ code: "ERR_WEBEID_ACTION_TIMEOUT" });
  });

  it("sign: de handtekening van de kaart komt terug", async () => {
    const host = fakeHost();
    const client = loaded(host);
    const p = client.sign("Q0VSVA==", "aGFzaA==", "SHA-256");
    await flush();
    host.reply({ action: "web-eid:sign-ack" });
    host.reply({
      action: "web-eid:sign-success",
      signature: "U0lH",
      signatureAlgorithm: { cryptoAlgorithm: "RSA", hashFunction: "SHA-256", paddingScheme: "PKCS1.5" },
    });
    await expect(p).resolves.toEqual({
      signature: "U0lH",
      signatureAlgorithm: { cryptoAlgorithm: "RSA", hashFunction: "SHA-256", paddingScheme: "PKCS1.5" },
    });
    client.close();
  });
});

// --- het tekenvlak ------------------------------------------------------------------------------

// Een PNG van 1 × 1 pixel (zwart, RGBA), zonder pHYs
const TINY = Uint8Array.from(
  atob("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="),
  (c) => c.charCodeAt(0),
);

function chunkTypes(png: Uint8Array): string[] {
  const view = new DataView(png.buffer, png.byteOffset, png.byteLength);
  const out: string[] = [];
  let pos = 8;
  while (pos + 12 <= png.length) {
    const len = view.getUint32(pos);
    const type = String.fromCharCode(...png.subarray(pos + 4, pos + 8));
    const crc = view.getUint32(pos + 8 + len);
    expect(crc32(png.subarray(pos + 4, pos + 8 + len))).toBe(crc);
    out.push(type);
    pos += 12 + len;
  }
  return out;
}

describe("het tekenvlak (ondertekenen/pad.ts)", () => {
  it("crc32 zoals in PNG", () => {
    expect(crc32(new TextEncoder().encode("IEND"))).toBe(0xae426082);
    expect(crc32(new TextEncoder().encode("123456789"))).toBe(0xcbf43926);
  });

  it("600 dpi in de PNG: een pHYs-blok direct na IHDR, met een juiste crc; een oud blok gaat eruit", () => {
    expect(dpiOf(TINY)).toBeNull();
    const png = withDpi(TINY, 600);
    expect(chunkTypes(png)).toEqual(["IHDR", "pHYs", "IDAT", "IEND"]);
    expect(dpiOf(png)).toBe(600);
    const again = withDpi(png, 300);
    expect(chunkTypes(again)).toEqual(["IHDR", "pHYs", "IDAT", "IEND"]);
    expect(dpiOf(again)).toBe(300);
    expect(again.length).toBe(TINY.length + 21);
    expect(() => withDpi(new Uint8Array(40), 600)).toThrow();
  });

  it("de PNG wordt 2400 pixels breed, hooguit 1600 hoog, met wat wit rond de inkt", () => {
    const strokes: Stroke[] = [
      {
        color: "#111",
        points: [
          { x: 100, y: 100, w: 5 },
          { x: 600, y: 250, w: 5 },
        ],
      },
    ];
    const box = inkBounds(strokes)!;
    expect(box).toEqual({ x0: 97.5, y0: 97.5, x1: 602.5, y1: 252.5 });
    const plan = exportPlan(box);
    expect(plan.width).toBe(EXPORT_W);
    expect(plan.height).toBeLessThan(EXPORT_MAX_H);
    expect(plan.x).toBeLessThan(box.x0);
    // Een hoge handtekening: de hoogte begrenst
    const tall = exportPlan({ x0: 0, y0: 0, x1: 100, y1: 300 });
    expect(tall.height).toBe(EXPORT_MAX_H);
    expect(tall.width).toBeLessThan(EXPORT_W);
    expect(inkBounds([])).toBeNull();
    expect(rasterSize(300, 100)).toEqual({ width: EXPORT_W, height: 800 });
    expect(rasterSize(1000, 1000)).toEqual({ width: EXPORT_MAX_H, height: EXPORT_MAX_H });
  });

  it("de dikte: drukgevoelig met een pen, dunner als je snel gaat met muis of vinger", () => {
    const slow = widthAt(5, { pen: false, pressure: 0.5, distance: 1, ms: 16 }, null);
    const fast = widthAt(5, { pen: false, pressure: 0.5, distance: 60, ms: 16 }, null);
    expect(fast).toBeLessThan(slow);
    const light = widthAt(5, { pen: true, pressure: 0.1, distance: 1, ms: 16 }, null);
    const hard = widthAt(5, { pen: true, pressure: 1, distance: 1, ms: 16 }, null);
    expect(hard).toBeGreaterThan(light);
    // Afgevlakt: niet meteen helemaal naar de nieuwe dikte
    const smooth = widthAt(5, { pen: true, pressure: 1, distance: 1, ms: 16 }, light);
    expect(smooth).toBeGreaterThan(light);
    expect(smooth).toBeLessThan(hard);
  });

  it("tekenen: een punt is een rondje, een lijn vloeiende stukjes op de juiste schaal", () => {
    const calls: string[] = [];
    const ctx = {
      lineCap: "butt",
      lineJoin: "miter",
      lineWidth: 1,
      strokeStyle: "",
      fillStyle: "",
      beginPath: () => calls.push("begin"),
      moveTo: (x: number, y: number) => calls.push(`move ${x},${y}`),
      quadraticCurveTo: (cx: number, cy: number, x: number, y: number) => calls.push(`quad ${cx},${cy} ${x},${y}`),
      lineTo: (x: number, y: number) => calls.push(`line ${x},${y}`),
      arc: (x: number, y: number, r: number) => calls.push(`arc ${x},${y} ${r}`),
      fill: () => calls.push("fill"),
      stroke: () => calls.push("stroke"),
    } satisfies Ink;
    drawStroke(ctx, { color: "#123", points: [{ x: 10, y: 20, w: 4 }] }, 2);
    expect(calls).toEqual(["begin", "arc 20,40 4", "fill"]);
    expect(ctx.fillStyle).toBe("#123");
    calls.length = 0;
    drawStroke(ctx, { color: "#123", points: [{ x: 0, y: 0, w: 2 }, { x: 10, y: 0, w: 2 }, { x: 20, y: 10, w: 2 }] }, 1, 0, 0);
    expect(calls).toEqual(["begin", "move 0,0", "quad 0,0 5,0", "stroke", "begin", "move 5,0", "quad 10,0 15,5", "line 20,10", "stroke"]);
    expect(ctx.lineCap).toBe("round");
  });

  it("wit papier wordt doorzichtig, inkt blijft; het vak met de inkt komt terug", () => {
    // 3 × 1: wit, grijs, zwart
    const data = new Uint8ClampedArray([255, 255, 255, 255, 170, 170, 170, 255, 0, 0, 0, 255]);
    const box = whiteToAlpha(data, 3, 1);
    expect(data[3]).toBe(0);
    expect(data[7]).toBeGreaterThan(0);
    expect(data[7]).toBeLessThan(255);
    expect(data[11]).toBe(255);
    expect(box).toEqual({ x0: 1, y0: 0, x1: 3, y1: 1 });
    expect(whiteToAlpha(new Uint8ClampedArray([255, 255, 255, 255]), 1, 1)).toBeNull();
  });
});

// --- plaatsen -------------------------------------------------------------------------------------

describe("de plaats op de pagina (ondertekenen/place.ts)", () => {
  const A4: [number, number] = [595, 842];

  it("een nieuw vak: zoveel cm breed, de verhouding zoals op papier, gecentreerd en binnen de pagina", () => {
    const b = newBox(A4, 0.5, 0.5, 5, 0.4);
    expect(b.w).toBeCloseTo((5 * 72) / 2.54 / 595, 4);
    // Op papier: hoogte / breedte = 0.4
    expect((b.h * 842) / (b.w * 595)).toBeCloseTo(0.4, 4);
    expect(b.x + b.w / 2).toBeCloseTo(0.5, 6);
    // Tegen de rand: blijft binnen de pagina
    const edge = newBox(A4, 0.99, 0.99, 5, 0.4);
    expect(edge.x + edge.w).toBeLessThanOrEqual(1);
    expect(edge.y + edge.h).toBeLessThanOrEqual(1);
    // Een liggende pagina (zoals je hem ziet)
    const land = newBox([842, 595], 0.5, 0.5, 5, 0.4);
    expect((land.h * 595) / (land.w * 842)).toBeCloseTo(0.4, 4);
  });

  it("verplaatsen en groter maken blijven binnen de pagina; met een vaste verhouding blijft die", () => {
    const b = { x: 0.1, y: 0.1, w: 0.2, h: 0.05 };
    expect(moveBox(b, -1, -1)).toMatchObject({ x: 0, y: 0 });
    expect(moveBox(b, 5, 5)).toMatchObject({ x: 0.8, y: 0.95 });
    const r = resizeBox(b, 0.1, 0, A4, 0.4);
    expect(r.w).toBeCloseTo(0.3, 6);
    expect((r.h * 842) / (r.w * 595)).toBeCloseTo(0.4, 4);
    const free = resizeBox(b, 0.1, 0.2, A4, null);
    expect(free).toMatchObject({ w: 0.30000000000000004, h: 0.25 });
    // Niet kleiner dan 2 %
    expect(resizeBox(b, -1, -1, A4, null).w).toBeCloseTo(0.02, 6);
    // Een vak dat onderaan uit de pagina zou groeien met een vaste verhouding: de hoogte past
    const low = resizeBox({ x: 0.1, y: 0.9, w: 0.2, h: 0.05 }, 0.5, 0, A4, 0.4);
    expect(low.y + low.h).toBeLessThanOrEqual(1.0000001);
    expect((low.h * 842) / (low.w * 595)).toBeCloseTo(0.4, 4);
  });

  it("naar de server: afgerond op 4 decimalen, zonder id, binnen de pagina", () => {
    expect(forServer({ id: "p1", page: 2, x: 0.123456, y: -0.1, w: 0.25, h: 0.1 })).toEqual({ page: 2, x: 0.1235, y: 0, w: 0.25, h: 0.1 });
    expect(clampBox({ x: 0.9, y: 0.9, w: 2, h: 0.5 })).toEqual({ x: 0, y: 0.5, w: 1, h: 0.5 });
  });
});
