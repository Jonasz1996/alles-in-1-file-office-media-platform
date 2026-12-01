import type { Translation } from "../types";
import type nl from "./notify.nl";

const en: Translation<typeof nl> = {
  bell: "Notifications, {n} unread",
  title: "Notifications",
  empty: "No notifications.",
  allRead: "Mark all read",
  remove: "Remove",
  share: "{by} shared “{name}” with you",
  newDevice: "New sign-in to your account from {device}. Wasn't you? Change your password.",
  quota: "Your storage is {percent}% full",
  request: {
    approved: "Your request “{title}” was approved",
    declined: "Your request “{title}” was declined",
    available: "“{title}” is ready to watch",
  },
  disk: "The data disk of {node} is {percent}% full",
  task: {
    whisper: "Subtitles",
    upscale: "Upscaling",
    done: "{what} done: “{title}”",
    failed: "{what} failed: “{title}”",
  },
  comment: "{by} commented on “{name}”: {text}",
  mention: "{by} mentioned you on “{name}”: {text}",
  // Inzichten: een drempel is overschreden of weer normaal (alleen beheerders)
  virus: { found: "Virus found in “{name}”: {signature}", moved: "Virus found in “{name}”: {signature}. The file is now in the trash." },
  insight: { firing: "Insights: {name}{node} ({value})", resolved: "Insights: {name}{node} is back to normal ({value})", on: " on {node}" },
  reminder: "Reminder: {title}, {when} ({calendar})",
  unknown: "Notification",
};

export default en;
