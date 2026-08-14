"use client";

import { useTranslations } from "next-intl";
import { useEffect } from "react";
import type { ReactNode } from "react";

import { useRouter } from "../../i18n/navigation";
import { useAuth } from "../../lib/hooks/useAuth";

// Client-side role guard for the admin surface (SPEC §11 RBAC). While the session resolves it
// shows a loading state; a non-admin (guest, wrong role, or no session) is redirected to the
// admin login and nothing is rendered. The server API is the real authority — every admin route
// is role-guarded (T6) — so this is UX, not a security boundary.
export function RequireAdmin({ children }: { children: ReactNode }) {
  const { isAdmin, isPending } = useAuth();
  const router = useRouter();
  const t = useTranslations("Admin");

  useEffect(() => {
    if (!isPending && !isAdmin) {
      router.replace("/admin/login");
    }
  }, [isPending, isAdmin, router]);

  if (isPending) {
    return <p className="p-6">{t("loading")}</p>;
  }
  if (!isAdmin) {
    return null;
  }
  return <>{children}</>;
}
