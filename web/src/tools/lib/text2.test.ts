import { describe, expect, it } from "vitest";
import { inspectChars, numeronym, obfuscate } from "./text2";

describe("tekst-hulpjes", () => {
  it("maakt numeroniemen per woord", () => {
    expect(numeronym("internationalization en localization")).toBe("i18n en l10n");
    expect(numeronym("Kubernetes!")).toBe("K8s!");
  });

  it("verbergt het midden", () => {
    expect(obfuscate("geheim-wachtwoord", 2, 2)).toBe("ge*************rd");
    expect(obfuscate("ab cd ef", 1, 0, "•")).toBe("a• •• ••");
    expect(obfuscate("ab cd", 0, 0, "x", false)).toBe("xxxxx");
  });

  it("toont elk teken, ook onzichtbare", () => {
    const got = inspectChars("Aé​😀");
    expect(got.map((c) => c.code)).toEqual(["U+0041", "U+00E9", "U+200B", "U+1F600"]);
    expect(got.map((c) => c.kind)).toEqual(["upper", "lower", "control", "symbol"]);
    expect(got[3].utf8).toBe("F0 9F 98 80");
  });
});
