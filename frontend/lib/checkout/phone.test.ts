import { describe, expect, it } from "vitest";

import { PHONE_MAX_DIGITS, isValidPhone, phoneDigits } from "./phone";

describe("phoneDigits", () => {
  it("keeps Western digits and drops everything else", () => {
    expect(phoneDigits("091-234 5678")).toBe("0912345678");
    expect(phoneDigits("+218 91 abc")).toBe("21891");
  });

  it("converts Arabic-Indic digits rather than erasing them", () => {
    expect(phoneDigits("٠٩١٢٣٤٥٦٧٨")).toBe("0912345678");
  });

  it("converts Extended Arabic-Indic digits too", () => {
    expect(phoneDigits("۰۹۱۲۳۴۵۶۷۸")).toBe("0912345678");
  });

  it("caps the number at the longest the server accepts", () => {
    expect(phoneDigits("1".repeat(20))).toHaveLength(PHONE_MAX_DIGITS);
  });
});

describe("isValidPhone", () => {
  it("accepts a Libyan mobile number", () => {
    expect(isValidPhone("0912345678")).toBe(true);
  });

  it("refuses a number too short to dial", () => {
    expect(isValidPhone("09123")).toBe(false);
  });

  it("refuses anything that is not digits", () => {
    expect(isValidPhone("09123 4567")).toBe(false);
    expect(isValidPhone("")).toBe(false);
  });
});
