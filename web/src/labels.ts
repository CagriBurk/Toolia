import { t } from "./i18n";

/** İş türlerinin Türkçe adları. Arka uçtaki her iş türünün (`jobs/models.py` JobRequest) burada
 * adı olmalı: tests/test_settings_api.py bunu denetler. */
export const JOB_TYPE_LABEL: Record<string, string> = {
  compose: "Sayfa düzenleme",
  merge: "Birleştirme",
  split: "Bölme",
  images_to_pdf: "Resim → PDF",
  pdf_to_images: "PDF → Resim",
  pdf_to_word: "PDF → Word",
  pdf_to_excel: "PDF → Excel",
  pdf_to_md: "PDF → Markdown",
  md_to_pdf: "Markdown → PDF",
  office_to_pdf: "Office → PDF",
  apply: "İçerik ekleme",
  compress: "Sıkıştırma",
  ocr: "OCR (metin tanıma)",
  layout: "Sayfa düzeni ve yazdırma",
  encrypt: "Şifreleme",
  decrypt: "Şifre kaldırma",
  clean_metadata: "Meta veri temizliği",
  repair: "Onarım",
  convert: "Biçim dönüştürme",
  install_engine: "Motor kurulumu",
  tex_to_pdf: "LaTeX → PDF",
  pipeline: "İş akışı reçetesi",
};

const ENGINE_NAME: Record<string, string> = { libreoffice: "LibreOffice", miktex: "MiKTeX" };

/** İşin ekranda görünen adı. Bilinmeyen türde (yeni sürümden kalmış kayıt) ham ad. */
export function jobLabel(type: string, request?: Record<string, unknown>): string {
  if (type === "install_engine" && typeof request?.engine === "string") {
    return t("{ad} kurulumu", { ad: ENGINE_NAME[request.engine] ?? request.engine });
  }
  return t(JOB_TYPE_LABEL[type] ?? type);
}
