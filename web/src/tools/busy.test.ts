import { describe, expect, it } from "vitest";
import { ApiError } from "../api";
import { whenFree } from "./busy";

const busy = () => new ApiError(429, "Even te druk", "rate_limited");

describe("zware tool bezig (429): opnieuw proberen", () => {
  it("probeert opnieuw tot het lukt", async () => {
    let calls = 0;
    const out = await whenFree(
      async () => {
        calls++;
        if (calls < 3) throw busy();
        return "klaar";
      },
      { wait: 1 },
    );
    expect(out).toBe("klaar");
    expect(calls).toBe(3);
  });

  it("geeft na het laatste aantal pogingen de 429 door", async () => {
    let calls = 0;
    await expect(
      whenFree(
        async () => {
          calls++;
          throw busy();
        },
        { tries: 4, wait: 1 },
      ),
    ).rejects.toMatchObject({ status: 429 });
    expect(calls).toBe(4);
  });

  it("andere fouten meteen door, zonder opnieuw", async () => {
    let calls = 0;
    await expect(
      whenFree(
        async () => {
          calls++;
          throw new ApiError(400, "kapot", "pdf_unreadable");
        },
        { wait: 1 },
      ),
    ).rejects.toMatchObject({ status: 400 });
    expect(calls).toBe(1);
  });

  it("stopt als de component weg is", async () => {
    let calls = 0;
    await expect(
      whenFree(
        async () => {
          calls++;
          throw busy();
        },
        { wait: 1, alive: () => false },
      ),
    ).rejects.toMatchObject({ status: 429 });
    expect(calls).toBe(1);
  });
});
