// Huisstijl op /beheer (zoals bij Nextcloud): een eigen logo (bovenbalk en inlogscherm) en een
// achtergrond voor het inlogscherm. De API staat in api/app/routers/branding.py.
import { type JSX, useRef, useState } from "react";
import { api } from "../api";
import { type Branding, type BrandingKind, brandingUrl, setBranding, useBranding } from "../branding";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";

const KINDS: BrandingKind[] = ["logo", "background"];
const MAX_MB: Record<BrandingKind, number> = { logo: 1, background: 5 };

export default function BrandingBlock(): JSX.Element {
  const brand = useBranding();
  const [busy, setBusy] = useState<BrandingKind | null>(null);
  const [error, setError] = useState<string | null>(null);
  const inputs = useRef<Partial<Record<BrandingKind, HTMLInputElement | null>>>({});

  async function run(kind: BrandingKind, work: () => Promise<Branding>, done: string) {
    setBusy(kind);
    setError(null);
    try {
      setBranding(await work());
      toast(done);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  function upload(kind: BrandingKind, file: File | undefined) {
    if (!file) return;
    if (file.size > MAX_MB[kind] * 1024 * 1024) {
      setError(t("admin.branding.tooLarge", { mb: MAX_MB[kind] }));
      return;
    }
    void run(kind, () => api.putBlob<Branding>(`/api/v1/admin/branding/${kind}`, file), t("admin.branding.saved"));
  }

  return (
    <section aria-labelledby="admin-branding">
      <h3 id="admin-branding">{t("admin.branding.title")}</h3>
      <p className="muted">{t("admin.branding.intro")}</p>
      {error && (
        <p role="alert" className="field-error">
          {error}
        </p>
      )}
      <ul className="branding-list">
        {KINDS.map((kind) => {
          const v = brand[kind];
          const label = t(`admin.branding.${kind}`);
          return (
            <li key={kind} className="branding-item">
              <div className="branding-preview" data-kind={kind}>
                {v ? <img src={brandingUrl(kind, v)} alt={label} /> : <span className="muted">{t("admin.branding.default")}</span>}
              </div>
              <div>
                <strong>{label}</strong>
                <p className="muted">{t(`admin.branding.${kind}Hint`, { mb: MAX_MB[kind] })}</p>
                <div className="plugin-actions">
                  <input
                    ref={(el) => {
                      inputs.current[kind] = el;
                    }}
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    hidden
                    aria-label={t("admin.branding.choose", { what: label })}
                    onChange={(e) => {
                      upload(kind, e.currentTarget.files?.[0]);
                      e.currentTarget.value = "";
                    }}
                  />
                  <Button icon="upload" busy={busy === kind} onClick={() => inputs.current[kind]?.click()}>
                    {t("admin.branding.choose", { what: label })}
                  </Button>
                  {v && (
                    <Button
                      variant="ghost"
                      disabled={busy !== null}
                      onClick={() =>
                        void run(
                          kind,
                          () => api.request<Branding>("DELETE", `/api/v1/admin/branding/${kind}`),
                          t("admin.branding.removed"),
                        )
                      }
                    >
                      {t("admin.branding.remove")}
                    </Button>
                  )}
                </div>
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
