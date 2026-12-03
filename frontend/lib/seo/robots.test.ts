import { describe, expect, it } from "vitest";

import { buildRobots } from "./robots";
import { DISALLOWED_LOCALE_PREFIXES } from "./routes";
import { routing } from "../../i18n/routing";

const BASE = "https://nibras.ly";

describe("buildRobots", () => {
  it("points at the sitemap on the same origin", () => {
    expect(buildRobots(BASE).sitemap).toBe("https://nibras.ly/sitemap.xml");
  });

  // The point of the whole module. Routes are locale-prefixed, so a bare `Disallow: /admin/`
  // matches nothing that exists; this asserts the expansion happens for *every* locale, which is
  // what keeps a third locale from shipping with a crawlable admin panel.
  it("disallows every protected prefix under every locale", () => {
    const rules = buildRobots(BASE).rules;
    const disallow = Array.isArray(rules) ? rules[0].disallow : rules.disallow;
    const entries = Array.isArray(disallow) ? disallow : [disallow];

    for (const locale of routing.locales) {
      for (const prefix of DISALLOWED_LOCALE_PREFIXES) {
        expect(entries).toContain(`/${locale}${prefix}/`);
      }
    }
    expect(entries).toContain("/api/");
  });

  it("allows the rest of the site", () => {
    const rules = buildRobots(BASE).rules;
    const rule = Array.isArray(rules) ? rules[0] : rules;
    expect(rule.userAgent).toBe("*");
    expect(rule.allow).toBe("/");
  });
});
