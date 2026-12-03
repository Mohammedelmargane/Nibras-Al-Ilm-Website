// Flat ESLint config.
//
// Beyond the recommended JS/TS sets, this enforces Hard Rule 5: Tailwind logical
// properties only. Physical classes are banned in every string and template literal
// in the tree — so RTL works without a second stylesheet. Use the logical
// equivalents instead (`ms-`/`me-`/`ps-`/`pe-`/`start-`/`end-`, `border-s`/`border-e`,
// `rounded-s`/`rounded-e`, `text-start`/`text-end`).
import js from "@eslint/js";
import tseslint from "typescript-eslint";

// A physical Tailwind class as a whole token, in three shapes. Each branch carries its
// own boundary: start of string, whitespace, or the `:` that ends a variant prefix like
// `md:`/`hover:`, optionally followed by the `!` important flag and a negative `-`.
//
// 1. Scales that always carry a value  — `ml-4`, `-right-2`, `scroll-pl-6`.
// 2. Sides and corners, bare or valued — `border-l`, `rounded-tr-lg`. The `(?![a-z])`
//    guard is what keeps `rounded-lg` and `border-red-500` out of the net.
// 3. Keyword utilities                 — `text-left`, `float-right`, `origin-top-left`,
//    `object-right-bottom`, `bg-left`.
//
// Block-axis physical classes (`mt-`/`mb-`/`top-`/`bottom-`/`border-t`/`rounded-t`) are
// deliberately absent: `dir` flips the inline axis only, so they are already correct.
const BOUNDARY = "(?:^|\\s|:)!?-?";
const PHYSICAL_CLASS_REGEX = [
  `${BOUNDARY}(?:ml|mr|pl|pr|left|right|scroll-ml|scroll-mr|scroll-pl|scroll-pr)-`,
  `${BOUNDARY}(?:border-(?:l|r)|rounded-(?:tl|tr|bl|br|l|r))(?![a-z])`,
  `${BOUNDARY}(?:text|float|clear|origin|object|bg)-(?:top-|bottom-)?(?:left|right)(?![\\w-])`,
  `${BOUNDARY}(?:origin|object|bg)-(?:left|right)-(?:top|bottom)(?![\\w-])`,
].join("|");

const RULE5_MESSAGE =
  "Hard Rule 5: use Tailwind logical properties (ms-/me-/ps-/pe-/start-/end-, " +
  "border-s/border-e, rounded-s/rounded-e, text-start/text-end), not physical " +
  "ml-/mr-/pl-/pr-/left-/right-/border-l/border-r/rounded-l/rounded-r/float-left/" +
  "text-left and friends.";

export default tseslint.config(
  {
    // `playwright-report/` and `test-results/` are Playwright's own output: a bundled CodeMirror
    // and a trace viewer, minified, neither of them this project's code. They are gitignored, but
    // eslint walks the working tree rather than the index — so **a failed `make test-e2e` used to
    // turn `make lint` red**, with hundreds of `no-undef` errors in a vendored bundle and no way
    // back but deleting a directory. Found at T16, running exactly that sequence.
    ignores: [
      ".next/**",
      "node_modules/**",
      "next-env.d.ts",
      "playwright-report/**",
      "test-results/**",
    ],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["**/*.{ts,tsx}"],
    rules: {
      "no-restricted-syntax": [
        "error",
        // Not scoped to `className`: a class string is just as physical when it is built
        // in a `const`, returned from a helper, or held in a variant map, and that was
        // the gap. Fabric canvas geometry is unaffected — it names `left`/`right` as bare
        // object keys and values, never as a hyphenated class token (§12: canvas
        // coordinates do not flip with `dir`).
        {
          selector: `Literal[value=/${PHYSICAL_CLASS_REGEX}/]`,
          message: RULE5_MESSAGE,
        },
        {
          selector: `TemplateElement[value.raw=/${PHYSICAL_CLASS_REGEX}/]`,
          message: RULE5_MESSAGE,
        },
      ],
    },
  },
);
