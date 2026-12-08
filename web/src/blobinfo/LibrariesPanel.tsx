// Je opslag bovenaan Mijn bestanden (plugin blobinfo). Bugfixronde 1 van 8/12, punt 4 (Jonas: "bij
// bestanden iedere aparte bibliotheek duidelijk weergeven de grootte en hoeveel kopieën"), en
// Jonas 8-12 daarna: bovenaan een totaalregel (grootte, bestanden, vrij), dan elke bibliotheek en
// Bestanden (wat erbuiten valt) als eigen blok met grootte, bestanden, kopieën en haar mappen.
// Elk blok klapt in en uit en verschuift (slepen aan het handvat, of met omhoog en omlaag): "als
// ik met de onderste bibliotheek bezig ben wil ik niet elke keer naar onder scrollen". Volgorde
// en dichtgeklapte blokken bewaart de server per gebruiker (layout.ts). Eigen chunk; API:
// GET /api/v1/blobinfo/libraries (api/app/libstorage.py). Zonder bibliotheken: niets.
import { type DragEvent, type JSX, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText, fmt, type MessageKey, t } from "../i18n";
import { Link } from "../links";
import { IconButton } from "../ui/Button";
import { Icon, type IconName } from "../ui/Icon";
import { toast } from "../ui/toast";
import { arrange, byName, dropAt, FIRST_FOLDERS, type Layout, move, OUTSIDE, toggle } from "./layout";
import "./blobinfo.css";

export interface Folder {
  id: string;
  name: string;
}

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
  folders?: Folder[];
  more_folders?: number;
  loose_files?: number;
}

export interface Outside {
  unique: number;
  copies: number | null;
  source: OwnLibrary["source"];
  stored: number | null;
  root_id: string;
  folders: Folder[];
  more_folders: number;
  loose_files: number;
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
  layout?: Layout;
}

/** Eén blok: een bibliotheek, of Bestanden (OUTSIDE). */
export interface Block {
  id: string;
  name: string;
  kind: string;
  icon: IconName;
  root_id: string | null;
  files: number;
  logical: number;
  copies: number | null;
  source: OwnLibrary["source"];
  stored: number | null;
  folders: Folder[];
  more_folders: number;
  loose_files: number;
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

/** De blokken uit het antwoord: Bestanden eerst, dan de bibliotheken (zoals de server ze geeft). */
export function blocksOf(data: OwnLibraries): Block[] {
  const o = data.outside;
  const out: Block[] = [
    {
      id: OUTSIDE,
      name: t("blobinfo.libraries.outsideName"),
      kind: "",
      icon: "folder",
      root_id: null, // je eigen hoofdmap: de lijst hieronder
      files: data.outside_files,
      logical: data.outside_bytes,
      copies: o ? o.copies : null,
      source: o ? o.source : "storage",
      stored: o ? o.stored : null,
      folders: byName(o?.folders ?? []),
      more_folders: o?.more_folders ?? 0,
      loose_files: o?.loose_files ?? 0,
    },
  ];
  for (const l of data.libraries) {
    out.push({
      id: l.id,
      name: l.name,
      kind: l.kind,
      icon: ICONS[l.kind] ?? "folder",
      root_id: l.root_id,
      files: l.files,
      logical: l.logical,
      copies: l.copies,
      source: l.source,
      stored: l.stored,
      folders: byName(l.folders ?? []),
      more_folders: l.more_folders ?? 0,
      loose_files: l.loose_files ?? 0,
    });
  }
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

const OPEN_KEY = "files.libraries";

function wasOpen(): boolean {
  try {
    return localStorage.getItem(OPEN_KEY) !== "closed";
  } catch {
    return true;
  }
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

interface Hint {
  id: string;
  after: boolean;
}

function BlockView({
  block,
  closed,
  first,
  last,
  hint,
  onToggle,
  onMove,
  onDragStart,
  onDragOver,
  onDrop,
  onDragEnd,
}: {
  block: Block;
  closed: boolean;
  first: boolean;
  last: boolean;
  hint: Hint | null;
  onToggle: () => void;
  onMove: (delta: number) => void;
  onDragStart: (e: DragEvent<HTMLElement>) => void;
  onDragOver: (e: DragEvent<HTMLLIElement>) => void;
  onDrop: (e: DragEvent<HTMLLIElement>) => void;
  onDragEnd: () => void;
}): JSX.Element {
  const [all, setAll] = useState(false);
  const shown = all ? block.folders : block.folders.slice(0, FIRST_FOLDERS);
  const hidden = block.folders.length - shown.length;
  const bodyId = `library-block-${block.id}`;
  const drop = hint?.id === block.id ? (hint.after ? " drop-after" : " drop-before") : "";
  return (
    <li className={`library-block${drop}`} data-library={block.id} onDragOver={onDragOver} onDrop={onDrop}>
      <div className="library-head">
        <span
          className="library-grip"
          draggable
          title={t("blobinfo.libraries.drag")}
          onDragStart={onDragStart}
          onDragEnd={onDragEnd}
        >
          <Icon name="grip" size={20} />
        </span>
        <button
          type="button"
          className="library-toggle"
          aria-expanded={!closed}
          aria-controls={bodyId}
          onClick={onToggle}
        >
          <Icon name={closed ? "chevron-right" : "chevron-down"} size={16} />
          <Icon name={block.icon} size={20} />
          <strong className="library-name">{block.name}</strong>
          <span className="muted library-kind">
            {block.id === OUTSIDE ? t("blobinfo.libraries.outsideNote") : kindText(block.kind)}
          </span>
        </button>
        <span className="library-facts">
          <span data-fact="size">{fmt.bytes(block.logical)}</span>
          <span data-fact="files">{t("blobinfo.libraries.files", { n: block.files })}</span>
          <span data-fact="copies">{librariesCopiesText(block)}</span>
          {block.stored !== null && (
            <span data-fact="stored">{t("blobinfo.libraries.stored", { size: fmt.bytes(block.stored) })}</span>
          )}
        </span>
        <span className="library-tools">
          {block.root_id && (
            <Link to={`/map/${block.root_id}`} className="btn ghost">
              {t("blobinfo.libraries.open")}
            </Link>
          )}
          <IconButton
            icon="chevron-up"
            label={t("blobinfo.libraries.up", { name: block.name })}
            disabled={first}
            onClick={() => onMove(-1)}
          />
          <IconButton
            icon="chevron-down"
            label={t("blobinfo.libraries.down", { name: block.name })}
            disabled={last}
            onClick={() => onMove(1)}
          />
        </span>
      </div>
      {!closed && (
        <div className="library-body" id={bodyId}>
          {block.folders.length > 0 ? (
            <ul className="library-folders">
              {shown.map((f) => (
                <li key={f.id}>
                  <Link to={`/map/${f.id}`} title={f.name}>
                    <Icon name="folder" size={16} />
                    <span>{f.name}</span>
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            block.loose_files === 0 && <p className="muted">{t("blobinfo.libraries.empty")}</p>
          )}
          {(hidden > 0 || all || block.more_folders > 0 || block.loose_files > 0) && (
            <p className="library-more muted">
              {(hidden > 0 || all) && (
                <button type="button" className="btn link" onClick={() => setAll(!all)}>
                  {all
                    ? t("blobinfo.libraries.fewerFolders")
                    : t("blobinfo.libraries.allFolders", { count: block.folders.length })}
                </button>
              )}
              {block.more_folders > 0 && <span>{t("blobinfo.libraries.moreFolders", { n: block.more_folders })}</span>}
              {block.loose_files > 0 &&
                (block.root_id ? (
                  <Link to={`/map/${block.root_id}`}>{t("blobinfo.libraries.loose", { n: block.loose_files })}</Link>
                ) : (
                  <span>{t("blobinfo.libraries.loose", { n: block.loose_files })}</span>
                ))}
            </p>
          )}
        </div>
      )}
    </li>
  );
}

export default function LibrariesPanel(): JSX.Element | null {
  const [data, setData] = useState<OwnLibraries | null>(null);
  const [layout, setLayout] = useState<Layout>({ order: [], closed: [] });
  // Het hele paneel dicht geklapt blijft dicht (op dit apparaat): de lijst staat dan bovenaan
  const [open, setOpen] = useState(wasOpen);
  // Wat er gesleept wordt: een ref (dragover komt al vóór de volgende render), de state alleen
  // voor het uiterlijk
  const dragged = useRef<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [hint, setHint] = useState<Hint | null>(null);
  const save = useSaver();
  useEffect(() => {
    const controller = new AbortController();
    api.request<OwnLibraries>("GET", "/api/v1/blobinfo/libraries", undefined, { signal: controller.signal }).then(
      (d) => {
        setData(d);
        if (d.layout) setLayout({ order: d.layout.order ?? [], closed: d.layout.closed ?? [] });
      },
      () => {
        /* geen overzicht: Bestanden werkt gewoon verder */
      },
    );
    return () => controller.abort();
  }, []);
  if (!data || data.libraries.length === 0) return null;
  const blocks = blocksOf(data);
  const byId = new Map(blocks.map((b) => [b.id, b]));
  const order = arrange(
    blocks.map((b) => b.id),
    layout.order,
  );
  const change = (next: Layout) => {
    setLayout(next);
    save(next);
  };
  const below = (e: DragEvent<HTMLLIElement>): boolean => {
    const r = e.currentTarget.getBoundingClientRect();
    return e.clientY > r.top + r.height / 2;
  };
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
        <strong>{t("blobinfo.libraries.total")}</strong> <span data-files="total">{totalText(data)}</span>
      </summary>
      <ol className={`library-blocks${dragging ? " is-dragging" : ""}`}>
        {order.map((id, i) => {
          const block = byId.get(id);
          if (!block) return null;
          return (
            <BlockView
              key={id}
              block={block}
              closed={layout.closed.includes(id)}
              first={i === 0}
              last={i === order.length - 1}
              hint={hint}
              onToggle={() => change({ order, closed: toggle(layout.closed, id) })}
              onMove={(delta) => change({ order: move(order, id, delta), closed: layout.closed })}
              onDragStart={(e) => {
                e.dataTransfer.effectAllowed = "move";
                e.dataTransfer.setData("text/plain", block.name);
                const li = e.currentTarget.closest("li");
                if (li) e.dataTransfer.setDragImage(li, 16, 16);
                dragged.current = id;
                setDragging(true);
              }}
              onDragOver={(e) => {
                if (!dragged.current) return; // geen blok (bv. een bestand van je pc): voor de lijst
                e.preventDefault();
                e.dataTransfer.dropEffect = "move";
                const after = below(e);
                if (hint?.id !== id || hint.after !== after) setHint({ id, after });
              }}
              onDrop={(e) => {
                const from = dragged.current;
                if (!from) return;
                e.preventDefault();
                change({ order: dropAt(order, from, id, below(e)), closed: layout.closed });
                dragged.current = null;
                setDragging(false);
                setHint(null);
              }}
              onDragEnd={() => {
                dragged.current = null;
                setDragging(false);
                setHint(null);
              }}
            />
          );
        })}
      </ol>
    </details>
  );
}
