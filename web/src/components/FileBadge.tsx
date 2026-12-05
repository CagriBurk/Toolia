import { useState } from "react";
import { api, type FileMeta } from "../api";
import { lowerExt } from "../tools";

/** Tarayıcının doğrudan gösterebildiği resim uzantıları (HEIC/HEIF ve TIF/TIFF hariç). */
const BROWSER_IMAGE_EXTS = new Set([".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"]);

/** Tarayıcı <img> / <canvas> ile bu resmi doğrudan çözebilir mi? */
export function isBrowserImage(name: string): boolean {
  return BROWSER_IMAGE_EXTS.has(lowerExt(name));
}

/** Dosya türü rozetindeki kısa ad: uzantı, yoksa tür (ASCII büyük harf: ZİP/GİF/TİFF olmaz). */
export function fileType(name: string, kind: FileMeta["kind"]): string {
  const dot = name.lastIndexOf(".");
  const ext = dot > 0 ? name.slice(dot + 1) : kind;
  return ext.slice(0, 4).toUpperCase();
}

/** Dosya türü rozetinin renk sınıfı: göz tek bakışta PDF / Word / Excel / Sunu / Resim / MD ayırır. */
export function fileTypeTone(name: string, kind: FileMeta["kind"]): string {
  const ext = lowerExt(name);
  if (kind === "pdf" || ext === ".pdf") return "ft-pdf";
  if (kind === "image") return "ft-img";
  if (kind === "markdown" || kind === "tex") return "ft-md";
  if ([".xlsx", ".xls", ".xlsm", ".ods", ".csv"].includes(ext)) return "ft-sheet";
  if ([".pptx", ".ppt", ".pptm", ".odp"].includes(ext)) return "ft-slide";
  if (kind === "office" || [".docx", ".doc", ".docm", ".odt", ".rtf", ".wpd"].includes(ext)) return "ft-doc";
  return "ft-other";
}

/** Dosya için gerçek küçük resim URL'si; desteklenmiyorsa veya PDF şifreliyse null.
 * Resimde de aslı (`/raw`) değil sunucunun küçülttüğü kopya istenir: küçük bir PNG 20.000 ×
 * 20.000 piksele açılıp sekmeyi kilitleyebilir; sunucu piksel sınırını uygular. `peek`: rozet
 * dosyayı kullanımda saymaz (yoksa yalnız listelemek otomatik temizliği durdururdu). SVG'yi
 * sunucu çözmez, rozeti gösterilir. */
export function badgeThumbUrl(file: Pick<FileMeta, "id" | "name" | "kind" | "encrypted">): string | null {
  if (file.kind === "image" && isBrowserImage(file.name) && lowerExt(file.name) !== ".svg") {
    return api.thumbUrl(file.id, 0, 120, true);
  }
  if (file.kind === "pdf" && !file.encrypted) {
    return api.thumbUrl(file.id, 0, 120, true);
  }
  return null;
}

/**
 * Dosya satırları için ortak rozet: desteklenen resim ve şifresiz PDF'lerde gerçek küçük resim,
 * diğer türlerde veya yükleme hatasında renkli kıvrık köşeli dosya rozeti.
 */
export default function FileBadge({ file }: { file: Pick<FileMeta, "id" | "name" | "kind" | "encrypted"> }) {
  const src = badgeThumbUrl(file);
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const tone = fileTypeTone(file.name, file.kind);

  if (src && failedSrc !== src) {
    return (
      <span className={`ftype ftype-thumb ${tone}`} aria-hidden="true">
        <img
          src={src}
          loading="lazy"
          decoding="async"
          alt=""
          onError={() => setFailedSrc(src)}
        />
      </span>
    );
  }

  return (
    <span className={`ftype ${tone}`} aria-hidden="true">
      {fileType(file.name, file.kind)}
    </span>
  );
}
