// Huisstijl op /beheer (zoals bij Nextcloud): een eigen logo (bovenbalk en inlogscherm) en een
// achtergrond voor het inlogscherm. De API staat in api/app/routers/branding.py.
import { type JSX, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { applyAccent, type Branding, type BrandingKind, brandingUrl, setBranding, useBranding } from "../branding";
import { errorText, t } from "../i18n";
import { LOCALES } from "../i18n/locale";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";

const KINDS: BrandingKind[] = ["logo", "background"];
const MAX_MB: Record<BrandingKind, number> = { logo: 1, background: 5 };
/** Het standaardblauw (tokens.css --accent in het lichte thema) */
const DEFAULT_ACCENT = "#1d5fd1";

export default function BrandingBlock(): JSX.Element {
  const brand = useBranding();
  const [busy, setBusy] = useState<BrandingKind | "accent" | "locale" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const inputs = useRef<Partial<Record<BrandingKind, HTMLInputElement | null>>>({});
  const [color, setColor] = useState(brand.accent ?? DEFAULT_ACCENT);
  useEffect(() => setColor(brand.accent ?? DEFAULT_ACCENT), [brand.accent]);

  function saveAccent(accent: string | null) {
    void run("accent", () => api.request<Branding>("PUT", "/api/v1/admin/branding", { accent }), t(accent ? "admin.branding.saved" : "admin.branding.removed"));
  }

  function saveLocale(locale: string | null) {
    void run("locale", () => api.request<Branding>("PUT", "/api/v1/admin/branding", { locale }), t("admin.branding.saved"));
  }

  async function run(kind: BrandingKind | "accent" | "locale", work: () => Promise<Branding>, done: string) {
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
        <li className="branding-item">
          <div aria-hidden="true" className="branding-preview" />
          <div>
            <label htmlFor="branding-locale">
              <strong>{t("admin.branding.language")}</strong>
            </label>
            <p className="muted">{t("admin.branding.languageHint")}</p>
            <select
              id="branding-locale"
              value={brand.locale_set && brand.locale ? brand.locale : ""}
              disabled={busy !== null}
              onChange={(e) => saveLocale(e.currentTarget.value || null)}
            >
              <option value="">
                {!brand.locale_set && brand.locale
                  ? t("admin.branding.languageEnv", { lang: t(`shell.language.${brand.locale as "nl" | "en"}`) })
                  : t("admin.branding.languageAuto")}
              </option>
              {LOCALES.map((l) => (
                <option key={l} value={l}>
                  {t(`shell.language.${l}`)}
                </option>
              ))}
            </select>
          </div>
        </li>
        <li className="branding-item">
          <div className="branding-preview branding-accent" style={{ background: color }} aria-hidden="true" />
          <div>
            <label htmlFor="branding-accent">
              <strong>{t("admin.branding.accent")}</strong>
            </label>
            <p className="muted">{t("admin.branding.accentHint")}</p>
            <div className="plugin-actions">
              <input
                id="branding-accent"
                type="color"
                value={color}
                onInput={(e) => {
                  // Meteen zien hoe het wordt; bewaren pas met de knop
                  setColor(e.currentTarget.value);
                  applyAccent(e.currentTarget.value);
                }}
                onChange={(e) => setColor(e.currentTarget.value)}
              />
              <Button
                variant="primary"
                busy={busy === "accent"}
                disabled={color === (brand.accent ?? DEFAULT_ACCENT)}
                onClick={() => saveAccent(color)}
              >
                {t("admin.branding.saveAccent")}
              </Button>
              {brand.accent && (
                <Button variant="ghost" disabled={busy !== null} onClick={() => saveAccent(null)}>
                  {t("admin.branding.remove")}
                </Button>
              )}
            </div>
          </div>
        </li>
      </ul>
    </section>
  );
}
