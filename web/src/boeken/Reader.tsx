// Boeken: een EPUB lezen in de browser (/boeken/lezen/<boek>?bestand=<bestand>; deel 2, 13-12).
// Het e-book komt als zip binnen en wordt hier uitgepakt (epub.ts). Elk hoofdstuk staat in een
// iframe zonder scripts (sandbox; alleen dezelfde oorsprong, zodat deze pagina erin kan
// schrijven) en is eerst schoongemaakt (epubDom.ts). De CSS van het boek en de eigen opmaak
// (lettergrootte, kleuren, lettertype; reader.ts) komen als opgebouwde stylesheets: de CSP van
// de app laat geen inline stijl toe. Waar je bent (hoofdstuk en hoe ver daarin) gaat naar de
// server (Mijn boeken), zodat je op elk apparaat verder leest. Een eigen chunk (lazy vanuit
// BoekenPage): het uitpakken laadt pas wie leest.

import { type JSX, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { useQueryParam } from "../router";
import { Button, IconButton } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Skeleton } from "../ui/Spinner";
import { toast } from "../ui/toast";
import * as A from "./api";
import { type EpubBook, isMedia, mimeOf, openEpub, percentOf, type TocItem } from "./epub";
import { type ChapterCtx, chapterSheets, parseChapter, renderChapter } from "./epubDom";
import { bookPath, pickEpub } from "./model";
import {
  FONTS,
  parseSettings,
  placeKey,
  type ReaderSettings,
  SETTINGS_KEY,
  SIZES,
  stepSize,
  THEMES,
  themeCss,
} from "./reader";

/** Zo lang na het laatste scrollen gaat de plek naar de server */
const SAVE_MS = 4000;
const SKELETON = '<!doctype html><html><head><meta charset="utf-8"></head><body></body></html>';
const dec = new TextDecoder();

type Win = typeof globalThis;

function appDark(): boolean {
  const theme = document.documentElement.getAttribute("data-theme");
  if (theme) return theme === "dark";
  return !!window.matchMedia?.("(prefers-color-scheme: dark)").matches;
}

function readSettings(): ReaderSettings {
  let raw: string | null = null;
  try {
    raw = localStorage.getItem(SETTINGS_KEY);
  } catch {
    // privévenster zonder opslag
  }
  return parseSettings(raw, appDark());
}

function storeSettings(s: ReaderSettings): void {
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(s));
  } catch {
    // privévenster: alleen voor nu
  }
}

function BackLink({ id }: { id: string }): JSX.Element {
  return (
    <nav className="crumbs" aria-label={t("boeken.crumbs")}>
      <Link to={bookPath(id)}>
        <Icon name="chevron-left" size={16} /> {t("boeken.reader.back")}
      </Link>
    </nav>
  );
}

/** /boeken/lezen/<id>: het boek laden en het EPUB kiezen. */
export function ReaderView({ id }: { id: string }): JSX.Element {
  const [wanted] = useQueryParam("bestand");
  const [book, setBook] = useState<A.BookDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setBook(null);
    setError(null);
    A.book(id).then(
      (b) => {
        if (live) setBook(b);
      },
      (e: unknown) => {
        if (live) setError(errorText(e));
      },
    );
    return () => {
      live = false;
    };
  }, [id]);

  const file = useMemo(() => (book ? pickEpub(book.files, wanted, book.mine?.place?.node ?? null) : null), [book, wanted]);

  if (error)
    return (
      <>
        <BackLink id={id} />
        <p role="alert">{error}</p>
      </>
    );
  if (!book) return <Skeleton lines={8} />;
  if (!file)
    return (
      <>
        <BackLink id={id} />
        <PageTitle>{book.title}</PageTitle>
        <p className="muted">{t("boeken.reader.noEpub")}</p>
      </>
    );
  return <Reader key={file.id} book={book} file={file} />;
}

function Reader({ book, file }: { book: A.BookDetail; file: A.BookFile }): JSX.Element {
  const [epub, setEpub] = useState<EpubBook | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [settings, setSettings] = useState<ReaderSettings>(readSettings);
  const [chapter, setChapter] = useState(0);
  const [percent, setPercent] = useState(book.mine?.percent ?? 0);
  const [atEnd, setAtEnd] = useState(false);
  const [status, setStatus] = useState<A.ReadStatus | null>(book.mine?.status ?? null);
  const [doc, setDoc] = useState<Document | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  /** Waar het volgende hoofdstuk begint: bij een anker of op een fractie */
  const target = useRef<{ fraction?: number; hash?: string }>({});
  /** Waar je nu bent, en wat het laatst naar de server ging */
  const where = useRef({ chapter: 0, fraction: 0 });
  const savedKey = useRef("");
  const timer = useRef<number | undefined>(undefined);
  const urls = useRef(new Map<string, string>());
  const sheets = useRef(new Map<string, CSSStyleSheet>());
  const theme = useRef<CSSStyleSheet | null>(null);
  const start = useRef(book.mine?.place?.node === file.id ? book.mine.place : null);

  // Het bestand ophalen en uitpakken; dan het hoofdstuk waar je was
  useEffect(() => {
    let live = true;
    void (async () => {
      try {
        const url = await api.downloadUrl(file.id);
        const res = await fetch(url, { credentials: "same-origin" });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const bytes = new Uint8Array(await res.arrayBuffer());
        let e: EpubBook;
        try {
          e = await openEpub(bytes);
        } catch {
          throw new Error(t("boeken.reader.broken"));
        }
        if (!live) return;
        const place = start.current;
        const at = place ? Math.max(0, Math.min(e.spine.length - 1, place.chapter)) : 0;
        const fraction = place ? place.fraction : 0;
        target.current = { fraction };
        where.current = { chapter: at, fraction };
        savedKey.current = placeKey(at, fraction);
        setChapter(at);
        setEpub(e);
      } catch (e) {
        if (live) setFailed(errorText(e));
      }
    })();
    return () => {
      live = false;
    };
  }, [file.id]);

  // Blob-adressen voor plaatjes uit het boek: bij het eerste gebruik, weg bij het sluiten
  const urlFor = useCallback(
    (path: string): string | null => {
      const have = urls.current.get(path);
      if (have) return have;
      const data = epub?.files.get(path);
      if (!data || !isMedia(path)) return null;
      const url = URL.createObjectURL(new Blob([data as Uint8Array<ArrayBuffer>], { type: mimeOf(path) }));
      urls.current.set(path, url);
      return url;
    },
    [epub],
  );

  useEffect(() => {
    const made = urls.current;
    return () => {
      for (const url of made.values()) URL.revokeObjectURL(url);
      made.clear();
    };
  }, []);

  const chapters = useMemo(() => new Map(epub?.spine.map((c, i) => [c.path, i]) ?? []), [epub]);

  /** De plek naar de server (Mijn boeken); niets als die niet veranderde. */
  const save = useCallback(
    (keepalive = false) => {
      window.clearTimeout(timer.current);
      if (!epub) return;
      const { chapter: c, fraction } = where.current;
      const key = placeKey(c, fraction);
      if (key === savedKey.current) return;
      savedKey.current = key;
      A.setPlace(book.id, { node: file.id, chapter: c, fraction: Math.round(fraction * 10000) / 10000 }, percentOf(epub.spine, c, fraction), keepalive).then(
        (m) => setStatus(m.status),
        () => {
          savedKey.current = "";
        },
      );
    },
    [book.id, file.id, epub],
  );

  /** Hoe ver je bent in dit hoofdstuk (na scrollen), en bewaren als het even stil is. */
  const track = useCallback(() => {
    const win = doc?.defaultView;
    const el = doc?.scrollingElement;
    if (!epub || !win || !el) return;
    const max = el.scrollHeight - win.innerHeight;
    const fraction = max > 4 ? Math.min(1, Math.max(0, win.scrollY / max)) : 0;
    const c = where.current.chapter;
    where.current = { chapter: c, fraction };
    setPercent(percentOf(epub.spine, c, fraction));
    setAtEnd(c === epub.spine.length - 1 && (max <= 4 || fraction > 0.97));
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => save(), SAVE_MS);
  }, [doc, epub, save]);

  /** Naar een hoofdstuk (en eventueel een anker daarin). */
  const go = useCallback(
    (next: number, hash = "") => {
      if (!epub) return;
      const i = Math.max(0, Math.min(epub.spine.length - 1, next));
      if (i === where.current.chapter) {
        if (hash) doc?.getElementById(hash)?.scrollIntoView({ block: "start" });
        return;
      }
      save();
      target.current = hash ? { hash } : { fraction: 0 };
      setChapter(i);
    },
    [epub, doc, save],
  );

  // Het iframe staat klaar: een eigen stylesheet voor de opmaak (uit het venster van het iframe)
  const onLoad = () => {
    const d = frame.current?.contentDocument ?? null;
    const W = d?.defaultView as unknown as Win | null | undefined;
    if (!d || !W) return;
    try {
      theme.current = new W.CSSStyleSheet();
    } catch {
      theme.current = null; // een oude browser: dan zonder opmaak
    }
    setDoc(d);
  };

  // De opmaak (en bewaren op dit apparaat); op dezelfde plek blijven
  useEffect(() => {
    storeSettings(settings);
    const win = doc?.defaultView;
    const el = doc?.scrollingElement;
    if (!theme.current || !win || !el) return;
    const { fraction } = where.current;
    theme.current.replaceSync(themeCss(settings));
    const max = el.scrollHeight - win.innerHeight;
    if (max > 0) win.scrollTo(0, fraction * max);
  }, [settings, doc]);

  // Het hoofdstuk tonen
  useEffect(() => {
    const win = doc?.defaultView as (Window & Win) | null | undefined;
    const item = epub?.spine[chapter];
    if (!epub || !doc || !win || !item) return;
    const read = (p: string): string | null => {
      const f = epub.files.get(p);
      return f ? dec.decode(f) : null;
    };
    const parsed = parseChapter(read(item.path) ?? "");
    const ctx: ChapterCtx = {
      path: item.path,
      urlFor,
      chapterOf: (p) => chapters.get(p) ?? -1,
      outTitle: t("boeken.reader.external"),
    };
    renderChapter(doc, parsed, ctx, epub.language);
    if (theme.current) {
      const list: CSSStyleSheet[] = [];
      for (const s of chapterSheets(parsed, item.path, read, urlFor)) {
        let sheet = sheets.current.get(s.key);
        if (!sheet) {
          sheet = new win.CSSStyleSheet();
          try {
            sheet.replaceSync(s.css());
          } catch {
            // CSS die de browser niet aanneemt: zonder
          }
          sheets.current.set(s.key, sheet);
        }
        list.push(sheet);
      }
      list.push(theme.current);
      doc.adoptedStyleSheets = list;
    }
    // Waar beginnen: bij het anker, op de fractie, of bovenaan
    const want = target.current;
    target.current = {};
    const place = (): number => {
      const el = doc.scrollingElement;
      const anchor = want.hash ? doc.getElementById(want.hash) : null;
      if (anchor) anchor.scrollIntoView({ block: "start" });
      else win.scrollTo(0, el ? (want.fraction ?? 0) * Math.max(0, el.scrollHeight - win.innerHeight) : 0);
      return win.scrollY;
    };
    let at = place();
    // Plaatjes veranderen de hoogte: als je intussen niet scrolde, opnieuw
    const images = Array.from(doc.images);
    if (images.length)
      void Promise.allSettled(images.map((img) => img.decode())).then(() => {
        if (doc.defaultView === win && Math.abs(win.scrollY - at) < 2) at = place();
      });
    where.current = { chapter, fraction: want.fraction ?? 0 };
    track();
    save();
  }, [epub, doc, chapter, chapters, urlFor, track, save]);

  // Scrollen in het iframe (luisteraar van deze pagina: in het iframe draait niets)
  useEffect(() => {
    const win = doc?.defaultView;
    if (!win) return;
    let frameId = 0;
    const onScroll = () => {
      if (frameId) return;
      frameId = window.requestAnimationFrame(() => {
        frameId = 0;
        track();
      });
    };
    win.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      win.removeEventListener("scroll", onScroll);
      if (frameId) window.cancelAnimationFrame(frameId);
    };
  }, [doc, track]);

  // Links in het boek: een hoofdstuk hier, naar buiten in een nieuw tabblad
  useEffect(() => {
    if (!doc) return;
    const onClick = (e: MouseEvent) => {
      const a = (e.target as Element | null)?.closest?.("a, area");
      if (!a) return;
      e.preventDefault();
      const out = a.getAttribute("data-epub-out");
      if (out && /^(https?:\/\/|mailto:)/i.test(out)) {
        window.open(out, "_blank", "noopener,noreferrer");
        return;
      }
      const to = a.getAttribute("data-epub-href");
      if (!to) return;
      const n = Number.parseInt(to, 10);
      if (Number.isFinite(n)) go(n, to.slice(to.indexOf("#") + 1));
    };
    doc.addEventListener("click", onClick);
    return () => doc.removeEventListener("click", onClick);
  }, [doc, go]);

  // Pijltjes links en rechts: vorige en volgende hoofdstuk (ook met de focus in het boek)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      if ((e.target as Element | null)?.closest?.("input, select, textarea, [contenteditable]")) return;
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      e.preventDefault();
      go(where.current.chapter + (e.key === "ArrowRight" ? 1 : -1));
    };
    window.addEventListener("keydown", onKey);
    doc?.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      doc?.removeEventListener("keydown", onKey);
    };
  }, [doc, go]);

  // Weg van de pagina of het tabblad naar de achtergrond: de plek bewaren
  useEffect(() => {
    const hide = () => {
      if (document.visibilityState === "hidden") save(true);
    };
    const leave = () => save(true);
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", leave);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", leave);
      save(true);
    };
  }, [save]);

  const toc: readonly TocItem[] = useMemo(() => {
    if (!epub) return [];
    if (epub.toc.length) return epub.toc;
    return epub.spine.map((_, i) => ({ label: t("boeken.reader.chapter", { n: i + 1 }), chapter: i, hash: "", depth: 0 }));
  }, [epub]);

  const tocIndex = useMemo(() => {
    const same = toc.findIndex((x) => x.chapter === chapter);
    if (same >= 0) return same;
    let found = -1;
    toc.forEach((x, i) => {
      if (x.chapter < chapter) found = i;
    });
    return found;
  }, [toc, chapter]);

  const markRead = async () => {
    try {
      const m = await A.setMine(book.id, { status: "read" });
      setStatus(m?.status ?? "read");
      toast(t("boeken.mine.saved"), { kind: "ok" });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  };

  const fullscreen = () => {
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    else void box.current?.requestFullscreen?.().catch(() => undefined);
  };

  const change = (patch: Partial<ReaderSettings>) => setSettings((s) => ({ ...s, ...patch }));
  const last = epub ? epub.spine.length - 1 : 0;

  return (
    <>
      <BackLink id={book.id} />
      <PageTitle>{book.title}</PageTitle>
      <div className="boeken-reader" ref={box}>
        <div className="toolbar boeken-reader-bar">
          <label className="boeken-reader-toc">
            <span className="sr-only">{t("boeken.reader.toc")}</span>
            <select
              value={tocIndex}
              disabled={!epub}
              onChange={(e) => {
                const item = toc[Number(e.target.value)];
                if (item) go(item.chapter, item.hash);
              }}
            >
              {tocIndex < 0 && <option value={-1}>{t("boeken.reader.toc")}</option>}
              {toc.map((x, i) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: de inhoudsopgave verandert niet
                <option key={i} value={i}>
                  {`${" ".repeat(x.depth * 3)}${x.label}`}
                </option>
              ))}
            </select>
          </label>
          <span className="boeken-reader-size">
            <IconButton
              icon="zoom-out"
              label={t("boeken.reader.smaller")}
              disabled={settings.size <= SIZES[0]}
              onClick={() => change({ size: stepSize(settings.size, -1) })}
            />
            <span className="muted" title={t("boeken.reader.fontSize", { n: settings.size })}>
              {t("boeken.reader.progress", { n: settings.size })}
            </span>
            <IconButton
              icon="zoom-in"
              label={t("boeken.reader.larger")}
              disabled={settings.size >= SIZES[SIZES.length - 1]}
              onClick={() => change({ size: stepSize(settings.size, 1) })}
            />
          </span>
          <label>
            <span className="sr-only">{t("boeken.reader.theme")}</span>
            <select value={settings.theme} onChange={(e) => change({ theme: THEMES.find((x) => x === e.target.value) ?? settings.theme })}>
              {THEMES.map((x) => (
                <option key={x} value={x}>
                  {t(`boeken.reader.themes.${x}`)}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="sr-only">{t("boeken.reader.font")}</span>
            <select value={settings.font} onChange={(e) => change({ font: FONTS.find((x) => x === e.target.value) ?? settings.font })}>
              {FONTS.map((x) => (
                <option key={x} value={x}>
                  {t(`boeken.reader.fonts.${x}`)}
                </option>
              ))}
            </select>
          </label>
          <IconButton icon="fullscreen" label={t("boeken.reader.fullscreen")} onClick={fullscreen} />
        </div>
        {failed ? (
          <p role="alert">{t("boeken.reader.failed", { reason: failed })}</p>
        ) : (
          <>
            {!epub && (
              <p className="muted" role="status">
                {t("boeken.reader.loading")}
              </p>
            )}
            <iframe
              ref={frame}
              className="boeken-reader-frame"
              title={t("boeken.reader.frame")}
              sandbox="allow-same-origin"
              srcDoc={SKELETON}
              onLoad={onLoad}
            />
          </>
        )}
        <div className="boeken-reader-foot">
          <Button disabled={!epub || chapter <= 0} onClick={() => go(chapter - 1)}>
            {t("boeken.reader.previous")}
          </Button>
          <span className="muted" role="status">
            {t("boeken.reader.progress", { n: fmt.number(percent) })}
          </span>
          {atEnd && status !== "read" && (
            <span className="boeken-reader-end">
              {t("boeken.reader.end")}{" "}
              <Button variant="primary" onClick={() => void markRead()}>
                {t("boeken.reader.markRead")}
              </Button>
            </span>
          )}
          <Button disabled={!epub || chapter >= last} onClick={() => go(chapter + 1)}>
            {t("boeken.reader.next")}
          </Button>
        </div>
      </div>
    </>
  );
}

export default ReaderView;
