import { describe, expect, it, vi } from "vitest";
import { brandingUrl, loadBranding, setBranding } from "./branding";

describe("huisstijl", () => {
  it("vraagt het één keer en valt terug op de standaard", async () => {
    const fetchFn = vi.fn(async () => new Response(JSON.stringify({ logo: "abc", background: null })));
    const a = await loadBranding(fetchFn as unknown as typeof fetch);
    const b = await loadBranding(fetchFn as unknown as typeof fetch);
    expect(a).toEqual({ logo: "abc", background: null });
    expect(b).toBe(a);
    expect(fetchFn).toHaveBeenCalledTimes(1);
    setBranding({ logo: null, background: "x" });
    expect(brandingUrl("background", "x y")).toBe("/api/v1/branding/background?v=x%20y");
  });
});
