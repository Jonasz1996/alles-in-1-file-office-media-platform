import { describe, expect, it } from "vitest";
import { errorKey, hostOf, safeUrl } from "./util";

describe("websites", () => {
  it("geeft de tekst bij een fout van de server", () => {
    expect(errorKey("status_404")).toBe("websites.err.status");
    expect(errorKey("filter_empty")).toBe("websites.err.filter_empty");
    expect(errorKey("iets_nieuws")).toBe("websites.err.unknown");
  });
  it("opent alleen http(s)", () => {
    expect(safeUrl("https://a.be/x")).toBe("https://a.be/x");
    expect(safeUrl("javascript:alert(1)")).toBeNull();
    expect(hostOf("https://www.a.be/x?y")).toBe("www.a.be");
  });
});
