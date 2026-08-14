// Flat ESLint config.
//
// Beyond the recommended JS/TS sets, this enforces Hard Rule 5: Tailwind logical
// properties only. Physical classes (`ml-`/`mr-`/`pl-`/`pr-`/`left-`/`right-`/
// `text-left`/`text-right`) are banned in `className` values — string and template
// literals alike — so RTL works without a second stylesheet. Use the logical
// equivalents instead (`ms-`/`me-`/`ps-`/`pe-`/`start-`/`end-`).
import js from "@eslint/js";
import tseslint from "typescript-eslint";

// Matches a physical Tailwind class as a token (optionally with a variant prefix like
// `md:` or `hover:`, a leading `!` important flag, or a negative `-`). `text-left`/
// `text-right` are matched separately so `text-red-500` and friends do not trip it.
const PHYSICAL_CLASS_REGEX =
  "(?:^|\\s|:)!?-?(?:ml|mr|pl|pr|left|right)-|(?:^|\\s|:)text-(?:left|right)(?!\\w)(?!-)";

const RULE5_MESSAGE =
  "Hard Rule 5: use Tailwind logical properties (ms-/me-/ps-/pe-/start-/end-), " +
  "not physical ml-/mr-/pl-/pr-/left-/right-/text-left/text-right.";

export default tseslint.config(
  {
    ignores: [".next/**", "node_modules/**", "next-env.d.ts"],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["**/*.{ts,tsx}"],
    rules: {
      "no-restricted-syntax": [
        "error",
        {
          selector: `JSXAttribute[name.name='className'] Literal[value=/${PHYSICAL_CLASS_REGEX}/]`,
          message: RULE5_MESSAGE,
        },
        {
          selector: `JSXAttribute[name.name='className'] TemplateElement[value.raw=/${PHYSICAL_CLASS_REGEX}/]`,
          message: RULE5_MESSAGE,
        },
      ],
    },
  },
);
