import type { Translation } from "../types";
import type nl from "./agenda.nl";

const en: Translation<typeof nl> = {
  title: "Calendar and contacts",
  intro: "Your appointments and contacts from your phone or Thunderbird. Add and change them in that app; here you can view them.",
  tabs: {
    label: "Calendar and contacts",
    calendar: "Calendar",
    contacts: "Contacts",
    connect: "Connect",
  },
  calendar: {
    prev: "Previous month",
    next: "Next month",
    today: "Today",
    allDay: "All day",
    repeats: "Repeats",
    untitled: "(no title)",
    task: "Task",
    empty: "No appointments this month.",
  },
  contacts: {
    search: "Search by name",
    empty: "No contacts yet.",
    none: "No contact found.",
    email: "Email",
    phone: "Phone",
  },
  connect: {
    intro: "How to set up your calendar and contacts on your phone or in Thunderbird. You need an app password; your normal password does not work here.",
    appPassword: "Create an app password on Account",
    login: "Username",
    server: "Server address",
    caldav: "Calendars (CalDAV)",
    carddav: "Contacts (CardDAV)",
    android: "Android: install DAVx⁵, choose “Login with URL and user name” and enter the server address, your username and the app password.",
    apple: "iPhone and Mac: Settings → Calendar → Add Account → Other → CalDAV account. The same with CardDAV for contacts.",
    thunderbird: "Thunderbird: New Calendar → On the Network, with the server address and your username.",
    copy: "Copy",
    copied: "Copied",
    items: { one: "{n} item", other: "{n} items" },
  },
};

export default en;
