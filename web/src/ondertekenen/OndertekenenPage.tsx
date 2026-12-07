// /ondertekenen (plugin ondertekenen, docs/ondertekenen.md): PDF's ondertekenen zoals LibreSign.
// Met de eID (Web eID in de browser, een gekwalificeerde PAdES-handtekening) of met een
// getekende handtekening die je vrij op de pagina zet. Tabbladen: Ondertekenen (?bestand=<id>),
// Handtekeningen (tekenen en bewaren) en Controleren (?bestand=<id>).
import { type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import { type RouteProps, useQueryParam } from "../router";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { toast } from "../ui/toast";
import { CheckTab } from "./CheckTab";
import { SignatureImage } from "./parts";
import { forgetImages, listSignatures, type SignatureItem, type SignatureList } from "./shared";
import { SignaturePad } from "./SignaturePad";
import { SignTab } from "./SignTab";
import "./ondertekenen.css";

const TABS = [
  ["", "sign"],
  ["handtekeningen", "signatures"],
  ["controleren", "check"],
] as const;

export default function OndertekenenPage({ params }: RouteProps): JSX.Element {
  const tab = TABS.some(([path]) => path === (params.tab ?? "")) ? (params.tab ?? "") : "";
  const [fileId, setFileId] = useQueryParam("bestand");
  const [list, setList] = useState<SignatureList | null>(null);

  const reload = useCallback(async (): Promise<SignatureItem[]> => {
    try {
      const l = await listSignatures();
      setList(l);
      return l.items;
    } catch (e) {
      toast(errorText(e), { kind: "error" });
      return [];
    }
  }, []);

  useEffect(() => {
    void reload();
    return forgetImages;
  }, [reload]);

  return (
    <main className="wide sign-page">
      <PageTitle>{t("ondertekenen.title")}</PageTitle>
      <p className="muted">{t("ondertekenen.intro")}</p>
      <Tabs
        label={t("ondertekenen.tabs.label")}
        current={tab}
        tabs={TABS.map(([path, key]) => ({
          id: path,
          label: t(`ondertekenen.tabs.${key}`),
          href: `/ondertekenen${path ? `/${path}` : ""}${fileId && path !== "handtekeningen" ? `?bestand=${encodeURIComponent(fileId)}` : ""}`,
        }))}
      />
      {tab === "" && <SignTab fileId={fileId} onFile={(id) => setFileId(id)} signatures={list?.items ?? null} reloadSignatures={reload} />}
      {tab === "handtekeningen" && <SignaturesTab list={list} reload={reload} />}
      {tab === "controleren" && <CheckTab fileId={fileId} onFile={(id) => setFileId(id)} />}
    </main>
  );
}

function SignaturesTab({ list, reload }: { list: SignatureList | null; reload(): Promise<SignatureItem[]> }): JSX.Element {
  const [sizes, setSizes] = useState<Record<string, [number, number]>>({});

  async function remove(s: SignatureItem): Promise<void> {
    const ok = await confirm({
      title: t("ondertekenen.list.removeTitle", { name: s.name.replace(/\.png$/i, "") }),
      message: t("ondertekenen.list.removeText"),
      confirm: t("ondertekenen.list.remove"),
      danger: true,
    });
    if (!ok) return;
    try {
      await api.trash(s.id);
      await reload();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  return (
    <div className="sign-signatures">
      <SignaturePad
        onSaved={() => {
          toast(t("ondertekenen.pad.saved"));
          void reload();
        }}
      />
      <section aria-labelledby="sign-list-title">
        <h2 id="sign-list-title">{t("ondertekenen.list.title")}</h2>
        {list === null ? (
          <Spinner />
        ) : list.items.length === 0 ? (
          <p className="muted">{t("ondertekenen.list.empty")}</p>
        ) : (
          <>
            <ul className="sign-list">
              {list.items.map((s) => (
                <li key={s.id}>
                  <div className="sign-list-image">
                    <SignatureImage id={s.id} name={s.name} onSize={(w, h) => setSizes((m) => ({ ...m, [s.id]: [w, h] }))} />
                  </div>
                  <span className="sign-list-name">{s.name.replace(/\.png$/i, "")}</span>
                  {sizes[s.id] && <span className="muted">{t("ondertekenen.list.pixels", { w: sizes[s.id][0], h: sizes[s.id][1] })}</span>}
                  <Button variant="ghost" icon="trash" onClick={() => void remove(s)}>
                    {t("ondertekenen.list.remove")}
                  </Button>
                </li>
              ))}
            </ul>
            <p className="muted">
              {t("ondertekenen.list.folder")}{" "}
              {list.folder_id && (
                <Link to={`/map/${list.folder_id}`}>
                  {t("ondertekenen.list.openFolder")}
                </Link>
              )}
            </p>
          </>
        )}
      </section>
    </div>
  );
}
