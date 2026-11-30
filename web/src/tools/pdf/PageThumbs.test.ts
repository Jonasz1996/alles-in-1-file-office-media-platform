import { describe, expect, it } from "vitest";
import { appendPage } from "./PageThumbs";

describe("appendPage", () => {
  it("zet een nummer achteraan", () => {
    expect(appendPage("", 3)).toBe("3");
    expect(appendPage("1-3", 5)).toBe("1-3, 5");
    expect(appendPage("1-3, ", 5)).toBe("1-3, 5");
  });
});
