"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { login } from "../../lib/api/auth";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../lib/hooks/useAuth";
import { useRouter } from "../../i18n/navigation";

// Admin login (SPEC §11, §13.7). On success the session cookie is set server-side; we invalidate
// the ["me"] query so the new session (and its CSRF token) become the single source, then send
// the admin to the product list. An already-authenticated admin skips the form.
export function LoginForm() {
  const t = useTranslations("Admin");
  const errorMessage = useApiErrorMessage();
  const { isAdmin } = useAuth();
  const queryClient = useQueryClient();
  const router = useRouter();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  useEffect(() => {
    if (isAdmin) {
      router.replace("/admin");
    }
  }, [isAdmin, router]);

  const loginMutation = useMutation({
    mutationFn: () => login(email, password),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      router.replace("/admin");
    },
  });

  return (
    <main className="mx-auto max-w-sm p-6">
      <h1 className="mb-6 text-2xl font-bold">{t("loginTitle")}</h1>
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          loginMutation.mutate();
        }}
      >
        <label className="block">
          <span className="mb-1 block text-sm">{t("email")}</span>
          <input
            type="email"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>
        <label className="block">
          <span className="mb-1 block text-sm">{t("password")}</span>
          <input
            type="password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>
        {loginMutation.isError && (
          <p className="text-sm text-red-600" role="alert">
            {errorMessage(loginMutation.error)}
          </p>
        )}
        <button
          type="submit"
          disabled={loginMutation.isPending}
          className="w-full rounded bg-black py-2 text-white"
        >
          {t("signIn")}
        </button>
      </form>
    </main>
  );
}
