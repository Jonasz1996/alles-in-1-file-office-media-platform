import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { isFavorite, loadFavorites, resetFavoritesForTests, setFavorite } from "./store";

afterEach(() => {
  vi.restoreAllMocks();
  resetFavoritesForTests();
});

describe("favorieten", () => {
  it("weet het pas na het laden, en per gebruiker", async () => {
    const request = vi.spyOn(api, "request").mockResolvedValue(["a"]);
    expect(isFavorite("a")).toBeNull();
    await loadFavorites("eva");
    expect(isFavorite("a")).toBe(true);
    expect(isFavorite("b")).toBe(false);
    await loadFavorites("eva");
    expect(request).toHaveBeenCalledTimes(1);
    request.mockResolvedValue([]);
    await loadFavorites("bram");
    expect(isFavorite("a")).toBe(false);
  });

  it("zet en haalt een ster", async () => {
    resetFavoritesForTests([]);
    const request = vi.spyOn(api, "request").mockResolvedValue(undefined);
    await setFavorite("x", true);
    expect(request).toHaveBeenLastCalledWith("PUT", "/api/v1/favorites/x");
    expect(isFavorite("x")).toBe(true);
    await setFavorite("x", false);
    expect(request).toHaveBeenLastCalledWith("DELETE", "/api/v1/favorites/x");
    expect(isFavorite("x")).toBe(false);
  });
});
