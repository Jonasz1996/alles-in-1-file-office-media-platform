// /homepage (plugin homepage): je eigen startpagina ingebed in Start
import type { JSX } from "react";
import type { RouteProps } from "../router";
import { EmbedPage } from "./EmbedPage";

export default function HomepagePage(_: RouteProps): JSX.Element {
  return <EmbedPage plugin="homepage" />;
}
