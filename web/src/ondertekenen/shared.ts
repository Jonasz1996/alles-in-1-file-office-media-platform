// Wat de tabbladen van Ondertekenen delen: de API (app/routers/ondertekenen.py) en de
// afbeeldingen van de bewaarde handtekeningen (met het token, dus via fetch en een blob-URL).
import { api, type FileNode } from "../api";

export const API = "/api/v1/ondertekenen";

export interface SignatureItem {
  id: string;
  name: string;
  size: number;
}

export interface SignatureList {
  folder_id: string | null;
  items: SignatureItem[];
}

export interface Checked {
  field: string;
  state: "ok" | "invalid" | "broken";
  signer?: string;
  issuer?: string;
  signed_at?: string | null;
  timestamp?: string | null;
  whole_file?: boolean;
  changed_after?: "none" | "form" | "annotations" | "other";
  qualified?: boolean;
  algorithm?: string;
}

export interface Made {
  node: FileNode;
  timestamp?: string | null;
  warning?: string;
}

export const listSignatures = () => api.request<SignatureList>("GET", `${API}/handtekeningen`);

/** Een handtekening (PNG) bewaren in de map Handtekeningen. */
export async function saveSignature(png: Blob, name: string): Promise<FileNode> {
  const form = new FormData();
  form.append("file", new File([png], "handtekening.png", { type: "image/png" }));
  form.append("name", name);
  const res = await api.rawRequest(`${API}/handtekeningen`, { method: "POST", body: form });
  return (await res.json()) as FileNode;
}

// De afbeeldingen van de handtekeningen: één keer ophalen per bestand
const images = new Map<string, Promise<string>>();

export function signatureUrl(id: string): Promise<string> {
  let p = images.get(id);
  if (!p) {
    p = api
      .rawRequest(`/api/v1/files/${encodeURIComponent(id)}/content`)
      .then((r) => r.blob())
      .then((b) => URL.createObjectURL(b));
    p.catch(() => images.delete(id));
    images.set(id, p);
  }
  return p;
}

/** Bij het verlaten van de pagina: de blob-URL's weer vrijgeven. */
export function forgetImages(): void {
  for (const p of images.values()) p.then((u) => URL.revokeObjectURL(u), () => {});
  images.clear();
}

export const isPdf = (n: Pick<FileNode, "name" | "mime">) => /\.pdf$/i.test(n.name) || n.mime === "application/pdf";
