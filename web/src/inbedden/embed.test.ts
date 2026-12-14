import { describe, expect, it } from "vitest";
import { isLoginDone, LOGIN_DONE, mixedContent, originOf, popupFeatures } from "./embed";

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

  it("zet het inlogvenster in het midden van media", () => {
    const win = { screenX: 100, screenY: 50, outerWidth: 1600, outerHeight: 1000 };
    expect(popupFeatures(520, 720, win)).toBe("popup=yes,width=520,height=720,left=640,top=190");
    expect(popupFeatures(520, 720, { screenX: 0, screenY: 0, outerWidth: 400, outerHeight: 500 })).toBe(
      "popup=yes,width=520,height=720,left=0,top=0",
    );
  });

  it("aanvaardt alleen het bericht van Home Assistant zelf", () => {
    const ha = "https://homeassistant.example.org";
    expect(isLoginDone({ origin: ha, data: { type: LOGIN_DONE } }, ha)).toBe(true);
    expect(isLoginDone({ origin: "https://evil.example", data: { type: LOGIN_DONE } }, ha)).toBe(false);
    expect(isLoginDone({ origin: ha, data: { type: "iets anders" } }, ha)).toBe(false);
    expect(isLoginDone({ origin: ha, data: LOGIN_DONE }, ha)).toBe(false);
    expect(isLoginDone({ origin: ha, data: null }, ha)).toBe(false);
    expect(isLoginDone({ origin: "", data: { type: LOGIN_DONE } }, "")).toBe(false);
  });
});

