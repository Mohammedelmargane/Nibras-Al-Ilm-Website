"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useRef, useState } from "react";

import { deleteImage, uploadImage, type AdminImage } from "../../lib/api/admin";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../lib/hooks/useAuth";

// Product image gallery management (SPEC §11, §13.3/§13.6). Uploads go through the multipart
// endpoint that magic-byte validates and stores the bytes, persisting only the URL — the client
// never handles base64. Unsupported type / too-large surface as localized codes.
export function ProductImageManager({
  productId,
  images,
}: {
  productId: number;
  images: AdminImage[];
}) {
  const t = useTranslations("Admin");
  const errorMessage = useApiErrorMessage();
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);

  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: ["admin-product", productId] });

  const uploadMutation = useMutation({
    mutationFn: () => uploadImage(productId, file as File, csrfToken ?? ""),
    onSuccess: async () => {
      setFile(null);
      if (inputRef.current) {
        inputRef.current.value = "";
      }
      await invalidate();
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (imageId: number) => deleteImage(productId, imageId, csrfToken ?? ""),
    onSuccess: () => invalidate(),
  });

  return (
    <section>
      <h2 className="mb-2 text-lg font-semibold">{t("imagesTitle")}</h2>

      {images.length > 0 && (
        <ul className="mb-4 grid grid-cols-2 gap-4 sm:grid-cols-3">
          {images.map((image) => (
            <li key={image.id} className="space-y-1">
              <img src={image.url} alt="" className="h-32 w-full object-cover" />
              <button
                type="button"
                onClick={() => deleteMutation.mutate(image.id)}
                disabled={deleteMutation.isPending}
                className="rounded border px-2 py-1 text-sm"
              >
                {t("deleteImage")}
              </button>
            </li>
          ))}
        </ul>
      )}

      <div className="flex items-center gap-3">
        <input
          ref={inputRef}
          type="file"
          accept="image/*"
          onChange={(event) => setFile(event.target.files?.[0] ?? null)}
        />
        <button
          type="button"
          onClick={() => uploadMutation.mutate()}
          disabled={!file || uploadMutation.isPending}
          className="rounded bg-black px-3 py-1 text-white"
        >
          {t("uploadImage")}
        </button>
      </div>

      {(uploadMutation.isError || deleteMutation.isError) && (
        <p className="mt-2 text-sm text-red-600" role="alert">
          {errorMessage(uploadMutation.error ?? deleteMutation.error)}
        </p>
      )}
    </section>
  );
}
