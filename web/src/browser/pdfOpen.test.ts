import { describe, expect, it } from "vitest";
import type { OfficeStatus } from "../office/types";
import { pdfOpen } from "./pdfOpen";
import { fileNode } from "./testNodes";

const office = (formats: string[]): OfficeStatus => ({
  enabled: true,
  editing: true,
  state: "ok",
  edit_formats: formats,
  new_kinds: ["docx"],
  max_bytes: 100 * 1024 * 1024,
});
const pdf = fileNode({ id: "rapport.pdf", size: 1000 });
const on = () => true;
const off = () => false;

describe("een PDF openen in Bestanden (bug 13)", () => {
  it("office als die PDF's bewerkt, anders de plugin, anders de viewer", () => {
    expect(pdfOpen(pdf, office(["docx", "pdf"]), on, false)).toBe("office");
    expect(pdfOpen(pdf, office(["docx"]), on, false)).toBe("pdf-edit");
    expect(pdfOpen(pdf, office(["docx"]), off, false)).toBeNull();
    expect(pdfOpen(pdf, null, off, false)).toBeNull();
  });
  it("geen PDF of een gast: de viewer", () => {
    expect(pdfOpen(fileNode({ id: "foto.jpg" }), office(["pdf"]), on, false)).toBeNull();
    expect(pdfOpen(pdf, office(["pdf"]), on, true)).toBeNull();
  });
});
