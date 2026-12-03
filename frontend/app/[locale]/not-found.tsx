import { NotFoundView } from "../../components/NotFoundView";

// Localized 404 for the routes outside the `(shop)` group — today, §7's class link. Same page as
// the storefront's, without the shop chrome the group's layout adds: a classmate who follows a
// dead link is not being invited to browse the shop.
export default function NotFound() {
  return <NotFoundView />;
}
