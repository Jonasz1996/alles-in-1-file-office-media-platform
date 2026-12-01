import { describe, expect, it } from "vitest";
import { digest, hex, hmac, utf8 } from "./hash";

describe("hashes (eigen code, zonder crypto.subtle)", () => {
  it("de bekende testvectoren", () => {
    expect(hex(digest("md5", utf8("")))).toBe("d41d8cd98f00b204e9800998ecf8427e");
    expect(hex(digest("md5", utf8("abc")))).toBe("900150983cd24fb0d6963f7d28e17f72");
    expect(hex(digest("sha1", utf8("abc")))).toBe("a9993e364706816aba3e25717850c26c9cd0d89d");
    expect(hex(digest("sha256", utf8("abc")))).toBe(
      "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    );
    expect(hex(digest("sha512", utf8("abc")))).toBe(
      "ddaf35a193617abacc417349ae20413112e6fa4e89a97ea20a9eeee64b55d39a" +
        "2192992a274fc1a836ba3c23a3feebbd454d4423643ce80e2a9ac94fa54ca49f",
    );
  });

  it("langer dan één blok, en utf-8", () => {
    const long = utf8("a".repeat(1000));
    expect(hex(digest("sha256", long))).toBe("41edece42d63e8d9bf515a9ba6932e1c20cbc9f5a5d134645adb5db1b9737ea3");
    expect(hex(digest("md5", utf8("The quick brown fox jumps over the lazy dog")))).toBe("9e107d9d372bb6826bd81d3542a419d6");
    expect(hex(digest("sha512", utf8("")))).toBe(
      "cf83e1357eefb8bdf1542850d66d8007d620e4050b5715dc83f4a921d36ce9ce" +
        "47d0d13c5d85f2b0ff8318d2877eec2f63b931bd47417a81a538327af927da3e",
    );
  });

  it("HMAC (RFC 4231, test 2)", () => {
    expect(hex(hmac("sha256", utf8("Jefe"), utf8("what do ya want for nothing?")))).toBe(
      "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843",
    );
  });
});
