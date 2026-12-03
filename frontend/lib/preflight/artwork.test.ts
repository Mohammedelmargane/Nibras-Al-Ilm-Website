// The pure half of §9's staff artwork panel (phase-7 T7). Two things are worth pinning: the byte
// conversion that has already been wrong once in a way only a rendered page caught, and the gate
// that decides whether staff are offered a customer's print file — which must fail closed on every
// value that is not exactly `clean`.

import { describe, expect, it } from "vitest";

import {
  SCAN_CLEAN,
  SCAN_INFECTED,
  SCAN_PENDING,
  artworkDownloadState,
  bytesToMegabytes,
  fileSize,
} from "./artwork";

describe("bytesToMegabytes", () => {
  // The seeded `upload.max_bytes` row, and §9's stated cap. A decimal divisor prints 52 here, which
  // is what T6 found on the widget: a shop rule of 50 MB shown to the customer as 52.
  it("counts a megabyte the way a file manager does", () => {
    expect(bytesToMegabytes(52_428_800)).toBe(50);
  });

  it("is a plain conversion, not a rounding", () => {
    // 1.5 MB stays 1.5 — the caller decides how many decimals to show, through the §12 numeral
    // formatter, because that is a locale question and not this module's.
    expect(bytesToMegabytes(1_572_864)).toBe(1.5);
    expect(bytesToMegabytes(0)).toBe(0);
  });
});

describe("fileSize", () => {
  it("does not round a real file down to zero", () => {
    // The regression: the 5 KB PNG this panel was first tested with printed "0 MB" at one decimal
    // place, which reads as a broken upload rather than a small file.
    expect(fileSize(5_004)).toEqual({ value: 5_004 / 1024, unit: "kb" });
    expect(fileSize(5_004).value).toBeGreaterThan(1);
  });

  it("switches to megabytes at exactly one megabyte", () => {
    expect(fileSize(1_048_575).unit).toBe("kb");
    expect(fileSize(1_048_576)).toEqual({ value: 1, unit: "mb" });
    expect(fileSize(52_428_800)).toEqual({ value: 50, unit: "mb" });
  });

  it("answers a unit for an empty file rather than dividing by nothing", () => {
    expect(fileSize(0)).toEqual({ value: 0, unit: "kb" });
  });
});

describe("artworkDownloadState", () => {
  it("opens the download only once the scan says clean", () => {
    expect(artworkDownloadState(SCAN_CLEAN)).toEqual({ canDownload: true, noticeKey: null });
  });

  it("refuses a pending scan with its own reason, not a generic one", () => {
    // `pending` is the refused state, not a neutral one (D15): it covers "the job has not run yet"
    // and "this box has no scanner", and staff have to be able to tell those from an infection.
    expect(artworkDownloadState(SCAN_PENDING)).toEqual({
      canDownload: false,
      noticeKey: "scanPending",
    });
  });

  it("refuses an infected file with the quarantine reason", () => {
    expect(artworkDownloadState(SCAN_INFECTED)).toEqual({
      canDownload: false,
      noticeKey: "scanInfected",
    });
  });

  it("fails closed on a missing asset row", () => {
    // `null` is what an order reports when the artwork row it names is gone. There is nothing to
    // prove clean, so there is nothing to offer.
    expect(artworkDownloadState(null)).toEqual({
      canDownload: false,
      noticeKey: "scanUnavailable",
    });
    expect(artworkDownloadState(undefined).canDownload).toBe(false);
  });

  it("fails closed on a status this frontend has never heard of", () => {
    // A scanner state added on the backend must not read as permission on the way through here.
    // The server refuses it again regardless (Rule 3) — but the button must not have offered it.
    for (const unknown of ["quarantined", "CLEAN", "clean ", "", "ok"]) {
      expect(artworkDownloadState(unknown).canDownload).toBe(false);
    }
  });
});
