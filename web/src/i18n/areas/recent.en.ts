import type { Translation } from "../types";
import type nl from "./recent.nl";

const en: Translation<typeof nl> = {
  title: "Recent",
  intro: "Your most recently changed and uploaded files, from all folders.",
  empty: "No files yet.",
  today: "Today",
  yesterday: "Yesterday",
  more: "Show more",
};

export default en;
