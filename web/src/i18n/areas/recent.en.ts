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
  activity: {
    title: "Activity",
    intro: "Who added, changed, moved, deleted or shared what, newest first. Including what others did in folders you share with them.",
    introFolder: "What happened in {name} and everything below it.",
    all: "All activity",
    empty: "No activity yet.",
    you: "You",
    someone: "Someone via a link or the system",
    action: {
      created: "added",
      updated: "new content",
      renamed: "renamed (was {detail})",
      moved: "moved to {place}",
      deleted: "moved to the trash",
      restored: "restored from the trash",
      shared: "shared with {detail}",
      linked: "public link created",
    },
    filter: {
      who: "Who",
      everyone: "Everyone",
      others: "Only others",
      me: "Only me",
      kind: "What",
      everything: "Everything",
      added: "Added",
      changed: "Changed",
      deleted: "Deleted",
      shared: "Shared",
    },
    gone: "Can no longer be opened",
  },
};

export default en;
