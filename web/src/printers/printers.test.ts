import { describe, expect, it } from "vitest";
import {
  driverKind,
  everywhereFits,
  freeRawPorts,
  newPrinter,
  pagesOk,
  type Printer,
  printable,
  queueName,
} from "./api";
import { connectLines, jobStateKey, stateKey } from "./PrintersPage";

describe("printers", () => {
  it("maakt een geldige wachtrijnaam en houdt hem uniek", () => {
    expect(queueName("HP LaserJet Pro M404 (Bureau)")).toBe("HP-LaserJet-Pro-M404-Bureau");
    expect(queueName("Épson ET-2850")).toBe("Epson-ET-2850");
    expect(queueName("Bureau", ["bureau", "Bureau-2"])).toBe("Bureau-3");
    expect(queueName("")).toBe("Printer");
  });

  it("kiest zonder driver alleen voor een IPP-adres", () => {
    expect(everywhereFits("ipps://192.168.1.5/ipp/print")).toBe(true);
    expect(everywhereFits("socket://192.168.1.5:9100")).toBe(false);
    const found = newPrinter({ name: "Brother HL", uri: "ipp://192.168.1.5/ipp/print", driverless: true }, []);
    expect(found.driver).toBe("everywhere");
    expect(found.default).toBe(true);
    const raw = newPrinter({ name: "Oud", uri: "socket://192.168.1.6:9100", driverless: false }, ["Bureau"]);
    expect(raw.driver).toBe("generic-ps");
    expect(raw.default).toBe(false);
    expect(driverKind("ppd:drv:///sample.drv/generic.ppd")).toBe("ppd");
    expect(driverKind(`upload:${"a".repeat(64)}`)).toBe("upload");
    expect(driverKind("raw")).toBe("raw");
  });

  it("geeft alleen vrije raw-poorten (de eigen telt als vrij)", () => {
    const a = { ...newPrinter(), name: "A", raw_port: 9100 } as Printer;
    const b = { ...newPrinter(), name: "B", raw_port: 9101 } as Printer;
    expect(freeRawPorts([a, b], "A")).toEqual([9100, 9102, 9103, 9104, 9105, 9106, 9107, 9108, 9109]);
  });

  it("weet wat printbaar is en welke pagina's kloppen", () => {
    expect(printable("application/pdf")).toBe(true);
    expect(printable("image/jpeg; charset=binary")).toBe(true);
    expect(printable("application/zip")).toBe(false);
    expect(printable(null)).toBe(false);
    expect(pagesOk("")).toBe(true);
    expect(pagesOk("1-3, 5")).toBe(true);
    expect(pagesOk("3-1")).toBe(false);
    expect(pagesOk("a")).toBe(false);
  });

  it("toont alleen de adressen die er zijn, en kent de standen", () => {
    const view = {
      name: "Bureau",
      info: "",
      location: "",
      state: "idle",
      state_message: "",
      jobs: 0,
      needs_login: true,
      may_print: true,
      default: true,
      color: null,
      duplex: null,
      urls: { ipp: "ipp://h/printers/Bureau", ipps: "ipps://h/printers/Bureau", smb: "", lpd: "", raw: "" },
    };
    expect(connectLines(view).map((l) => l.key)).toEqual(["ipp", "ipps"]);
    expect(stateKey("stopped")).toBe("printers.state.stopped");
    expect(stateKey("vreemd")).toBe("printers.state.unknown");
    expect(jobStateKey("completed")).toBe("printers.jobs.state.completed");
    expect(jobStateKey("?")).toBe("printers.jobs.state.unknown");
  });
});
