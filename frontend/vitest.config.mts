import { defineConfig } from "vitest/config";

// Unit tests for the frontend's **pure** modules — the geometry and derivation helpers that both
// tiers must agree about (SPEC §5.4, §5.8, §14). Deliberately narrow: `environment: "node"` keeps
// the runner dependency-free (no jsdom), which is all the pure modules need. Component and canvas
// tests would need a DOM and are a separate decision; this exists so the maths that decides whether
// a design can be manufactured is not verified by hand.
export default defineConfig({
  test: {
    environment: "node",
    include: ["lib/**/*.test.ts"],
  },
});
