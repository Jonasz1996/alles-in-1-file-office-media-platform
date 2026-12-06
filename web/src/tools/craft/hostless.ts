// De editors zonder bridge (PhotoCraft, DesignCraft, EffectCraft, LightCraft, SoundCraft, CadCraft,
// FigCraft, MaterialCraft, TextureCraft) kennen geen ?host=parent. Ze draaien wel op onze origin
// (/editors/<kind>/), dus de pagina kan in hun venster meekijken:
//
// - openen: de editor opent de bestandskiezer (input type=file .click() of .showPicker(), of
//   showOpenFilePicker). Wij vragen eerst: van je pc (dan alsnog de gewone kiezer) of uit
//   Bestanden (dan zetten wij het bestand in die input en sturen "change").
// - opslaan en exporteren: de editor downloadt (een <a download> met een blob: of data: URL, of
//   showSaveFilePicker). Wij nemen het bestand over en vragen waar het heen moet.
//
// Zonder DOM-afhankelijkheden in de logica zelf: te testen met een nagemaakt venster.

/** Wat de gebruiker koos bij openen: bestanden uit Bestanden, de gewone kiezer van de pc, of niets. */
export type Picked = File[] | "pc" | null;

export interface HostlessHooks {
  /** De editor wil een bestand openen */
  pick(accept: string, multiple: boolean): Promise<Picked>;
  /** De editor bood een bestand aan om te downloaden; zonder: downloads blijven van de editor
   * (Tekenen bewaart die zelf, kept.ts) en alleen openen gaat via ons */
  save?(name: string, blob: Blob): void;
}

/** Het deel van het venster van de editor dat we gebruiken. */
type EditorWindow = Window & typeof globalThis & {
  showOpenFilePicker?: (o?: unknown) => Promise<unknown[]>;
  showSaveFilePicker?: (o?: { suggestedName?: string }) => Promise<unknown>;
};

/** De naam van een download, zonder map en zonder rare tekens. */
export function downloadName(a: { download: string; href: string }): string {
  const fromHref = a.href.startsWith("blob:") || a.href.startsWith("data:") ? "" : (a.href.split("/").pop() ?? "");
  const base = (a.download || fromHref).split(/[\\/]/).pop() ?? "";
  const clean = base.replace(/[\u0000-\u001f]/g, "").trim().slice(0, 255);
  return clean && clean !== "." && clean !== ".." ? clean : "bestand";
}

/** De accept-lijst van showOpenFilePicker als tekst zoals bij een input (".png,image/*"). */
export function acceptOf(options: unknown): string {
  const types = (options as { types?: { accept?: Record<string, string | string[]> }[] } | undefined)?.types ?? [];
  const out: string[] = [];
  for (const type of types) {
    for (const [mime, exts] of Object.entries(type.accept ?? {})) {
      out.push(mime, ...(Array.isArray(exts) ? exts : [exts]));
    }
  }
  return out.filter(Boolean).join(",");
}

function dataBlob(url: string): Blob | null {
  const m = /^data:([^,]*?)(;base64)?,(.*)$/s.exec(url);
  if (!m) return null;
  const type = m[1] || "application/octet-stream";
  if (m[2]) {
    const bin = atob(m[3]);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new Blob([bytes], { type });
  }
  return new Blob([decodeURIComponent(m[3])], { type });
}

/** Een schrijfbaar bestand voor showSaveFilePicker: wat de editor schrijft, gaat bij close() naar save. */
function fakeHandle(name: string, save: (name: string, blob: Blob) => void) {
  return {
    kind: "file" as const,
    name,
    async getFile() {
      return new File([], name);
    },
    async queryPermission() {
      return "granted";
    },
    async requestPermission() {
      return "granted";
    },
    async createWritable() {
      const parts: BlobPart[] = [];
      return {
        async write(chunk: unknown) {
          const c = chunk as { type?: string; data?: unknown };
          if (c && typeof c === "object" && typeof c.type === "string" && !(chunk instanceof Blob)) {
            if (c.type === "write" && c.data !== undefined) parts.push(c.data as BlobPart);
            if (c.type === "truncate") parts.length = 0;
            return;
          }
          parts.push(chunk as BlobPart);
        },
        async seek() {},
        async truncate(size: number) {
          if (size === 0) parts.length = 0;
        },
        async close() {
          save(name, new Blob(parts));
        },
        async abort() {},
      };
    },
  };
}

/**
 * Kijk mee in het venster van een editor zonder bridge. Geeft een functie om alles terug te zetten.
 */
export function installHostless(win: EditorWindow, hooks: HostlessHooks): () => void {
  const undo: (() => void)[] = [];
  const blobs = new Map<string, Blob>();

  function patch<T extends object, K extends keyof T>(obj: T, key: K, value: T[K]) {
    const had = Object.prototype.hasOwnProperty.call(obj, key);
    const old = obj[key];
    obj[key] = value;
    undo.push(() => {
      if (had) obj[key] = old;
      else delete obj[key];
    });
  }

  // Downloads overnemen (alleen met hooks.save)
  const save = hooks.save;
  if (save) patchDownloads(save);

  function patchDownloads(save: (name: string, blob: Blob) => void) {
    // De blob achter een blob: URL onthouden: editors trekken die vaak meteen na de klik in
    const URLs = win.URL;
    const create = URLs.createObjectURL.bind(URLs);
    const revoke = URLs.revokeObjectURL.bind(URLs);
    patch(URLs, "createObjectURL", (obj: Blob | MediaSource) => {
      const url = create(obj);
      if (obj instanceof win.Blob || obj instanceof Blob) blobs.set(url, obj as Blob);
      return url;
    });
    patch(URLs, "revokeObjectURL", (url: string) => {
      revoke(url);
      // Nog even laten staan: de klik op de link kan net daarvoor gebeurd zijn
      win.setTimeout(() => blobs.delete(url), 60_000);
    });

    /** Een download overnemen: true als het gelukt is (dan geen echte download). */
    function take(a: HTMLAnchorElement): boolean {
      if (!a.hasAttribute("download")) return false;
      const href = a.href;
      const blob = href.startsWith("blob:") ? blobs.get(href) : href.startsWith("data:") ? dataBlob(href) : null;
      if (!blob) return false;
      save(downloadName(a), blob);
      return true;
    }

    const anchor = win.HTMLAnchorElement.prototype;
    const anchorClick = anchor.click;
    patch(anchor, "click", function (this: HTMLAnchorElement) {
      if (!take(this)) anchorClick.call(this);
    });
    // Een link in de pagina zelf waarop geklikt wordt (of een click-event dat de editor stuurt)
    const onClick = (e: Event) => {
      const a = (e.target as Element | null)?.closest?.("a[download]") as HTMLAnchorElement | null;
      if (a && take(a)) e.preventDefault();
    };
    win.document.addEventListener("click", onClick, true);
    undo.push(() => win.document.removeEventListener("click", onClick, true));
  }

  // Openen: eerst kiezen tussen de pc en Bestanden
  const input = win.HTMLInputElement.prototype;
  const inputClick = input.click;
  const inputPicker = input.showPicker as ((this: HTMLInputElement) => void) | undefined;
  function choose(this: HTMLInputElement, native: () => void) {
    void hooks.pick(this.accept, this.multiple).then((r) => {
      if (r === "pc") native();
      else if (r && r.length) {
        const dt = new win.DataTransfer();
        for (const f of r) dt.items.add(new win.File([f], f.name, { type: f.type, lastModified: f.lastModified }));
        this.files = dt.files;
        this.dispatchEvent(new win.Event("input", { bubbles: true }));
        this.dispatchEvent(new win.Event("change", { bubbles: true }));
      } else this.dispatchEvent(new win.Event("cancel", { bubbles: false }));
    });
  }
  patch(input, "click", function (this: HTMLInputElement) {
    if (this.type !== "file") return inputClick.call(this);
    choose.call(this, () => inputClick.call(this));
  });
  if (inputPicker) {
    patch(input, "showPicker", function (this: HTMLInputElement) {
      if (this.type !== "file") return inputPicker.call(this);
      choose.call(this, () => inputPicker.call(this));
    });
  }

  // De File System Access API (Chrome, Edge)
  const openPicker = win.showOpenFilePicker;
  if (openPicker) {
    patch(win, "showOpenFilePicker", async (options?: unknown) => {
      const multiple = (options as { multiple?: boolean } | undefined)?.multiple === true;
      const r = await hooks.pick(acceptOf(options), multiple);
      if (r === "pc") return openPicker.call(win, options);
      if (!r || !r.length) throw new win.DOMException("Geen bestand gekozen", "AbortError");
      const keep = save ?? (() => {});
      return r.map((f) => ({ ...fakeHandle(f.name, keep), getFile: async () => f }));
    });
  }
  if (win.showSaveFilePicker && save) {
    patch(win, "showSaveFilePicker", async (options?: { suggestedName?: string }) =>
      fakeHandle(downloadName({ download: options?.suggestedName ?? "", href: "" }), save),
    );
  }

  return () => {
    for (const f of undo.reverse()) f();
    undo.length = 0;
  };
}

/**
 * Een bestand dat de gebruiker buiten de editor koos (de knoppen boven de editor) in de editor
 * zetten, zoals de editor het zelf zou krijgen: in een bestandskiezer die er al staat (met
 * "change"), anders als een bestand dat je op de editor laat vallen (drop midden in het venster).
 * Geeft terug hoe ("input", "drop").
 */
export function injectFile(win: Window & typeof globalThis, file: File): "input" | "drop" {
  const doc = win.document;
  const dt = new win.DataTransfer();
  dt.items.add(file);
  const input = [...doc.querySelectorAll<HTMLInputElement>("input[type=file]")].find((i) => fits(i.accept, file));
  if (input) {
    input.files = dt.files;
    input.dispatchEvent(new win.Event("input", { bubbles: true }));
    input.dispatchEvent(new win.Event("change", { bubbles: true }));
    return "input";
  }
  const target =
    doc.elementFromPoint(Math.floor(win.innerWidth / 2), Math.floor(win.innerHeight / 2)) ?? doc.body ?? doc.documentElement;
  for (const type of ["dragenter", "dragover", "drop"]) {
    target.dispatchEvent(new win.DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt }));
  }
  return "drop";
}

/** Past een bestand bij een accept-lijst (".png,image/*"; leeg = alles)? */
export function fits(accept: string, file: { name: string; type: string }): boolean {
  const list = accept
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean);
  if (!list.length) return true;
  const name = file.name.toLowerCase();
  const type = file.type.toLowerCase();
  return list.some((a) =>
    a.startsWith(".") ? name.endsWith(a) : a.endsWith("/*") ? type.startsWith(a.slice(0, -1)) : type === a,
  );
}

/** Ctrl+S (Cmd+S op een Mac) in het venster van de editor: zo bewaart de editor zelf, en dat
 * komt dan bij ons binnen als download of als bericht van de bridge. */
export function pressSave(win: Window & typeof globalThis, mac = /Mac|iPhone|iPad/.test(win.navigator.platform)): void {
  const init: KeyboardEventInit = { key: "s", code: "KeyS", ctrlKey: !mac, metaKey: mac, bubbles: true, cancelable: true };
  const target = win.document.activeElement ?? win.document.body ?? win.document.documentElement;
  target.dispatchEvent(new win.KeyboardEvent("keydown", init));
  target.dispatchEvent(new win.KeyboardEvent("keyup", init));
}
