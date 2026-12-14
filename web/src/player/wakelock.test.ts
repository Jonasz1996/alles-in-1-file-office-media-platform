import { describe, expect, it } from "vitest";
import { ScreenAwake, type Sentinel } from "./wakelock";

function fake(opts: { visible?: boolean; fail?: boolean } = {}) {
  const state = { visible: opts.visible ?? true, requests: 0, released: 0, sentinels: [] as Array<Sentinel & { fire(): void }> };
  const request = async () => {
    state.requests++;
    if (opts.fail) throw new DOMException("nee", "NotAllowedError");
    let on: (() => void) | null = null;
    const s = {
      release: async () => {
        state.released++;
      },
      addEventListener: (_t: "release", fn: () => void) => {
        on = fn;
      },
      fire: () => on?.(),
    };
    state.sentinels.push(s);
    return s;
  };
  return { state, env: { request, visible: () => state.visible } };
}

const tick = () => new Promise((r) => setTimeout(r, 0));

describe("ScreenAwake", () => {
  it("houdt het scherm aan tijdens spelen en laat los bij pauze", async () => {
    const { state, env } = fake();
    const a = new ScreenAwake(env);
    a.want(true);
    await tick();
    expect(a.held).toBe(true);
    a.want(true);
    await tick();
    expect(state.requests).toBe(1);
    a.want(false);
    expect(a.held).toBe(false);
    expect(state.released).toBe(1);
  });

  it("vraagt opnieuw na terugkeer naar het tabblad", async () => {
    const { state, env } = fake();
    const a = new ScreenAwake(env);
    a.want(true);
    await tick();
    state.sentinels[0].fire(); // verborgen: de browser liet los
    expect(a.held).toBe(false);
    a.resume();
    await tick();
    expect(a.held).toBe(true);
    expect(state.requests).toBe(2);
  });

  it("niet als de pagina verborgen is, en niet na pauze", async () => {
    const { state, env } = fake({ visible: false });
    const a = new ScreenAwake(env);
    a.want(true);
    await tick();
    expect(state.requests).toBe(0);
    a.want(false);
    state.visible = true;
    a.resume();
    await tick();
    expect(state.requests).toBe(0);
  });

  it("laat een slot dat binnenkwam na pauze meteen weer los", async () => {
    const { state, env } = fake();
    const a = new ScreenAwake(env);
    a.want(true);
    a.want(false);
    await tick();
    expect(a.held).toBe(false);
    expect(state.released).toBe(1);
  });

  it("zonder Wake Lock of bij weigering: geen fout", async () => {
    const none = new ScreenAwake({ request: null, visible: () => true });
    none.want(true);
    await tick();
    expect(none.held).toBe(false);
    const { env } = fake({ fail: true });
    const a = new ScreenAwake(env);
    a.want(true);
    await tick();
    expect(a.held).toBe(false);
  });
});
