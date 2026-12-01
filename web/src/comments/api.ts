// Opmerkingen bij mappen en bestanden (BACKLOG punt 33; api/app/routers/comments.py).

import { api } from "../api";

export interface Comment {
  id: string;
  at: string;
  text: string;
  author_id: string | null;
  author_name: string | null;
  mine: boolean;
  can_delete: boolean;
}

export const MAX_TEXT = 2000;

export function listComments(nodeId: string): Promise<{ comments: Comment[]; more: boolean }> {
  return api.request("GET", `/api/v1/files/${encodeURIComponent(nodeId)}/comments`);
}

export function addComment(nodeId: string, text: string): Promise<Comment> {
  return api.request<Comment>("POST", `/api/v1/files/${encodeURIComponent(nodeId)}/comments`, { text });
}

export function removeComment(id: string): Promise<void> {
  return api.request<void>("DELETE", `/api/v1/comments/${encodeURIComponent(id)}`);
}

/** Wat er te plaatsen valt: de tekst zonder spaties eromheen, of null als er niets staat. */
export function postable(text: string): string | null {
  const clean = text.trim();
  return clean && clean.length <= MAX_TEXT ? clean : null;
}
