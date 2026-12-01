// De aanroepen van Tools (app/routers/tools.py): de snelkoppelingen.

import { api } from "../api";

export interface Shortcut {
  name: string;
  url: string;
  description: string;
}

export interface Shortcuts {
  items: Shortcut[];
  can_edit: boolean;
}

export function shortcuts(): Promise<Shortcuts> {
  return api.request<Shortcuts>("GET", "/api/v1/tools/shortcuts");
}

export function saveShortcuts(items: Shortcut[]): Promise<Shortcuts> {
  return api.request<Shortcuts>("PUT", "/api/v1/tools/shortcuts", { items });
}
