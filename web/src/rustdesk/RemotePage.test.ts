import { describe, expect, it } from "vitest";
import { rows } from "./RemotePage";

describe("rustdesk", () => {
  it("toont alleen ingevulde instellingen", () => {
    expect(rows({ id_server: "rd.lan", relay_server: "rd.lan:21117", key: "", web_url: "", reachable: true })).toEqual([
      { key: "idServer", value: "rd.lan" },
      { key: "relay", value: "rd.lan:21117" },
    ]);
    expect(rows({ id_server: "", relay_server: "", key: "", web_url: "", reachable: false })).toEqual([]);
  });
});
