// Kleine voorbeelden van de pagina's (POST /api/v1/tools/pdf/thumbs): klik op een pagina om haar
// nummer achteraan in het bereik te zetten. Voor "Pagina's kiezen of herschikken" en "weghalen".

import { type JSX, useEffect, useState } from "react";
import { api } from "../../api";
import { t } from "../../i18n";

/** Een paginanummer achteraan een bereik zetten ("1-3" + 5 = "1-3, 5"). */
export function appendPage(spec: string, n: number): string {
  const s = spec.trim().replace(/,\s*$/, "");
  return s ? `${s}, ${n}` : String(n);
}

export function PageThumbs({
  source,
  password,
  onPick,
}: {
  source: { file?: File; id?: string; key: string } | null;
  password: string;
  onPick(n: number): void;
}): JSX.Element | null {
  const [thumbs, setThumbs] = useState<string[] | null>(null);
  const [pages, setPages] = useState(0);
  const key = source?.key ?? "";

  useEffect(() => {
    setThumbs(null);
    if (!source) return;
    let live = true;
    const form = new FormData();
    if (source.file) form.append("files", source.file);
    if (source.id) form.append("ids", source.id);
    form.append("opts", JSON.stringify({ height: 120, password: password || undefined }));
    // Het aantal pagina's wordt tegelijk gevraagd: bij 429 (één zware tool per gebruiker) even wachten
    (async () => {
      for (let attempt = 0; attempt < 5 && live; attempt++) {
        const r = await api.rawRequest("/api/v1/tools/pdf/thumbs", { method: "POST", body: form }).catch(() => null);
        if (r?.status === 429) {
          await new Promise((done) => window.setTimeout(done, 700));
          continue;
        }
        const b = r?.ok ? ((await r.json()) as { pages: number; thumbs: string[] }) : null;
        if (live && b) {
          setThumbs(b.thumbs);
          setPages(b.pages);
        }
        return;
      }
    })();
    return () => {
      live = false;
    };
  }, [key, password]);

  if (!thumbs?.length) return null;
  return (
    <div className="tools-thumbs-wrap">
      <p className="muted">{t("tools.pdf.thumbsHint")}</p>
      <ul className="tools-thumbs">
        {thumbs.map((src, i) => (
          <li key={i}>
            <button type="button" onClick={() => onPick(i + 1)} aria-label={t("tools.pdf.thumbAdd", { n: i + 1 })}>
              <img src={src} alt="" />
              <span>{i + 1}</span>
            </button>
          </li>
        ))}
      </ul>
      {pages > thumbs.length && <p className="muted">{t("tools.pdf.thumbsMore", { n: thumbs.length, total: pages })}</p>}
    </div>
  );
}
