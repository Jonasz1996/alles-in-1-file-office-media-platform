// Mijn bestanden per bibliotheek (plugin blobinfo). Jonas 8-12, na de blokken bovenaan (#381):
// "iedere bibliotheek apart zoals onderaan mijn bestanden maar met grote hoeveelheid files enzo
// bij, die ik bibliotheek per bibliotheek kan open en dichtvouwen en herrangschikken. lijsten
// moeten blijven zoals ze vroeger waren allemaal onder elkaar". Dus niets meer bovenaan: elke
// sectie is de gewone lijst van Bestanden (Files.tsx, met alles erop en eraan: openen met één
// klik, selecteren, rechtsklik, slepen) onder één kopregel met grootte, bestanden en kopieën.
// Bestanden zelf (je hoofdmap zonder de hoofdmappen van je bibliotheken) is ook een sectie. Elke
// sectie klapt in en uit en verschuift (slepen aan het handvat, of omhoog en omlaag); volgorde en
// dichte secties bewaart de server per gebruiker (PUT /api/v1/blobinfo/layout). De cijfers komen
// uit GET /api/v1/blobinfo/libraries (api/app/libstorage.py, telt met een cache van 5 minuten):
// tot ze er zijn, staan de lijsten er al. Onderaan één regel met het totaal en wat er vrij is.
import { type DragEvent, type JSX, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText, fmt, type MessageKey, t } from "../i18n";
import { Link } from "../links";
import { IconButton } from "../ui/Button";
import { Icon, type IconName } from "../ui/Icon";
import { toast } from "../ui/toast";
import { arrange, dropAt, type Layout, move, OUTSIDE, toggle } from "./layout";
import type { Section, Sections } from "./sections";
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

export interface Outside {
  unique: number;
  copies: number | null;
  source: OwnLibrary["source"];
  stored: number | null;
  root_id: string;
}

export interface OwnLibraries {
  libraries: OwnLibrary[];
  outside_files: number;
  outside_bytes: number;
  split: boolean;
  default_copies: number | null;
  counted_at: string;
  total_files?: number | null;
  total_bytes?: number | null;
  free_bytes?: number | null;
  quota_bytes?: number | null;
  outside?: Outside | null;
}

/** De cijfers in de kopregel van een sectie. */
export interface Facts {
  logical: number;
  files: number;
  copies: number | null;
  source: OwnLibrary["source"];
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
export function librariesCopiesText(l: Pick<Facts, "copies" | "source">): string {
  if (l.source === "storage" || l.copies === null) return t("blobinfo.libraries.copies.storage");
  return t(`blobinfo.libraries.copies.${l.source}` as MessageKey, { n: l.copies });
}

/** Per sectie (een bibliotheek-id, of OUTSIDE voor Bestanden) de cijfers uit het antwoord. */
export function factsOf(data: OwnLibraries): Map<string, Facts> {
  const o = data.outside;
  const out = new Map<string, Facts>([
    [
      OUTSIDE,
      {
        logical: data.outside_bytes,
        files: data.outside_files,
        copies: o ? o.copies : null,
        source: o ? o.source : "storage",
      },
    ],
  ]);
  for (const l of data.libraries)
    out.set(l.id, { logical: l.logical, files: l.files, copies: l.copies, source: l.source });
  return out;
}

/** "571,6 GB · 59.609 bestanden · 1,2 TB vrij" */
export function totalText(data: OwnLibraries): string {
  const bytes = data.total_bytes ?? data.libraries.reduce((sum, l) => sum + l.logical, data.outside_bytes);
  const files = data.total_files ?? data.libraries.reduce((sum, l) => sum + l.files, data.outside_files);
  const parts = [fmt.bytes(bytes), t("blobinfo.libraries.files", { n: files })];
  if (data.free_bytes !== null && data.free_bytes !== undefined) {
    parts.push(t("blobinfo.libraries.free", { size: fmt.bytes(data.free_bytes) }));
  }
  return parts.join(" · ");
}

/** De secties in jouw volgorde: Bestanden en de bibliotheken (nieuwe achteraan). */
export function sectionOrder(data: Pick<Sections, "sections" | "layout">): string[] {
  return arrange([OUTSIDE, ...data.sections.map((s) => s.id)], data.layout.order);
}

/** Het laatste antwoord met de cijfers (de server telt hooguit elke 5 minuten opnieuw): terug
 * naar Mijn bestanden staan ze er meteen, en ze worden in de achtergrond opnieuw gevraagd. */
let lastFacts: { root: string | null; data: OwnLibraries } | null = null;

function useFacts(root: string | null): OwnLibraries | null {
  const [data, setData] = useState(() => (lastFacts && lastFacts.root === root ? lastFacts.data : null));
  useEffect(() => {
    const controller = new AbortController();
    api.request<OwnLibraries>("GET", "/api/v1/blobinfo/libraries", undefined, { signal: controller.signal }).then(
      (d) => {
        lastFacts = { root, data: d };
        setData(d);
      },
      () => {
        /* geen cijfers: de lijsten werken gewoon */
      },
    );
    return () => controller.abort();
  }, [root]);
  return data;
}

/** Bewaren zonder dat twee verzoeken elkaar inhalen: loopt er een, dan gaat daarna alleen de
 * laatste stand. */
function useSaver(): (layout: Layout) => void {
  const busy = useRef(false);
  const next = useRef<Layout | null>(null);
  return useCallback((layout: Layout) => {
    next.current = layout;
    if (busy.current) return;
    busy.current = true;
    void (async () => {
      while (next.current) {
        const body = next.current;
        next.current = null;
        try {
          await api.request("PUT", "/api/v1/blobinfo/layout", body);
        } catch (e) {
          toast(`${t("blobinfo.libraries.notSaved")}: ${errorText(e)}`, { kind: "error" });
        }
      }
      busy.current = false;
    })();
  }, []);
}

/** Wat er gesleept wordt is een sectie (geen bestand of map). */
const SECTION_TYPE = "application/x-platform-section";

interface Hint {
  id: string;
  after: boolean;
}

export interface LibrarySectionsProps {
  data: Sections;
  /** De lijst van Bestanden: je hoofdmap zonder de hoofdmappen van je bibliotheken (null: er
   * staat verder niets in) */
  main: ReactNode;
  /** De lijst van een bibliotheek (de inhoud van haar hoofdmap) */
  library(section: Section): ReactNode;
  /** Een nieuwe volgorde of dichte secties (meteen in beeld; dit component bewaart ze) */
  onLayout(layout: Layout): void;
}

export default function LibrarySections({ data, main, library, onLayout }: LibrarySectionsProps): JSX.Element {
  const facts = useFacts(data.root_id);
  const numbers = facts ? factsOf(facts) : null;
  const byId = new Map(data.sections.map((s) => [s.id, s]));
  const order = sectionOrder(data);
  const closed = data.layout.closed;
  const save = useSaver();
  // Wat er gesleept wordt: een ref (dragover komt al vóór de volgende render), de state alleen
  // voor het uiterlijk
  const dragged = useRef<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [hint, setHint] = useState<Hint | null>(null);

  const change = (next: Layout) => {
    onLayout(next);
    save(next);
  };
  // Een sectie gaat open of dicht, of verschuift: de lijsten eronder staan nu ergens anders en
  // rekenen opnieuw uit welke rijen in beeld zijn (ui/virtual.tsx luistert naar resize)
  const shape = `${order.join()}|${closed.join()}`;
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    window.dispatchEvent(new Event("resize"));
  }, [shape]);

  const below = (e: DragEvent<HTMLElement>): boolean => {
    const r = e.currentTarget.getBoundingClientRect();
    return e.clientY > r.top + r.height / 2;
  };
  const stopDrag = () => {
    dragged.current = null;
    setDragging(false);
    setHint(null);
  };

  return (
    <div className={`library-sections${dragging ? " is-dragging" : ""}`} data-files="sections">
      {order.map((id, i) => {
        const section = id === OUTSIDE ? null : byId.get(id);
        if (id !== OUTSIDE && !section) return null;
        const name = section ? section.name : t("blobinfo.libraries.outsideName");
        const isClosed = closed.includes(id);
        const nums = numbers?.get(id);
        const headId = `library-head-${id}`;
        const bodyId = `library-body-${id}`;
        const drop = hint?.id === id ? (hint.after ? " drop-after" : " drop-before") : "";
        return (
          <section
            key={id}
            className={`library-section${isClosed ? " is-closed" : ""}${drop}`}
            data-library={id}
            aria-labelledby={headId}
            onDragOver={(e) => {
              if (!dragged.current) return; // een bestand of map: voor de lijst eronder
              e.preventDefault();
              e.dataTransfer.dropEffect = "move";
              const after = below(e);
              if (hint?.id !== id || hint.after !== after) setHint({ id, after });
            }}
            onDrop={(e) => {
              const from = dragged.current;
              if (!from) return;
              e.preventDefault();
              e.stopPropagation();
              change({ order: dropAt(order, from, id, below(e)), closed });
              stopDrag();
            }}
          >
            <div className="library-section-head">
              <span
                className="library-grip"
                draggable
                title={t("blobinfo.libraries.drag")}
                onDragStart={(e) => {
                  e.stopPropagation();
                  e.dataTransfer.effectAllowed = "move";
                  e.dataTransfer.setData(SECTION_TYPE, id);
                  e.dataTransfer.setData("text/plain", name);
                  const box = e.currentTarget.closest(".library-section-head");
                  if (box instanceof HTMLElement) e.dataTransfer.setDragImage(box, 16, 16);
                  dragged.current = id;
                  setDragging(true);
                }}
                onDragEnd={stopDrag}
              >
                <Icon name="grip" size={20} />
              </span>
              <button
                type="button"
                id={headId}
                className="library-toggle"
                aria-expanded={!isClosed}
                aria-controls={bodyId}
                onClick={() => change({ order, closed: toggle(closed, id) })}
              >
                <Icon name={isClosed ? "chevron-right" : "chevron-down"} size={16} />
                <Icon name={section ? (ICONS[section.kind] ?? "folder") : "folder"} size={20} />
                <strong className="library-name">{name}</strong>
                <span className="muted library-kind">
                  {section ? kindText(section.kind) : t("blobinfo.libraries.outsideNote")}
                </span>
              </button>
              <span className="library-facts">
                {nums && (
                  <>
                    <span data-fact="size">{fmt.bytes(nums.logical)}</span>
                    <span data-fact="files">{t("blobinfo.libraries.files", { n: nums.files })}</span>
                    <span data-fact="copies">{librariesCopiesText(nums)}</span>
                  </>
                )}
              </span>
              <span className="library-tools">
                {section && (
                  <Link to={`/map/${section.root_id}`} className="btn ghost">
                    {t("blobinfo.libraries.open")}
                  </Link>
                )}
                <IconButton
                  icon="chevron-up"
                  label={t("blobinfo.libraries.up", { name })}
                  disabled={i === 0}
                  onClick={() => change({ order: move(order, id, -1), closed })}
                />
                <IconButton
                  icon="chevron-down"
                  label={t("blobinfo.libraries.down", { name })}
                  disabled={i === order.length - 1}
                  onClick={() => change({ order: move(order, id, 1), closed })}
                />
              </span>
            </div>
            {!isClosed && (
              <div className="library-section-body" id={bodyId}>
                {section ? (
                  library(section)
                ) : main === null ? (
                  <p className="muted">{t("blobinfo.libraries.emptyOutside")}</p>
                ) : (
                  main
                )}
              </div>
            )}
          </section>
        );
      })}
      {facts && (
        <p className="muted library-total" data-files="total">
          {t("blobinfo.libraries.total")}: {totalText(facts)}
        </p>
      )}
    </div>
  );
}
