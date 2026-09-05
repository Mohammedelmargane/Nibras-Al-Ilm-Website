// The pure half of the §9 upload widget (phase-7 T6). What is worth pinning here is not the happy
// path but the four places the report can lie to a customer: a finding that resolves to the wrong
// sentence, a warning that never becomes a tick, a tick that opens the button while a warning is
// still outstanding, and a size the widget states that the DPI check was not measured against.

import { describe, expect, it } from "vitest";

import {
  SEVERITY_NOT_CHECKED,
  SEVERITY_OK,
  SEVERITY_WARN,
  acceptAttribute,
  acceptedExtensions,
  checkKey,
  findingMessageKey,
  findingValues,
  unacknowledgedCodes,
  variantOrderedSize,
  variantSizeLabel,
  warningCodes,
} from "./findings";
import type { PreflightFinding } from "../api/uploads";

const finding = (
  code: string,
  severity: string,
  detail: Record<string, unknown> = {},
): PreflightFinding => ({ code, severity, detail });

// The shape `services/preflight.run_checks` always returns: one finding per check, in order, with
// the checks a format cannot answer saying so rather than being omitted (D11).
const A_LOW_DPI_PNG: PreflightFinding[] = [
  finding("preflight.dpi", SEVERITY_WARN, {
    dpi: 91.9,
    ordered_width_mm: 210,
    ordered_height_mm: 297,
    required: 300,
  }),
  finding("preflight.colour_mode", SEVERITY_WARN, { mode: "rgb" }),
  finding("preflight.bleed", SEVERITY_NOT_CHECKED, { reason: "format_not_supported" }),
  finding("preflight.fonts", SEVERITY_NOT_CHECKED, { reason: "format_not_supported" }),
  finding("preflight.transparency", SEVERITY_OK, { present: false }),
  finding("preflight.page_count", SEVERITY_OK, { pages: 1, expected: 1 }),
];

const LATIN = { locale: "en", numeralSystem: "latn" } as const;

describe("findingMessageKey", () => {
  it("keys on the check suffix and the severity", () => {
    expect(findingMessageKey(finding("preflight.colour_mode", SEVERITY_WARN))).toBe(
      "colour_mode.warn",
    );
    expect(findingMessageKey(finding("preflight.bleed", SEVERITY_NOT_CHECKED))).toBe(
      "bleed.not_checked",
    );
    expect(checkKey("preflight.page_count")).toBe("page_count");
  });

  // A pure-vector file has no bitmap to run out of pixels, so `_check_dpi` passes it with
  // `vector: true` and no measurement. The generic `dpi.ok` sentence quotes `{dpi}`, which is not
  // in that detail — the customer would read "Sharp at this size — {dpi} DPI".
  it("uses the vector wording for a vector file that has no DPI to quote", () => {
    expect(findingMessageKey(finding("preflight.dpi", SEVERITY_OK, { vector: true }))).toBe(
      "dpi.ok_vector",
    );
  });

  it("uses the measured wording when a DPI was actually measured", () => {
    expect(findingMessageKey(finding("preflight.dpi", SEVERITY_OK, { dpi: 412.5 }))).toBe("dpi.ok");
  });
});

describe("warningCodes", () => {
  it("is exactly the findings that warn, in the order the server reported them", () => {
    expect(warningCodes(A_LOW_DPI_PNG)).toEqual(["preflight.dpi", "preflight.colour_mode"]);
  });

  // §9's results are warnings, not blocks. There is nothing to consent to in "we could not check
  // this", and asking a customer to accept it would be asking them to accept a non-statement.
  it("never asks a customer to acknowledge an ok or a not_checked finding", () => {
    const clean = A_LOW_DPI_PNG.filter((f) => f.severity !== SEVERITY_WARN);
    expect(warningCodes(clean)).toEqual([]);
  });
});

describe("unacknowledgedCodes", () => {
  it("holds the gate shut until every warning is ticked", () => {
    expect(unacknowledgedCodes(A_LOW_DPI_PNG, [])).toEqual([
      "preflight.dpi",
      "preflight.colour_mode",
    ]);
    expect(unacknowledgedCodes(A_LOW_DPI_PNG, ["preflight.dpi"])).toEqual([
      "preflight.colour_mode",
    ]);
    expect(unacknowledgedCodes(A_LOW_DPI_PNG, ["preflight.dpi", "preflight.colour_mode"])).toEqual(
      [],
    );
  });

  // The client's list decides only whether the line is *offered*; the server recomputes its own set
  // and records that (Rule 3). A tick on a code nothing raised must not open the gate on its own.
  it("is not satisfied by ticking a code the server never raised", () => {
    expect(unacknowledgedCodes(A_LOW_DPI_PNG, ["preflight.bleed"]).length).toBe(2);
  });
});

describe("findingValues", () => {
  it("rounds to the one decimal place the backend reports and returns strings", () => {
    const values = findingValues(A_LOW_DPI_PNG[0], LATIN);
    expect(values).toEqual({
      dpi: "91.9",
      ordered_width_mm: "210",
      ordered_height_mm: "297",
      required: "300",
    });
  });

  // `{missing}` is one ICU placeholder and the fonts finding carries an array behind it.
  it("joins a list into the single placeholder its sentence has", () => {
    const values = findingValues(
      finding("preflight.fonts", SEVERITY_WARN, {
        missing: ["Cairo", "Amiri"],
        missing_count: 2,
        total: 3,
      }),
      LATIN,
    );
    expect(values.missing).toBe("Cairo and Amiri");
    expect(values.missing_count).toBe("2");
  });

  it("passes a declared colour mode through as it stands", () => {
    expect(
      findingValues(finding("preflight.colour_mode", SEVERITY_WARN, { mode: "rgb" }), LATIN),
    ).toEqual({ mode: "rgb" });
  });
});

describe("acceptAttribute", () => {
  // Rule 4: the picker names formats because a Setting row does, not because this file does. The
  // shop narrowing `upload.accepted_types` to two rows must narrow the picker with no deploy.
  const TYPES = [
    { format: "pdf", content_type: "application/pdf", extensions: ["pdf", "ai"] },
    { format: "png", content_type: "image/png", extensions: ["png"] },
  ];

  it("offers every extension and content type the rows name, and nothing else", () => {
    expect(acceptAttribute(TYPES)).toBe(".pdf,.ai,application/pdf,.png,image/png");
    expect(acceptedExtensions(TYPES)).toEqual(["pdf", "ai", "png"]);
  });

  it("collapses to nothing when the shop accepts nothing", () => {
    expect(acceptAttribute([])).toBe("");
  });
});

describe("variantOrderedSize", () => {
  it("reads the millimetres off the variant that names the size (D12)", () => {
    expect(
      variantOrderedSize({ size_en: "A4", size_ar: "مقاس A4", width_mm: 210, height_mm: 297 }),
    ).toEqual({ widthMm: 210, heightMm: 297 });
  });

  // Every stole and colour variant in the catalogue carries no dimensions. Answering `null` is what
  // keeps the widget from stating a size the DPI check was never measured against — the server says
  // `not_checked` with a reason in exactly that case.
  it("answers null for a variant that carries no dimensions, rather than NaN millimetres", () => {
    expect(variantOrderedSize({ colour_en: "Navy" })).toBeNull();
    expect(variantOrderedSize({ width_mm: "210", height_mm: "297" })).toBeNull();
    expect(variantOrderedSize({ width_mm: 0, height_mm: 297 })).toBeNull();
  });
});

describe("variantSizeLabel", () => {
  const ATTRS = { size_ar: "مقاس A4", size_en: "A4", width_mm: 210, height_mm: 297 };

  it("reads the label in the customer's own language (§12)", () => {
    expect(variantSizeLabel(ATTRS, "ar")).toBe("مقاس A4");
    expect(variantSizeLabel(ATTRS, "en")).toBe("A4");
  });

  it("falls back to the other locale rather than showing nothing", () => {
    expect(variantSizeLabel({ size_ar: "مقاس A4" }, "en")).toBe("مقاس A4");
  });

  // `attributes` is free-form JSONB. A sibling string — a finish, a colour name — must never be
  // shown to a customer as the size they are ordering; the caller shows the SKU instead.
  it("answers null rather than borrowing an unrelated attribute", () => {
    expect(variantSizeLabel({ finish_en: "Matte" }, "en")).toBeNull();
  });
});
