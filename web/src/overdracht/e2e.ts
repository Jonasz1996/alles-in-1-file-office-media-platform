// Eind-tot-eind-versleuteling voor Overdracht (plugin overdracht, docs/overdracht.md), zoals
// in Gokapi: de browser versleutelt de inhoud en de namen met AES-256-GCM; de sleutel staat
// alleen in het #-deel van de link (dat stuurt een browser nooit naar de server). De server
// bewaart alleen versleutelde bytes en een versleutelde lijst met namen (e2e_meta).
//
// Formaat van een bestand: "ODE1" + 8 willekeurige bytes (12 bytes kop), daarna stukken van
// 1 MiB klare tekst, elk versleuteld met iv = die 8 bytes + het volgnummer (32 bits) en als
// extra gegevens 1 byte: 1 voor het laatste stuk, anders 0 (een afgeknipt bestand valt zo op).
// Elk stuk wordt 16 bytes langer (de GCM-tag). Een leeg bestand is één leeg stuk.

export const PLAIN_CHUNK = 1024 * 1024;
const TAG = 16;
export const ENC_CHUNK = PLAIN_CHUNK + TAG;
const MAGIC = [0x4f, 0x44, 0x45, 0x31]; // "ODE1"
export const HEADER = 12;
export const SUFFIX = ".e2e";

function b64url(bytes: Uint8Array): string {
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function fromB64url(text: string): Uint8Array<ArrayBuffer> {
  const s = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}

export async function newKey(): Promise<{ key: CryptoKey; text: string }> {
  const raw = crypto.getRandomValues(new Uint8Array(32));
  return { key: await importKey(b64url(raw)), text: b64url(raw) };
}

export async function importKey(text: string): Promise<CryptoKey> {
  const raw = fromB64url(text);
  if (raw.length !== 32) throw new Error("Ongeldige sleutel");
  return crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt"]);
}

/** De sleutel uit het #-deel van een link ("#k=..."), of null. */
export function keyFromHash(hash: string): string | null {
  const m = /(?:^#|&)k=([A-Za-z0-9_-]{43})/.exec(hash);
  return m ? m[1] : null;
}

/** Aantal stukken voor zoveel bytes klare tekst (minstens één). */
export function chunks(plainSize: number): number {
  return Math.max(1, Math.ceil(plainSize / PLAIN_CHUNK));
}

export function encryptedSize(plainSize: number): number {
  return HEADER + chunks(plainSize) * TAG + plainSize;
}

export function plainSize(encSize: number): number {
  const n = Math.max(1, Math.ceil((encSize - HEADER) / ENC_CHUNK));
  return encSize - HEADER - n * TAG;
}

function iv(fileId: Uint8Array, index: number): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(12);
  out.set(fileId, 0);
  new DataView(out.buffer).setUint32(8, index);
  return out;
}

const flag = (last: boolean) => new Uint8Array([last ? 1 : 0]);

async function seal(key: CryptoKey, fileId: Uint8Array, index: number, plain: ArrayBuffer, last: boolean): Promise<Uint8Array> {
  return new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv: iv(fileId, index), additionalData: flag(last) }, key, plain));
}

/** Een stuk van een upload: alleen het bereik, de bytes komen pas bij het versturen (async). */
export class RangeBlob extends Blob {
  constructor(
    readonly source: EncryptedFile,
    readonly from: number,
    readonly to: number,
  ) {
    super([]);
  }

  override get size(): number {
    return this.to - this.from;
  }
}

/**
 * Een bestand dat versleuteld geüpload wordt. Gedraagt zich voor uploadFile als een File (naam,
 * grootte, slice); de versleuteling gebeurt stuk per stuk bij het versturen (bytes()).
 */
export class EncryptedFile {
  readonly size: number;
  readonly lastModified: number;
  readonly type = "application/octet-stream";
  private readonly header: Uint8Array;
  private readonly fileId: Uint8Array;
  private cache: { index: number; data: Uint8Array } | null = null;

  constructor(
    readonly plain: File,
    private readonly key: CryptoKey,
    readonly name: string,
  ) {
    this.size = encryptedSize(plain.size);
    this.lastModified = plain.lastModified;
    this.fileId = crypto.getRandomValues(new Uint8Array(8));
    this.header = new Uint8Array(HEADER);
    this.header.set(MAGIC, 0);
    this.header.set(this.fileId, 4);
  }

  slice(from = 0, to = this.size): Blob {
    return new RangeBlob(this, Math.max(0, from), Math.min(this.size, to));
  }

  private async chunk(index: number): Promise<Uint8Array> {
    if (this.cache?.index === index) return this.cache.data;
    const n = chunks(this.plain.size);
    const start = index * PLAIN_CHUNK;
    const plain = await this.plain.slice(start, Math.min(this.plain.size, start + PLAIN_CHUNK)).arrayBuffer();
    const data = await seal(this.key, this.fileId, index, plain, index === n - 1);
    this.cache = { index, data };
    return data;
  }

  /** De versleutelde bytes van from tot to. */
  async bytes(from: number, to: number): Promise<Blob> {
    const parts: BlobPart[] = [];
    let pos = from;
    if (pos < HEADER) {
      parts.push(this.header.slice(pos, Math.min(to, HEADER)));
      pos = HEADER;
    }
    while (pos < to) {
      const index = Math.floor((pos - HEADER) / ENC_CHUNK);
      const start = HEADER + index * ENC_CHUNK;
      const enc = await this.chunk(index);
      const end = Math.min(enc.length, to - start);
      parts.push(enc.slice(pos - start, end));
      pos = start + end;
    }
    return new Blob(parts as BlobPart[]);
  }
}

/** Bytes die binnenkomen in stukken; take(n) haalt er de eerste n af zonder alles te kopiëren. */
class Queue {
  private parts: Uint8Array[] = [];
  length = 0;

  push(part: Uint8Array): void {
    this.parts.push(part);
    this.length += part.length;
  }

  take(n: number): Uint8Array<ArrayBuffer> {
    const out = new Uint8Array(n);
    let at = 0;
    while (at < n) {
      const head = this.parts[0];
      const use = Math.min(head.length, n - at);
      out.set(head.subarray(0, use), at);
      at += use;
      if (use === head.length) this.parts.shift();
      else this.parts[0] = head.subarray(use);
    }
    this.length -= n;
    return out;
  }
}

/** Ontsleutelt een versleuteld bestand terwijl het binnenkomt; write krijgt de klare stukken. */
export async function decryptStream(
  key: CryptoKey,
  body: ReadableStream<Uint8Array>,
  encSize: number,
  write: (part: Uint8Array) => Promise<void> | void,
  onProgress?: (done: number) => void,
): Promise<void> {
  const total = Math.max(1, Math.ceil((encSize - HEADER) / ENC_CHUNK));
  const reader = body.getReader();
  const queue = new Queue();
  let fileId: Uint8Array | null = null;
  let index = 0;
  let received = 0;
  const drain = async (final: boolean) => {
    if (!fileId) {
      if (queue.length < HEADER) return;
      const header = queue.take(HEADER);
      if (MAGIC.some((b, i) => header[i] !== b)) throw new Error("Geen versleuteld bestand");
      fileId = header.slice(4);
    }
    while (index < total && (queue.length >= ENC_CHUNK || final)) {
      const last = index === total - 1;
      const piece = queue.take(Math.min(ENC_CHUNK, queue.length));
      const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv: iv(fileId, index), additionalData: flag(last) }, key, piece);
      index++;
      await write(new Uint8Array(plain));
    }
  };
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    received += value.length;
    queue.push(value);
    await drain(false);
    onProgress?.(received / Math.max(1, encSize));
  }
  await drain(true);
  if (index !== total || queue.length) throw new Error("Het bestand is onvolledig");
}

// --- de lijst met echte namen (e2e_meta) ----------------------------------------------------

export interface E2eEntry {
  /** Pad met de echte naam ("Vakantie/dag 1/foto.jpg") */
  path: string;
  size: number;
  type: string;
}

export type Manifest = Record<string, E2eEntry>;

export async function sealManifest(key: CryptoKey, manifest: Manifest): Promise<string> {
  const ivBytes = crypto.getRandomValues(new Uint8Array(12));
  const data = new TextEncoder().encode(JSON.stringify(manifest));
  const enc = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv: ivBytes }, key, data));
  const out = new Uint8Array(12 + enc.length);
  out.set(ivBytes, 0);
  out.set(enc, 12);
  return b64url(out);
}

export async function openManifest(key: CryptoKey, text: string | null | undefined): Promise<Manifest> {
  if (!text) return {};
  const raw = fromB64url(text);
  const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv: raw.slice(0, 12) }, key, raw.slice(12));
  const parsed = JSON.parse(new TextDecoder().decode(plain)) as unknown;
  return parsed && typeof parsed === "object" ? (parsed as Manifest) : {};
}

/** Een willekeurige opslagnaam voor een versleuteld bestand ("k3f9...e2e"). */
export function storedName(): string {
  return b64url(crypto.getRandomValues(new Uint8Array(12))) + SUFFIX;
}

// --- de sleutel van de eigenaar, in deze browser --------------------------------------------

const STORE = "overdracht-e2e:";

export function rememberKey(transferId: string, text: string): void {
  try {
    localStorage.setItem(STORE + transferId, text);
  } catch {
    /* opslag uit: de eigenaar moet de link zelf bewaren */
  }
}

export function storedKey(transferId: string): string | null {
  try {
    return localStorage.getItem(STORE + transferId);
  } catch {
    return null;
  }
}
