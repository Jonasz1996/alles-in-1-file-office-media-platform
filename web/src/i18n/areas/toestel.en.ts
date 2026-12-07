// Toestel zoeken (plugin toestel-zoeken)
import type { Translation } from "../types";
import type nl from "./toestel.nl";

const en: Translation<typeof nl> = {
  title: "Find my device",
  intro: "Where is your phone? See its last location on the map, make it ring (also when silent) or ask for its location now.",
  setup: {
    title: "No device yet",
    body: "Turn on Find my device in the Android app (version 0.4.0 or newer): Sync tab → Find my device. Give the app access to your location, also in the background (‘Allow all the time’).",
    apps: "Go to the apps",
  },
  list: {
    label: "Devices",
  },
  reach: {
    off: "Turned off on the device",
    direct: "Reachable right away",
    recent: "Reachable at the next round",
    stale: "No longer reporting",
    never: "Nothing reported yet",
  },
  seen: "Last report {when}",
  seenNever: "Never reported",
  battery: "Battery {n} %",
  batteryCharging: "Battery {n} %, charging",
  accuracy: "within {m} m",
  at: "location of {when}",
  noPlace: "Place unknown",
  actions: {
    ring: "Make it ring",
    stop: "Stop ringing",
    locate: "Locate now",
    message: "Show a message…",
    messageTitle: "Ring with a message",
    messageLabel: "Message on the screen, e.g. a number to call",
    messageGo: "Make it ring",
    sent: "Command sent",
    more: "More for {name}",
    rename: "Rename…",
    renameTitle: "Name of the device",
    renameLabel: "Name",
    remove: "Remove…",
    removeTitle: "Remove {name}?",
    removeBody:
      "The locations of this device are deleted and it no longer reports. Turn Find my device on again in the app to see it back.",
    removeGo: "Remove",
    removed: "Device removed",
    osm: "Open in OpenStreetMap",
  },
  trail: {
    label: "Route",
    none: "No route",
    day: "Last 24 hours",
    week: "Last 7 days",
    points: { one: "{n} location", other: "{n} locations" },
  },
  command: {
    kind: { ring: "Make it ring", stop: "Stop", locate: "Locate now" },
    status: {
      pending: "sent, waiting for the device",
      delivered: "arrived on the device",
      busy: "ringing now",
      done: "done",
      failed: "failed",
      expired: "did not arrive (too late)",
    },
    line: "{kind}: {status} ({when})",
  },
  wait: {
    direct: "The device gets a command right away.",
    later:
      "The device gets a command at its next round (every {n} minutes), or right away when ‘Reachable right away’ is on in the app.",
    off: "Turn Find my device on again in the app to send commands.",
  },
  problem: {
    no_permission: "The app may not use the location. Give access to your location in the Android settings.",
    no_background:
      "The app may only use the location while it is open. Choose ‘Allow all the time’ for the location in the Android settings.",
    location_off: "Location is turned off on the device.",
    no_fix: "The device found no location (indoors, no GPS?). The last known location is on the map.",
    unknown: "The device reports a problem: {code}",
  },
  facts: {
    title: "About this device",
    model: "Device",
    os: "System",
    app: "App",
    network: "Network",
    interval: "Round",
    every: { one: "every minute", other: "every {n} minutes" },
    added: "Added",
  },
  network: {
    wifi: "Wi-Fi",
    mobile: "mobile",
    ethernet: "cable",
    none: "none",
  },
  map: {
    label: "Map with the location of {name}",
    noLocation: "No location yet",
    zoomIn: "Zoom in",
    zoomOut: "Zoom out",
    fit: "Show everything",
  },
  keep: { one: "Locations are kept for {n} day.", other: "Locations are kept for {n} days." },
  keepAll: "All locations are kept.",
};

export default en;
