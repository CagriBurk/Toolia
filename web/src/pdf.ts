// "legacy" derleme: pdf.js'in normal derlemesi yalnızca en yeni tarayıcıda çalışır
// (Map.getOrInsertComputed, Math.sumPrecise... yedeksiz kullanılır). Biraz eski bir Edge/Chrome'da
// hiçbir sayfa çizilmez; legacy derleme bu API'leri kendisi sağlar.
import * as pdfjs from "pdfjs-dist/legacy/build/pdf.mjs";
import type { PDFDocumentProxy } from "pdfjs-dist/legacy/build/pdf.mjs";
import workerUrl from "pdfjs-dist/legacy/build/pdf.worker.min.mjs?url";
import { api } from "./api";
import { t } from "./i18n";

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

export class PasswordNeededError extends Error {
  constructor(public wrong: boolean) {
    super(wrong ? t("Şifre yanlış") : t("Bu PDF şifreli"));
  }
}

/** Önbellek anahtarı için sürüm kimliği. Sürüm NUMARASI yeniden kullanılır (Kaydet → v2, Önceki
 * sürüme dön → v1, Kaydet → yeni v2); `updated` (sürümün oluşturulma zamanı) her sürümde farklıdır.
 * `FileMeta` bu alanları taşır. */
export interface PdfRef {
  id: string;
  version: number;
  updated: number;
}

export const MAX_DOCS = 8;
export const MAX_THUMBS = 150;

const refKey = (ref: PdfRef) => `${ref.id}@${ref.version}:${ref.updated}`;

interface DocEntry {
  task: ReturnType<typeof pdfjs.getDocument>;
  doc: Promise<PDFDocumentProxy>;
  resolvedDoc?: PDFDocumentProxy;
  evicted: boolean;
}

const docs = new Map<string, DocEntry>();

function destroyDoc(doc?: PDFDocumentProxy): void {
  const fn = (doc as { destroy?: () => Promise<void> } | undefined)?.destroy;
  if (typeof fn === "function") {
    void Promise.resolve(fn.call(doc)).catch(() => undefined);
  }
}

function destroyEntry(entry: DocEntry): void {
  if (entry.evicted) return;
  entry.evicted = true;
  destroyDoc(entry.resolvedDoc);
  void Promise.resolve(entry.task.destroy()).catch(() => undefined);
}

/** Aynı dosya + sürüm bir kez açılır, sonra LRU önbellekten verilir (en çok MAX_DOCS belge). */
export function openPdf(ref: PdfRef, password?: string): Promise<PDFDocumentProxy> {
  const key = refKey(ref);
  const existing = docs.get(key);
  if (existing) {
    // LRU: son erişilen en sona taşınır.
    docs.delete(key);
    docs.set(key, existing);
    return existing.doc;
  }

  while (docs.size >= MAX_DOCS) {
    const oldest = docs.entries().next().value;
    if (!oldest) break;
    const [oldKey, oldEntry] = oldest;
    docs.delete(oldKey);
    destroyEntry(oldEntry);
  }

  // Büyük dosya (GB'lar): yalnızca çizilen sayfaların baytları aralık isteğiyle istenir. Yoksa
  // pdf.js arka planda bütün dosyayı tarayıcı belleğine çeker (ölçüldü: 2 GB'lık dosyada 15 sn'de
  // 578 MB ve sürüyordu; 8 GB'ta tarayıcı belleği tükenir). Parça boyutu varsayılanda (64 KB)
  // kalır: pdf.js açılışta bütün sayfa nesnelerini okur, bunlar resimlerin arasına dağılmıştır;
  // 1 MB'lık parçayla her küçük nesne 1 MB indirme demekti. Büyük resim yine tek istekte gelir
  // (bitişik parçalar birleştirilir).
  const task = pdfjs.getDocument({
    url: api.rawUrl(ref.id, ref.version),
    password,
    withCredentials: true,
    disableAutoFetch: true,
    disableStream: true,
  });

  const entry: DocEntry = {
    task,
    doc: null as unknown as Promise<PDFDocumentProxy>,
    evicted: false,
  };

  entry.doc = task.promise
    .then((d) => {
      if (entry.evicted) {
        destroyDoc(d);
      } else {
        entry.resolvedDoc = d;
      }
      return d;
    })
    .catch((e: { name?: string; code?: number }) => {
      if (docs.get(key) === entry) docs.delete(key);
      if (e?.name === "PasswordException") throw new PasswordNeededError(e.code === 2);
      throw e;
    });

  docs.set(key, entry);
  return entry.doc;
}

const thumbs = new Map<string, Promise<string>>();
// Ekranda bir <img>'in kullandığı küçük resim adresleri (adres → kullanan sayısı). Önbellekten
// düşen adres kullanılıyorsa hemen değil, son kullanan bırakınca serbest bırakılır: 300+ sayfalık
// PDF'te önbellek (MAX_THUMBS) dolup taşınca görünen küçük resimler kırılıyordu.
const holds = new Map<string, number>();
const orphaned = new Set<string>();

function revokeUrl(url: string): void {
  if (url.startsWith("blob:") && typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") {
    URL.revokeObjectURL(url);
  }
}

/** Önbellekten düşen küçük resim: kullanan yoksa hemen, varsa son `release`'te serbest bırakılır. */
function revokeThumb(p: Promise<string>): void {
  void p
    .then((url) => {
      if (holds.has(url)) orphaned.add(url);
      else revokeUrl(url);
    })
    .catch(() => undefined);
}

/** Küçük resim adresini ekranda kullanmaya başla; dönen fonksiyon bırakır (bir kez çalışır). */
export function holdThumb(url: string): () => void {
  holds.set(url, (holds.get(url) ?? 0) + 1);
  let released = false;
  return () => {
    if (released) return;
    released = true;
    const left = (holds.get(url) ?? 1) - 1;
    if (left > 0) {
      holds.set(url, left);
      return;
    }
    holds.delete(url);
    if (orphaned.delete(url)) revokeUrl(url);
  };
}

function canvasToUrl(canvas: HTMLCanvasElement): Promise<string> {
  if (
    typeof canvas.toBlob === "function" &&
    typeof URL !== "undefined" &&
    typeof URL.createObjectURL === "function"
  ) {
    return new Promise<string>((resolve, reject) => {
      canvas.toBlob(
        (blob) => {
          if (blob) {
            resolve(URL.createObjectURL(blob));
          } else if (typeof canvas.toDataURL === "function") {
            resolve(canvas.toDataURL("image/jpeg", 0.82));
          } else {
            reject(new Error("Canvas export failed"));
          }
        },
        "image/jpeg",
        0.82,
      );
    });
  }
  return Promise.resolve(canvas.toDataURL("image/jpeg", 0.82));
}

/** Dosyanın açık belgelerini ve küçük resimlerini bırakır (yeni sürüm kaydedilince, geri alınınca).
 * Anahtarlar zaten sürüme özgü; bu bellek ve object URL temizliği içindir. */
export function forgetPdf(fileId: string): void {
  for (const [key, entry] of [...docs.entries()]) {
    if (key.startsWith(`${fileId}@`)) {
      docs.delete(key);
      destroyEntry(entry);
    }
  }
  for (const [key, p] of [...thumbs.entries()]) {
    if (key.startsWith(`${fileId}@`)) {
      thumbs.delete(key);
      revokeThumb(p);
    }
  }
}

// Aynı anda çok sayfa çizmek arayüzü kilitler; küçük bir sıra.
let running = 0;
const queue: (() => void)[] = [];
const MAX_PARALLEL = 3;

function slot<T>(fn: () => Promise<T>): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const start = () => {
      running++;
      fn()
        .then(resolve, reject)
        .finally(() => {
          running--;
          queue.shift()?.();
        });
    };
    if (running < MAX_PARALLEL) start();
    else queue.push(start);
  });
}

/** Sayfanın küçük resmi (object URL; jsdom/desteksiz ortamda data URL). Kaynaktaki döndürme pdf.js tarafından uygulanır.
 * Adresi bir <img>'de gösteren bileşen `holdThumb` ile tutar ve kaldırılınca bırakır. */
export function thumbnail(ref: PdfRef, pageIndex: number, width: number, password?: string): Promise<string> {
  const key = `${refKey(ref)}#${pageIndex}w${width}`;
  const existing = thumbs.get(key);
  if (existing) {
    thumbs.delete(key);
    thumbs.set(key, existing);
    return existing;
  }

  const p = slot(async () => {
    const doc = await openPdf(ref, password);
    const page = await doc.getPage(pageIndex + 1);
    const canvas = document.createElement("canvas");
    try {
      const base = page.getViewport({ scale: 1 });
      const ratio = window.devicePixelRatio || 1;
      const viewport = page.getViewport({ scale: (width / base.width) * ratio });
      canvas.width = Math.ceil(viewport.width);
      canvas.height = Math.ceil(viewport.height);
      await page.render({ canvas, viewport }).promise;
      return await canvasToUrl(canvas);
    } finally {
      page.cleanup();
      canvas.width = 0;
      canvas.height = 0;
    }
  });

  p.catch(() => {
    if (thumbs.get(key) === p) thumbs.delete(key);
  });

  while (thumbs.size >= MAX_THUMBS) {
    const oldest = thumbs.entries().next().value;
    if (!oldest) break;
    const [oldKey, oldPromise] = oldest;
    thumbs.delete(oldKey);
    revokeThumb(oldPromise);
  }
  thumbs.set(key, p);
  return p;
}
