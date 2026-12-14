import type { Translation } from "../types";
import type nl from "./games.nl";

const en: Translation<typeof nl> = {
  title: "Games",
  search: "Search a game",
  download: "Download games",
  count: { one: "{n} game", other: "{n} games" },
  files: { one: "{n} file", other: "{n} files" },
  copies: { one: "{n} copy in the cluster", other: "{n} copies in the cluster" },
  shared: "shared with you",
  nasShare: "Share over NAS",
  openFolder: "Open folder",
  emptyShelf: "No games yet: put one folder per game in this library.",
  noMatch: "No game with that name.",
  emptyTitle: "No Games library yet",
  emptyText:
    "Turn a folder into a library: Media → New library → kind Games. Each folder (or file) in it is a game; a cover.jpg in the folder becomes the cover. The administrator chooses on /beheer → Media how many copies the cluster keeps.",
  toMedia: "To Media",
};

export default en;
