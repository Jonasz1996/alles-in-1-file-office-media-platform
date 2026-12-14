// Een SVG (tekst of Blob) als PNG, via een canvas in de browser. Voor QR-codes en
// streepjescodes: Word en etiketprinters willen vaak een PNG. `scale` vergroot zonder vervaging
// (de SVG wordt op die maat getekend, niet het plaatje opgerekt).

/** De maat uit de width/height van het svg-element (of de viewBox). */
export function svgSize(svg: string): { w: number; h: number } {
  const tag = /<svg\b[^>]*>/i.exec(svg)?.[0] ?? "";
  const num = (name: string) => Number(new RegExp(`\\b${name}="([\\d.]+)`).exec(tag)?.[1] ?? 0);
  let w = num("width");
  let h = num("height");
  if (!w || !h) {
    const vb = /viewBox="[\d.\s-]*?([\d.]+)\s+([\d.]+)"/.exec(tag);
    w = Number(vb?.[1] ?? 0);
    h = Number(vb?.[2] ?? 0);
  }
  return { w: w || 256, h: h || 256 };
}

export async function svgToPng(svg: string | Blob, scale = 4): Promise<Blob> {
  const text = typeof svg === "string" ? svg : await svg.text();
  const { w, h } = svgSize(text);
  const url = URL.createObjectURL(new Blob([text], { type: "image/svg+xml" }));
  try {
    const img = new Image();
    img.decoding = "async";
    await new Promise<void>((resolve, reject) => {
      img.onload = () => resolve();
      img.onerror = () => reject(new Error("svg"));
      img.src = url;
    });
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(h * scale);
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("canvas");
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    return await new Promise<Blob>((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("png"))), "image/png"));
  } finally {
    URL.revokeObjectURL(url);
  }
}
