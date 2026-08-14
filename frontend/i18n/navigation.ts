import { createNavigation } from "next-intl/navigation";

import { routing } from "./routing";

// Locale-aware navigation helpers. Use these (not next/link or next/navigation directly)
// so links and redirects keep the active locale prefix — e.g. the language switch (T9)
// preserves the current route while swapping the locale.
export const { Link, redirect, usePathname, useRouter, getPathname } = createNavigation(routing);
