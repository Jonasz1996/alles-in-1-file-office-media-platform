import { describe, expect, it } from "vitest";
import { NODE_TYPE } from "./dragState";
import { droppedIds } from "./useDrag";

const dt = (data: string) => ({ getData: (type: string) => (type === NODE_TYPE ? data : "") }) as unknown as DataTransfer;

describe("slepen uit een ander venster", () => {
  it("leest de ids uit de dataTransfer, en niets bij rommel", () => {
    expect(droppedIds(dt('["a","b"]'))).toEqual(["a", "b"]);
    expect(droppedIds(dt('["a",3,null]'))).toEqual(["a"]);
    expect(droppedIds(dt("{nee"))).toEqual([]);
    expect(droppedIds(dt('{"a":1}'))).toEqual([]);
    expect(droppedIds(dt(""))).toEqual([]);
  });
});
