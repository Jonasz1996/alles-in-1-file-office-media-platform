// Je bibliotheken bovenaan Bestanden (plugin blobinfo; bugfixronde 1 van 8/12, punt 4. Jonas: "bij
// bestanden iedere aparte bibliotheek duidelijk weergeven de grootte en hoeveel kopieën"): per
// bibliotheek een kaart met grootte, aantal bestanden, kopieën en wat dat op de schijven inneemt,
// en wat er buiten je bibliotheken staat. Eigen chunk; API: GET /api/v1/blobinfo/libraries
// (api/app/libstorage.py). Zonder bibliotheken: niets.
import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { fmt, type MessageKey, t } from "../i18n";
import { Link } from "../links";
import { Icon, type IconName } from "../ui/Icon";
import "./blobinfo.css";

export interface OwnLibrary {
  id: string;
  name: string;
  kind: string;
  root_id: string;
  files: number;
  logical: number;
  unique: number;
  copies: number | null;
  source: "library" | "default" | "nas" | "single" | "storage";
  nas: boolean;
  stored: number | null;
  counted_at: string;
}

export interface OwnLibraries {
  libraries: OwnLibrary[];
  outside_files: number;
  outside_bytes: number;
  split: boolean;
  default_copies: number | null;
  counted_at: string;
}

const ICONS: Record<string, IconName> = {
  movies: "video",
  shows: "tv",
  music: "audio",
  videos: "video",
  games: "gamepad",
  books: "book",
};
const KINDS = Object.keys(ICONS);

export function kindText(kind: string): string {
  return KINDS.includes(kind) ? t(`blobinfo.libraries.kinds.${kind}` as MessageKey) : kind;
}

/** "2 kopieën (eigen keuze)", "1 kopie, op de NAS", ... */
export function librariesCopiesText(l: Pick<OwnLibrary, "copies" | "source">): string {
  if (l.source === "storage" || l.copies === null) return t("blobinfo.libraries.copies.storage");
  return t(`blobinfo.libraries.copies.${l.source}` as MessageKey, { n: l.copies });
}

const OPEN_KEY = "files.libraries";

function wasOpen(): boolean {
  try {
    return localStorage.getItem(OPEN_KEY) !== "closed";
  } catch {
    return true;
  }
}

export default function LibrariesPanel(): JSX.Element | null {
  const [data, setData] = useState<OwnLibraries | null>(null);
  // Dicht geklapt blijft dicht (op dit apparaat): de lijst met bestanden staat dan weer bovenaan
  const [open, setOpen] = useState(wasOpen);
  useEffect(() => {
    const controller = new AbortController();
    api
      .request<OwnLibraries>("GET", "/api/v1/blobinfo/libraries", undefined, { signal: controller.signal })
      .then(setData, () => {
        /* geen overzicht: Bestanden werkt gewoon verder */
      });
    return () => controller.abort();
  }, []);
  if (!data || data.libraries.length === 0) return null;
  const total = data.libraries.reduce((sum, l) => sum + l.logical, 0);
  return (
    <details
      className="libraries-panel"
      data-files="libraries"
      open={open}
      onToggle={(e) => {
        const now = e.currentTarget.open;
        setOpen(now);
        try {
          localStorage.setItem(OPEN_KEY, now ? "open" : "closed");
        } catch {
          /* privévenster: alleen voor nu */
        }
      }}
    >
      <summary className="libraries-title">
        <strong>{t("blobinfo.libraries.title")}</strong>{" "}
        <span className="muted">
          {t("blobinfo.libraries.summary", { n: data.libraries.length, size: fmt.bytes(total) })}
        </span>
      </summary>
      <ul className="libraries-cards">
        {data.libraries.map((l) => (
          <li key={l.id} className="library-card" data-library={l.id}>
            <Link to={`/map/${l.root_id}`} className="library-name">
              <Icon name={ICONS[l.kind] ?? "folder"} size={20} />
              <span>{l.name}</span>
            </Link>
            <span className="muted library-kind">{kindText(l.kind)}</span>
            <dl className="library-facts">
              <div>
                <dt>{t("blobinfo.libraries.size")}</dt>
                <dd data-fact="size">{fmt.bytes(l.logical)}</dd>
              </div>
              <div>
                <dt>{t("blobinfo.libraries.files")}</dt>
                <dd data-fact="files">{fmt.number(l.files)}</dd>
              </div>
              <div>
                <dt>{t("blobinfo.libraries.copiesHead")}</dt>
                <dd data-fact="copies">{librariesCopiesText(l)}</dd>
              </div>
              <div>
                <dt>{t("blobinfo.libraries.onDisk")}</dt>
                <dd data-fact="stored">{l.stored === null ? t("blobinfo.unknown") : fmt.bytes(l.stored)}</dd>
              </div>
            </dl>
          </li>
        ))}
      </ul>
      <p className="muted" data-files="outside">
        {t("blobinfo.libraries.outside", { size: fmt.bytes(data.outside_bytes), n: data.outside_files })}
      </p>
    </details>
  );
}
