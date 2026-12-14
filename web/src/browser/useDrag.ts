// Slepen binnen de bestandsbrowser: rijen en cellen oppakken, loslaten op een map in de lijst of
// in het pad erboven. Wat er gesleept wordt staat in dragState; de dataTransfer krijgt alleen de
// ids (NODE_TYPE) en een badge met het aantal. Een doel dat niet kan, krijgt dropEffect "none" en
// de reden via de live region (één keer per reden, niet bij elke dragover).
//
// Bestanden van je pc (Verkenner, Finder) kun je ook op een map in de lijst of in het pad loslaten:
// dan komen ze in die map, niet in de map die open staat (UX 1-12; deps.upload). En tussen twee
// vensters (of tabbladen) van het platform: wat je in het ene oppakt, laat je in het andere los op
// een map; dragState is er dan niet, de ids staan in de dataTransfer (deps.lookup).

import { type DragEvent, useEffect, useMemo, useRef } from "react";
import type { FileNode } from "../api";
import { t } from "../i18n";
import { announce } from "../ui/toast";
import { dragState, dropDecision, EdgeScroller, hasNodes, NODE_TYPE, setDragBadge, wantsCopy } from "./dragState";
import type { DragCallbacks } from "./rowEvents";

export interface DragDeps {
  /** De node op plek i in de lijst (zoals die getoond wordt) */
  get(i: number): FileNode | undefined;
  /** Wat er meegaat als je rij i oppakt: de selectie als i erin zit, anders alleen i */
  pick(i: number): readonly FileNode[];
  /** De map die open staat (waar ze vandaan komen) */
  folderId: string | null;
  me: string | null;
  setDropId(id: string | null): void;
  /** Verplaatsen of kopiëren naar map target */
  transfer(nodes: readonly FileNode[], target: FileNode, mode: "cut" | "copy"): void;
  /** Bestanden van buiten de app (je pc): mag het in map target, en uploaden (synchroon aanroepen) */
  upload?: { can(target: FileNode): boolean; drop(dt: DataTransfer, target: FileNode): void };
  /** De nodes bij ids uit een ander venster (zoals je ze nu ziet) */
  lookup?: (ids: string[]) => Promise<FileNode[]>;
}

/** De ids uit de dataTransfer van een ander venster (NODE_TYPE), of [] als ze er niet in staan. */
export function droppedIds(dt: DataTransfer): string[] {
  try {
    const ids: unknown = JSON.parse(dt.getData(NODE_TYPE) || "[]");
    return Array.isArray(ids) ? ids.filter((x): x is string => typeof x === "string").slice(0, 1000) : [];
  } catch {
    return [];
  }
}

/** Sleep je bestanden van buiten de browser (je pc)? */
function external(dt: DataTransfer | null): boolean {
  return !!dt && Array.from(dt.types ?? []).includes("Files");
}

export interface DragApi {
  /** Voor de lijst of het raster (useRowEvents) */
  rows: DragCallbacks;
  /** Voor een map buiten de lijst (een stap in het pad) */
  target(node: FileNode): {
    onDragOver(e: DragEvent<HTMLElement>): void;
    onDragLeave(): void;
    onDrop(e: DragEvent<HTMLElement>): void;
  };
  /** Bij elke dragover op de pagina: automatisch scrollen bij de rand */
  edge(e: DragEvent<HTMLElement>): void;
}

export function useDrag(deps: DragDeps): DragApi {
  const latest = useRef(deps);
  latest.current = deps;
  const lastReason = useRef<string | null>(null);
  const scroller = useMemo(() => new EdgeScroller(), []);

  useEffect(() => () => scroller.stop(), [scroller]);

  return useMemo(() => {
    const d = () => latest.current;

    /** Of loslaten op target kan; zet dropEffect en (bij nee) meldt de reden. */
    function over(target: FileNode | undefined, e: DragEvent<HTMLElement>): boolean {
      const drag = dragState.get();
      if (!drag && external(e.dataTransfer)) {
        // Van je pc: op een map waarin je mag schrijven in die map, anders doet de pagina het
        const up = d().upload;
        if (!target || target.kind !== "dir" || !up?.can(target)) {
          d().setDropId(null);
          return false;
        }
        e.preventDefault();
        e.stopPropagation();
        e.dataTransfer.dropEffect = "copy";
        d().setDropId(target.id);
        return true;
      }
      if (!drag && hasNodes(e.dataTransfer)) {
        // Uit een ander venster: op een map waarin je mag schrijven (de server kijkt de rest na)
        if (!target || target.kind !== "dir" || !d().upload?.can(target) || !d().lookup) {
          e.preventDefault();
          e.dataTransfer.dropEffect = "none";
          d().setDropId(null);
          return false;
        }
        e.preventDefault();
        e.stopPropagation();
        e.dataTransfer.dropEffect = wantsCopy(e) ? "copy" : "move";
        d().setDropId(target.id);
        return true;
      }
      if (!drag || !hasNodes(e.dataTransfer)) return false;
      // Binnen de app altijd zelf afhandelen: de pagina (upload) doet er niets mee
      e.preventDefault();
      e.stopPropagation();
      if (!target || target.kind !== "dir") {
        e.dataTransfer.dropEffect = "none";
        d().setDropId(null);
        return false;
      }
      const decision = dropDecision(drag, target, wantsCopy(e), d().me);
      if (decision.effect === "none") {
        e.dataTransfer.dropEffect = "none";
        d().setDropId(null);
        const reason = decision.reason ? t(`browser.reasons.${decision.reason}`) : null;
        if (reason && reason !== lastReason.current) {
          lastReason.current = reason;
          announce(reason);
        }
        return false;
      }
      lastReason.current = null;
      e.dataTransfer.dropEffect = decision.effect;
      d().setDropId(target.id);
      return true;
    }

    function drop(target: FileNode | undefined, e: DragEvent<HTMLElement>): void {
      const drag = dragState.get();
      if (!drag && external(e.dataTransfer)) {
        const up = d().upload;
        d().setDropId(null);
        if (!target || target.kind !== "dir" || !up?.can(target)) return; // de pagina uploadt
        e.preventDefault();
        e.stopPropagation();
        up.drop(e.dataTransfer, target);
        return;
      }
      if (!drag && hasNodes(e.dataTransfer)) {
        e.preventDefault();
        e.stopPropagation();
        d().setDropId(null);
        const lookup = d().lookup;
        if (!target || target.kind !== "dir" || !d().upload?.can(target) || !lookup) return;
        const ids = droppedIds(e.dataTransfer).filter((id) => id !== target.id);
        const mode = wantsCopy(e) ? "copy" : "cut";
        if (ids.length)
          void lookup(ids).then(
            (nodes) => {
              const moving = nodes.filter((n) => n.parent_id !== target.id || mode === "copy");
              if (moving.length) d().transfer(moving, target, mode);
            },
            () => {},
          );
        return;
      }
      if (!drag || !hasNodes(e.dataTransfer)) return;
      e.preventDefault();
      e.stopPropagation();
      scroller.stop();
      d().setDropId(null);
      if (target && target.kind === "dir") {
        const decision = dropDecision(drag, target, wantsCopy(e), d().me);
        if (decision.effect !== "none") d().transfer(drag.nodes, target, decision.effect === "copy" ? "copy" : "cut");
      }
      dragState.end();
    }

    const rows: DragCallbacks = {
      onDragStart(i, e) {
        const nodes = d().pick(i);
        if (!nodes.length) {
          e.preventDefault();
          return;
        }
        const info = dragState.start(nodes, d().folderId);
        e.dataTransfer.effectAllowed = "copyMove";
        e.dataTransfer.setData(NODE_TYPE, JSON.stringify(info.ids));
        e.dataTransfer.setData("text/plain", nodes.map((n) => n.name).join("\n"));
        setDragBadge(e.dataTransfer, t("browser.dragBadge", { n: nodes.length }));
        lastReason.current = null;
      },
      onDragOver(i, e) {
        if (i === null) {
          if (!dragState.get() && (external(e.dataTransfer) || hasNodes(e.dataTransfer))) d().setDropId(null);
          if (dragState.get() && hasNodes(e.dataTransfer)) over(undefined, e);
          return;
        }
        over(d().get(i), e);
      },
      onDrop(i, e) {
        drop(i === null ? undefined : d().get(i), e);
      },
      onDragLeave() {
        d().setDropId(null);
      },
      onDragEnd() {
        scroller.stop();
        d().setDropId(null);
        dragState.end();
      },
    };

    return {
      rows,
      target: (node: FileNode) => ({
        onDragOver: (e: DragEvent<HTMLElement>) => {
          over(node, e);
        },
        onDragLeave: () => d().setDropId(null),
        onDrop: (e: DragEvent<HTMLElement>) => drop(node, e),
      }),
      edge(e: DragEvent<HTMLElement>) {
        if (dragState.get()) scroller.update(e.clientY);
      },
    };
  }, [scroller]);
}
