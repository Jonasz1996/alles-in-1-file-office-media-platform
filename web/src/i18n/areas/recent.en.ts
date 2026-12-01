import type { Translation } from "../types";
import type nl from "./recent.nl";

const en: Translation<typeof nl> = {
  title: "Recent",
  intro: "Your most recently changed and uploaded files, from all folders.",
  empty: "No files yet.",
  today: "Today",
  yesterday: "Yesterday",
  more: "Show more",
  favorites: {
    title: "Favorites",
    intro: "Folders and files with a star. Add a star from the menu of a folder or file.",
    empty: "No favorites yet.",
    remove: "Remove star from {name}",
    tooMany: "Only the first 500 are shown.",
  },
};

export default en;
