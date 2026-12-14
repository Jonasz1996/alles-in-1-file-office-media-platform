import type { Translation } from "../types";
import type nl from "./muziekmappen.nl";

const en: Translation<typeof nl> = {
  tabs: { folders: "Folders", profiles: "Profiles" },
  folders: {
    label: "Folders in {name}",
    path: "Path",
    empty: "No subfolders or tracks in this folder.",
    play: "Play",
    download: "Download",
    settings: "Settings",
    tracks: "Tracks in {name}",
    open: "Open folder {name}",
  },
  settings: {
    title: "Set up folder {name}",
    name: "Name",
    nameHint: "Empty = the folder's name.",
    image: "Image",
    auto: "Automatic (cover.jpg, folder.jpg …)",
    fromFiles: "From Files",
    fromPc: "From your PC",
    pick: "Choose an image",
    notImage: "Choose an image (jpg, png or webp).",
    added: "Image {name} added to the folder",
    imageHint: "Also the cover of this folder's album.",
    sort: "Track order",
    sorts: { name: "By file name", track: "By track number", added: "Newest first" },
    save: "Save",
    saved: "Settings saved",
  },
  profiles: {
    label: "Profiles",
    empty: "Nobody has put playlists on their profile yet.",
    emptyText: "Open a playlist and choose On my profile.",
    me: "{name} (you)",
    count: { one: "{n} playlist", other: "{n} playlists" },
    back: "All profiles",
    lists: "Playlists of {name}",
    downloadAll: "Download all",
    noLists: "No playlists you can see.",
  },
  list: {
    download: "Download",
    public: "On my profile",
    publicOn: "Now on your profile",
    publicOff: "No longer on your profile",
    empty: "No tracks you may listen to.",
  },
  zip: "Download started",
};
export default en;
