#!/usr/bin/env node
// `next build`, then the SPEC §14 bundle budget for the configurator (phase-5 T14 / Q14).
//
// Why this exists at all: §14 asks for the configurator to be interactive within 3 s on a mid-range
// Android over 4G. That is a device claim, and this environment has no device — so the budget in
// `bundle-budget.json` stands in for the part of it that is actually about bytes, and fails the
// build when a change would break it. See that file's `_why` for what the numbers mean and why a
// breach is a decision rather than a nuisance.
//
// It wraps the build rather than reading a saved log so there is exactly one build, its output
// reaches the terminal unchanged, and nothing can check a stale report.

// `console` and `process` are imported rather than taken as globals: eslint lints this directory
// with the browser-oriented config the app uses, where neither is defined (the same reason
// `gen-stole-assets.mjs` imports them).
import { spawn } from "node:child_process";
import console from "node:console";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const projectRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const budgetPath = resolve(projectRoot, "bundle-budget.json");

// Next colourises only for a TTY and this is a pipe, but a `FORCE_COLOR` in the environment would
// still get through, and an escape sequence in the middle of a number is a silently wrong parse.
// Built from a string rather than a literal so no raw ESC byte sits invisibly in this file (and
// so `no-control-regex` has nothing to complain about).
const ANSI = new RegExp(`${String.fromCharCode(27)}\\[[0-9;]*m`, "g");

const UNITS = { B: 1 / 1024, kB: 1, MB: 1024 };

// A route row: a tree glyph, the render-mode marker, the path, then route JS and first-load JS.
const ROUTE_ROW =
  /^[\s│├└┌─]*[○●ƒλ]\s+(\S+)\s+([\d.]+)\s*(B|kB|MB)\s+([\d.]+)\s*(B|kB|MB)\s*$/;
const SHARED_ROW = /^\+\s*First Load JS shared by all\s+([\d.]+)\s*(B|kB|MB)/;

function parseSizes(output) {
  const routes = new Map();
  let shared = null;
  for (const rawLine of output.split("\n")) {
    const line = rawLine.replace(ANSI, "").trimEnd();
    const route = ROUTE_ROW.exec(line);
    if (route) {
      routes.set(route[1], {
        routeKb: Number(route[2]) * UNITS[route[3]],
        firstLoadKb: Number(route[4]) * UNITS[route[5]],
      });
      continue;
    }
    const sharedMatch = SHARED_ROW.exec(line);
    if (sharedMatch) shared = Number(sharedMatch[1]) * UNITS[sharedMatch[2]];
  }
  return { routes, shared };
}

function fmt(kb) {
  return `${kb.toFixed(1)} kB`;
}

function check(output) {
  const budget = JSON.parse(readFileSync(budgetPath, "utf8"));
  const { routes, shared } = parseSizes(output);
  const failures = [];
  const lines = [];

  for (const [route, limits] of Object.entries(budget.routes ?? {})) {
    const measured = routes.get(route);
    // A missing route is a failure, not a pass. Renaming or removing `/configure` without touching
    // the budget would otherwise quietly retire the check that keeps Fabric out of the first load.
    if (!measured) {
      failures.push(
        `${route}: not found in the build output — has the route moved or been renamed?`,
      );
      continue;
    }
    for (const field of ["routeKb", "firstLoadKb"]) {
      if (limits[field] === undefined) continue;
      const over = measured[field] - limits[field];
      const label = field === "routeKb" ? "route JS" : "first load JS";
      lines.push(
        `  ${route}  ${label}: ${fmt(measured[field])} / ${fmt(limits[field])}` +
          (over > 0 ? `  OVER by ${fmt(over)}` : ""),
      );
      if (over > 0) {
        failures.push(
          `${route} ${label} is ${fmt(measured[field])}, over the ` +
            `${fmt(limits[field])} budget by ${fmt(over)}`,
        );
      }
    }
  }

  if (budget.sharedKb !== undefined) {
    if (shared === null) {
      failures.push("shared first-load JS: not found in the build output");
    } else {
      const over = shared - budget.sharedKb;
      lines.push(
        `  shared by all       first load JS: ${fmt(shared)} / ${fmt(budget.sharedKb)}` +
          (over > 0 ? `  OVER by ${fmt(over)}` : ""),
      );
      if (over > 0) {
        failures.push(
          `shared first-load JS is ${fmt(shared)}, over the ` +
            `${fmt(budget.sharedKb)} budget by ${fmt(over)}`,
        );
      }
    }
  }

  console.log("\nBundle budget (SPEC §14 — bundle-budget.json):");
  for (const line of lines) console.log(line);

  if (failures.length === 0) {
    console.log("  PASS\n");
    return 0;
  }
  console.error("\nBundle budget FAILED:");
  for (const failure of failures) console.error(`  - ${failure}`);
  console.error(
    "\nThe fix is normally to keep the offending module out of the initial chunk (a `dynamic()`\n" +
      "import), not to raise the budget. Raise it in bundle-budget.json only as a deliberate\n" +
      "decision about what a customer downloads before they can design (SPEC §14).\n",
  );
  return 1;
}

// The project's own Next, run through this Node — not `npx`, which may go looking for a package to
// install and would make the check depend on the network.
const nextBin = resolve(projectRoot, "node_modules/next/dist/bin/next");
const build = spawn(process.execPath, [nextBin, "build"], {
  cwd: projectRoot,
  stdio: ["inherit", "pipe", "inherit"],
});

let captured = "";
build.stdout.on("data", (chunk) => {
  captured += chunk.toString();
  process.stdout.write(chunk);
});

build.on("error", (error) => {
  console.error(`bundle-budget: could not run next build — ${error.message}`);
  process.exit(1);
});

build.on("close", (code) => {
  if (code !== 0) process.exit(code ?? 1);
  process.exit(check(captured));
});
