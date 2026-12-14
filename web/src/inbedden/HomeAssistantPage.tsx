// /home-assistant (plugin home-assistant): Home Assistant ingebed in Thuis
import type { JSX } from "react";
import type { RouteProps } from "../router";
import { EmbedPage } from "./EmbedPage";

export default function HomeAssistantPage(_: RouteProps): JSX.Element {
  return <EmbedPage plugin="home-assistant" />;
}
