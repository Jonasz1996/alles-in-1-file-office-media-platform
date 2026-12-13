// Afdrukken uit Bestanden (rechtsklik → Afdrukken, plugin printserver): kies een printer en hoe.
// Een eigen chunk met het woordenboek printers; de API kijkt de rechten na (POST /print).
import { type FormEvent, type JSX, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { errorText, loadAreas, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { COLOR, getPrinters, MEDIA, pagesOk, type PrinterView, printFile, SIDES } from "./api";

function PrintDialog({ node, onClose }: { node: { id: string; name: string }; onClose(): void }): JSX.Element {
  const [printers, setPrinters] = useState<PrinterView[] | null>(null);
  const [printer, setPrinter] = useState("");
  const [copies, setCopies] = useState(1);
  const [pages, setPages] = useState("");
  const [media, setMedia] = useState("");
  const [sides, setSides] = useState("");
  const [color, setColor] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    getPrinters().then(
      (v) => {
        if (!live) return;
        const mine = v.printers.filter((p) => p.may_print);
        setPrinters(mine);
        setPrinter((mine.find((p) => p.default) ?? mine[0])?.name ?? "");
      },
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, []);

  async function send(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await printFile({
        node_id: node.id,
        printer,
        copies,
        pages: pages.trim(),
        media: media || null,
        sides: sides || null,
        color: color && color !== "auto" ? color : null,
      });
      const chosen = printers?.find((p) => p.name === printer);
      toast(t("printers.print.sent", { printer: chosen?.info || printer, job: r.job }), { kind: "ok" });
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const badPages = !pagesOk(pages);
  return (
    <Dialog
      title={t("printers.print.title", { name: node.name })}
      size="s"
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("printers.form.cancel")}</Button>
          <Button
            variant="primary"
            type="submit"
            form="print-form"
            busy={busy}
            disabled={!printer || badPages || copies < 1}
          >
            {t("printers.print.send")}
          </Button>
        </>
      }
    >
      {!printers && !error && <Spinner />}
      {printers && printers.length === 0 && <p className="muted">{t("printers.print.noPrinters")}</p>}
      {printers && printers.length > 0 && (
        <form id="print-form" className="stack" onSubmit={(e) => void send(e)}>
          <Field label={t("printers.print.printer")}>
            {(c) => (
              <select {...c} data-autofocus value={printer} onChange={(e) => setPrinter(e.target.value)}>
                {printers.map((p) => (
                  <option key={p.name} value={p.name}>
                    {p.info || p.name}
                    {p.location ? ` (${p.location})` : ""}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label={t("printers.print.copies")}>
            {(c) => (
              <input
                {...c}
                type="number"
                min={1}
                max={99}
                value={copies}
                onChange={(e) => setCopies(Math.max(1, Math.min(99, Number(e.target.value) || 1)))}
              />
            )}
          </Field>
          <Field
            label={t("printers.print.pages")}
            hint={t("printers.print.pagesHint")}
            error={badPages ? t("printers.print.pagesBad") : null}
          >
            {(c) => <input {...c} value={pages} maxLength={100} onChange={(e) => setPages(e.target.value)} />}
          </Field>
          <Field label={t("printers.print.media")}>
            {(c) => (
              <select {...c} value={media} onChange={(e) => setMedia(e.target.value)}>
                <option value="">{t("printers.print.asPrinter")}</option>
                {MEDIA.map((m) => (
                  <option key={m} value={m}>
                    {t(`printers.media.${m}`)}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label={t("printers.print.sides")}>
            {(c) => (
              <select {...c} value={sides} onChange={(e) => setSides(e.target.value)}>
                <option value="">{t("printers.print.asPrinter")}</option>
                {SIDES.map((s) => (
                  <option key={s} value={s}>
                    {t(`printers.sides.${s}`)}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label={t("printers.print.color")}>
            {(c) => (
              <select {...c} value={color} onChange={(e) => setColor(e.target.value)}>
                {COLOR.map((s) => (
                  <option key={s} value={s === "auto" ? "" : s}>
                    {t(`printers.colors.${s}`)}
                  </option>
                ))}
              </select>
            )}
          </Field>
        </form>
      )}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
    </Dialog>
  );
}

/** Opent Afdrukken voor dit bestand (laadt eerst de teksten). */
export async function openPrint(node: { id: string; name: string }): Promise<void> {
  await loadAreas(["printers"]);
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    queueMicrotask(() => {
      root.unmount();
      host.remove();
    });
  };
  root.render(<PrintDialog node={node} onClose={close} />);
}
