// "Inloggen met een passkey" onder het inlogformulier (Login.tsx laadt dit lazy, met het gebied
// passkeys). Alleen als de browser passkeys kan en de pagina veilig is (https of localhost).

import { type JSX, useState } from "react";
import { api, type User } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { assertion, supported } from "./webauthn";

export default function PasskeyLogin({
  onLoggedIn,
  onError,
}: {
  onLoggedIn: (u: User) => void;
  onError: (message: string) => void;
}): JSX.Element | null {
  const [busy, setBusy] = useState(false);
  if (!supported()) return null;
  async function go() {
    setBusy(true);
    try {
      const body = await assertion();
      if (body) onLoggedIn(await api.passkeyLogin(body));
    } catch (e) {
      onError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login-passkey">
      <span className="muted">{t("passkeys.or")}</span>
      <Button busy={busy} onClick={() => void go()}>
        {t("passkeys.login")}
      </Button>
    </div>
  );
}
