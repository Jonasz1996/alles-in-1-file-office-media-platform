import { describe, expect, it } from "vitest";
import { creationOptions, fromB64url, toB64url } from "./webauthn";

describe("passkeys: base64url", () => {
  it("heen en terug zonder opvulling", () => {
    for (const len of [0, 1, 2, 3, 31, 32, 65]) {
      const bytes = new Uint8Array(len).map((_, i) => (i * 37 + 251) % 256);
      const text = toB64url(bytes.buffer);
      expect(text).not.toMatch(/[+/=]/);
      expect(new Uint8Array(fromB64url(text))).toEqual(bytes);
    }
  });

  it("zet de binaire velden van de server om", () => {
    const opts = creationOptions({
      challenge: "AQID",
      rp: { id: "localhost", name: "Platform" },
      user: { id: "BAU", name: "jonas", displayName: "Jonas" },
      pubKeyCredParams: [{ type: "public-key", alg: -7 }],
      excludeCredentials: [{ type: "public-key", id: "Bg" }],
    });
    expect(new Uint8Array(opts.challenge as ArrayBuffer)).toEqual(new Uint8Array([1, 2, 3]));
    expect(new Uint8Array(opts.user.id as ArrayBuffer)).toEqual(new Uint8Array([4, 5]));
    expect(new Uint8Array(opts.excludeCredentials![0].id as ArrayBuffer)).toEqual(new Uint8Array([6]));
  });
});
