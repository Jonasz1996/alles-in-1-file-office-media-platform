import { describe, expect, it } from "vitest";
import { formatSql, jsonDiff, parseUserAgent } from "./more2";

describe("jsonDiff", () => {
  it("geeft toegevoegd, weg en anders met een pad", () => {
    const a = { naam: "x", poorten: [80, 443], diep: { a: 1, "met spatie": true } };
    const b = { naam: "y", poorten: [80], diep: { a: 1, b: 2 } };
    expect(jsonDiff(a, b)).toEqual([
      { path: "$.naam", kind: "changed", from: "x", to: "y" },
      { path: "$.poorten[1]", kind: "removed", from: 443 },
      { path: '$.diep["met spatie"]', kind: "removed", from: true },
      { path: "$.diep.b", kind: "added", to: 2 },
    ]);
  });

  it("negeert de volgorde van sleutels", () => {
    expect(jsonDiff({ a: 1, b: { c: [1] } }, { b: { c: [1] }, a: 1 })).toEqual([]);
    expect(jsonDiff(1, "1")).toEqual([{ path: "$", kind: "changed", from: 1, to: "1" }]);
  });
});

describe("formatSql", () => {
  it("zet clausules op een eigen regel en kolommen ingesprongen", () => {
    const sql = "select a.id, count(*) as n, 'from, x' from users a left join files f on f.owner = a.id where a.active and f.size > 10 group by a.id order by n desc limit 5";
    expect(formatSql(sql)).toBe(
      [
        "SELECT",
        "  a.id,",
        "  COUNT(*) AS n,",
        "  'from, x'",
        "FROM users a",
        "LEFT JOIN files f ON f.owner = a.id",
        "WHERE a.active",
        "  AND f.size > 10",
        "GROUP BY a.id",
        "ORDER BY n DESC",
        "LIMIT 5",
      ].join("\n"),
    );
  });

  it("houdt commentaar, strings en meerdere statements", () => {
    const out = formatSql("update t set a = 1, b = 'x;y' where id in (1, 2); -- klaar\ndelete from t where x::int = 3");
    expect(out).toContain("UPDATE t\nSET\n  a = 1, b = 'x;y'\nWHERE id IN (1, 2);");
    expect(out).toContain("-- klaar");
    expect(out).toContain("DELETE FROM t\nWHERE x::int = 3");
  });
});

describe("parseUserAgent", () => {
  it("herkent gangbare browsers en toestellen", () => {
    expect(
      parseUserAgent("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.2903.70"),
    ).toEqual({ browser: "Edge", version: "131.0.2903.70", engine: "Blink", os: "Windows 10/11", device: "computer" });
    expect(parseUserAgent("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1")).toEqual({
      browser: "Safari",
      version: "18.1",
      engine: "WebKit",
      os: "iOS 18.1",
      device: "mobiel",
    });
    expect(parseUserAgent("Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0")).toMatchObject({
      browser: "Firefox",
      engine: "Gecko",
      os: "Linux",
      device: "computer",
    });
    expect(parseUserAgent("Mozilla/5.0 (Linux; Android 14; SM-X710) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36").device).toBe("tablet");
    expect(parseUserAgent("curl/8.5.0")).toMatchObject({ browser: "curl", device: "bot" });
  });
});
