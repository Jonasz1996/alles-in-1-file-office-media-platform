import type { Translation } from "../types";
import type nl from "./navigatie.nl";

const en: Translation<typeof nl> = {
  title: "Navigation",
  planner: "Plan a route",
  from: "From",
  to: "To",
  searchPlaceholder: "Address, place or point on the map",
  myLocation: "My location",
  noGps: "Your location is not available (permission or GPS).",
  mode: "Mode of transport",
  profiel: { auto: "Car", fiets: "Bike", voet: "On foot" },
  showTraffic: "Show traffic",
  avoidClosed: "Avoid closed roads",
  plan: "Get route",
  swap: "Swap",
  noRouting: "No routing server has been set up yet: map only.",
  clickHint: "Tap the map to pick a start and destination.",
  delay: "+{time} due to traffic",
  incidents: "{n} incidents on the way",
  after: "after {d}",
  avoided: "{n} closed roads avoided",
  start: "Start navigation",
  stop: "Stop",
  speak: "Spoken",
  arrived: "You have arrived",
  remaining: "{d} left · {time}",
  noMap: "There is no map on the platform yet. Ask an administrator to install a region.",
  noMapAdmin: "There is no map on the platform yet. Install a region in Admin → Plugins → Navigation.",
  toAdmin: "To Admin → Plugins",
};
export default en;
