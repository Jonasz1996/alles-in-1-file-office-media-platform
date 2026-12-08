// De eigen weericonen (weercodes van Open-Meteo → app/weer/codes.py): zon, maan, wolk, mist,
// motregen, regen, buien, ijzel, sneeuw en onweer, als kleine SVG zonder afbeeldingen van buiten.
import type { JSX } from "react";

const SUN = (
  <g className="wi-sun">
    <circle cx="12" cy="12" r="4.2" />
    <path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4L7 17M17 7l1.4-1.4" />
  </g>
);
const SMALL_SUN = (
  <g className="wi-sun">
    <circle cx="8" cy="8" r="3" />
    <path d="M8 2v1.5M2 8h1.5M3.8 3.8l1 1M12.2 3.8l-1 1" />
  </g>
);
const MOON = <path className="wi-moon" d="M17 14.5A6.5 6.5 0 1 1 9.5 6a5.2 5.2 0 0 0 7.5 8.5z" />;
const SMALL_MOON = <path className="wi-moon" d="M11 9a4 4 0 1 1-4.6-4.6A3.2 3.2 0 0 0 11 9z" />;
const CLOUD = <path className="wi-cloud" d="M7 18h10a4 4 0 0 0 .4-8A5.5 5.5 0 0 0 6.8 11 3.5 3.5 0 0 0 7 18z" />;
const LOW_CLOUD = <path className="wi-cloud" d="M7 15h10a3.5 3.5 0 0 0 .3-7A5 5 0 0 0 7 9a3 3 0 0 0 0 6z" />;

function drops(kind: "rain" | "drizzle" | "snow" | "ice"): JSX.Element {
  if (kind === "snow") return <path className="wi-snow" d="M8 18.5h.01M12 20h.01M16 18.5h.01M10 22h.01M14 22h.01" />;
  if (kind === "drizzle") return <path className="wi-rain" d="M8.5 18v1M12 19v1M15.5 18v1" />;
  if (kind === "ice") return <path className="wi-ice" d="M8.5 17.5l-1 2.5M12.5 17.5l-1 2.5M16.5 17.5l-1 2.5M10 22h.01M14 22h.01" />;
  return <path className="wi-rain" d="M8.5 17.5l-1 3M12.5 17.5l-1 3M16.5 17.5l-1 3" />;
}

export function WeatherIcon({ icon, size = 32, label }: { icon: string | undefined; size?: number; label?: string }): JSX.Element {
  let body: JSX.Element;
  switch (icon) {
    case "zon":
      body = SUN;
      break;
    case "maan":
      body = MOON;
      break;
    case "zon-wolk":
      body = (
        <>
          {SMALL_SUN}
          {CLOUD}
        </>
      );
      break;
    case "maan-wolk":
      body = (
        <>
          {SMALL_MOON}
          {CLOUD}
        </>
      );
      break;
    case "mist":
      body = (
        <>
          {LOW_CLOUD}
          <path className="wi-fog" d="M4 18h16M6 21h12" />
        </>
      );
      break;
    case "motregen":
      body = (
        <>
          {LOW_CLOUD}
          {drops("drizzle")}
        </>
      );
      break;
    case "regen":
      body = (
        <>
          {LOW_CLOUD}
          {drops("rain")}
        </>
      );
      break;
    case "buien":
      body = (
        <>
          {SMALL_SUN}
          {LOW_CLOUD}
          {drops("rain")}
        </>
      );
      break;
    case "ijzel":
      body = (
        <>
          {LOW_CLOUD}
          {drops("ice")}
        </>
      );
      break;
    case "sneeuw":
      body = (
        <>
          {LOW_CLOUD}
          {drops("snow")}
        </>
      );
      break;
    case "onweer":
      body = (
        <>
          {LOW_CLOUD}
          <path className="wi-bolt" d="M13 15l-3 4h3l-2 4" />
        </>
      );
      break;
    default:
      body = CLOUD;
  }
  return (
    <svg
      className="weather-icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      strokeWidth={1.6}
      strokeLinecap="round"
      strokeLinejoin="round"
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      {body}
    </svg>
  );
}
