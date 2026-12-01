import { describe, expect, it } from "vitest";
import { connectUrl } from "./NasAccess";

describe("connectUrl", () => {
  it("met en zonder poort", () => {
    expect(connectUrl("sftp", "media.example", 2222)).toBe("sftp://media.example:2222");
    expect(connectUrl("smb", "media.example", null)).toBe("smb://media.example");
  });
  it("NFS: het mount-commando, MOUNT en NFS op dezelfde poort", () => {
    expect(connectUrl("nfs", "10.0.0.5", 2049)).toBe(
      "mount -t nfs -o vers=3,proto=tcp,port=2049,mountport=2049,mountproto=tcp,nolock 10.0.0.5:/ /mnt/platform",
    );
  });
});
