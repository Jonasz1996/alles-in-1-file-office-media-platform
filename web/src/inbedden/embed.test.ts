import { describe, expect, it } from "vitest";
import { mixedContent, originOf } from "./embed";

describe("ingebedde pagina's", () => {
  it("herkent een http-adres in een https-pagina", () => {
    expect(mixedContent("http://192.168.10.5:8123", "https:")).toBe(true);
    expect(mixedContent("HTTP://ha.local", "https:")).toBe(true);
    expect(mixedContent("https://ha.example.org", "https:")).toBe(false);
    expect(mixedContent("http://192.168.10.5:8123", "http:")).toBe(false);
  });

  it("geeft de origin zoals de CSP-melding ze noemt", () => {
    expect(originOf("https://ha.example.org/lovelace/0?kiosk")).toBe("https://ha.example.org");
    expect(originOf("http://192.168.10.5:8123/")).toBe("http://192.168.10.5:8123");
    expect(originOf("https://ha.example.org:443/")).toBe("https://ha.example.org");
    expect(originOf("inline")).toBe("");
    expect(originOf("")).toBe("");
    expect(originOf("data:text/html,hoi")).toBe("");
  });
});
