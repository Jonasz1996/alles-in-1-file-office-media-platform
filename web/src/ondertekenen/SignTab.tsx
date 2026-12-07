// Het tabblad Ondertekenen: de PDF met de viewer (PageViewer), daarover de plaats van de
// handtekening, en rechts hoe je tekent: met de eID (Web eID, wettelijk geldig) of alleen een
// afbeelding van je handtekening op één of meer plaatsen.
import { type JSX, type KeyboardEvent, type PointerEvent, useCallback, useEffect, useRef, useState } from "react";
import { api, type FileNode } from "../api";
import { errorText, fmt, locale, t } from "../i18n";
import { Link, nodeHref } from "../links";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Spinner } from "../ui/Spinner";
import { type DocumentInfo, pageHref } from "../viewer/api";
import PageViewer from "../viewer/PageViewer";
import { keepFresh } from "../viewer/renew";
import { EidNotice, PickPdf, SignatureImage } from "./parts";
import { clampBox, FIELD_ASPECT, FIELD_CM, forServer, IMAGE_CM, moveBox, newBox, type Placement, resizeBox } from "./place";
import { API, isPdf, type Made, type SignatureItem } from "./shared";
import { SignaturePad } from "./SignaturePad";
import { type Missing, missingFrom, type Versions, webEid, WebEidError } from "./webeid";

type Mode = "eid" | "image";
const MODE_KEY = "ondertekenen.mode";

interface Prepared {
  token: string;
  hash: string;
  hash_function: string;
  signer: string;
}

interface Done {
  made: Made;
  /** Met de eID: wie tekende */
  signer: string | null;
}

let nextId = 0;
const newId = () => `p${++nextId}`;

function loadMode(): Mode {
  try {
    return localStorage.getItem(MODE_KEY) === "image" ? "image" : "eid";
  } catch {
    return "eid";
  }
}

export function SignTab({
  fileId,
  onFile,
  signatures,
  reloadSignatures,
}: {
  fileId: string | null;
  onFile(id: string | null): void;
  signatures: SignatureItem[] | null;
  reloadSignatures(): Promise<SignatureItem[]>;
}): JSX.Element {
  const [node, setNode] = useState<FileNode | null>(null);
  const [doc, setDoc] = useState<DocumentInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mode, setModeState] = useState<Mode>(loadMode);
  const [places, setPlaces] = useState<Placement[]>([]);
  const [visible, setVisible] = useState(true);
  const [imageId, setImageId] = useState<string | null>(null);
  // Hoogte / breedte van elke handtekening (zodra haar afbeelding geladen is)
  const [aspects, setAspects] = useState<Record<string, number>>({});
  const [done, setDone] = useState<Done | null>(null);
  const renewals = useRef({ count: 0, at: 0 });

  // De PDF en zijn pagina's
  useEffect(() => {
    setNode(null);
    setDoc(null);
    setError(null);
    setPlaces([]);
    setDone(null);
    if (!fileId) return;
    let live = true;
    const id = encodeURIComponent(fileId);
    api.request<FileNode>("GET", `/api/v1/files/${id}`).then(
      (n) => {
        if (!live) return;
        if (!isPdf(n)) {
          setError(t("ondertekenen.file.notPdf"));
          return;
        }
        setNode(n);
        api.request<DocumentInfo>("GET", `/api/v1/files/${id}/document`).then(
          (d) => live && setDoc(d),
          (e: unknown) => live && setError(errorText(e)),
        );
      },
      (e: unknown) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [fileId]);

  const renew = useCallback((): Promise<number> => {
    if (!fileId) return Promise.reject(new Error("geen bestand"));
    return api.request<DocumentInfo>("GET", `/api/v1/files/${encodeURIComponent(fileId)}/document`).then((d) => {
      setDoc(d);
      return d.token_expires_in;
    });
  }, [fileId]);

  const loaded = doc !== null;
  useEffect(() => {
    if (!loaded || !doc) return;
    return keepFresh(doc.token_expires_in, renew);
    // Eén keer na het laden: keepFresh plant zelf de volgende
  }, [loaded, renew]);

  // De eerste handtekening als er nog geen gekozen is
  useEffect(() => {
    if (!imageId && signatures?.length && mode === "image") setImageId(signatures[0].id);
  }, [signatures, mode]);

  function setMode(m: Mode): void {
    setModeState(m);
    setPlaces([]);
    try {
      localStorage.setItem(MODE_KEY, m);
    } catch {
      /* privévenster */
    }
  }

  const sizes = doc?.page_sizes ?? [];
  const pageSize = (page: number): readonly [number, number] => sizes[page - 1] ?? [595, 842];
  const aspect = imageId ? (aspects[imageId] ?? null) : null;
  /** Hoogte / breedte op papier van wat we plaatsen; null = vrij (het eID-veld) */
  const lockAspect = mode === "image" ? (aspect ?? 0.35) : null;

  // Een andere afbeelding: de vakken krijgen haar verhouding
  useEffect(() => {
    if (mode !== "image" || aspect === null) return;
    setPlaces((ps) =>
      ps.map((p) => {
        const [pw, ph] = pageSize(p.page);
        return { ...p, ...clampBox({ ...p, h: (p.w * pw * aspect) / Math.max(1, ph) }) };
      }),
    );
  }, [aspect]);

  function addAt(page: number, fx: number, fy: number): void {
    if (done) return;
    if (mode === "eid") {
      if (!visible) return;
      const box = newBox(pageSize(page), fx, fy, FIELD_CM, FIELD_ASPECT);
      setPlaces([{ id: newId(), page, ...box }]);
      return;
    }
    const box = newBox(pageSize(page), fx, fy, IMAGE_CM, lockAspect ?? 0.35);
    setPlaces((ps) => [...ps, { id: newId(), page, ...box }]);
  }

  const template = doc?.page_url ?? null;
  const url = useCallback((n: number, w: number) => (template ? pageHref(template, n, w) : ""), [template]);

  const update = (id: string, f: (p: Placement) => Placement) => setPlaces((ps) => ps.map((p) => (p.id === id ? f(p) : p)));
  const remove = (id: string) => setPlaces((ps) => ps.filter((p) => p.id !== id));

  if (!fileId) {
    return (
      <div className="sign-start">
        <p>{t("ondertekenen.file.none")}</p>
        <PickPdf primary label={t("ondertekenen.file.pick")} onPick={(n) => onFile(n.id)} />
      </div>
    );
  }
  if (error) {
    return (
      <div className="sign-start">
        <p role="alert">{error}</p>
        <PickPdf label={t("ondertekenen.file.change")} onPick={(n) => onFile(n.id)} />
      </div>
    );
  }
  if (!node || !doc) return <Spinner label={t("viewer.loading")} />;

  const imageName = signatures?.find((s) => s.id === imageId)?.name ?? "";

  const overlay = (n: number, w: number, h: number) => (
    <div
      className={done ? "sign-layer" : "sign-layer placing"}
      onClick={(e) => {
        if (e.target !== e.currentTarget) return;
        const r = e.currentTarget.getBoundingClientRect();
        addAt(n, (e.clientX - r.left) / Math.max(1, r.width), (e.clientY - r.top) / Math.max(1, r.height));
      }}
    >
      {places
        .filter((p) => p.page === n)
        .map((p) => (
          <PlaceBox
            key={p.id}
            place={p}
            w={w}
            h={h}
            size={pageSize(n)}
            aspect={lockAspect}
            onChange={(f) => update(p.id, f)}
            onRemove={() => remove(p.id)}
          >
            {mode === "image" ? (
              imageId ? <SignatureImage id={imageId} name={imageName} /> : null
            ) : (
              <FieldPreview imageId={imageId} imageName={imageName} height={p.h * h} />
            )}
          </PlaceBox>
        ))}
    </div>
  );

  return (
    <div className="sign-work">
      <div className="sign-doc">
        {doc.kind === "pdf" && doc.pages && doc.page_sizes && template ? (
          <PageViewer
            count={doc.pages}
            sizes={doc.page_sizes}
            widths={doc.widths}
            url={url}
            labels={doc.labels}
            toc={doc.toc}
            onPageError={() => {
              const now = Date.now();
              const r = renewals.current;
              if (now - r.at > 60_000) r.count = 0;
              if (r.count >= 3) return;
              r.count++;
              r.at = now;
              renew().catch(() => {});
            }}
            overlay={overlay}
          />
        ) : (
          <p className="sign-start muted">{t("ondertekenen.file.noPages")}</p>
        )}
      </div>
      <aside className="sign-side" aria-label={t("ondertekenen.mode.label")}>
        <div className="sign-file">
          <strong title={node.name}>{node.name}</strong>
          <PickPdf label={t("ondertekenen.file.change")} onPick={(n) => onFile(n.id)} />
        </div>
        {done ? (
          <Result done={done} onAgain={() => onFile(null)} />
        ) : (
          <>
            <fieldset className="sign-modes">
              <legend>{t("ondertekenen.mode.label")}</legend>
              <label className={mode === "eid" ? "sign-mode on" : "sign-mode"}>
                <input type="radio" name="sign-mode" checked={mode === "eid"} onChange={() => setMode("eid")} />
                <span>
                  <strong>{t("ondertekenen.mode.eid")}</strong>
                  <small>{t("ondertekenen.mode.eidHint")}</small>
                </span>
              </label>
              <label className={mode === "image" ? "sign-mode on" : "sign-mode"}>
                <input type="radio" name="sign-mode" checked={mode === "image"} onChange={() => setMode("image")} />
                <span>
                  <strong>{t("ondertekenen.mode.image")}</strong>
                  <small>{t("ondertekenen.mode.imageHint")}</small>
                </span>
              </label>
            </fieldset>
            {mode === "eid" ? (
              <EidSide
                file={node}
                place={visible ? (places[0] ?? null) : null}
                visible={visible}
                setVisible={(v) => {
                  setVisible(v);
                  if (!v) setPlaces([]);
                }}
                imageId={imageId}
                setImageId={setImageId}
                signatures={signatures}
                onDone={setDone}
              />
            ) : (
              <ImageSide
                file={node}
                places={places}
                imageId={imageId}
                setImageId={setImageId}
                onAspect={(id, a) => setAspects((m) => (m[id] === a ? m : { ...m, [id]: a }))}
                signatures={signatures}
                reloadSignatures={reloadSignatures}
                onDone={setDone}
              />
            )}
          </>
        )}
      </aside>
    </div>
  );
}

// --- een vak op de pagina -----------------------------------------------------------------------

function PlaceBox({
  place,
  w,
  h,
  size,
  aspect,
  onChange,
  onRemove,
  children,
}: {
  place: Placement;
  w: number;
  h: number;
  size: readonly [number, number];
  aspect: number | null;
  onChange(f: (p: Placement) => Placement): void;
  onRemove(): void;
  children: JSX.Element | null;
}): JSX.Element {
  const drag = useRef<{ kind: "move" | "size"; x: number; y: number; start: Placement } | null>(null);

  function start(e: PointerEvent<HTMLElement>, kind: "move" | "size"): void {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { kind, x: e.clientX, y: e.clientY, start: place };
  }

  function move(e: PointerEvent<HTMLElement>): void {
    const d = drag.current;
    if (!d) return;
    const dx = (e.clientX - d.x) / Math.max(1, w);
    const dy = (e.clientY - d.y) / Math.max(1, h);
    onChange(() => (d.kind === "move" ? moveBox(d.start, dx, dy) : resizeBox(d.start, dx, dy, size, aspect)));
  }

  function end(): void {
    drag.current = null;
  }

  function key(e: KeyboardEvent<HTMLDivElement>): void {
    const step = e.shiftKey ? 0.05 : 0.01;
    const moves: Record<string, [number, number]> = {
      ArrowLeft: [-step, 0],
      ArrowRight: [step, 0],
      ArrowUp: [0, -step],
      ArrowDown: [0, step],
    };
    if (moves[e.key]) {
      const [dx, dy] = moves[e.key];
      onChange((p) => moveBox(p, dx, dy));
    } else if (e.key === "+" || e.key === "=" || e.key === "-") {
      const dw = e.key === "-" ? -0.02 : 0.02;
      onChange((p) => resizeBox(p, dw, (dw * p.h) / Math.max(0.001, p.w), size, aspect));
    } else if (e.key === "Delete" || e.key === "Backspace") {
      onRemove();
    } else {
      return;
    }
    e.preventDefault();
    e.stopPropagation();
  }

  return (
    <div
      className="sign-box"
      role="group"
      tabIndex={0}
      aria-label={t("ondertekenen.box.label", { n: place.page })}
      title={t("ondertekenen.box.keys")}
      style={{ left: `${place.x * w}px`, top: `${place.y * h}px`, width: `${place.w * w}px`, height: `${place.h * h}px` }}
      onPointerDown={(e) => start(e, "move")}
      onPointerMove={move}
      onPointerUp={end}
      onPointerCancel={end}
      onClick={(e) => e.stopPropagation()}
      onKeyDown={key}
    >
      {children}
      <IconButton
        icon="close"
        className="sign-box-remove"
        label={t("ondertekenen.box.remove")}
        onPointerDown={(e) => e.stopPropagation()}
        onClick={(e) => {
          e.stopPropagation();
          onRemove();
        }}
      />
      <span
        className="sign-box-size"
        aria-hidden="true"
        onPointerDown={(e) => start(e, "size")}
        onPointerMove={move}
        onPointerUp={end}
        onPointerCancel={end}
      />
    </div>
  );
}

/** Hoe het zichtbare eID-veld eruitziet (zoals work.py het tekent: afbeelding boven, tekst onder). */
function FieldPreview({ imageId, imageName, height }: { imageId: string | null; imageName: string; height: number }): JSX.Element {
  const font = Math.max(6, Math.min(14, height / 7));
  return (
    <div className="sign-field-preview" style={{ fontSize: `${font}px` }}>
      {imageId && (
        <div className="sign-field-image">
          <SignatureImage id={imageId} name={imageName} />
        </div>
      )}
      <div className="sign-field-text">
        <span>
          {t("ondertekenen.eid.previewLine")} {t("ondertekenen.eid.previewName")}
        </span>
        <span>{fmt.dateTime(new Date().toISOString())}</span>
      </div>
    </div>
  );
}

// --- met de eID -------------------------------------------------------------------------------

type Status =
  | { kind: "checking" }
  | { kind: "ok"; versions: Versions }
  | { kind: "missing"; missing: Exclude<Missing, null> }
  | { kind: "error"; text: string };
type Step = "cert" | "prepare" | "pin" | "finish";
const STEP_TEXT = {
  cert: "ondertekenen.eid.stepCert",
  prepare: "ondertekenen.eid.stepPrepare",
  pin: "ondertekenen.eid.stepPin",
  finish: "ondertekenen.eid.stepFinish",
} as const;

function eidErrorText(e: WebEidError): string {
  switch (e.code) {
    case "ERR_WEBEID_USER_CANCELLED":
      return t("ondertekenen.eid.cancelled");
    case "ERR_WEBEID_USER_TIMEOUT":
    case "ERR_WEBEID_ACTION_TIMEOUT":
      return t("ondertekenen.eid.timeout");
    case "ERR_WEBEID_ACTION_PENDING":
      return t("ondertekenen.eid.pending");
    default:
      return t("ondertekenen.eid.failed", { code: e.code });
  }
}

function EidSide({
  file,
  place,
  visible,
  setVisible,
  imageId,
  setImageId,
  signatures,
  onDone,
}: {
  file: FileNode;
  place: Placement | null;
  visible: boolean;
  setVisible(v: boolean): void;
  imageId: string | null;
  setImageId(id: string | null): void;
  signatures: SignatureItem[] | null;
  onDone(d: Done): void;
}): JSX.Element {
  const [status, setStatus] = useState<Status>({ kind: "checking" });
  const [reason, setReason] = useState("");
  const [where, setWhere] = useState("");
  const [step, setStep] = useState<Step | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [check, setCheck] = useState(0);

  useEffect(() => {
    let live = true;
    setStatus({ kind: "checking" });
    webEid()
      .status()
      .then(
        (versions) => live && setStatus({ kind: "ok", versions }),
        (e: unknown) => {
          if (!live) return;
          // De extensie antwoordde, de app niet: dan ontbreekt de app (of hangt ze)
          const missing = missingFrom(e) ?? (e instanceof WebEidError && e.code === "ERR_WEBEID_ACTION_TIMEOUT" ? "app" : null);
          if (missing) setStatus({ kind: "missing", missing });
          else setStatus({ kind: "error", text: e instanceof WebEidError ? eidErrorText(e) : errorText(e) });
        },
      );
    return () => {
      live = false;
    };
  }, [check]);

  async function sign(): Promise<void> {
    setError(null);
    if (visible && !place) {
      setError(t("ondertekenen.eid.placeFirst"));
      return;
    }
    const lang = locale();
    const client = webEid();
    try {
      setStep("cert");
      const cert = await client.getSigningCertificate({ lang });
      setStep("prepare");
      const prep = await api.request<Prepared>("POST", `${API}/eid/voorbereiden`, {
        file_id: file.id,
        certificate: cert.certificate,
        algorithms: cert.supportedSignatureAlgorithms,
        image_id: visible ? imageId : null,
        place: visible && place ? forServer(place) : null,
        reason: reason.trim(),
        location: where.trim(),
        lang,
      });
      setStep("pin");
      const signed = await client.sign(cert.certificate, prep.hash, prep.hash_function, { lang });
      setStep("finish");
      const made = await api.request<Made>("POST", `${API}/eid/afronden`, { token: prep.token, signature: signed.signature });
      onDone({ made, signer: prep.signer });
    } catch (e) {
      if (e instanceof WebEidError) {
        const missing = missingFrom(e);
        if (missing) setStatus({ kind: "missing", missing });
        else setError(eidErrorText(e));
      } else {
        setError(errorText(e));
      }
    } finally {
      setStep(null);
    }
  }

  return (
    <div className="sign-panel">
      {status.kind === "checking" && <Spinner label={t("ondertekenen.eid.checking")} />}
      {status.kind === "missing" && <EidNotice missing={status.missing} onRecheck={() => setCheck((c) => c + 1)} />}
      {status.kind === "error" && (
        <div className="sign-notice" role="alert">
          <p>{status.text}</p>
          <Button onClick={() => setCheck((c) => c + 1)}>{t("ondertekenen.eid.recheck")}</Button>
        </div>
      )}
      {status.kind === "ok" && status.versions.nativeApp && (
        <>
          <p className="sign-ok">{t("ondertekenen.eid.ready", { version: status.versions.nativeApp })}</p>
          <p className="muted">{t("ondertekenen.eid.mwNote")}</p>
        </>
      )}
      <fieldset className="sign-options">
        <label>
          <input type="radio" name="sign-visible" checked={visible} onChange={() => setVisible(true)} />
          {t("ondertekenen.eid.visible")}
        </label>
        <label>
          <input type="radio" name="sign-visible" checked={!visible} onChange={() => setVisible(false)} />
          {t("ondertekenen.eid.invisible")}
        </label>
      </fieldset>
      {visible && (
        <>
          <p className="muted">{t("ondertekenen.eid.visibleHint")}</p>
          <label className="sign-field">
            <span>{t("ondertekenen.eid.image")}</span>
            <select value={imageId ?? ""} onChange={(e) => setImageId(e.target.value || null)}>
              <option value="">{t("ondertekenen.eid.noImage")}</option>
              {(signatures ?? []).map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name.replace(/\.png$/i, "")}
                </option>
              ))}
            </select>
          </label>
        </>
      )}
      <label className="sign-field">
        <span>{t("ondertekenen.eid.reason")}</span>
        <input value={reason} maxLength={200} placeholder={t("ondertekenen.eid.reasonPlaceholder")} onChange={(e) => setReason(e.target.value)} />
      </label>
      <label className="sign-field">
        <span>{t("ondertekenen.eid.location")}</span>
        <input value={where} maxLength={200} onChange={(e) => setWhere(e.target.value)} />
      </label>
      <Button variant="primary" icon="shield" busy={step !== null} onClick={() => void sign()}>
        {t("ondertekenen.eid.sign")}
      </Button>
      {step && (
        <p className="sign-step" role="status">
          {t(STEP_TEXT[step])}
        </p>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

// --- alleen de afbeelding ----------------------------------------------------------------------

function ImageSide({
  file,
  places,
  imageId,
  setImageId,
  onAspect,
  signatures,
  reloadSignatures,
  onDone,
}: {
  file: FileNode;
  places: Placement[];
  imageId: string | null;
  setImageId(id: string): void;
  onAspect(id: string, a: number): void;
  signatures: SignatureItem[] | null;
  reloadSignatures(): Promise<SignatureItem[]>;
  onDone(d: Done): void;
}): JSX.Element {
  const [drawing, setDrawing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(): Promise<void> {
    setError(null);
    if (!imageId) {
      setError(t("ondertekenen.image.chooseFirst"));
      return;
    }
    if (places.length === 0) {
      setError(t("ondertekenen.image.placeFirst"));
      return;
    }
    setBusy(true);
    try {
      const made = await api.request<Made>("POST", `${API}/plaatsen`, {
        file_id: file.id,
        image_id: imageId,
        places: places.map(forServer),
        lang: locale(),
      });
      onDone({ made, signer: null });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="sign-panel">
      <p className="sign-warn">{t("ondertekenen.image.notDigital")}</p>
      <fieldset className="sign-choose">
        <legend>{t("ondertekenen.image.choose")}</legend>
        {signatures === null ? (
          <Spinner inline />
        ) : signatures.length === 0 ? (
          <p className="muted">{t("ondertekenen.image.none")}</p>
        ) : (
          <div className="sign-thumbs">
            {signatures.map((s) => (
              <label key={s.id} className={imageId === s.id ? "sign-thumb on" : "sign-thumb"}>
                <input type="radio" name="sign-image" checked={imageId === s.id} onChange={() => setImageId(s.id)} />
                <SignatureImage id={s.id} name={s.name} onSize={(w, h) => w > 0 && onAspect(s.id, h / w)} />
                <span>{s.name.replace(/\.png$/i, "")}</span>
              </label>
            ))}
          </div>
        )}
        <Button icon="rename" onClick={() => setDrawing(true)}>
          {t("ondertekenen.image.new")}
        </Button>
      </fieldset>
      <p className="muted">{t("ondertekenen.image.hint")}</p>
      {places.length > 0 && <p>{t("ondertekenen.image.places", { n: places.length })}</p>}
      <Button variant="primary" busy={busy} onClick={() => void save()}>
        {t("ondertekenen.image.save")}
      </Button>
      {error && <p role="alert">{error}</p>}
      {drawing && (
        <Dialog title={t("ondertekenen.pad.title")} size="l" onClose={() => setDrawing(false)}>
          <SignaturePad
            onSaved={(n) => {
              setDrawing(false);
              void reloadSignatures().then(() => setImageId(n.id));
            }}
          />
        </Dialog>
      )}
    </div>
  );
}

function Result({ done, onAgain }: { done: Done; onAgain(): void }): JSX.Element {
  const { made, signer } = done;
  return (
    <div className="sign-result" role="status">
      <p>
        <strong>{signer ? t("ondertekenen.eid.done", { name: signer }) : t("ondertekenen.image.done", { name: made.node.name })}</strong>
      </p>
      {signer && <p>{t("ondertekenen.image.done", { name: made.node.name })}</p>}
      {made.warning === "tsa_failed" && <p className="sign-warn">{t("ondertekenen.eid.tsaFailed")}</p>}
      <div className="sign-row">
        <Link to={nodeHref(made.node)} className="btn primary">
          {t("ondertekenen.result.open")}
        </Link>
        {signer && (
          <Link to={`/ondertekenen/controleren?bestand=${encodeURIComponent(made.node.id)}`} className="btn">
            {t("ondertekenen.result.check")}
          </Link>
        )}
        <Button onClick={onAgain}>{t("ondertekenen.result.again")}</Button>
      </div>
    </div>
  );
}
