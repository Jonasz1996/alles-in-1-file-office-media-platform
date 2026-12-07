// Gesprekken (plugin gesprekken, docs/gesprekken.md): de types en verzoeken van de API. Gedeeld
// door de pagina (GesprekkenPage) en het belscherm (CallHost), elk een eigen chunk.

import { api } from "../api";

export const API = "/api/v1/gesprekken";

export interface Person {
  id: string;
  display_name: string;
}
export interface Member extends Person {
  role: string;
  read_id: number;
  delivered_id: number;
}
export interface ChatFile {
  node_id: string | null;
  name: string;
  kind: string;
  mime: string | null;
  size: number | null;
  available: boolean;
}
export interface Message {
  id: number;
  room_id: string;
  user_id: string | null;
  name: string;
  at: string;
  kind: "text" | "file" | "call" | "system";
  body: string;
  meta: Record<string, unknown>;
  reply_to: number | null;
  edited_at: string | null;
  deleted: boolean;
  file: ChatFile | null;
}
export interface CallInfo {
  id: string;
  room_id: string;
  media: "audio" | "video";
  started_by: string;
  started_at: string;
  participants: string[];
}
export interface Room {
  id: string;
  kind: "direct" | "group";
  title: string;
  members: Member[];
  last: Message | null;
  unread: number;
  muted: boolean;
  role: string;
  last_at: string;
  call: CallInfo | null;
}
export interface Joined {
  call: CallInfo;
  participants: string[];
  ice_servers: RTCIceServer[];
}

export const chat = {
  rooms: () => api.request<Room[]>("GET", API),
  room: (id: string) => api.request<Room>("GET", `${API}/${id}`),
  create: (user_ids: string[], title = "") =>
    api.request<Room>("POST", API, { user_ids, title }),
  change: (id: string, body: { title?: string; muted?: boolean }) =>
    api.request<Room>("PATCH", `${API}/${id}`, body),
  addMembers: (id: string, user_ids: string[]) =>
    api.request<Room>("POST", `${API}/${id}/leden`, { user_ids }),
  removeMember: (id: string, userId: string) =>
    api.request<void>("DELETE", `${API}/${id}/leden/${userId}`),
  messages: (
    id: string,
    q: { voor?: number; na?: number; limit?: number } = {},
  ) => {
    const p = new URLSearchParams();
    for (const [k, v] of Object.entries(q))
      if (v !== undefined) p.set(k, String(v));
    return api.request<Message[]>("GET", `${API}/${id}/berichten?${p}`);
  },
  send: (
    id: string,
    body: { body?: string; node_id?: string; reply_to?: number | null },
  ) => api.request<Message>("POST", `${API}/${id}/berichten`, body),
  edit: (id: string, nr: number, body: string) =>
    api.request<Message>("PATCH", `${API}/${id}/berichten/${nr}`, { body }),
  remove: (id: string, nr: number) =>
    api.request<void>("DELETE", `${API}/${id}/berichten/${nr}`),
  read: (id: string, upto: number) =>
    api.request<void>("POST", `${API}/${id}/gelezen`, { id: upto }),
  delivered: (id: string, upto: number) =>
    api.request<void>("POST", `${API}/${id}/ontvangen`, { id: upto }),
  typing: (id: string) => api.request<void>("POST", `${API}/${id}/typen`),
  folder: () => api.request<{ id: string }>("GET", `${API}/map`),
  calls: () => api.request<CallInfo[]>("GET", `${API}/oproepen`),
  startCall: (id: string, media: "audio" | "video") =>
    api.request<Joined>("POST", `${API}/${id}/oproep`, { media }),
  answer: (id: string) =>
    api.request<Joined>("POST", `${API}/${id}/oproep/opnemen`),
  decline: (id: string) =>
    api.request<void>("POST", `${API}/${id}/oproep/weigeren`),
  signal: (id: string, to: string, kind: string, data: unknown) =>
    api.request<void>("POST", `${API}/${id}/oproep/signaal`, {
      to,
      kind,
      data,
    }),
  heartbeat: (id: string) =>
    api.request<void>("POST", `${API}/${id}/oproep/hartslag`),
  hangUp: (id: string) =>
    api.request<void>("POST", `${API}/${id}/oproep/ophangen`),
};

/** Een bestand van het toestel in de map Gesprekken zetten (daarna delen). */
export async function uploadToChatFolder(file: File): Promise<string> {
  const { id } = await chat.folder();
  const q = new URLSearchParams({
    name: file.name,
    conflict: "rename",
    mtime: String(file.lastModified),
  });
  // rawRequest gooit zelf een ApiError als het niet lukt (vol, te groot, …)
  const res = await api.rawRequest(`/api/v1/files/${id}/upload?${q}`, {
    method: "PUT",
    body: file,
  });
  return ((await res.json()) as { id: string }).id;
}
