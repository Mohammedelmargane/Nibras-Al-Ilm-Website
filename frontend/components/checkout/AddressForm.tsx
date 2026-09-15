"use client";

import { useTranslations } from "next-intl";

// The contact + delivery-address fields frozen onto the order (§3). Controlled by CheckoutView so
// the same values drive the shipping-options lookup (city/region) and the final place-order call.
// Two forms over one value: the contact details are always asked, the delivery address only when the
// customer chose delivery — an in-store pickup freezes no address, so it is never asked for.
// All labels come from message files (§12); logical Tailwind only (Rule 5).

export type CheckoutForm = {
  customer_name: string;
  customer_email: string;
  customer_phone: string;
  recipient_name: string;
  recipient_phone: string;
  line1: string;
  line2: string;
  city: string;
  region: string;
  notes: string;
};

export const emptyCheckoutForm: CheckoutForm = {
  customer_name: "",
  customer_email: "",
  customer_phone: "",
  recipient_name: "",
  recipient_phone: "",
  line1: "",
  line2: "",
  city: "",
  region: "",
  notes: "",
};

type FormProps = {
  value: CheckoutForm;
  onChange: (value: CheckoutForm) => void;
  disabled: boolean;
};

function Field({
  label,
  value,
  onChange,
  type = "text",
  required = false,
  disabled = false,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: string;
  required?: boolean;
  disabled?: boolean;
}) {
  return (
    <label className="block">
      <span className="mb-1 block text-sm">
        {label}
        {required ? " *" : ""}
      </span>
      <input
        type={type}
        value={value}
        required={required}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
        className="w-full rounded border px-3 py-2 disabled:opacity-40"
      />
    </label>
  );
}

export function ContactForm({ value, onChange, disabled }: FormProps) {
  const t = useTranslations("Checkout");
  const set = (patch: Partial<CheckoutForm>) => onChange({ ...value, ...patch });

  return (
    <fieldset className="space-y-4">
      <legend className="text-lg font-semibold">{t("sections.contact")}</legend>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          label={t("fields.customerName")}
          value={value.customer_name}
          onChange={(v) => set({ customer_name: v })}
          required
          disabled={disabled}
        />
        <Field
          label={t("fields.customerPhone")}
          value={value.customer_phone}
          onChange={(v) => set({ customer_phone: v })}
          type="tel"
          required
          disabled={disabled}
        />
        <Field
          label={t("fields.customerEmail")}
          value={value.customer_email}
          onChange={(v) => set({ customer_email: v })}
          type="email"
          disabled={disabled}
        />
      </div>
    </fieldset>
  );
}

export function DeliveryAddressForm({ value, onChange, disabled }: FormProps) {
  const t = useTranslations("Checkout");
  const set = (patch: Partial<CheckoutForm>) => onChange({ ...value, ...patch });

  return (
    <fieldset className="space-y-4">
      <legend className="text-lg font-semibold">{t("sections.shippingAddress")}</legend>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          label={t("fields.recipientName")}
          value={value.recipient_name}
          onChange={(v) => set({ recipient_name: v })}
          required
          disabled={disabled}
        />
        <Field
          label={t("fields.recipientPhone")}
          value={value.recipient_phone}
          onChange={(v) => set({ recipient_phone: v })}
          type="tel"
          required
          disabled={disabled}
        />
        <Field
          label={t("fields.line1")}
          value={value.line1}
          onChange={(v) => set({ line1: v })}
          required
          disabled={disabled}
        />
        <Field
          label={t("fields.line2")}
          value={value.line2}
          onChange={(v) => set({ line2: v })}
          disabled={disabled}
        />
        <Field
          label={t("fields.city")}
          value={value.city}
          onChange={(v) => set({ city: v })}
          required
          disabled={disabled}
        />
        <Field
          label={t("fields.region")}
          value={value.region}
          onChange={(v) => set({ region: v })}
          required
          disabled={disabled}
        />
      </div>
      <label className="block">
        <span className="mb-1 block text-sm">{t("fields.notes")}</span>
        <textarea
          value={value.notes}
          disabled={disabled}
          onChange={(event) => set({ notes: event.target.value })}
          className="w-full rounded border px-3 py-2 disabled:opacity-40"
          rows={2}
        />
      </label>
    </fieldset>
  );
}
