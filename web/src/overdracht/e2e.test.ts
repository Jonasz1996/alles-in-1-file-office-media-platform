// Eind-tot-eind-versleuteling van Overdracht: in stukken versleutelen (zoals tus ze vraagt) en
// als stroom ontsleutelen geeft hetzelfde bestand; aanpassen of afknippen valt op.
import { describe, expect, it } from "vitest";
import {
  decryptStream,
  EncryptedFile,
  encryptedSize,
  keyFromHash,
  newKey,
  openManifest,
  PLAIN_CHUNK,
  plainSize,
  RangeBlob,
  sealManifest,
} from "./e2e";

function data(n: number): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(n);
  for (let i = 0; i < n; i++) out[i] = (i * 31 + 7) & 0xff;
  return out;
}

/** Versleutelt zoals de upload: in stukken van `step` bytes via slice() en bytes(). */
async function encrypt(file: EncryptedFile, step: number): Promise<Uint8Array> {
  const parts: Uint8Array[] = [];
  for (let at = 0; at < file.size; at += step) {
    const range = file.slice(at, at + step) as RangeBlob;
    expect(range).toBeInstanceOf(RangeBlob);
    parts.push(new Uint8Array(await (await range.source.bytes(range.from, range.to)).arrayBuffer()));
  }
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) {
    out.set(p, at);
    at += p.length;
  }
  return out;
}

function stream(bytes: Uint8Array, piece = 70_000): ReadableStream<Uint8Array> {
  let at = 0;
  return new ReadableStream({
    pull(c) {
      if (at >= bytes.length) return c.close();
      c.enqueue(bytes.slice(at, at + piece));
      at += piece;
    },
  });
}

async function decrypt(key: CryptoKey, bytes: Uint8Array): Promise<Uint8Array> {
  const parts: Uint8Array[] = [];
  await decryptStream(key, stream(bytes), bytes.length, (p) => {
    parts.push(p);
  });
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) {
    out.set(p, at);
    at += p.length;
  }
  return out;
}

describe("e2e", () => {
  it.each([0, 5, PLAIN_CHUNK, PLAIN_CHUNK + 1, 2 * PLAIN_CHUNK + 12345])("heen en terug (%i bytes)", async (n) => {
    const { key } = await newKey();
    const plain = data(n);
    const file = new EncryptedFile(new File([plain], "x.bin"), key, "abc.e2e");
    expect(file.size).toBe(encryptedSize(n));
    expect(plainSize(file.size)).toBe(n);
    const enc = await encrypt(file, 700_001);
    expect(enc.length).toBe(file.size);
    const back = await decrypt(key, enc);
    // Byte voor byte zelf vergelijken: toEqual op megabytes is traag
    expect(back.length).toBe(n);
    expect(back.every((b, i) => b === plain[i])).toBe(true);
  });

  it("weigert een aangepast of afgeknipt bestand", async () => {
    const { key } = await newKey();
    const file = new EncryptedFile(new File([data(PLAIN_CHUNK + 10)], "x"), key, "a.e2e");
    const enc = await encrypt(file, file.size);
    const changed = enc.slice();
    changed[100] ^= 1;
    await expect(decrypt(key, changed)).rejects.toThrow();
    // Het laatste stuk weg: het voorlaatste is niet als "laatste" versleuteld
    await expect(decrypt(key, enc.slice(0, 12 + PLAIN_CHUNK + 16))).rejects.toThrow();
  });

  it("namenlijst en sleutel in de link", async () => {
    const { key, text } = await newKey();
    expect(keyFromHash(`#k=${text}`)).toBe(text);
    expect(keyFromHash("#x=1")).toBeNull();
    const sealed = await sealManifest(key, { "a.e2e": { path: "map/foto.jpg", size: 3, type: "image/jpeg" } });
    expect(sealed).not.toContain("foto");
    expect((await openManifest(key, sealed))["a.e2e"].path).toBe("map/foto.jpg");
    const other = (await newKey()).key;
    await expect(openManifest(other, sealed)).rejects.toThrow();
  });
});
