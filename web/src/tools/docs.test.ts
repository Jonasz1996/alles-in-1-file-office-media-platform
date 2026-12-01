import { describe, expect, it } from "vitest";
import nl from "../i18n/areas/tools.nl";
import { TOOLS } from "./registry";

// docs/tools.md als tekst (Vite leest het bij het testen; het komt niet in de app)
const files = import.meta.glob("../../../docs/tools.md", { query: "?raw", import: "default", eager: true });
const doc = Object.values(files)[0] as string;

describe("docs/tools.md (backlog-tools punt 129)", () => {
  it("heeft in Alle tools een regel voor elke tool, met de naam uit de app", () => {
    expect(doc).toContain("## Alle tools");
    const table = doc.split("## Alle tools")[1].split("\n## ")[0];
    const items = nl.items as Record<string, { name: string }>;
    const missing = TOOLS.filter((tool) => !table.includes(`| \`${tool.id}\` | ${items[tool.id]?.name} |`)).map((tool) => tool.id);
    expect(missing).toEqual([]);
  });
});
