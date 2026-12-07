import { describe, expect, it } from "vitest";
import { fileNameOf, lineKind } from "./api";

describe("opnsense", () => {
  it("leest de bestandsnaam zoals de server hem geeft", () => {
    expect(fileNameOf('attachment; filename="config-fw.thuis.lan-20261207090503.xml"')).toBe(
      "config-fw.thuis.lan-20261207090503.xml",
    );
    expect(fileNameOf("attachment; filename=config-a.xml")).toBe("config-a.xml");
    expect(fileNameOf(null)).toBe("config.xml");
  });

  it("kleurt de regels van een diff", () => {
    expect(["--- a", "+++ b", "@@ -1 +1 @@", "+  <x/>", "-  <y/>", "   <z/>"].map(lineKind)).toEqual([
      "file",
      "file",
      "hunk",
      "add",
      "del",
      "same",
    ]);
  });
});
