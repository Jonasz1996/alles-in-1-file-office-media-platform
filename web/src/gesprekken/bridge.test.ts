// De token-brug van de Android-app (api.ts, appBridge): in de WebView van Gesprekken komt het
// access-token van de app, niet van het refresh-cookie.
import { afterEach, describe, expect, it } from "vitest";
import { Api } from "../api";

type Bridge = { postMessage(m: string): void; onmessage: ((e: { data: string }) => void) | null };

function install(reply: string): string[] {
  const asked: string[] = [];
  const bridge: Bridge = {
    onmessage: null,
    postMessage(m) {
      asked.push(m);
      setTimeout(() => bridge.onmessage?.({ data: reply }), 0);
    },
  };
  (globalThis as { PlatformApp?: Bridge }).PlatformApp = bridge;
  return asked;
}

afterEach(() => {
  delete (globalThis as { PlatformApp?: Bridge }).PlatformApp;
});

describe("token van de Android-app", () => {
  it("vraagt het token aan de app en haalt de gebruiker op, zonder /auth/refresh", async () => {
    const asked = install("tok-1");
    const seen: string[] = [];
    const api = new Api(async (input, init) => {
      seen.push(`${String(input)} ${new Headers(init?.headers).get("Authorization")}`);
      return new Response(JSON.stringify({ id: "u1", display_name: "Jonas" }), { status: 200 });
    });
    const user = await api.refresh();
    expect(user?.id).toBe("u1");
    expect(asked).toEqual(["token"]);
    expect(seen).toEqual(["/api/v1/auth/me Bearer tok-1"]);
    expect(api.loggedIn).toBe(true);
  });

  it("geen token van de app: niet ingelogd", async () => {
    install("");
    const api = new Api(async () => new Response(null, { status: 500 }));
    expect(await api.refresh()).toBeNull();
    expect(api.loggedIn).toBe(false);
  });
});
