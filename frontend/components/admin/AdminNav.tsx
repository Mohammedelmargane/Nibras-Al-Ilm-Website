"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { logout } from "../../lib/api/auth";
import { useAuth } from "../../lib/hooks/useAuth";
import { Link, useRouter } from "../../i18n/navigation";

// Admin chrome shown above every guarded page: a link back to the product list and a logout
// button. Logout is CSRF-protected, so it replays the session token from useAuth; on success the
// ["me"] query is invalidated and the user is sent to the login page. Logical properties only
// (Hard Rule 5) so the bar mirrors under `dir`.
export function AdminNav() {
  const t = useTranslations("Admin");
  const { csrfToken, me } = useAuth();
  const queryClient = useQueryClient();
  const router = useRouter();

  const logoutMutation = useMutation({
    mutationFn: () => logout(csrfToken ?? ""),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      router.replace("/admin/login");
    },
  });

  return (
    // Wrapping, not scrolling: §14 is mobile-first, and at 393 px a fourth section does not fit
    // beside the account and the sign-out button. A bar that overflows sideways takes the rest of
    // the page with it, which is how a control the staff member needs ends up off-screen.
    <nav className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b px-6 py-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Link href="/admin" className="font-bold">
          {t("title")}
        </Link>
        <Link href="/admin" className="text-sm underline">
          {t("productsNav")}
        </Link>
        <Link href="/admin/orders" className="text-sm underline">
          {t("ordersNav")}
        </Link>
        <Link href="/admin/configurator/vinyl" className="text-sm underline">
          {t("configuratorNav")}
        </Link>
        <Link href="/admin/inventory" className="text-sm underline">
          {t("inventoryNav")}
        </Link>
        <Link href="/admin/reports" className="text-sm underline">
          {t("reportsNav")}
        </Link>
        <Link href="/admin/settings" className="text-sm underline">
          {t("settingsNav")}
        </Link>
        <Link href="/admin/shipping" className="text-sm underline">
          {t("shippingNav")}
        </Link>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        {me?.email && <span className="text-sm">{me.email}</span>}
        <button
          type="button"
          onClick={() => logoutMutation.mutate()}
          disabled={logoutMutation.isPending}
          className="rounded border px-3 py-1"
        >
          {t("logout")}
        </button>
      </div>
    </nav>
  );
}
