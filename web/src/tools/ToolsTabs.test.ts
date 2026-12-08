import { describe, expect, it } from "vitest";
import { TABS } from "./registry";
import { OVERVIEWS } from "./ToolsTabs";

describe("de tabbladen van Tools (Jonas 8-12)", () => {
  it("de overzichten zijn die van /tools", () => {
    expect([...OVERVIEWS]).toEqual([...TABS]);
  });
});
