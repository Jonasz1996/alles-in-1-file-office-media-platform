import { describe, expect, it } from "vitest";
import { connectUrl } from "./NasAccess";

describe("connectUrl", () => {
  it("met en zonder poort", () => {
    expect(connectUrl("sftp", "media.example", 2222)).toBe("sftp://media.example:2222");
    expect(connectUrl("ftp", "media.example", null)).toBe("ftp://media.example");
  });
  it("SMB: het pad van de share", () => {
    expect(connectUrl("smb", "media.example", 445)).toBe("\\\\media.example\\platform");
    expect(connectUrl("smb", "media.example", 4445)).toBe("smb://media.example:4445/platform");
  });
  it("NFS: het mount-commando, MOUNT en NFS op dezelfde poort", () => {
    expect(connectUrl("nfs", "10.0.0.5", 2049)).toBe(
      "mount -t nfs -o vers=3,proto=tcp,port=2049,mountport=2049,mountproto=tcp,nolock 10.0.0.5:/ /mnt/platform",
    );
  });
});
