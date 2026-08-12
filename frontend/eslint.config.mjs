// Minimal flat ESLint config (T1 scaffolding).
//
// This passes on the empty source tree and gives later tasks a place to land.
// T8 layers in `eslint-config-next` and the physical-Tailwind-class ban
// (Hard Rule 5: no `ml-`/`mr-`/`left-`/`right-`/`text-left`/`text-right`).
import js from "@eslint/js";
import tseslint from "typescript-eslint";

export default tseslint.config(
  {
    ignores: [".next/**", "node_modules/**", "next-env.d.ts"],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
);
