import { NotFoundView } from "../../../components/NotFoundView";

// Localized 404 for anything under the storefront — reached when a page calls notFound() (unknown
// or inactive product/category slug). Renders inside `(shop)/layout.tsx`, so it keeps the site
// header; the bare twin at `app/[locale]/not-found.tsx` serves the routes outside the group.
export default function NotFound() {
  return <NotFoundView />;
}
