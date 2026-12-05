import { useCallback, useRef } from "react";
import { useUpload } from "./hooks";
import { t } from "./i18n";
import { homeRoute } from "./pages/Home";
import { navigate } from "./router";
import { toast } from "./toast";

const EDITABLE_TAGS = new Set(["INPUT", "TEXTAREA", "SELECT"]);
const GENERIC_CLIPBOARD_NAME = /^(image|blob|clipboard)(\.[a-z0-9]+)?$/i;
const IMAGE_EXT_RE = /\.(png|jpe?g|gif|webp|svg|bmp|tiff?|heic|heif)$/i;

const MIME_TO_EXT: Record<string, string> = {
  "image/png": ".png",
  "image/jpeg": ".jpg",
  "image/webp": ".webp",
  "image/gif": ".gif",
  "image/bmp": ".bmp",
  "image/tiff": ".tiff",
  "image/svg+xml": ".svg",
};

/** Hedef kullanıcı yazısı kabul eden bir alan mı (`input`, `textarea`, `select`, `contenteditable`). */
export function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;
  if (EDITABLE_TAGS.has(target.tagName.toUpperCase())) return true;
  if ((target as HTMLElement).isContentEditable) return true;
  const ce = target.getAttribute("contenteditable");
  if (ce !== null && ce.toLowerCase() !== "false") return true;
  return !!target.closest('[contenteditable=""], [contenteditable="true"], [contenteditable="plaintext-only"]');
}

/** Dosyanın resim olup olmadığını MIME türü veya uzantısından anlar. */
export function isImageFile(file: File): boolean {
  return file.type.startsWith("image/") || IMAGE_EXT_RE.test(file.name);
}

/** Yerel tarih-saati `YYYYMMDD-HHMMSS-mmm` biçimine çevirir. Milisaniye de var: aynı saniyede
 * yapıştırılan iki ekran görüntüsü aynı adı alıp birbirinin yerine geçiyordu. */
export function formatPasteStamp(date = new Date()): string {
  const pad = (n: number, width = 2) => String(n).padStart(width, "0");
  return (
    `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}` +
    `-${pad(date.getHours())}${pad(date.getMinutes())}${pad(date.getSeconds())}` +
    `-${pad(date.getMilliseconds(), 3)}`
  );
}

/** `![[ad]]` gömmesinde sözdizimini bozan karakterler (Obsidian bağlantısı): `[` `]` `|` `#` `^`,
 * satır sonu ve denetim karakterleri `-` olur. Boş kalırsa `resim`. */
export function wikiSafeName(name: string): string {
  // eslint-disable-next-line no-control-regex
  const cleaned = name.replace(/[[\]|#^\u0000-\u001f\u007f]+/g, "-").trim();
  return cleaned && !/^[-.]+$/.test(cleaned) ? cleaned : "resim";
}

/** Panoda metin de var mı? Excel / OneNote metnin yanına bir PNG de koyar; o zaman yapıştırma
 * metindir, resim yüklemesi değil. */
export function clipboardHasText(data: DataTransfer | null | undefined): boolean {
  if (!data || typeof data.getData !== "function") return false;
  try {
    return data.getData("text/plain").trim() !== "";
  } catch {
    return false;
  }
}

/** Panodan gelen isimsiz ekran görüntüsünü (`image.png` / boş ad) zaman damgalı adla yeniden adlandırır. */
export function normalizePastedFile(file: File, now = new Date(), index = 0): File {
  const trimmed = file.name.trim();
  const isGeneric = !trimmed || GENERIC_CLIPBOARD_NAME.test(trimmed);
  if (!isGeneric) return file;

  const dot = trimmed.lastIndexOf(".");
  const extFromName = dot > 0 ? trimmed.slice(dot).toLowerCase() : "";
  const ext = extFromName || MIME_TO_EXT[file.type.toLowerCase()] || ".png";
  const suffix = index > 0 ? `-${index + 1}` : "";
  const nextName = `ekran-goruntusu-${formatPasteStamp(now)}${suffix}${ext}`;

  return new File([file], nextName, { type: file.type, lastModified: file.lastModified });
}

/** `ClipboardEvent.clipboardData` içindeki dosyaları çıkarır ve adsız ekran görüntülerini adlandırır.
 * Panoda metin de varsa boş döner: yapıştırma metin olarak işlenir. */
export function filesFromClipboard(data: DataTransfer | null | undefined, now = new Date()): File[] {
  if (!data || clipboardHasText(data)) return [];
  const raw: File[] = [];
  if (data.items && data.items.length > 0) {
    for (const item of Array.from(data.items)) {
      if (item.kind === "file") {
        const f = item.getAsFile();
        if (f) raw.push(f);
      }
    }
  }
  if (!raw.length && data.files && data.files.length > 0) {
    raw.push(...Array.from(data.files));
  }
  return raw.map((f, i) => normalizePastedFile(f, now, i));
}

/** Sürükle-bırak veya panodan gelen dosyaları yükleyip `homeRoute` ile uygun araca yönlendirir. */
export function useIncomingFiles() {
  const { upload, uploading, progress } = useUpload({ toastErrors: true });
  const busyRef = useRef(false);

  const receive = useCallback(
    async (files: File[]): Promise<boolean> => {
      if (!files.length) return false;
      if (busyRef.current) {
        toast.info(t("Önceki dosyalar hâlâ yükleniyor; bitince yeniden dene."));
        return false;
      }
      busyRef.current = true;
      try {
        const metas = await upload(files);
        if (!metas.length) return false;
        const next = homeRoute(metas);
        if (next.type === "go") navigate(next.path, next.query);
        else if (next.type === "choose") navigate("donustur", { dosya: next.ids });
        else toast.error(next.message);
        return true;
      } finally {
        busyRef.current = false;
      }
    },
    [upload],
  );

  return { receive, uploading, progress };
}
