import { describe, expect, it, vi } from "vitest";
import { acceptOf, downloadName, installHostless, type Picked } from "./hostless";

/** Een nagemaakt venster van een editor: net genoeg voor installHostless. */
function fakeWindow() {
  const native = { anchor: vi.fn(), input: vi.fn() };
  class A {
    href = "";
    download = "";
    hasAttribute(n: string) {
      return n === "download" && this.download !== "";
    }
    click() {
      native.anchor(this);
    }
  }
  class I {
    type = "file";
    accept = "";
    multiple = false;
    files: unknown = null;
    events: string[] = [];
    click() {
      native.input(this);
    }
    dispatchEvent(e: Event) {
      this.events.push(e.type);
      return true;
    }
  }
  class DT {
    list: File[] = [];
    items = { add: (f: File) => this.list.push(f) };
    get files() {
      return this.list;
    }
  }
  let n = 0;
  const win = {
    URL: { createObjectURL: (_: Blob) => `blob:x/${++n}`, revokeObjectURL: (_: string) => {} },
    HTMLAnchorElement: A,
    HTMLInputElement: I,
    DataTransfer: DT,
    Blob,
    File,
    Event,
    DOMException,
    setTimeout: (f: () => void, ms: number) => setTimeout(f, ms),
    document: { addEventListener: vi.fn(), removeEventListener: vi.fn() },
    showSaveFilePicker: vi.fn(),
  };
  return { win: win as unknown as Parameters<typeof installHostless>[0], native, A, I };
}

const tick = () => new Promise((r) => setTimeout(r, 0));

describe("de editors zonder bridge", () => {
  it("zonder save: alleen openen via ons, downloads blijven van de editor (Tekenen)", async () => {
    const { win, native, A, I } = fakeWindow();
    const pick = vi.fn(async (): Promise<Picked> => [new File(["x"], "logo.svg")]);
    installHostless(win, { pick });
    const a = new A();
    a.download = "logo.svg";
    a.href = win.URL.createObjectURL(new Blob(["<svg/>"]));
    a.click();
    expect(native.anchor).toHaveBeenCalledTimes(1);
    const input = new I();
    input.click();
    await tick();
    expect(pick).toHaveBeenCalledTimes(1);
    expect(input.events).toContain("change");
    expect(native.input).not.toHaveBeenCalled();
  });

  it("neemt een download over, ook als de URL meteen ingetrokken wordt", () => {
    const { win, native, A } = fakeWindow();
    const save = vi.fn();
    installHostless(win, { pick: async () => null, save });
    const blob = new Blob(["png"]);
    const a = new A();
    a.href = win.URL.createObjectURL(blob);
    a.download = "map/foto.png";
    win.URL.revokeObjectURL(a.href);
    a.click();
    expect(save).toHaveBeenCalledWith("foto.png", blob);
    expect(native.anchor).not.toHaveBeenCalled();
    // Een gewone link zonder download gaat gewoon
    const b = new A();
    b.href = "https://example.org/";
    b.click();
    expect(native.anchor).toHaveBeenCalledWith(b);
  });

  it("leest een data: URL", async () => {
    const { win, A } = fakeWindow();
    const save = vi.fn();
    installHostless(win, { pick: async () => null, save });
    const a = new A();
    a.href = "data:text/plain;base64,aGFsbG8=";
    a.download = "a.txt";
    a.click();
    expect(await (save.mock.calls[0][1] as Blob).text()).toBe("hallo");
  });

  it("vraagt bij openen: van de pc de gewone kiezer, uit Bestanden het bestand in de input", async () => {
    const { win, native, I } = fakeWindow();
    let answer: Picked = "pc";
    const pick = vi.fn(async () => answer);
    installHostless(win, { pick, save: () => {} });
    const input = new I();
    input.accept = "image/*";
    input.click();
    await tick();
    expect(pick).toHaveBeenCalledWith("image/*", false);
    expect(native.input).toHaveBeenCalledWith(input);

    answer = [new File(["x"], "foto.jpg", { type: "image/jpeg" })];
    input.click();
    await tick();
    expect((input.files as File[])[0].name).toBe("foto.jpg");
    expect(input.events).toEqual(["input", "change"]);
    expect(native.input).toHaveBeenCalledTimes(1);

    // Een andere input dan een bestandskiezer gaat gewoon
    const text = new I();
    text.type = "text";
    text.click();
    expect(native.input).toHaveBeenCalledTimes(2);
  });

  it("showSaveFilePicker schrijft naar save", async () => {
    const { win } = fakeWindow();
    const save = vi.fn();
    installHostless(win, { pick: async () => null, save });
    const handle = (await (win as unknown as { showSaveFilePicker: (o: object) => Promise<any> }).showSaveFilePicker({
      suggestedName: "ontwerp.fig",
    })) as { createWritable(): Promise<{ write(c: unknown): Promise<void>; close(): Promise<void> }> };
    const w = await handle.createWritable();
    await w.write("ab");
    await w.write({ type: "write", data: "cd" });
    await w.close();
    expect(save.mock.calls[0][0]).toBe("ontwerp.fig");
    expect(await (save.mock.calls[0][1] as Blob).text()).toBe("abcd");
  });

  it("zet alles terug", () => {
    const { win, native, A } = fakeWindow();
    const before = win.URL.createObjectURL;
    const undo = installHostless(win, { pick: async () => null, save: vi.fn() });
    undo();
    expect(win.URL.createObjectURL).toBe(before);
    const a = new A();
    a.href = "blob:x/1";
    a.download = "a";
    a.click();
    expect(native.anchor).toHaveBeenCalled();
  });

  it("namen en accept-lijsten", () => {
    expect(downloadName({ download: "", href: "blob:x/1" })).toBe("bestand");
    expect(downloadName({ download: "..", href: "" })).toBe("bestand");
    expect(downloadName({ download: "", href: "https://x/y/plan.dxf" })).toBe("plan.dxf");
    expect(acceptOf({ types: [{ accept: { "image/*": [".png", ".jpg"] } }] })).toBe("image/*,.png,.jpg");
    expect(acceptOf(undefined)).toBe("");
  });
});

describe("een gekozen bestand in de editor zetten", () => {
  it("accept-lijsten", async () => {
    const { fits } = await import("./hostless");
    const png = { name: "Foto.PNG", type: "image/png" };
    expect(fits("", png)).toBe(true);
    expect(fits(".png,.jpg", png)).toBe(true);
    expect(fits("image/*", png)).toBe(true);
    expect(fits("audio/*,.wav", png)).toBe(false);
    expect(fits("image/png", png)).toBe(true);
  });
});
