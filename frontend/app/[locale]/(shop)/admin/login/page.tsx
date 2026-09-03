import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { LoginForm } from "../../../../../components/admin/LoginForm";
import { isValidLocale } from "../../../../../i18n/routing";

type PageParams = { locale: string };

// Admin login. Standalone (not behind RequireAdmin) — it is where an unauthenticated admin lands.
export default async function AdminLoginPage({ params }: { params: Promise<PageParams> }) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);
  return <LoginForm />;
}
