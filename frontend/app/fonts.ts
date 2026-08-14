import { Cairo, Inter } from "next/font/google";

// UI-chrome fonts, self-hosted by next/font at build time — never CDN-loaded at runtime
// (SPEC §5.8 item 6). These are distinct from the canvas/print DesignFont binaries, which
// arrive with the configurator in Phase 3. Each is exposed as a CSS variable consumed by
// tailwind.config.ts and applied on <body>.
export const arabicFont = Cairo({
  subsets: ["arabic", "latin"],
  variable: "--font-sans-ar",
  display: "swap",
});

export const latinFont = Inter({
  subsets: ["latin"],
  variable: "--font-sans-latin",
  display: "swap",
});
