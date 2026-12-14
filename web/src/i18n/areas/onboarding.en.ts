import type { Translation } from "../types";
import type nl from "./onboarding.nl";

const en: Translation<typeof nl> = {
  title: "Tour",
  step: "Step {n} of {total}",
  next: "Next",
  back: "Back",
  done: "Get started",
  skip: "Skip",
  steps: {
    welcome: {
      title: "Welcome",
      text: "Your files, photos, media and calendar live here in one place, on your own server. This short tour shows where everything is.",
    },
    files: {
      title: "Files",
      text: "Drag files from your computer straight into a folder, or choose Upload. Drag between folders to move. Press P to see a preview of what you click on the right.",
    },
    search: {
      title: "Search",
      text: "Ctrl+F searches everywhere: names, tags, people, places and pages. Inside a folder you search that folder first, with one click to search everywhere.",
    },
    notify: {
      title: "Notifications",
      text: "The bell at the top shows what happened: a share, a finished download, a backup or a virus scan.",
    },
    keys: {
      title: "Shortcuts",
      text: "Press ? for all shortcuts. Alt+Shift and a letter jumps to a section, for example Alt+Shift+B to Files.",
    },
    more: {
      title: "And more",
      text: "The menu has Photos, Media, Studio for documents and designs, and Tools. You can restart the tour any time from your account menu.",
    },
  },
};

export default en;
