// Kleuren uit een afbeelding: de pixels (RGBA, al verkleind) in emmers van 4 bits per kanaal,
// de grootste emmers eerst, en alleen kleuren die duidelijk van elkaar verschillen. Een tint die
// minder dan 1% van het beeld is (bijv. de overgang tussen twee vlakken) valt weg.

export interface Swatch {
  hex: string;
  rgb: [number, number, number];
  /** Aandeel van de zichtbare pixels, 0..1 */
  share: number;
}

const hex2 = (n: number) => n.toString(16).padStart(2, "0");

export function palette(data: ArrayLike<number>, n = 6, minDistance = 48, minShare = 0.01): Swatch[] {
  const count = new Uint32Array(4096);
  const sums = new Float64Array(4096 * 3);
  let total = 0;
  for (let i = 0; i + 3 < data.length; i += 4) {
    if (data[i + 3] < 128) continue; // (bijna) doorzichtig telt niet
    const r = data[i];
    const g = data[i + 1];
    const b = data[i + 2];
    const k = ((r >> 4) << 8) | ((g >> 4) << 4) | (b >> 4);
    count[k]++;
    sums[k * 3] += r;
    sums[k * 3 + 1] += g;
    sums[k * 3 + 2] += b;
    total++;
  }
  if (!total) return [];
  const keys = [...count.keys()].filter((k) => count[k] > 0).sort((a, b) => count[b] - count[a]);
  const out: Swatch[] = [];
  for (const k of keys) {
    const rgb = [0, 1, 2].map((c) => Math.round(sums[k * 3 + c] / count[k])) as [number, number, number];
    const near = out.find((s) => Math.hypot(s.rgb[0] - rgb[0], s.rgb[1] - rgb[1], s.rgb[2] - rgb[2]) < minDistance);
    if (near) {
      near.share += count[k] / total; // een tint van een gekozen kleur telt mee bij die kleur
      continue;
    }
    out.push({ hex: `#${rgb.map(hex2).join("")}`, rgb, share: count[k] / total });
  }
  return out
    .filter((s) => s.share >= minShare)
    .sort((a, b) => b.share - a.share)
    .slice(0, n);
}

/** Als CSS-variabelen, om te plakken. */
export function asCss(list: Swatch[]): string {
  return `:root {\n${list.map((s, i) => `  --kleur-${i + 1}: ${s.hex};`).join("\n")}\n}`;
}
