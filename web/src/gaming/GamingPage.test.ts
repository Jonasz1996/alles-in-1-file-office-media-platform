import { describe, expect, it } from "vitest";
import { stateOf } from "./GamingPage";

describe("gaming", () => {
  it("zegt waarom je (niet) kunt spelen", () => {
    expect(stateOf({ url: "", reachable: false })).toBe("unset");
    expect(stateOf({ url: "http://moon:8080", reachable: false })).toBe("down");
    expect(stateOf({ url: "http://moon:8080", reachable: true })).toBe("ok");
  });
});
