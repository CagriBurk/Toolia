import { useState } from "react";
import type { FileMeta } from "../api";
import { t } from "../i18n";
import { sheetUrl } from "../stage";
import { fileType, isBrowserImage } from "./FileBadge";

export type SheetFile = Pick<FileMeta, "id" | "name" | "kind" | "encrypted" | "version" | "updated">;

/** Sunucunun resmini üretebildiği dosya mı (şifresiz PDF ya da tarayıcı resmi)? */
export function hasSheet(file: SheetFile): boolean {
  return (file.kind === "pdf" && !file.encrypted) || (file.kind === "image" && isBrowserImage(file.name) && !/\.svg$/i.test(file.name));
}

/** Dosyanın bir sayfası; resmi yoksa türünü yazan boş yaprak (şifreli, bozuk ya da PDF olmayan). */
export default function Sheet({
  file,
  page = 0,
  width = 600,
  onRatio,
  note = false,
}: {
  file: SheetFile;
  page?: number;
  width?: number;
  /** Resmin en / boy oranı (sahne kâğıdı gerçek boyutuna göre kurar). */
  onRatio?: (ratio: number) => void;
  /** Resim yoksa nedenini de yaz (küçük yapraklarda sığmaz). */
  note?: boolean;
}) {
  const src = hasSheet(file) ? sheetUrl(file, page, width) : null;
  const [failed, setFailed] = useState<string | null>(null);
  if (src && failed !== src)
    return (
      <img
        className="sheet-img"
        src={src}
        alt=""
        draggable={false}
        onLoad={(e) => onRatio?.(e.currentTarget.naturalWidth / Math.max(1, e.currentTarget.naturalHeight))}
        onError={() => setFailed(src)}
      />
    );
  return (
    <span className="sheet-blank">
      <b>{fileType(file.name, file.kind)}</b>
      {note && file.encrypted && <span>{t("Şifreli. Araç açılınca şifresi sorulur.")}</span>}
      {note && !file.encrypted && src && <span>{t("Önizleme açılamadı. Dosya bozuksa Güvenlik ve Bakım onarmayı deneyebilir.")}</span>}
    </span>
  );
}
