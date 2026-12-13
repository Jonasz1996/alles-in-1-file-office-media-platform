// Audio voor de spraakdienst (app/jarvis.check_wav): mono, 16 kHz, 16 bit PCM in een WAV. Puur,
// getest in jarvis.test.ts.

export const RATE = 16_000;
/** Eén frame van 20 ms bij 16 kHz */
export const FRAME = 320;

/** Naar 16 kHz: het gemiddelde over elk venster (een eenvoudig laagdoorlaatfilter) bij omlaag,
 * lineair bij omhoog. Wat van een blok overblijft, gaat mee naar het volgende (geen klikjes). */
export class Resampler {
  private rest = new Float32Array(0);
  private pos = 0;

  constructor(private readonly from: number) {}

  push(input: Float32Array): Float32Array {
    const step = this.from / RATE;
    if (step === 1) return input.slice();
    const all = new Float32Array(this.rest.length + input.length);
    all.set(this.rest);
    all.set(input, this.rest.length);
    const out: number[] = [];
    let pos = this.pos;
    if (step > 1) {
      while (pos + step <= all.length) {
        const a = Math.floor(pos);
        const b = Math.floor(pos + step);
        let sum = 0;
        for (let i = a; i < b; i++) sum += all[i];
        out.push(sum / Math.max(1, b - a));
        pos += step;
      }
    } else {
      while (pos + 1 < all.length) {
        const i = Math.floor(pos);
        out.push(all[i] + (all[i + 1] - all[i]) * (pos - i));
        pos += step;
      }
    }
    const keep = Math.floor(pos);
    this.rest = all.slice(keep);
    this.pos = pos - keep;
    return Float32Array.from(out);
  }
}

/** Float32 (-1..1) bij 16 kHz naar een WAV-bestand. */
export function encodeWav(samples: Float32Array): ArrayBuffer {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const str = (o: number, s: string) => {
    for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i));
  };
  str(0, "RIFF");
  v.setUint32(4, 36 + samples.length * 2, true);
  str(8, "WAVE");
  str(12, "fmt ");
  v.setUint32(16, 16, true);
  v.setUint16(20, 1, true); // PCM
  v.setUint16(22, 1, true); // mono
  v.setUint32(24, RATE, true);
  v.setUint32(28, RATE * 2, true);
  v.setUint16(32, 2, true);
  v.setUint16(34, 16, true);
  str(36, "data");
  v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return buf;
}
