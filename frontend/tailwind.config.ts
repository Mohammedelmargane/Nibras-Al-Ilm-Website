import type { Config } from "tailwindcss";

// Tailwind's logical utilities (ms-/me-/ps-/pe-/start-/end-) are built into core — no
// plugin needed. Physical properties (ml-/mr-/left-/right-/text-left/text-right) are
// banned by ESLint (Hard Rule 5), not by config, so a violation fails lint with a message.
const config: Config = {
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
    "./lib/**/*.{ts,tsx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        // Bound to the next/font CSS variables in app/fonts.ts. `sans` resolves per locale
        // via the html/body font-variable stack; Arabic falls back to Latin metrics.
        sans: ["var(--font-sans-ar)", "var(--font-sans-latin)", "system-ui", "sans-serif"],
        latin: ["var(--font-sans-latin)", "system-ui", "sans-serif"],
        arabic: ["var(--font-sans-ar)", "system-ui", "sans-serif"],
      },
    },
  },
  plugins: [],
};

export default config;
