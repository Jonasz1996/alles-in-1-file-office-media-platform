import { describe, expect, it } from "vitest";
import { ocrName } from "./OcrImage";

describe("tekstherkenning als .txt (punt 140)", () => {
  it("de naam van de afbeelding met .txt", () => {
    expect(ocrName("bon 12.jpg")).toBe("bon 12.txt");
    expect(ocrName("scan.v2.png")).toBe("scan.v2.txt");
  });
  it("zonder naam: tekst.txt", () => {
    expect(ocrName()).toBe("tekst.txt");
    expect(ocrName(".png")).toBe("tekst.txt");
  });
});
