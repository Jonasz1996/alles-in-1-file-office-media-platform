import { describe, expect, it } from "vitest";
import { svgSize } from "./svgpng";

describe("svgSize", () => {
  it("leest width en height", () => {
    expect(svgSize('<svg xmlns="http://www.w3.org/2000/svg" width="210" height="118" viewBox="0 0 210 118">')).toEqual({ w: 210, h: 118 });
  });

  it("valt terug op de viewBox", () => {
    expect(svgSize('<svg viewBox="0 0 37 37" xmlns="http://www.w3.org/2000/svg"><path/></svg>')).toEqual({ w: 37, h: 37 });
  });

  it("geeft 256 zonder maat", () => {
    expect(svgSize("<svg></svg>")).toEqual({ w: 256, h: 256 });
  });
});
