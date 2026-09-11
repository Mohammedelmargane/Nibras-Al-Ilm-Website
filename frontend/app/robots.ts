import type { MetadataRoute } from "next";

import { buildRobots } from "../lib/seo/robots";
import { siteUrl } from "../lib/seo/urls";

// `/robots.txt` (§14). No catalogue read — the rules are route shapes, not content — so unlike
// `sitemap.ts` this has nothing to fail at.
export default function robots(): MetadataRoute.Robots {
  return buildRobots(siteUrl());
}
