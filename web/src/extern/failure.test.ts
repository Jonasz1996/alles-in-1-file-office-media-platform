import { beforeAll, describe, expect, it } from "vitest";
import { ApiError } from "../api";
import { loadAreas } from "../i18n";
import { failure } from "./failure";

describe("extern: fouten met SMB-code, stap en tip", () => {
  beforeAll(async () => {
    await loadAreas(["extern"]);
  });

  it("toont de NT-status en de stap bij een geweigerde login, met de TrueNAS-tip", () => {
    const e = new ApiError(422, "De server weigert de login", "extern_auth", {
      nt_status: "STATUS_LOGON_FAILURE",
      step: "login",
    });
    const f = failure(e, "smb");
    expect(f.text).toBe("De server weigert de login");
    expect(f.detail).toBe("SMB-code STATUS_LOGON_FAILURE, bij inloggen");
    expect(f.tip).toMatch(/TrueNAS/);
    expect(failure(e, "sftp").tip).toBeNull();
  });

  it("herkent hosts allow, geen lijst met shares en een onbekende share", () => {
    const closed = failure(
      new ApiError(502, "x", "extern_closed", { step: "negotiate" }),
      "smb",
    );
    expect(closed.detail).toBe("Mislukt bij kennismaken (SMB-versie)");
    expect(closed.tip).toMatch(/hosts allow/);
    const list = failure(
      new ApiError(403, "x", "extern_no_share_list", {
        nt_status: "STATUS_ACCESS_DENIED",
        step: "shares",
      }),
      "smb",
    );
    expect(list.detail).toBe(
      "SMB-code STATUS_ACCESS_DENIED, bij lijst met shares ophalen",
    );
    expect(list.tip).toMatch(/Shares → SMB/);
    expect(
      failure(new ApiError(404, "x", "extern_no_share", {}), "smb").tip,
    ).toMatch(/Shares ophalen/);
    const denied = failure(
      new ApiError(403, "x", "extern_denied", { step: "share" }),
      "smb",
    );
    expect(denied.tip).toMatch(/ACL/);
  });

  it("laat vreemde waarden weg en werkt zonder params", () => {
    const f = failure(
      new ApiError(502, "De server is niet bereikbaar", "extern_unreachable", {
        nt_status: "<b>x</b>",
        step: "iets",
      }),
      "smb",
    );
    expect(f.detail).toBeNull();
    expect(f.tip).toBeNull();
    expect(
      failure(new ApiError(404, "Niet gevonden", "not_found"), "smb"),
    ).toEqual({
      text: "Niet gevonden",
      detail: null,
      tip: null,
    });
  });
});
