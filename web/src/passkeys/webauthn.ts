// WebAuthn in de browser (BACKLOG punt 8): de opties van de server (base64url) naar ArrayBuffers
// voor navigator.credentials, en het antwoord terug naar base64url voor de server
// (api/app/routers/passkeys.py).

import { api } from "../api";

type Json = Record<string, unknown>;

export function toB64url(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function fromB64url(text: string): ArrayBuffer {
  const b64 = text.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (text.length % 4)) % 4);
  const raw = atob(b64);
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out.buffer;
}

/** Kan deze browser passkeys (en is de pagina veilig: https of localhost)? */
export function supported(): boolean {
  return typeof window !== "undefined" && window.isSecureContext && "PublicKeyCredential" in window;
}

export interface Passkey {
  id: string;
  name: string;
  created_at: string;
  last_used_at: string | null;
}

export function list(): Promise<Passkey[]> {
  return api.request<Passkey[]>("GET", "/api/v1/auth/passkeys");
}

export function remove(id: string): Promise<void> {
  return api.request<void>("DELETE", `/api/v1/auth/passkeys/${encodeURIComponent(id)}`);
}

/** De opties voor create() met de binaire velden als ArrayBuffer. */
export function creationOptions(pk: Json): PublicKeyCredentialCreationOptions {
  const user = pk.user as Json;
  return {
    ...(pk as unknown as PublicKeyCredentialCreationOptions),
    challenge: fromB64url(pk.challenge as string),
    user: { ...(user as unknown as PublicKeyCredentialUserEntity), id: fromB64url(user.id as string) },
    excludeCredentials: ((pk.excludeCredentials as Json[]) ?? []).map((c) => ({
      type: "public-key" as const,
      id: fromB64url(c.id as string),
    })),
  };
}

export function requestOptions(pk: Json): PublicKeyCredentialRequestOptions {
  return {
    ...(pk as unknown as PublicKeyCredentialRequestOptions),
    challenge: fromB64url(pk.challenge as string),
    allowCredentials: [],
  };
}

/** Een passkey toevoegen aan het eigen account. null: de gebruiker brak af. */
export async function add(name: string): Promise<Passkey | null> {
  const opts = await api.request<{ state: string; public_key: Json }>("POST", "/api/v1/auth/passkeys/options");
  const cred = (await navigator.credentials
    .create({ publicKey: creationOptions(opts.public_key) })
    .catch(cancelled)) as PublicKeyCredential | null;
  if (!cred) return null;
  const res = cred.response as AuthenticatorAttestationResponse;
  return api.request<Passkey>("POST", "/api/v1/auth/passkeys", {
    state: opts.state,
    name,
    client_data_json: toB64url(res.clientDataJSON),
    attestation_object: toB64url(res.attestationObject),
  });
}

/** Inloggen met een passkey: het antwoord voor api.passkeyLogin, of null als de gebruiker afbrak. */
export async function assertion(): Promise<Json | null> {
  const opts = await api.request<{ state: string; public_key: Json }>("POST", "/api/v1/auth/passkey/options");
  const cred = (await navigator.credentials
    .get({ publicKey: requestOptions(opts.public_key) })
    .catch(cancelled)) as PublicKeyCredential | null;
  if (!cred) return null;
  const res = cred.response as AuthenticatorAssertionResponse;
  return {
    state: opts.state,
    id: toB64url(cred.rawId),
    client_data_json: toB64url(res.clientDataJSON),
    authenticator_data: toB64url(res.authenticatorData),
    signature: toB64url(res.signature),
    user_handle: res.userHandle ? toB64url(res.userHandle) : null,
  };
}

/** Afbreken in het venster van de browser (NotAllowedError, AbortError) is geen fout. */
function cancelled(e: unknown): null {
  if (e instanceof DOMException && (e.name === "NotAllowedError" || e.name === "AbortError")) return null;
  throw e;
}
