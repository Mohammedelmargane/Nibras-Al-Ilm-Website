import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { AdminNav } from "../../../../../components/admin/AdminNav";
import { ConfiguratorNav } from "../../../../../components/admin/configurator/ConfiguratorNav";
import { RequireAdmin } from "../../../../../components/admin/RequireAdmin";
import { isValidLocale } from "../../../../../i18n/routing";

type LayoutParams = { locale: string };

// Shared chrome for the §11 configurator-inventory screens: the role guard, the admin bar and the
// sub-nav, hoisted out of the pages so each screen is only its own table. The rest of the admin
// surface wraps `RequireAdmin` per page (it predates having more than one screen per section); with
// five screens landing here, repeating the guard five times would be the thing that eventually
// gets forgotten on one of them.
export default async function AdminConfiguratorLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<LayoutParams>;
}) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);
  return (
    <RequireAdmin>
      <AdminNav />
      <ConfiguratorNav />
      {children}
    </RequireAdmin>
  );
}
