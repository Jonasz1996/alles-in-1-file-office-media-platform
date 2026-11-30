import type { Translation } from "../types";
import type nl from "./comments.nl";

const en: Translation<typeof nl> = {
  title: "Comments on {name}",
  intro: "Everyone who can see this can join in, and gets a notification for each new comment.",
  empty: "No comments yet.",
  label: "New comment",
  send: "Post",
  remove: "Remove",
  removed: "Comment removed",
  someone: "A deleted account",
  tooMany: "Only the newest 500 are shown.",
  mention: "Mention someone",
  mentionHint: "Type @ and a name to mention someone; they get their own notification.",
};

export default en;
