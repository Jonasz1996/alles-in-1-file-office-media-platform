import { describe, expect, it } from "vitest";
import { safeDecode } from "./TextTools";

describe("safeDecode", () => {
  it("decodeert, en laat een kapotte %-code staan in plaats van te vallen", () => {
    expect(safeDecode("/caf%C3%A9")).toBe("/café");
    expect(safeDecode("/%E0%A4%A")).toBe("/%E0%A4%A");
    expect(safeDecode("/100%")).toBe("/100%");
  });
});
