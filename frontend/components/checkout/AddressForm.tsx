"use client";

import { useId } from "react";
import { useTranslations } from "next-intl";

import type { DeliveryCities } from "../../lib/api/shipping";
import { isValidPhone, phoneDigits } from "../../lib/checkout/phone";

// The contact + delivery-address fields frozen onto the order (§3). Controlled by CheckoutView so
// the same values drive the shipping-options lookup (the city) and the final place-order call.
// Two forms over one value: the contact details are always asked, the delivery address only when the
// customer chose delivery — an in-store pickup freezes no address, so it is never asked for.
//
// **Phone fields take digits only** (`lib/checkout/phone`): anything else is dropped as it is typed,
// Arabic-Indic digits are converted rather than lost, and a number too short to dial says so under
// the field. **The city is chosen from the shop's delivery list** (T42), each with its fee; "any
// other city" asks the customer to type the name and is charged the default fee.
// All labels come from message files (§12); logical Tailwind only (Rule 5).

export type CheckoutForm = {
  customer_name: string;
  customer_email: string;
  customer_phone: string;
  customer_phone_alt: string;
  recipient_name: string;
  recipient_phone: string;
  line1: string;
  line2: string;
  city: string;
  notes: string;
};

export const emptyCheckoutForm: CheckoutForm = {
  customer_name: "",
  customer_email: "",
  customer_phone: "",
  customer_phone_alt: "",
  recipient_name: "",
  recipient_phone: "",
  line1: "",
  line2: "",
  city: "",
  notes: "",
};

/** The city-list choice meaning "a city not in the list" — a UI value, never sent to the server. */
export const OTHER_CITY = "__other__";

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
  inputMode,
  required = false,
  disabled = false,
  error,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: string;
  inputMode?: "numeric";
  required?: boolean;
  disabled?: boolean;
  error?: string;
}) {
  const errorId = useId();
  return (
    <label className="block">
      <span className="mb-1 block text-sm">
        {label}
        {required ? " *" : ""}
      </span>
      <input
        type={type}
        inputMode={inputMode}
        value={value}
        required={required}
        disabled={disabled}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : undefined}
        onChange={(event) => onChange(event.target.value)}
        className="w-full rounded border px-3 py-2 disabled:opacity-40"
      />
      {error && (
        <span id={errorId} className="mt-1 block text-sm text-red-600">
          {error}
        </span>
      )}
    </label>
  );
}

function PhoneField({
  label,
  value,
  onChange,
  required = false,
  disabled,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
  disabled: boolean;
}) {
  const t = useTranslations("Checkout");
  // Said only once something is typed: an empty required field is the browser's to point out.
  const invalid = value !== "" && !isValidPhone(value);
  return (
    <Field
      label={label}
      value={value}
      onChange={(typed) => onChange(phoneDigits(typed))}
      type="tel"
      inputMode="numeric"
      required={required}
      disabled={disabled}
      error={invalid ? t("fields.phoneHint") : undefined}
    />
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
        <PhoneField
          label={t("fields.customerPhone")}
          value={value.customer_phone}
          onChange={(v) => set({ customer_phone: v })}
          required
          disabled={disabled}
        />
        <PhoneField
          label={t("fields.customerPhoneAlt")}
          value={value.customer_phone_alt}
          onChange={(v) => set({ customer_phone_alt: v })}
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

export function DeliveryAddressForm({
  value,
  onChange,
  disabled,
  cities,
  cityChoice,
  onCityChoice,
  money,
}: FormProps & {
  cities: DeliveryCities | undefined;
  cityChoice: string | null;
  onCityChoice: (choice: string) => void;
  money: (minor: number) => string;
}) {
  const t = useTranslations("Checkout");
  const tCommon = useTranslations("Common");
  const set = (patch: Partial<CheckoutForm>) => onChange({ ...value, ...patch });
  const fee = (minor: number) => (minor === 0 ? t("shipping.free") : money(minor));

  return (
    <fieldset className="space-y-4">
      <legend className="text-lg font-semibold">{t("sections.shippingAddress")}</legend>
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="block">
          <span className="mb-1 block text-sm">{t("fields.city")} *</span>
          <select
            value={cityChoice ?? ""}
            required
            disabled={disabled || cities === undefined}
            onChange={(event) => onCityChoice(event.target.value)}
            className="w-full rounded border px-3 py-2 disabled:opacity-40"
          >
            <option value="" disabled>
              {cities === undefined ? tCommon("loading") : t("fields.chooseCity")}
            </option>
            {cities?.cities.map((city) => (
              <option key={city.name} value={city.name}>
                {t("fields.cityOption", { city: city.name, fee: fee(city.fee) })}
              </option>
            ))}
            {cities?.other && (
              <option value={OTHER_CITY}>{t("fields.otherCity", { fee: fee(cities.other.fee) })}</option>
            )}
          </select>
        </label>
        {cityChoice === OTHER_CITY && (
          <Field
            label={t("fields.otherCityName")}
            value={value.city}
            onChange={(v) => set({ city: v })}
            required
            disabled={disabled}
          />
        )}
        <Field
          label={t("fields.recipientName")}
          value={value.recipient_name}
          onChange={(v) => set({ recipient_name: v })}
          required
          disabled={disabled}
        />
        <PhoneField
          label={t("fields.recipientPhone")}
          value={value.recipient_phone}
          onChange={(v) => set({ recipient_phone: v })}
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
