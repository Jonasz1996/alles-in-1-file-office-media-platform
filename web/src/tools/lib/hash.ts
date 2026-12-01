// Hashes zelf gerekend, zonder bibliotheek en zonder crypto.subtle: die bestaat alleen op https,
// en het platform draait in het LAN ook op gewoon http (poort 80). MD5, SHA-1, SHA-256 en SHA-512
// op bytes, met HMAC erbovenop. Getest tegen de bekende testvectoren (hash.test.ts).

export type HashName = "md5" | "sha1" | "sha256" | "sha512";
export const HASHES: readonly HashName[] = ["md5", "sha1", "sha256", "sha512"];

export function hex(bytes: Uint8Array): string {
  let s = "";
  for (const b of bytes) s += b.toString(16).padStart(2, "0");
  return s;
}

export function utf8(text: string): Uint8Array {
  return new TextEncoder().encode(text);
}

/** De berichtlengte in bits, achteraan; big-endian (SHA) of little-endian (MD5). */
function pad(data: Uint8Array, block: number, lenBytes: number, little: boolean): Uint8Array {
  const total = Math.ceil((data.length + 1 + lenBytes) / block) * block;
  const out = new Uint8Array(total);
  out.set(data);
  out[data.length] = 0x80;
  let bits = BigInt(data.length) * 8n;
  for (let i = 0; i < 8; i++) {
    const at = little ? total - lenBytes + i : total - 1 - i;
    out[at] = Number(bits & 0xffn);
    bits >>= 8n;
  }
  return out;
}

const rotl = (x: number, n: number) => (x << n) | (x >>> (32 - n));
const rotr = (x: number, n: number) => (x >>> n) | (x << (32 - n));

// --- MD5 ---

const MD5_S = [7, 12, 17, 22, 5, 9, 14, 20, 4, 11, 16, 23, 6, 10, 15, 21];
let md5K: Int32Array | null = null;

function md5(data: Uint8Array): Uint8Array {
  if (!md5K) {
    md5K = new Int32Array(64);
    for (let i = 0; i < 64; i++) md5K[i] = Math.floor(Math.abs(Math.sin(i + 1)) * 2 ** 32) | 0;
  }
  const K = md5K;
  const m = pad(data, 64, 8, true);
  const v = new DataView(m.buffer);
  let a0 = 0x67452301,
    b0 = 0xefcdab89 | 0,
    c0 = 0x98badcfe | 0,
    d0 = 0x10325476;
  const w = new Int32Array(16);
  for (let off = 0; off < m.length; off += 64) {
    for (let i = 0; i < 16; i++) w[i] = v.getInt32(off + i * 4, true);
    let a = a0,
      b = b0,
      c = c0,
      d = d0;
    for (let i = 0; i < 64; i++) {
      let f: number, g: number;
      const r = i >> 4;
      if (r === 0) {
        f = (b & c) | (~b & d);
        g = i;
      } else if (r === 1) {
        f = (d & b) | (~d & c);
        g = (5 * i + 1) & 15;
      } else if (r === 2) {
        f = b ^ c ^ d;
        g = (3 * i + 5) & 15;
      } else {
        f = c ^ (b | ~d);
        g = (7 * i) & 15;
      }
      const tmp = d;
      d = c;
      c = b;
      b = (b + rotl((a + f + K[i] + w[g]) | 0, MD5_S[(r << 2) | (i & 3)])) | 0;
      a = tmp;
    }
    a0 = (a0 + a) | 0;
    b0 = (b0 + b) | 0;
    c0 = (c0 + c) | 0;
    d0 = (d0 + d) | 0;
  }
  const out = new Uint8Array(16);
  const ov = new DataView(out.buffer);
  [a0, b0, c0, d0].forEach((x, i) => ov.setInt32(i * 4, x, true));
  return out;
}

// --- SHA-1 ---

function sha1(data: Uint8Array): Uint8Array {
  const m = pad(data, 64, 8, false);
  const v = new DataView(m.buffer);
  const h = [0x67452301, 0xefcdab89 | 0, 0x98badcfe | 0, 0x10325476, 0xc3d2e1f0 | 0];
  const w = new Int32Array(80);
  for (let off = 0; off < m.length; off += 64) {
    for (let i = 0; i < 16; i++) w[i] = v.getInt32(off + i * 4);
    for (let i = 16; i < 80; i++) w[i] = rotl(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1);
    let [a, b, c, d, e] = h;
    for (let i = 0; i < 80; i++) {
      let f: number, k: number;
      if (i < 20) {
        f = (b & c) | (~b & d);
        k = 0x5a827999;
      } else if (i < 40) {
        f = b ^ c ^ d;
        k = 0x6ed9eba1;
      } else if (i < 60) {
        f = (b & c) | (b & d) | (c & d);
        k = 0x8f1bbcdc | 0;
      } else {
        f = b ^ c ^ d;
        k = 0xca62c1d6 | 0;
      }
      const tmp = (rotl(a, 5) + f + e + k + w[i]) | 0;
      e = d;
      d = c;
      c = rotl(b, 30);
      b = a;
      a = tmp;
    }
    h[0] = (h[0] + a) | 0;
    h[1] = (h[1] + b) | 0;
    h[2] = (h[2] + c) | 0;
    h[3] = (h[3] + d) | 0;
    h[4] = (h[4] + e) | 0;
  }
  const out = new Uint8Array(20);
  const ov = new DataView(out.buffer);
  h.forEach((x, i) => ov.setInt32(i * 4, x));
  return out;
}

// --- SHA-256 ---

let k256: Int32Array | null = null;

/** De eerste 32 bits van de breukdelen van de derde- of tweedemachtswortels van de priemgetallen. */
function primes(n: number): number[] {
  const out: number[] = [];
  for (let c = 2; out.length < n; c++) if (out.every((p) => c % p !== 0)) out.push(c);
  return out;
}

function sha256(data: Uint8Array): Uint8Array {
  if (!k256) k256 = Int32Array.from(primes(64), (p) => Math.floor((Math.cbrt(p) % 1) * 2 ** 32) | 0);
  const K = k256;
  const m = pad(data, 64, 8, false);
  const v = new DataView(m.buffer);
  const h = Int32Array.from(primes(8), (p) => Math.floor((Math.sqrt(p) % 1) * 2 ** 32) | 0);
  const w = new Int32Array(64);
  for (let off = 0; off < m.length; off += 64) {
    for (let i = 0; i < 16; i++) w[i] = v.getInt32(off + i * 4);
    for (let i = 16; i < 64; i++) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) | 0;
    }
    let [a, b, c, d, e, f, g, hh] = h;
    for (let i = 0; i < 64; i++) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const t1 = (hh + S1 + ch + K[i] + w[i]) | 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (S0 + maj) | 0;
      hh = g;
      g = f;
      f = e;
      e = (d + t1) | 0;
      d = c;
      c = b;
      b = a;
      a = (t1 + t2) | 0;
    }
    [a, b, c, d, e, f, g, hh].forEach((x, i) => {
      h[i] = (h[i] + x) | 0;
    });
  }
  const out = new Uint8Array(32);
  const ov = new DataView(out.buffer);
  h.forEach((x, i) => ov.setInt32(i * 4, x));
  return out;
}

// --- SHA-512 (met BigInt: trager, maar klein en juist) ---

const M64 = (1n << 64n) - 1n;
let k512: bigint[] | null = null;
let h512: bigint[] | null = null;

/** De eerste 64 bits van het breukdeel van een wortel, exact met BigInt (Newton). */
function fracRoot(p: number, root: 2 | 3): bigint {
  const scale = 1n << 64n;
  // de wortel van p * 2^(64*root), naar beneden afgerond
  const target = BigInt(p) * scale ** BigInt(root);
  let x = BigInt(Math.floor(Math.pow(p, 1 / root))) * scale;
  for (let i = 0; i < 100; i++) {
    const next = root === 2 ? (x + target / x) / 2n : (2n * x + target / (x * x)) / 3n;
    if (next === x) break;
    x = next;
  }
  while (x ** BigInt(root) > target) x -= 1n;
  while ((x + 1n) ** BigInt(root) <= target) x += 1n;
  return x & M64;
}

const rotr64 = (x: bigint, n: bigint) => ((x >> n) | (x << (64n - n))) & M64;

function sha512(data: Uint8Array): Uint8Array {
  if (!k512) k512 = primes(80).map((p) => fracRoot(p, 3));
  if (!h512) h512 = primes(8).map((p) => fracRoot(p, 2));
  const K = k512;
  const m = pad(data, 128, 16, false);
  const v = new DataView(m.buffer);
  const h = [...h512];
  const w: bigint[] = new Array(80);
  for (let off = 0; off < m.length; off += 128) {
    for (let i = 0; i < 16; i++) w[i] = v.getBigUint64(off + i * 8);
    for (let i = 16; i < 80; i++) {
      const s0 = rotr64(w[i - 15], 1n) ^ rotr64(w[i - 15], 8n) ^ (w[i - 15] >> 7n);
      const s1 = rotr64(w[i - 2], 19n) ^ rotr64(w[i - 2], 61n) ^ (w[i - 2] >> 6n);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) & M64;
    }
    let [a, b, c, d, e, f, g, hh] = h;
    for (let i = 0; i < 80; i++) {
      const S1 = rotr64(e, 14n) ^ rotr64(e, 18n) ^ rotr64(e, 41n);
      const ch = (e & f) ^ (~e & M64 & g);
      const t1 = (hh + S1 + ch + K[i] + w[i]) & M64;
      const S0 = rotr64(a, 28n) ^ rotr64(a, 34n) ^ rotr64(a, 39n);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (S0 + maj) & M64;
      hh = g;
      g = f;
      f = e;
      e = (d + t1) & M64;
      d = c;
      c = b;
      b = a;
      a = (t1 + t2) & M64;
    }
    [a, b, c, d, e, f, g, hh].forEach((x, i) => {
      h[i] = (h[i] + x) & M64;
    });
  }
  const out = new Uint8Array(64);
  const ov = new DataView(out.buffer);
  h.forEach((x, i) => ov.setBigUint64(i * 8, x));
  return out;
}

const FNS: Record<HashName, { fn: (d: Uint8Array) => Uint8Array; block: number }> = {
  md5: { fn: md5, block: 64 },
  sha1: { fn: sha1, block: 64 },
  sha256: { fn: sha256, block: 64 },
  sha512: { fn: sha512, block: 128 },
};

export function digest(name: HashName, data: Uint8Array): Uint8Array {
  return FNS[name].fn(data);
}

/** HMAC (RFC 2104) met een van de hashes hierboven. */
export function hmac(name: HashName, key: Uint8Array, data: Uint8Array): Uint8Array {
  const { fn, block } = FNS[name];
  let k = key.length > block ? fn(key) : key;
  const padded = new Uint8Array(block);
  padded.set(k);
  k = padded;
  const inner = new Uint8Array(block + data.length);
  const outer = new Uint8Array(block);
  for (let i = 0; i < block; i++) {
    inner[i] = k[i] ^ 0x36;
    outer[i] = k[i] ^ 0x5c;
  }
  inner.set(data, block);
  const ih = fn(inner);
  const o = new Uint8Array(block + ih.length);
  o.set(outer);
  o.set(ih, block);
  return fn(o);
}
