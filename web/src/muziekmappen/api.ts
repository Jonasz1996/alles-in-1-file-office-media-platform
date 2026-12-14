// De API van de plugin muziekmappen (api/app/routers/muziekmappen.py) en de zip-download.
import { api } from "../api";
import { crossApi } from "../crossApi";
import type { Playlist, PlaylistDetail, Track } from "../media/types";

const API = "/api/v1/muziekmappen";

export type FolderSort = "name" | "track" | "added";

export interface FolderRef {
  id: string;
  name: string;
  title: string;
}

export interface FolderCard extends FolderRef {
  image_id: string | null;
}

export interface FolderSettings {
  title: string | null;
  image_id: string | null;
  sort: FolderSort;
}

export interface FolderView {
  library_id: string;
  folder: FolderCard;
  settings: FolderSettings;
  path: FolderRef[];
  folders: FolderCard[];
  tracks: Track[];
  images: FolderRef[];
  can_edit: boolean;
}

export interface ProfileCard {
  user_id: string;
  name: string;
  playlists: number;
  me: boolean;
}

export interface Profile {
  user_id: string;
  name: string;
  playlists: Playlist[];
}

const enc = encodeURIComponent;

export const folder = (lib: string, id: string | null) =>
  api.request<FolderView>("GET", `${API}/libraries/${enc(lib)}/folders/${enc(id ?? "root")}`);
export const saveFolder = (lib: string, id: string, body: FolderSettings) =>
  api.request<FolderSettings>("PUT", `${API}/libraries/${enc(lib)}/folders/${enc(id)}/settings`, body);
export const myPublic = () => api.request<string[]>("GET", `${API}/public`);
export const setPublic = (id: string, pub: boolean) =>
  api.request<string[]>("PUT", `${API}/public/${enc(id)}`, { public: pub });
export const profiles = () => api.request<ProfileCard[]>("GET", `${API}/profiles`);
export const profile = (user: string) => api.request<Profile>("GET", `${API}/profiles/${enc(user)}`);
export const profileList = (user: string, id: string) =>
  api.request<PlaylistDetail>("GET", `${API}/profiles/${enc(user)}/playlists/${enc(id)}`);

/** Een map of nummers in één keer als zip (de bestaande download van Bestanden). */
export async function downloadZip(ids: readonly string[], name: string): Promise<void> {
  const link = await crossApi.archiveLink([...ids], name);
  const a = document.createElement("a");
  a.href = link.url;
  a.download = `${name}.zip`;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
}
