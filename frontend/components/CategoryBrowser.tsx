"use client";

import { useSuspenseQuery } from "@tanstack/react-query";
import { useLocale } from "next-intl";

import { Link } from "../i18n/navigation";
import { categoriesQuery } from "../lib/api/queries";
import type { CategoryNode } from "../lib/api/catalogue";
import type { Locale } from "../i18n/routing";

function CategoryItem({ node }: { node: CategoryNode }) {
  return (
    <li className="py-1">
      <Link href={`/category/${node.slug}`} className="underline">
        {node.name}
      </Link>
      {node.children.length > 0 && (
        <ul className="ms-4 border-s ps-3">
          {node.children.map((child) => (
            <CategoryItem key={child.id} node={child} />
          ))}
        </ul>
      )}
    </li>
  );
}

// The category tree (SPEC §3). Data is prefetched server-side and hydrated, so this resolves
// without a loading flash on first paint (CONVENTIONS §4).
export function CategoryBrowser() {
  const locale = useLocale() as Locale;
  const { data } = useSuspenseQuery(categoriesQuery(locale));

  return (
    <ul>
      {data.map((node) => (
        <CategoryItem key={node.id} node={node} />
      ))}
    </ul>
  );
}
