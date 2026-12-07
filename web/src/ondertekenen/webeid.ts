// Web eID (https://web-eid.eu) zonder hun bibliotheek: dezelfde berichten als web-eid.js 2.2.0
// (MIT) via window.postMessage. De extensie in de browser geeft ze door aan de Web eID-app op de
// pc, en die praat met de kaartlezer; voor de Belgische eID via de eID-software van de overheid
// (de middleware, eid.belgium.be). Elk verzoek krijgt binnen een seconde een "-ack" van de
// extensie (anders is die er niet), daarna "-success" of "-failure" met {error: {code}}.
//
// Alleen antwoorden van dit venster zelf tellen (event.source en event.origin, zoals web-eid.js):
// een ander venster of iframe kan geen antwoord van de kaart nadoen.

export const LIBRARY_VERSION = "2.2.0";
const ACK_MS = 1000;
const NATIVE_MS = 5000;
const USER_MS = 2 * 60 * 1000;
/** De extensie krijgt een seconde om in de pagina te laden (zoals web-eid.js). */
const LOAD_MS = 1000;

/** De foutcodes van Web eID. */
export type WebEidCode =
  | "ERR_WEBEID_EXTENSION_UNAVAILABLE"
  | "ERR_WEBEID_NATIVE_UNAVAILABLE"
  | "ERR_WEBEID_NATIVE_FATAL"
  | "ERR_WEBEID_NATIVE_INVALID_ARGUMENT"
  | "ERR_WEBEID_USER_CANCELLED"
  | "ERR_WEBEID_USER_TIMEOUT"
  | "ERR_WEBEID_ACTION_TIMEOUT"
  | "ERR_WEBEID_ACTION_PENDING"
  | "ERR_WEBEID_CONTEXT_INSECURE"
  | "ERR_WEBEID_VERSION_MISMATCH"
  | "ERR_WEBEID_VERSION_INVALID"
  | "ERR_WEBEID_MISSING_PARAMETER"
  | "ERR_WEBEID_UNKNOWN_ERROR";

const KNOWN: ReadonlySet<string> = new Set<WebEidCode>([
  "ERR_WEBEID_EXTENSION_UNAVAILABLE",
  "ERR_WEBEID_NATIVE_UNAVAILABLE",
  "ERR_WEBEID_NATIVE_FATAL",
  "ERR_WEBEID_NATIVE_INVALID_ARGUMENT",
  "ERR_WEBEID_USER_CANCELLED",
  "ERR_WEBEID_USER_TIMEOUT",
  "ERR_WEBEID_ACTION_TIMEOUT",
  "ERR_WEBEID_ACTION_PENDING",
  "ERR_WEBEID_CONTEXT_INSECURE",
  "ERR_WEBEID_VERSION_MISMATCH",
  "ERR_WEBEID_VERSION_INVALID",
  "ERR_WEBEID_MISSING_PARAMETER",
  "ERR_WEBEID_UNKNOWN_ERROR",
]);

export class WebEidError extends Error {
  readonly code: WebEidCode;
  /** Bij ERR_WEBEID_VERSION_MISMATCH: wat bijgewerkt moet worden */
  readonly requiresUpdate: { extension: boolean; nativeApp: boolean };

  constructor(code: string, message?: string, requiresUpdate?: { extension?: boolean; nativeApp?: boolean }) {
    const known = (KNOWN.has(code) ? code : "ERR_WEBEID_UNKNOWN_ERROR") as WebEidCode;
    super(message || known);
    this.name = "WebEidError";
    this.code = known;
    this.requiresUpdate = { extension: !!requiresUpdate?.extension, nativeApp: !!requiresUpdate?.nativeApp };
  }
}

export interface SignatureAlgorithm {
  cryptoAlgorithm: string;
  hashFunction: string;
  paddingScheme: string;
}

export interface Versions {
  library: string;
  extension: string;
  nativeApp: string;
}

export interface SigningCertificate {
  /** Het certificaat (DER, base64) */
  certificate: string;
  supportedSignatureAlgorithms: SignatureAlgorithm[];
}

export interface Signed {
  /** De handtekening (base64); bij ECDSA r||s zoals de kaart hem geeft */
  signature: string;
  signatureAlgorithm: SignatureAlgorithm;
}

export interface Options {
  /** Taal van de vensters van de Web eID-app ("nl", "en", …) */
  lang?: string;
  userInteractionTimeout?: number;
}

/** Wat de client van het venster gebruikt (in tests een namaak). */
export interface Host {
  readonly isSecureContext: boolean;
  readonly location: { readonly origin: string };
  postMessage(message: unknown, targetOrigin: string): void;
  addEventListener(type: "message", listener: (e: MessageEvent) => void): void;
  removeEventListener(type: "message", listener: (e: MessageEvent) => void): void;
  setTimeout(fn: () => void, ms: number): number;
  clearTimeout(handle: number): void;
}

interface Pending {
  action: string;
  resolve(data: Record<string, unknown>): void;
  reject(e: WebEidError): void;
  ackTimer: number;
  replyTimer: number;
}

type Action = "web-eid:status" | "web-eid:get-signing-certificate" | "web-eid:sign";

export interface WebEid {
  status(): Promise<Versions>;
  getSigningCertificate(options?: Options): Promise<SigningCertificate>;
  sign(certificate: string, hash: string, hashFunction: string, options?: Options): Promise<Signed>;
  /** Niet meer luisteren (tests) */
  close(): void;
}

export function createWebEid(host: Host, now: () => number = () => Date.now()): WebEid {
  const started = now();
  let queue: Pending[] = [];

  const find = (action: string) => queue.find((p) => p.action === action);
  const remove = (action: string) => {
    const p = find(action);
    if (p) host.clearTimeout(p.replyTimer);
    queue = queue.filter((x) => x.action !== action);
  };

  function receive(event: MessageEvent): void {
    if (event.source !== (host as unknown) || event.origin !== host.location.origin) return;
    const data = event.data as { action?: unknown; error?: { code?: unknown; message?: unknown; requiresUpdate?: unknown } } | null;
    if (typeof data?.action !== "string" || !data.action.startsWith("web-eid:")) return;
    const suffix = (["success", "failure", "ack"] as const).find((s) => (data.action as string).endsWith(s));
    const pending = find(data.action.replace(/-success$|-failure$|-ack$/, ""));
    if (!pending || !suffix) return;
    if (suffix === "ack") {
      host.clearTimeout(pending.ackTimer);
    } else if (suffix === "success") {
      remove(pending.action);
      pending.resolve(data as Record<string, unknown>);
    } else {
      remove(pending.action);
      const err = data.error ?? {};
      pending.reject(
        new WebEidError(
          typeof err.code === "string" ? err.code : "ERR_WEBEID_UNKNOWN_ERROR",
          typeof err.message === "string" ? err.message : undefined,
          (err.requiresUpdate ?? undefined) as { extension?: boolean; nativeApp?: boolean } | undefined,
        ),
      );
    }
  }
  host.addEventListener("message", receive);

  async function loaded(): Promise<void> {
    const wait = started + LOAD_MS - now();
    if (wait > 0) await new Promise<void>((done) => host.setTimeout(done, wait));
  }

  async function send(message: { action: Action } & Record<string, unknown>, timeout: number): Promise<Record<string, unknown>> {
    await loaded();
    if (find(message.action)) throw new WebEidError("ERR_WEBEID_ACTION_PENDING");
    if (!host.isSecureContext) throw new WebEidError("ERR_WEBEID_CONTEXT_INSECURE");
    return new Promise((resolve, reject) => {
      const pending: Pending = { action: message.action, resolve, reject, ackTimer: 0, replyTimer: 0 };
      pending.ackTimer = host.setTimeout(() => {
        // Geen "-ack": de extensie is er niet (of staat uit voor deze site)
        host.clearTimeout(pending.replyTimer);
        queue = queue.filter((x) => x !== pending);
        reject(new WebEidError("ERR_WEBEID_EXTENSION_UNAVAILABLE"));
      }, ACK_MS);
      pending.replyTimer = host.setTimeout(() => {
        queue = queue.filter((x) => x !== pending);
        host.clearTimeout(pending.ackTimer);
        reject(new WebEidError("ERR_WEBEID_ACTION_TIMEOUT"));
      }, timeout);
      queue.push(pending);
      host.postMessage({ ...message, libraryVersion: LIBRARY_VERSION }, "*");
    });
  }

  const interaction = (o?: Options) => o?.userInteractionTimeout ?? USER_MS;
  // Twee keer status na elkaar (een pagina die opnieuw kijkt terwijl de vorige vraag nog loopt):
  // hetzelfde antwoord, geen ERR_WEBEID_ACTION_PENDING
  let checking: Promise<Versions> | null = null;

  return {
    status() {
      checking ??= send({ action: "web-eid:status" }, ACK_MS + NATIVE_MS)
        .then((r) => ({ library: String(r.library ?? LIBRARY_VERSION), extension: String(r.extension ?? ""), nativeApp: String(r.nativeApp ?? "") }))
        .finally(() => {
          checking = null;
        });
      return checking;
    },
    async getSigningCertificate(options) {
      const r = await send({ action: "web-eid:get-signing-certificate", options }, ACK_MS + NATIVE_MS + interaction(options) * 2);
      return {
        certificate: String(r.certificate ?? ""),
        supportedSignatureAlgorithms: Array.isArray(r.supportedSignatureAlgorithms) ? (r.supportedSignatureAlgorithms as SignatureAlgorithm[]) : [],
      };
    },
    async sign(certificate, hash, hashFunction, options) {
      if (!certificate || !hash || !hashFunction) throw new WebEidError("ERR_WEBEID_MISSING_PARAMETER");
      const r = await send(
        { action: "web-eid:sign", certificate, hash, hashFunction, options },
        ACK_MS + NATIVE_MS + interaction(options) * 2,
      );
      return { signature: String(r.signature ?? ""), signatureAlgorithm: r.signatureAlgorithm as SignatureAlgorithm };
    },
    close() {
      host.removeEventListener("message", receive);
    },
  };
}

let shared: WebEid | null = null;

/** De client van dit venster (één, zoals web-eid.js). */
export function webEid(): WebEid {
  shared ??= createWebEid(window as unknown as Host);
  return shared;
}

/** Wat er ontbreekt, uit een fout van Web eID: de basis voor de melding met de downloadlinks. */
export type Missing = "https" | "extension" | "app" | "update" | "card" | null;

export function missingFrom(e: unknown): Missing {
  if (!(e instanceof WebEidError)) return null;
  switch (e.code) {
    case "ERR_WEBEID_CONTEXT_INSECURE":
      return "https";
    case "ERR_WEBEID_EXTENSION_UNAVAILABLE":
      return "extension";
    case "ERR_WEBEID_NATIVE_UNAVAILABLE":
      return "app";
    case "ERR_WEBEID_VERSION_MISMATCH":
    case "ERR_WEBEID_VERSION_INVALID":
      return "update";
    case "ERR_WEBEID_NATIVE_FATAL":
      // De app draait, maar kan de kaart niet lezen: meestal ontbreekt de eID-software
      // (middleware) of zit de kaart er niet (goed) in
      return "card";
    default:
      return null;
  }
}
