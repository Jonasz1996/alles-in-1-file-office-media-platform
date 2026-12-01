import { describe, expect, it } from "vitest";
import { connectUrl } from "./NasAccess";

describe("connectUrl", () => {
  it("met en zonder poort", () => {
    expect(connectUrl("sftp", "media.example", 2222)).toBe("sftp://media.example:2222");
    expect(connectUrl("smb", "media.example", null)).toBe("smb://media.example");
  });
});
