import { describe, expect, it } from "vitest";
import { Segmenter, WAKE } from "./vad";
import { encodeWav, FRAME, RATE, Resampler } from "./wav";
import { isNoise, isStop, sentences, speakable, wake, yesNo } from "./words";

function tone(ms: number, amp: number, rate = RATE): Float32Array {
  const n = Math.round((ms / 1000) * rate);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) out[i] = amp * Math.sin((2 * Math.PI * 220 * i) / rate);
  return out;
}

function concat(...parts: Float32Array[]): Float32Array {
  const out = new Float32Array(parts.reduce((n, p) => n + p.length, 0));
  let o = 0;
  for (const p of parts) {
    out.set(p, o);
    o += p.length;
  }
  return out;
}

describe("wav", () => {
  it("maakt een WAV zoals de server hem wil", () => {
    const buf = encodeWav(Float32Array.from([0, 1, -1, 2]));
    const v = new DataView(buf);
    const str = (o: number) => String.fromCharCode(...new Uint8Array(buf, o, 4));
    expect(str(0)).toBe("RIFF");
    expect(str(8)).toBe("WAVE");
    expect(v.getUint16(20, true)).toBe(1); // PCM
    expect(v.getUint16(22, true)).toBe(1); // mono
    expect(v.getUint32(24, true)).toBe(16000);
    expect(v.getUint16(34, true)).toBe(16);
    expect(buf.byteLength).toBe(44 + 8);
    expect(v.getInt16(46, true)).toBe(32767);
    expect(v.getInt16(48, true)).toBe(-32768);
    expect(v.getInt16(50, true)).toBe(32767); // afgeknipt
  });

  it("zet 48 kHz en 44,1 kHz om naar 16 kHz, ook in blokken", () => {
    for (const from of [48_000, 44_100, 8_000]) {
      const r = new Resampler(from);
      let n = 0;
      for (let i = 0; i < 10; i++) n += r.push(new Float32Array(4096).fill(0.5)).length;
      const want = (10 * 4096 * RATE) / from;
      expect(Math.abs(n - want)).toBeLessThanOrEqual(2);
    }
    const r = new Resampler(48_000);
    const out = r.push(new Float32Array(4800).fill(0.25));
    expect(out.every((x) => Math.abs(x - 0.25) < 1e-6)).toBe(true);
  });
});

describe("vad", () => {
  it("vindt een stuk spraak tussen stilte, met wat ervoor", () => {
    const seg = new Segmenter(WAKE);
    const quiet = () => tone(1000, 0.001);
    expect(seg.push(quiet())).toEqual([]);
    const pieces = seg.push(concat(tone(800, 0.3), quiet()));
    expect(pieces).toHaveLength(1);
    const ms = (pieces[0].length / RATE) * 1000;
    expect(ms).toBeGreaterThan(800);
    expect(ms).toBeLessThan(800 + 300 + 250); // voorloop + een beetje stilte
    expect(pieces[0].length % FRAME).toBe(0);
  });

  it("negeert een klik en knipt te lange stukken af", () => {
    const seg = new Segmenter(WAKE);
    seg.push(tone(1000, 0.001));
    expect(seg.push(concat(tone(60, 0.5), tone(1000, 0.001)))).toEqual([]);
    const long = seg.push(tone(6000, 0.3));
    expect(long.length).toBeGreaterThanOrEqual(1);
    expect((long[0].length / RATE) * 1000).toBeLessThanOrEqual(WAKE.maxMs + 20);
  });

  it("past zich aan een luide achtergrond aan", () => {
    const seg = new Segmenter(WAKE);
    // Een tv op de achtergrond: na een tijd is dat de vloer, geen spraak meer
    const pieces = seg.push(tone(15_000, 0.02));
    expect(seg.floor).toBeGreaterThan(-45);
    expect(pieces.length).toBeLessThanOrEqual(1);
    expect(seg.push(tone(2000, 0.02))).toEqual([]);
    // Iemand die luider praat, wel
    expect(seg.push(concat(tone(700, 0.4), tone(1200, 0.02)))).toHaveLength(1);
  });
});

describe("wekwoord", () => {
  it("hoort de naam vooraan, ook verkeerd geschreven", () => {
    expect(wake("Jarvis.")).toEqual({ woke: true, rest: "" });
    expect(wake("Hé Jarvis, wat is het weer morgen?")).toEqual({ woke: true, rest: "wat is het weer morgen?" });
    expect(wake("Hey Jervis what time is it")).toEqual({ woke: true, rest: "what time is it" });
    expect(wake("Oké, Jarvus.").woke).toBe(true);
    expect(wake("JARVIS!").woke).toBe(true);
    expect(wake("Charvis, zet de lichten aan").rest).toBe("zet de lichten aan");
  });

  it("niet als de naam toevallig in een zin valt", () => {
    expect(wake("ik heb gisteren Jarvis gezien").woke).toBe(false);
    expect(wake("Service").woke).toBe(false);
    expect(wake("Paris").woke).toBe(false);
    expect(wake("").woke).toBe(false);
  });

  it("een andere naam, ook van twee woorden", () => {
    expect(wake("Hé Friday, hoe laat is het", "Friday").rest).toBe("hoe laat is het");
    expect(wake("Hey Mister Data, status", "Mister Data")).toEqual({ woke: true, rest: "status" });
    expect(wake("Jarvis", "Friday").woke).toBe(false);
  });
});

describe("ja, nee en stoppen", () => {
  it("ja of nee, in het Nederlands en het Engels", () => {
    expect(yesNo("Ja, doe maar.")).toBe("ja");
    expect(yesNo("Yes please")).toBe("ja");
    expect(yesNo("Oké")).toBe("ja");
    expect(yesNo("Nee.")).toBe("nee");
    expect(yesNo("Neen, niet doen")).toBe("nee");
    expect(yesNo("No, cancel that")).toBe("nee");
    expect(yesNo("Ja, nee, toch maar niet")).toBe("nee"); // twijfel = nee
    expect(yesNo("Wat zei je?")).toBe(null);
  });

  it("stoppen alleen als dat de hele zin is", () => {
    expect(isStop("Bedankt!")).toBe(true);
    expect(isStop("Stop.")).toBe(true);
    expect(isStop("Thanks, that's all")).toBe(true);
    expect(isStop("Stop de muziek in de woonkamer nu meteen")).toBe(false);
  });

  it("ruis die whisper verzint", () => {
    expect(isNoise("")).toBe(true);
    expect(isNoise("...")).toBe(true);
    expect(isNoise("Ondertiteld door de Amara.org gemeenschap")).toBe(true);
    expect(isNoise("Thank you.")).toBe(true);
    expect(isNoise("[Muziek]")).toBe(true);
    expect(isNoise("Wat is het weer?")).toBe(false);
  });
});

describe("voorlezen", () => {
  it("haalt opmaak, links, code en emoji weg", () => {
    expect(speakable("**Morgen** wordt het _zonnig_ 🌞, zie [het weer](https://x.be).")).toBe(
      "Morgen wordt het zonnig , zie het weer.",
    );
    expect(speakable("Je taken:\n- melk\n- brood\n")).toBe("Je taken: melk. brood.");
    expect(speakable("Zo:\n```sh\nrm -rf /\n```\nKlaar.")).toBe("Zo: Klaar.");
    expect(speakable("## Kop\nTekst `code`")).toBe("Kop. Tekst code");
  });

  it("knipt in zinnen terwijl de tekst binnenkomt", () => {
    expect(sentences("Het is 3.5 graden. Morgen wordt")).toEqual({
      done: ["Het is 3.5 graden."],
      rest: "Morgen wordt",
    });
    expect(sentences("Neem bv. een jas mee! En").done).toEqual(["Neem bv. een jas mee!"]);
    // Het einde van de tekst: misschien komt er nog een cijfer (3.)
    expect(sentences("Het is 3.")).toEqual({ done: [], rest: "Het is 3." });
    expect(sentences("Klaar? Ja. ").done).toEqual(["Klaar?", "Ja."]);
  });
});
