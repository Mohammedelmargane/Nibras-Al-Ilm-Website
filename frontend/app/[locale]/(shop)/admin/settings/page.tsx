import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { AdminNav } from "../../../../../components/admin/AdminNav";
import { RequireAdmin } from "../../../../../components/admin/RequireAdmin";
import { SettingsScreen } from "../../../../../components/admin/settings/SettingsScreen";
import { isValidLocale } from "../../../../../i18n/routing";

type PageParams = { locale: string };

// The shop's own configuration (§11 extension, T29) — the surface that lets the shop supply the
// numbers only it can know, instead of a developer writing SQL for each one.
//
// `admin` only, and the API is the authority: `GET /admin/settings` refuses `production_staff`,
// because these rows carry every pricing rate and the shop's bank account and §11 scopes that role
// to "order queue and files only". `RequireAdmin` is the UX half of the same rule — the same
// posture as the reports screen.
export default async function AdminSettingsPage({ params }: { params: Promise<PageParams> }) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);
  return (
    <RequireAdmin>
      <AdminNav />
      <SettingsScreen />
    </RequireAdmin>
  );
}
