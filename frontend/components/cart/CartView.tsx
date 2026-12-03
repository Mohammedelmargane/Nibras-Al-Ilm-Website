"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { CartLineItem } from "./CartLineItem";
import { CartSummary } from "./CartSummary";
import { CouponForm } from "./CouponForm";
import { RushToggle } from "./RushToggle";
import {
  applyCoupon,
  removeCartItem,
  removeCoupon,
  setRush,
  updateCartItem,
  type Cart,
} from "../../lib/api/cart";
import { cartQuery, sessionQuery } from "../../lib/api/queries";
import { formatMoney, numeralSystemForLocale } from "../../lib/format/numerals";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { Link } from "../../i18n/navigation";
import type { Locale } from "../../i18n/routing";

// The cart page body. Ensures a storefront session (bootstrapping a guest one), reads the cart, and
// owns the update/remove/coupon mutations. Every price shown is server-computed (Rule 2); all
// strings come from message files (§12); logical Tailwind only (Rule 5).
export function CartView() {
  const locale = useLocale() as Locale;
  const t = useTranslations("Cart");
  const tCommon = useTranslations("Common");
  const errorMessage = useApiErrorMessage("Cart.errors");
  const queryClient = useQueryClient();

  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minorUnits: number) => formatMoney(minorUnits, { locale, numeralSystem });

  const session = useQuery(sessionQuery());
  const csrfToken = session.data?.csrf_token ?? null;

  const cart = useQuery({ ...cartQuery(locale), enabled: session.isSuccess });

  // Each mutation returns the fresh cart; seed the cache so the UI updates without a refetch, then
  // invalidate so any other cart consumer (e.g. a header badge later) re-reads.
  const onCartMutated = (fresh: Cart) => {
    queryClient.setQueryData(cartQuery(locale).queryKey, fresh);
    void queryClient.invalidateQueries({ queryKey: ["cart"] });
  };

  const updateMutation = useMutation({
    mutationFn: ({ itemId, quantity }: { itemId: string; quantity: number }) =>
      updateCartItem(itemId, quantity, csrfToken ?? "", locale),
    onSuccess: onCartMutated,
  });

  const removeMutation = useMutation({
    mutationFn: (itemId: string) => removeCartItem(itemId, csrfToken ?? "", locale),
    onSuccess: onCartMutated,
  });

  const applyCouponMutation = useMutation({
    mutationFn: (code: string) => applyCoupon(code, csrfToken ?? "", locale),
    onSuccess: onCartMutated,
  });

  const removeCouponMutation = useMutation({
    mutationFn: () => removeCoupon(csrfToken ?? "", locale),
    onSuccess: onCartMutated,
  });

  // §4's rush request. Like the coupon it is an order-level modifier stored on the cart, and the
  // response is the whole re-priced cart — so the fee appears on the lines in the same round trip
  // that ticked the box, with no amount ever sent from here (Rule 2).
  const rushMutation = useMutation({
    mutationFn: (rush: boolean) => setRush(rush, csrfToken ?? "", locale),
    onSuccess: onCartMutated,
  });

  const mutating =
    updateMutation.isPending ||
    removeMutation.isPending ||
    applyCouponMutation.isPending ||
    removeCouponMutation.isPending ||
    rushMutation.isPending;
  const disabled = csrfToken === null || mutating;

  const mutationError =
    updateMutation.error ??
    removeMutation.error ??
    applyCouponMutation.error ??
    removeCouponMutation.error ??
    rushMutation.error ??
    null;

  if (session.isError || cart.isError) {
    return (
      <p className="text-red-600" role="alert">
        {errorMessage(session.error ?? cart.error)}
      </p>
    );
  }

  if (!cart.data) {
    return <p>{tCommon("loading")}</p>;
  }

  const { data } = cart;

  return (
    <section className="space-y-8">
      <h1 className="text-2xl font-bold">{t("title")}</h1>

      {mutationError && (
        <p className="text-red-600" role="alert">
          {errorMessage(mutationError)}
        </p>
      )}

      {data.items.length === 0 ? (
        <div className="space-y-4">
          <p>{t("empty")}</p>
          <Link href="/" className="inline-block rounded border px-4 py-2">
            {t("continueShopping")}
          </Link>
        </div>
      ) : (
        <>
          <ul>
            {data.items.map((item) => (
              <CartLineItem
                key={item.id}
                item={item}
                money={money}
                disabled={disabled}
                onUpdate={(itemId, quantity) => updateMutation.mutate({ itemId, quantity })}
                onRemove={(itemId) => removeMutation.mutate(itemId)}
              />
            ))}
          </ul>

          <CouponForm
            appliedCode={data.coupon_code}
            disabled={disabled}
            onApply={(code) => applyCouponMutation.mutate(code)}
            onRemove={() => removeCouponMutation.mutate()}
          />

          <RushToggle
            isRush={data.is_rush}
            disabled={disabled}
            onChange={(rush) => rushMutation.mutate(rush)}
          />

          <CartSummary cart={data} money={money} />

          <Link
            href="/checkout"
            className="inline-block rounded bg-black px-6 py-3 text-white"
          >
            {t("checkout")}
          </Link>
        </>
      )}
    </section>
  );
}
