import { describe, expect, it, vi } from "vitest";
import { accentText, applyAccent, applyBackground, brandingUrl, loadBranding, setBranding } from "./branding";

describe("huisstijl", () => {
  it("vraagt het één keer en valt terug op de standaard", async () => {
    const fetchFn = vi.fn(async () => new Response(JSON.stringify({ logo: "abc", background: null })));
    const a = await loadBranding(fetchFn as unknown as typeof fetch);
    const b = await loadBranding(fetchFn as unknown as typeof fetch);
    expect(a).toEqual({ logo: "abc", background: null, accent: null });
    expect(b).toBe(a);
    expect(fetchFn).toHaveBeenCalledTimes(1);
    setBranding({ logo: null, background: "x" });
    expect(brandingUrl("background", "x y")).toBe("/api/v1/branding/background?v=x%20y");
  });
});

describe("de achtergrond op elke pagina", () => {
  it("een klasse en het adres op <html>, en weer weg", () => {
    const props = new Map<string, string>();
    const classes = new Set<string>();
    const root = {
      style: {
        setProperty: (k: string, v: string) => props.set(k, v),
        removeProperty: (k: string) => props.delete(k),
        getPropertyValue: (k: string) => props.get(k) ?? "",
      },
      classList: {
        add: (c: string) => classes.add(c),
        remove: (c: string) => classes.delete(c),
        contains: (c: string) => classes.has(c),
      },
    } as unknown as HTMLElement;
    applyBackground("v1", root);
    expect(root.classList.contains("brand-bg")).toBe(true);
    expect(root.style.getPropertyValue("--brand-bg")).toBe('url("/api/v1/branding/background?v=v1")');
    applyAccent("#a0144b", root);
    expect(root.style.getPropertyValue("--accent")).toBe("#a0144b");
    expect(root.style.getPropertyValue("--accent-fg")).toBe("#ffffff");
    applyAccent("url(x)", root);
    expect(root.style.getPropertyValue("--accent")).toBe("");
    applyBackground(null, root);
    expect(root.classList.contains("brand-bg")).toBe(false);
    expect(root.style.getPropertyValue("--brand-bg")).toBe("");
  });
});

describe("tekst op de accentkleur", () => {
  it("wit op donker, zwart op licht", () => {
    expect(accentText("#1d5fd1")).toBe("#ffffff");
    expect(accentText("#ffd400")).toBe("#1a1a1a");
    expect(accentText("#000000")).toBe("#ffffff");
  });
});
