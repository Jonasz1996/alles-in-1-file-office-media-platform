import { describe, expect, it } from "vitest";
import type { AdminStatus } from "./api";
import { checkState } from "./Overview";

function status(api: boolean[], oneNode = false): AdminStatus {
  return {
    app_one_node: oneNode,
    nodes: api.map((up, i) => ({ name: `node${i + 1}`, checks: { api: up, etcd: true } })),
  } as unknown as AdminStatus;
}

describe("checkState (testronde 13/12)", () => {
  it("API uit op een passieve node is stand-by, geen storing", () => {
    expect(checkState(status([true, false, false]), "api", false)).toBe("standby");
    expect(checkState(status([false, false], true), "api", false)).toBe("down");
    expect(checkState(status([false, false]), "api", false)).toBe("down");
    expect(checkState(status([true, false]), "etcd", false)).toBe("down");
    expect(checkState(status([true]), "api", true)).toBe("up");
  });
});
