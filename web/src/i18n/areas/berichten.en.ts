import type { Translation } from "../types";
import type nl from "./berichten.nl";

const en: Translation<typeof nl> = {
  mail: "Mail",
  push: "Push notifications",
  alerts: "Notifications",
};

export default en;
