"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import {
  createProduct,
  productTypeSchema,
  updateProduct,
  type AdminProduct,
  type ProductCreateInput,
} from "../../lib/api/admin";
import { adminProductQuery, categoriesQuery } from "../../lib/api/queries";
import { majorToMinorUnits, minorUnitsToMajor } from "../../lib/format/numerals";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../lib/hooks/useAuth";
import { PriceTierEditor } from "./PriceTierEditor";
import { ProductImageManager } from "./ProductImageManager";
import { VariantEditor } from "./VariantEditor";
import { useRouter } from "../../i18n/navigation";
import type { CategoryNode } from "../../lib/api/catalogue";
import type { Locale } from "../../i18n/routing";

// Flatten the public category tree into a selectable, indented list (id + locale-resolved name).
// Reuses the storefront read endpoint — no separate admin category API this task.
function flattenCategories(
  nodes: CategoryNode[],
  depth = 0,
): { id: number; label: string }[] {
  return nodes.flatMap((node) => [
    { id: node.id, label: `${"— ".repeat(depth)}${node.name}` },
    ...flattenCategories(node.children, depth + 1),
  ]);
}

// String-backed form state so inputs stay controlled; converted to the API contract on submit.
type FormState = {
  category_id: string;
  slug: string;
  name_ar: string;
  name_en: string;
  description_ar: string;
  description_en: string;
  type: string;
  base_price: string; // major units (LYD) in the field; dirham on the wire
  is_active: boolean;
  meta_title_ar: string;
  meta_title_en: string;
  meta_description_ar: string;
  meta_description_en: string;
};

function initialState(product?: AdminProduct): FormState {
  return {
    category_id: product ? String(product.category_id) : "",
    slug: product?.slug ?? "",
    name_ar: product?.name_ar ?? "",
    name_en: product?.name_en ?? "",
    description_ar: product?.description_ar ?? "",
    description_en: product?.description_en ?? "",
    type: product?.type ?? "standard",
    base_price: product ? String(minorUnitsToMajor(product.base_price)) : "",
    is_active: product?.is_active ?? true,
    meta_title_ar: product?.meta_title_ar ?? "",
    meta_title_en: product?.meta_title_en ?? "",
    meta_description_ar: product?.meta_description_ar ?? "",
    meta_description_en: product?.meta_description_en ?? "",
  };
}

const orEmpty = (value: string): string | null => (value.trim() === "" ? null : value);

function toPayload(state: FormState): ProductCreateInput {
  return {
    category_id: Number(state.category_id),
    slug: state.slug.trim(),
    name_ar: state.name_ar.trim(),
    name_en: state.name_en.trim(),
    description_ar: orEmpty(state.description_ar),
    description_en: orEmpty(state.description_en),
    type: productTypeSchema.parse(state.type),
    // Major → minor is view-layer parsing, not pricing math (Rule 2).
    base_price: majorToMinorUnits(state.base_price),
    is_active: state.is_active,
    meta_title_ar: orEmpty(state.meta_title_ar),
    meta_title_en: orEmpty(state.meta_title_en),
    meta_description_ar: orEmpty(state.meta_description_ar),
    meta_description_en: orEmpty(state.meta_description_en),
  };
}

// The editable product fields (bilingual pairs + category/type/price/status). Mounted only once
// any existing product has loaded, so its state initializes directly from the row.
function ProductFields({ product }: { product?: AdminProduct }) {
  const t = useTranslations("Admin");
  const errorMessage = useApiErrorMessage();
  const locale = useLocale() as Locale;
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();
  const router = useRouter();

  const [state, setState] = useState<FormState>(() => initialState(product));
  const categories = useQuery(categoriesQuery(locale));

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setState((prev) => ({ ...prev, [key]: value }));

  const mutation = useMutation({
    mutationFn: () => {
      const payload = toPayload(state);
      const csrf = csrfToken ?? "";
      return product
        ? updateProduct(product.id, payload, csrf)
        : createProduct(payload, csrf);
    },
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries({ queryKey: ["admin-products"] });
      await queryClient.invalidateQueries({ queryKey: ["admin-product", saved.id] });
      if (!product) {
        // Redirect to the edit route so variants, tiers and images — each of which needs an id —
        // can be managed.
        router.replace(`/admin/products/${saved.id}`);
      }
    },
  });

  const field = (
    key: keyof FormState,
    label: string,
    dir?: "rtl" | "ltr",
  ) => (
    <label className="block">
      <span className="mb-1 block text-sm">{label}</span>
      <input
        type="text"
        dir={dir}
        value={state[key] as string}
        onChange={(event) => set(key, event.target.value)}
        className="w-full rounded border px-3 py-2"
      />
    </label>
  );

  return (
    <form
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        mutation.mutate();
      }}
    >
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {field("name_ar", t("nameAr"), "rtl")}
        {field("name_en", t("nameEn"), "ltr")}
        {field("description_ar", t("descriptionAr"), "rtl")}
        {field("description_en", t("descriptionEn"), "ltr")}
        {field("meta_title_ar", t("metaTitleAr"), "rtl")}
        {field("meta_title_en", t("metaTitleEn"), "ltr")}
        {field("meta_description_ar", t("metaDescriptionAr"), "rtl")}
        {field("meta_description_en", t("metaDescriptionEn"), "ltr")}
        {field("slug", t("slug"), "ltr")}

        <label className="block">
          <span className="mb-1 block text-sm">{t("category")}</span>
          <select
            required
            value={state.category_id}
            onChange={(event) => set("category_id", event.target.value)}
            className="w-full rounded border px-3 py-2"
          >
            <option value="" disabled>
              {t("selectCategory")}
            </option>
            {(categories.data ? flattenCategories(categories.data) : []).map((option) => (
              <option key={option.id} value={String(option.id)}>
                {option.label}
              </option>
            ))}
          </select>
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("typeLabel")}</span>
          <select
            value={state.type}
            onChange={(event) => set("type", event.target.value)}
            className="w-full rounded border px-3 py-2"
          >
            {productTypeSchema.options.map((option) => (
              <option key={option} value={option}>
                {t(`type.${option}`)}
              </option>
            ))}
          </select>
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("basePrice")}</span>
          <input
            type="number"
            min={0}
            step="0.001"
            required
            value={state.base_price}
            onChange={(event) => set("base_price", event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>
      </div>

      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={state.is_active}
          onChange={(event) => set("is_active", event.target.checked)}
        />
        <span>{t("isActive")}</span>
      </label>

      {mutation.isError && (
        <p className="text-sm text-red-600" role="alert">
          {errorMessage(mutation.error)}
        </p>
      )}

      <button
        type="submit"
        disabled={mutation.isPending}
        className="rounded bg-black px-4 py-2 text-white"
      >
        {product ? t("saveChanges") : t("createProduct")}
      </button>
    </form>
  );
}

// Create (no id) or edit (id) a product. In edit mode the row is fetched first so the fields,
// the variants panel, the price-tier ladder and the image manager all initialize from live data.
// The three child panels each need a product id, which is why none of them is offered until the
// row exists — creating redirects to the edit route for exactly that reason.
export function ProductForm({ id }: { id?: number }) {
  const t = useTranslations("Admin");
  const query = useQuery({ ...adminProductQuery(id ?? 0), enabled: id !== undefined });

  if (id === undefined) {
    return (
      <main className="p-6">
        <h1 className="mb-6 text-2xl font-bold">{t("createTitle")}</h1>
        <ProductFields />
      </main>
    );
  }

  if (query.isPending) {
    return <p className="p-6">{t("loading")}</p>;
  }
  if (query.isError || !query.data) {
    return <p className="p-6 text-red-600">{t("errors.generic")}</p>;
  }

  return (
    <main className="space-y-10 p-6">
      <section>
        <h1 className="mb-6 text-2xl font-bold">{t("editTitle")}</h1>
        <ProductFields product={query.data} />
      </section>
      <VariantEditor product={query.data} />
      <PriceTierEditor productId={id} tiers={query.data.price_tiers} />
      <ProductImageManager productId={id} images={query.data.images} />
    </main>
  );
}
