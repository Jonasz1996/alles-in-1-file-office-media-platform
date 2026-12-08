// De tegel Weer op Start (plugin weer): icoon, temperatuur, omschrijving, min/max vandaag, de zin
// "regen binnen het uur" en een gekleurde rand bij een waarschuwing. Uit de cache van de server
// (GET /api/v1/weer/huidig, geen weerdienst), om de 10 minuten opnieuw, nooit twee tegelijk.
import type { JSX } from "react";
import { usePolling } from "../admin/usePolling";
import { t } from "../i18n";
import { Link } from "../links";
import { Spinner } from "../ui/Spinner";
import { deg, getSummary } from "./api";
import { WeatherIcon } from "./WeatherIcon";
import "./tile.css";

export default function WeerTile(): JSX.Element {
  const { data, error } = usePolling((signal) => getSummary(signal), 10 * 60_000, { timeoutMs: 20_000 });
  if (!data) return error ? <p className="muted">{t("weer.tile.none")}</p> : <Spinner />;
  const w = data.warning;
  return (
    <Link to="/weer" className={`weer-tile${w ? ` weer-tile-${w.level}` : ""}`}>
      {data.available ? (
        <>
          <span className="weer-tile-now">
            <WeatherIcon icon={data.icon} size={48} />
            <span className="weer-tile-temp">{deg(data.temp)}</span>
          </span>
          <span className="weer-tile-text">
            <strong>{data.location.name}</strong> · {data.text}
            {data.min !== undefined && (
              <span className="muted">
                {" "}
                · {deg(data.min)} / {deg(data.max)}
              </span>
            )}
          </span>
          {data.rain && <span className="weer-tile-rain">{data.rain}</span>}
          {w && <span className="weer-tile-warn">{w.headline || t("weer.warning.short")}</span>}
        </>
      ) : (
        <span className="muted">{t("weer.tile.none")}</span>
      )}
    </Link>
  );
}
