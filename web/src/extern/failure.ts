// Externe opslag: een fout van /api/v1/extern als tekst, met de SMB-foutcode en de stap waar het
// misging (params nt_status en step: vaste namen uit het protocol, nooit tekst van de server) en
// een tip voor wat je op de server nakijkt (bugfixronde 1 van 8/12: TrueNAS weigerde, maar
// waarom zag je niet).

import { errorText, t } from "../i18n";

export type Step = "connect" | "negotiate" | "login" | "shares" | "share";
const STEPS: readonly Step[] = [
  "connect",
  "negotiate",
  "login",
  "shares",
  "share",
];

export interface Failure {
  text: string;
  /** Bijv. "SMB-code STATUS_LOGON_FAILURE, bij inloggen"; null zonder code of stap. */
  detail: string | null;
  tip: string | null;
}

export function failure(e: unknown, kind: string | undefined): Failure {
  const err = (typeof e === "object" && e !== null ? e : {}) as {
    code?: unknown;
    params?: Record<string, unknown>;
  };
  const params = err.params ?? {};
  const status =
    typeof params.nt_status === "string" &&
    /^[A-Z0-9_x]{1,60}$/.test(params.nt_status)
      ? params.nt_status
      : "";
  const step = STEPS.find((s) => s === params.step);
  const where = step ? t(`extern.step.${step}`) : "";
  let detail: string | null = null;
  if (status && where) detail = t("extern.errBoth", { status, step: where });
  else if (status) detail = t("extern.errStatus", { status });
  else if (where) detail = t("extern.errStep", { step: where });
  const code = typeof err.code === "string" ? err.code : "";
  return { text: errorText(e), detail, tip: tipFor(code, step, kind) };
}

function tipFor(
  code: string,
  step: Step | undefined,
  kind: string | undefined,
): string | null {
  if (code === "extern_closed") return t("extern.tip.closed");
  if (code === "extern_no_share_list") return t("extern.tip.noShareList");
  if (code === "extern_no_share") return t("extern.tip.noShare");
  if (kind !== "smb") return null;
  if (code === "extern_auth") return t("extern.tip.auth");
  if (code === "extern_denied" && step === "share")
    return t("extern.tip.shareDenied");
  return null;
}
