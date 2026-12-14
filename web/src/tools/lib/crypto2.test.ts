import { describe, expect, it } from "vitest";
import { bcryptRaw, bcryptBase64Decode, bcryptVerify, decryptText, encryptText, entropyToMnemonic, mnemonicToEntropy, mnemonicToSeed, piWords, rsaKeyPair } from "./crypto2";

describe("bcrypt", () => {
  it("beginwaarden van pi", () => {
    const pi = piWords();
    expect(pi[0]).toBe(0x243f6a88);
    expect(pi[17]).toBe(0x8979fb1b);
    expect(pi[18]).toBe(0xd1310ba6);
    expect(pi[1041]).toBe(0x3ac372e6);
  });
  it("testvectoren (OpenBSD, en python-bcrypt)", () => {
    const salt = bcryptBase64Decode("CCCCCCCCCCCCCCCCCCCCC.", 16);
    expect(bcryptRaw("U*U", salt, 5, "2a")).toBe("$2a$05$CCCCCCCCCCCCCCCCCCCCC.E5YPO9kmyuRGyh0XouQYb4YMJKvyOeW");
    expect(bcryptVerify("wachtwoord", "$2b$04$abcdefghijklmnopqrstuuzgIdprmCfpWS7vAMKSlI0AEJh84l9BK")).toBe(true);
    expect(bcryptVerify("fout", "$2b$04$abcdefghijklmnopqrstuuzgIdprmCfpWS7vAMKSlI0AEJh84l9BK")).toBe(false);
    expect(bcryptVerify("x", "geen hash")).toBeNull();
  });
});

describe("versleutelen", () => {
  it("heen en terug, en een fout wachtwoord faalt", async () => {
    const c = await encryptText("geheim bericht", "pw");
    expect(await decryptText(c, "pw")).toBe("geheim bericht");
    await expect(decryptText(c, "fout")).rejects.toThrow();
  });
});

describe("RSA", () => {
  it("maakt PEM", async () => {
    const k = await rsaKeyPair(2048);
    expect(k.publicPem).toMatch(/^-----BEGIN PUBLIC KEY-----\n/);
    expect(k.privatePem).toMatch(/-----END PRIVATE KEY-----\n$/);
  });
});

describe("BIP39", () => {
  it("de vector van Trezor", async () => {
    const m = entropyToMnemonic(new Uint8Array(16));
    expect(m).toBe("abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about");
    expect(mnemonicToEntropy(m)).toEqual(new Uint8Array(16));
    expect(mnemonicToEntropy(m.replace("about", "abandon"))).toBeNull();
    expect((await mnemonicToSeed(m, "TREZOR")).slice(0, 32)).toBe("c55257c360c07c72029aebc1b53c05ed");
  });
});
