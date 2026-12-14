// Cryptohulpjes uit IT-Tools, zelf gebouwd: bcrypt (Blowfish, OpenBSD-variant $2a/$2b/$2y), tekst
// versleutelen met een wachtwoord (AES-256-GCM, PBKDF2), een RSA-sleutelpaar (WebCrypto) en BIP39
// (geheugenzinnen voor wallets). Alles in de browser.

import { BIP39_WORDS } from "./bip39-words";
import { BLOWFISH_PI } from "./blowfish-data";
import { base64ToBytes, bytesToBase64 } from "./conv";
import { digest, utf8 } from "./hash";
import { say } from "./say";

// --- bcrypt ---------------------------------------------------------------------------------

const BCRYPT_ALPHABET = "./ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
const MAGIC = "OrpheanBeholderScryDoubt";

let PI_WORDS: Uint32Array | null = null;

/** De 1042 beginwoorden (18 P + 4 × 256 S). */
export function piWords(): Uint32Array {
  if (!PI_WORDS) {
    const bytes = base64ToBytes(BLOWFISH_PI);
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    PI_WORDS = new Uint32Array(1042);
    for (let i = 0; i < 1042; i++) PI_WORDS[i] = view.getUint32(i * 4);
  }
  return PI_WORDS;
}

export function bcryptBase64Encode(bytes: Uint8Array, length: number): string {
  let out = "";
  let i = 0;
  while (i < length) {
    let c1 = bytes[i++];
    out += BCRYPT_ALPHABET[(c1 >> 2) & 0x3f];
    c1 = (c1 & 0x03) << 4;
    if (i >= length) {
      out += BCRYPT_ALPHABET[c1 & 0x3f];
      break;
    }
    let c2 = bytes[i++];
    c1 |= (c2 >> 4) & 0x0f;
    out += BCRYPT_ALPHABET[c1 & 0x3f];
    c1 = (c2 & 0x0f) << 2;
    if (i >= length) {
      out += BCRYPT_ALPHABET[c1 & 0x3f];
      break;
    }
    c2 = bytes[i++];
    c1 |= (c2 >> 6) & 0x03;
    out += BCRYPT_ALPHABET[c1 & 0x3f];
    out += BCRYPT_ALPHABET[c2 & 0x3f];
  }
  return out;
}

export function bcryptBase64Decode(text: string, length: number): Uint8Array {
  const value = (ch: string) => {
    const v = BCRYPT_ALPHABET.indexOf(ch);
    if (v < 0) throw new Error(say("bcrypt: ongeldig teken", "bcrypt: invalid character"));
    return v;
  };
  const out: number[] = [];
  let i = 0;
  while (i < text.length - 1 && out.length < length) {
    const c1 = value(text[i++]);
    const c2 = value(text[i++]);
    out.push(((c1 << 2) | ((c2 & 0x30) >> 4)) & 0xff);
    if (out.length >= length || i >= text.length) break;
    const c3 = value(text[i++]);
    out.push((((c2 & 0x0f) << 4) | ((c3 & 0x3c) >> 2)) & 0xff);
    if (out.length >= length || i >= text.length) break;
    const c4 = value(text[i++]);
    out.push((((c3 & 0x03) << 6) | c4) & 0xff);
  }
  return Uint8Array.from(out);
}

class Blowfish {
  P: Uint32Array;
  S: Uint32Array; // 4 × 256 na elkaar

  constructor() {
    const pi = piWords();
    this.P = pi.slice(0, 18);
    this.S = pi.slice(18);
  }

  private f(x: number): number {
    const S = this.S;
    return ((((S[x >>> 24] + S[256 | ((x >>> 16) & 0xff)]) ^ S[512 | ((x >>> 8) & 0xff)]) + S[768 | (x & 0xff)]) >>> 0);
  }

  encrypt(lr: Uint32Array, off: number): void {
    let l = lr[off];
    let r = lr[off + 1];
    const P = this.P;
    l ^= P[0];
    for (let i = 1; i <= 16; i += 2) {
      r ^= this.f(l) ^ P[i];
      l ^= this.f(r) ^ P[i + 1];
    }
    lr[off] = (r ^ P[17]) >>> 0;
    lr[off + 1] = l >>> 0;
  }

  /** Een woord van 32 bits uit data (rond), vanaf pos.at. */
  static word(data: Uint8Array, pos: { at: number }): number {
    let w = 0;
    for (let i = 0; i < 4; i++) {
      w = ((w << 8) | data[pos.at]) >>> 0;
      pos.at = (pos.at + 1) % data.length;
    }
    return w;
  }

  expand(key: Uint8Array, salt?: Uint8Array): void {
    const P = this.P;
    const S = this.S;
    const kp = { at: 0 };
    for (let i = 0; i < 18; i++) P[i] = (P[i] ^ Blowfish.word(key, kp)) >>> 0;
    const lr = new Uint32Array(2);
    const sp = { at: 0 };
    for (let i = 0; i < 18; i += 2) {
      if (salt) {
        lr[0] ^= Blowfish.word(salt, sp);
        lr[1] ^= Blowfish.word(salt, sp);
      }
      this.encrypt(lr, 0);
      P[i] = lr[0];
      P[i + 1] = lr[1];
    }
    for (let i = 0; i < 1024; i += 2) {
      if (salt) {
        lr[0] ^= Blowfish.word(salt, sp);
        lr[1] ^= Blowfish.word(salt, sp);
      }
      this.encrypt(lr, 0);
      S[i] = lr[0];
      S[i + 1] = lr[1];
    }
  }
}

/** bcrypt van password met salt van 16 bytes en kosten (4..31): de hele "$2b$10$..."-tekst. */
export function bcryptRaw(password: string, salt: Uint8Array, cost: number, prefix: "2a" | "2b" | "2y" = "2b"): string {
  if (cost < 4 || cost > 31) throw new Error("bcrypt: kosten 4 tot 31");
  if (salt.length !== 16) throw new Error("bcrypt: salt van 16 bytes");
  const pw = utf8(password);
  const key = new Uint8Array(Math.min(pw.length + 1, 72));
  key.set(pw.subarray(0, Math.min(pw.length, 72)));
  const bf = new Blowfish();
  bf.expand(key, salt);
  const rounds = 2 ** cost;
  for (let i = 0; i < rounds; i++) {
    bf.expand(key);
    bf.expand(salt);
  }
  const magic = utf8(MAGIC);
  const cdata = new Uint32Array(6);
  for (let i = 0; i < 6; i++) cdata[i] = ((magic[i * 4] << 24) | (magic[i * 4 + 1] << 16) | (magic[i * 4 + 2] << 8) | magic[i * 4 + 3]) >>> 0;
  for (let i = 0; i < 64; i++) for (let j = 0; j < 6; j += 2) bf.encrypt(cdata, j);
  const out = new Uint8Array(24);
  for (let i = 0; i < 6; i++) {
    out[i * 4] = cdata[i] >>> 24;
    out[i * 4 + 1] = (cdata[i] >>> 16) & 0xff;
    out[i * 4 + 2] = (cdata[i] >>> 8) & 0xff;
    out[i * 4 + 3] = cdata[i] & 0xff;
  }
  return `$${prefix}$${String(cost).padStart(2, "0")}$${bcryptBase64Encode(salt, 16)}${bcryptBase64Encode(out, 23)}`;
}

export function bcryptHash(password: string, cost = 10): string {
  return bcryptRaw(password, crypto.getRandomValues(new Uint8Array(16)), cost);
}

const BCRYPT_RE = /^\$(2[aby])\$(\d\d)\$([./A-Za-z0-9]{22})([./A-Za-z0-9]{31})$/;

/** Klopt dit wachtwoord bij deze bcrypt-hash? null = geen geldige hash. */
export function bcryptVerify(password: string, hash: string): boolean | null {
  const m = BCRYPT_RE.exec(hash.trim());
  if (!m) return null;
  const cost = Number(m[2]);
  if (cost < 4 || cost > 31) return null;
  const salt = bcryptBase64Decode(m[3], 16);
  return bcryptRaw(password, salt, cost, m[1] as "2a" | "2b" | "2y") === hash.trim();
}

// --- Tekst versleutelen (AES-256-GCM met een wachtwoord) -------------------------------------

/** WebCrypto wil een BufferSource op een gewone ArrayBuffer. */
const bs = (b: Uint8Array): BufferSource => b as BufferSource;

const ITER = 250_000;
const VERSION = 1;

async function aesKey(password: string, salt: Uint8Array, iterations: number): Promise<CryptoKey> {
  const base = await crypto.subtle.importKey("raw", bs(utf8(password)), "PBKDF2", false, ["deriveKey"]);
  return crypto.subtle.deriveKey(
    { name: "PBKDF2", salt: bs(salt), iterations, hash: "SHA-256" },
    base,
    { name: "AES-GCM", length: 256 },
    false,
    ["encrypt", "decrypt"],
  );
}

/** Versleutel tekst: base64 van [versie, salt 16, iv 12, versleuteld]. */
export async function encryptText(text: string, password: string): Promise<string> {
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const key = await aesKey(password, salt, ITER);
  const data = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, bs(utf8(text))));
  const out = new Uint8Array(1 + 16 + 12 + data.length);
  out[0] = VERSION;
  out.set(salt, 1);
  out.set(iv, 17);
  out.set(data, 29);
  return bytesToBase64(out);
}

/** Ontsleutel wat encryptText maakte; een fout wachtwoord of kapotte tekst geeft een Error. */
export async function decryptText(cipher: string, password: string): Promise<string> {
  const bytes = base64ToBytes(cipher.trim());
  if (bytes.length < 29 + 16 || bytes[0] !== VERSION) throw new Error("bad");
  const key = await aesKey(password, bytes.slice(1, 17), ITER);
  const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv: bytes.slice(17, 29) }, key, bytes.slice(29));
  return new TextDecoder().decode(plain);
}

// --- RSA-sleutelpaar --------------------------------------------------------------------------

function pem(label: string, der: ArrayBuffer): string {
  const b64 = bytesToBase64(new Uint8Array(der));
  return `-----BEGIN ${label}-----\n${b64.replace(/(.{64})/g, "$1\n").replace(/\n$/, "")}\n-----END ${label}-----\n`;
}

export async function rsaKeyPair(bits: 2048 | 3072 | 4096): Promise<{ publicPem: string; privatePem: string }> {
  const pair = await crypto.subtle.generateKey(
    { name: "RSASSA-PKCS1-v1_5", modulusLength: bits, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" },
    true,
    ["sign", "verify"],
  );
  const spki = await crypto.subtle.exportKey("spki", pair.publicKey);
  const pkcs8 = await crypto.subtle.exportKey("pkcs8", pair.privateKey);
  return { publicPem: pem("PUBLIC KEY", spki), privatePem: pem("PRIVATE KEY", pkcs8) };
}

// --- BIP39 ------------------------------------------------------------------------------------

let WORDS: string[] | null = null;
export function bip39Words(): string[] {
  WORDS ??= BIP39_WORDS.split(" ");
  return WORDS;
}

/** Entropie (16..32 bytes, veelvoud van 4) naar de woorden (12..24). */
export function entropyToMnemonic(entropy: Uint8Array): string {
  if (entropy.length < 16 || entropy.length > 32 || entropy.length % 4) throw new Error("bip39: 16 tot 32 bytes");
  const hash = digest("sha256", entropy);
  const bits = [...entropy].map((b) => b.toString(2).padStart(8, "0")).join("") + hash[0].toString(2).padStart(8, "0").slice(0, entropy.length / 4);
  const words = bip39Words();
  const out: string[] = [];
  for (let i = 0; i < bits.length; i += 11) out.push(words[parseInt(bits.slice(i, i + 11), 2)]);
  return out.join(" ");
}

export function generateMnemonic(words: 12 | 15 | 18 | 21 | 24 = 12): string {
  return entropyToMnemonic(crypto.getRandomValues(new Uint8Array((words / 3) * 4)));
}

/** Een geheugenzin terug naar de entropie; null als een woord of de controlesom niet klopt. */
export function mnemonicToEntropy(mnemonic: string): Uint8Array | null {
  const list = mnemonic.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (![12, 15, 18, 21, 24].includes(list.length)) return null;
  const words = bip39Words();
  let bits = "";
  for (const w of list) {
    const i = words.indexOf(w);
    if (i < 0) return null;
    bits += i.toString(2).padStart(11, "0");
  }
  const cut = (bits.length / 33) * 32;
  const entropy = new Uint8Array(cut / 8);
  for (let i = 0; i < entropy.length; i++) entropy[i] = parseInt(bits.slice(i * 8, i * 8 + 8), 2);
  return entropyToMnemonic(entropy) === list.join(" ") ? entropy : null;
}

/** De seed (512 bits, hex) bij een geheugenzin en een optionele wachtzin (PBKDF2-HMAC-SHA512). */
export async function mnemonicToSeed(mnemonic: string, passphrase = ""): Promise<string> {
  const norm = (s: string) => s.normalize("NFKD");
  const base = await crypto.subtle.importKey("raw", bs(utf8(norm(mnemonic.trim().split(/\s+/).join(" ")))), "PBKDF2", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", salt: bs(utf8(`mnemonic${norm(passphrase)}`)), iterations: 2048, hash: "SHA-512" }, base, 512);
  return [...new Uint8Array(bits)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
