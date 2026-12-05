import { useEffect, useRef, useState } from "react";
import { api, formatSize, type FileMeta } from "../api";
import { t } from "../i18n";
import { lowerExt } from "../tools";
import { fileType, isBrowserImage } from "./FileBadge";

export type LossyTarget = ".jpg" | ".webp";
type ViewMode = "side" | "orig" | "out";

export const PREVIEW_DEBOUNCE_MS = 250;
/** Bundan büyük kaynak tarayıcıda canlı önizlenmez (tam boy tuval sekmeyi kilitler). */
export const PREVIEW_MAX_PIXELS = 40_000_000;
/** Kodlanan önizleme en çok bu kadar piksel; büyük çıktıda boyut küçültülmüş örnekten tahmin edilir. */
export const ENCODE_MAX_PIXELS = 8_000_000;

export interface QualityPreviewProps {
  file: Pick<FileMeta, "id" | "name" | "kind" | "size">;
  /** Kayıplı hedef biçim (`.jpg` veya `.webp`). */
  target: LossyTarget;
  /** 10..100 arası kalite değeri. */
  quality: number;
  /** JPG için saydam alan dolgu rengi (ör. "#ffffff"). */
  background?: string;
  /** Yeniden boyutlandırma için uzun kenar üst sınırı (px). */
  maxSide?: number;
}

export interface SizeDelta {
  percent: number;
  direction: "smaller" | "larger" | "same";
}

export function targetMime(target: LossyTarget): "image/jpeg" | "image/webp" {
  return target === ".webp" ? "image/webp" : "image/jpeg";
}

/** Hedef boyutları hesaplar; `maxSide` verilirse uzun kenarı orantılı küçültür. */
export function computePreviewDimensions(
  naturalWidth: number,
  naturalHeight: number,
  maxSide?: number,
): { width: number; height: number } {
  const w = Math.max(1, Math.round(naturalWidth));
  const h = Math.max(1, Math.round(naturalHeight));
  if (!maxSide || maxSide <= 0) return { width: w, height: h };
  const longest = Math.max(w, h);
  if (longest <= maxSide) return { width: w, height: h };
  const ratio = maxSide / longest;
  return {
    width: Math.max(1, Math.round(w * ratio)),
    height: Math.max(1, Math.round(h * ratio)),
  };
}

/** Kodlanacak örneğin boyutu: çıktı `maxPixels`'ten büyükse orantılı küçültülür. */
export function encodeDimensions(
  width: number,
  height: number,
  maxPixels = ENCODE_MAX_PIXELS,
): { width: number; height: number } {
  if (width * height <= maxPixels) return { width, height };
  const ratio = Math.sqrt(maxPixels / (width * height));
  return {
    width: Math.max(1, Math.floor(width * ratio)),
    height: Math.max(1, Math.floor(height * ratio)),
  };
}

/** Orijinal ve yaklaşık çıktı boyutu arasındaki yüzde farkını döndürür. */
export function sizeDelta(originalBytes: number, estimatedBytes: number): SizeDelta {
  if (originalBytes <= 0) return { percent: 0, direction: "same" };
  const pct = Math.round(((estimatedBytes - originalBytes) / originalBytes) * 100);
  if (pct < 0) return { percent: Math.abs(pct), direction: "smaller" };
  if (pct > 0) return { percent: pct, direction: "larger" };
  return { percent: 0, direction: "same" };
}

interface LoadedImage {
  fileId: string;
  img: HTMLImageElement;
  width: number;
  height: number;
}

interface Estimate {
  fileId: string;
  target: LossyTarget;
  quality: number;
  background: string;
  maxSide?: number;
  url: string;
  size: number;
  width: number;
  height: number;
  /** Boyut, küçültülmüş bir örneğin kodlanmasından tahmin edildi. */
  sampled: boolean;
}

/**
 * Tek resim + kayıplı hedef (JPG/WEBP) için canlı kalite ve yaklaşık boyut önizlemesi.
 * Tarayıcı `<canvas>` kodlayıcısıyla 250 ms debounce sonrası önizleme ve boyut farkı üretir.
 */
export default function QualityPreview({ file, target, quality, background, maxSide }: QualityPreviewProps) {
  // SVG: doğal boyutu belirsiz/sınırsız, tuvalde tarayıcıya göre farklı çizilir; önizlenmez.
  const supported = isBrowserImage(file.name) && lowerExt(file.name) !== ".svg";
  const [loaded, setLoaded] = useState<LoadedImage | null>(null);
  const [loadErrorId, setLoadErrorId] = useState<string | null>(null);
  const [tooLargeId, setTooLargeId] = useState<string | null>(null);
  const [estimate, setEstimate] = useState<Estimate | null>(null);
  const [encodeErrorKey, setEncodeErrorKey] = useState<string | null>(null);
  const [view, setView] = useState<ViewMode>("side");
  const objectUrlRef = useRef<string | null>(null);

  const fillBg = target === ".jpg" ? (background || "#ffffff") : "";
  const encodeKey = `${file.id}|${target}|${quality}|${fillBg}|${maxSide ?? ""}`;
  const rawUrl = api.rawUrl(file.id);

  // Kaynak resmi yalnızca dosya değiştiğinde yükle; dosya değişimi ve kaldırmada objectURL temizle.
  useEffect(() => {
    if (!supported) return;
    let cancelled = false;
    const img = new Image();
    img.onload = () => {
      if (cancelled) return;
      const width = img.naturalWidth || img.width || 1;
      const height = img.naturalHeight || img.height || 1;
      if (width * height > PREVIEW_MAX_PIXELS) {
        setTooLargeId(file.id);
        return;
      }
      setLoaded({ fileId: file.id, img, width, height });
    };
    img.onerror = () => {
      if (cancelled) return;
      setLoadErrorId(file.id);
    };
    img.src = rawUrl;
    return () => {
      cancelled = true;
      img.onload = null;
      img.onerror = null;
      if (objectUrlRef.current) {
        URL.revokeObjectURL(objectUrlRef.current);
        objectUrlRef.current = null;
      }
      // Serbest bırakılan adresi taşıyan tahmin kalmasın (A → B → A geçişinde kırık resim).
      setEstimate(null);
    };
  }, [file.id, rawUrl, supported]);

  const currentLoaded = supported && loaded?.fileId === file.id ? loaded : null;

  // Kalite, hedef, arka plan veya maxSide değişince 250 ms debounce ile yeniden kodla.
  useEffect(() => {
    if (!currentLoaded) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      if (cancelled) return;
      const { width, height } = computePreviewDimensions(currentLoaded.width, currentLoaded.height, maxSide);
      // Büyük çıktı tam boy kodlanmaz: küçük bir örnek kodlanır, boyut piksel oranıyla tahmin edilir.
      const sample = encodeDimensions(width, height);
      const sampled = sample.width !== width || sample.height !== height;
      const canvas = document.createElement("canvas");
      canvas.width = sample.width;
      canvas.height = sample.height;
      const ctx = canvas.getContext("2d");
      if (!ctx || typeof canvas.toBlob !== "function") {
        canvas.width = 0;
        canvas.height = 0;
        setEncodeErrorKey(encodeKey);
        return;
      }
      if (fillBg) {
        ctx.fillStyle = fillBg;
        ctx.fillRect(0, 0, sample.width, sample.height);
      }
      ctx.drawImage(currentLoaded.img, 0, 0, sample.width, sample.height);
      canvas.toBlob(
        (blob) => {
          canvas.width = 0;
          canvas.height = 0;
          if (cancelled) return;
          if (!blob) {
            setEncodeErrorKey(encodeKey);
            return;
          }
          const url = URL.createObjectURL(blob);
          const prev = objectUrlRef.current;
          objectUrlRef.current = url;
          if (prev && prev !== url) URL.revokeObjectURL(prev);
          setEncodeErrorKey(null);
          setEstimate({
            fileId: file.id,
            target,
            quality,
            background: fillBg,
            maxSide,
            url,
            size: sampled
              ? Math.round((blob.size * width * height) / (sample.width * sample.height))
              : blob.size,
            width,
            height,
            sampled,
          });
        },
        targetMime(target),
        quality / 100,
      );
    }, PREVIEW_DEBOUNCE_MS);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [currentLoaded, file.id, target, quality, fillBg, maxSide, encodeKey]);

  if (!supported) {
    return (
      <p className="quality-preview-note muted small">
        {t("Bu dosya biçimi ({ext}) tarayıcıda canlı önizlenemez; dönüştürme sunucuda yapılır.", {
          ext: fileType(file.name, file.kind),
        })}
      </p>
    );
  }

  if (tooLargeId === file.id) {
    return (
      <p className="quality-preview-note muted small">
        {t("Resim canlı önizleme için çok büyük; dönüştürme sunucuda normal çalışır.")}
      </p>
    );
  }

  if (loadErrorId === file.id || encodeErrorKey === encodeKey) {
    return (
      <p className="quality-preview-note muted small">
        {t("Önizleme oluşturulamadı; dönüştürme sunucuda normal çalışır.")}
      </p>
    );
  }

  const activeEstimate = estimate?.fileId === file.id ? estimate : null;
  const pending =
    !activeEstimate ||
    activeEstimate.target !== target ||
    activeEstimate.quality !== quality ||
    activeEstimate.background !== fillBg ||
    activeEstimate.maxSide !== maxSide;
  const delta = activeEstimate ? sizeDelta(file.size, activeEstimate.size) : null;
  const targetLabel = target === ".webp" ? "WEBP" : "JPG";
  const resized =
    currentLoaded != null &&
    activeEstimate != null &&
    (activeEstimate.width !== currentLoaded.width || activeEstimate.height !== currentLoaded.height);

  return (
    <div className="quality-preview">
      <div className="qp-head">
        <div className="qp-stats">
          <span className="qp-title">{t("Canlı önizleme")}</span>
          <span className="qp-sizes" aria-live="polite" aria-atomic="true">
            <span className="muted">{formatSize(file.size)}</span>
            <span className="qp-arrow" aria-hidden="true">→</span>
            <strong>{activeEstimate ? `~${formatSize(activeEstimate.size)}` : t("Hesaplanıyor…")}</strong>
          </span>
          {resized && (
            <span className="qp-dims muted small">
              {currentLoaded.width}×{currentLoaded.height} → {activeEstimate.width}×{activeEstimate.height} px
            </span>
          )}
          {delta && (
            <span
              aria-live="polite"
              className={`chip small${
                delta.direction === "smaller" ? " ok" : delta.direction === "larger" ? " warn" : ""
              }`}
            >
              {delta.direction === "smaller"
                ? t("%{p} daha küçük", { p: delta.percent })
                : delta.direction === "larger"
                  ? t("%{p} daha büyük", { p: delta.percent })
                  : t("Yaklaşık aynı boyut")}
            </span>
          )}
          {pending && activeEstimate && <span className="muted small">{t("Hesaplanıyor…")}</span>}
        </div>
        <div className="segmented seg-track qp-modes" role="group" aria-label={t("Önizleme görünümü")}>
          {(
            [
              ["side", "Yan yana"],
              ["orig", "Orijinal"],
              ["out", "Önizleme"],
            ] as const
          ).map(([mode, label]) => (
            <button
              key={mode}
              type="button"
              className={view === mode ? "on" : undefined}
              aria-pressed={view === mode}
              onClick={() => setView(mode)}
            >
              {t(label)}
            </button>
          ))}
        </div>
      </div>

      <div className={`qp-grid${view === "side" ? " side" : ""}`}>
        {(view === "side" || view === "orig") && (
          <figure className="qp-pane">
            <div className="qp-frame">
              <img src={rawUrl} alt={t("Orijinal resim")} />
            </div>
            <figcaption>
              <span>{t("Orijinal")}</span>
              <span className="muted">
                {currentLoaded ? `${currentLoaded.width}×${currentLoaded.height} · ${formatSize(file.size)}` : formatSize(file.size)}
              </span>
            </figcaption>
          </figure>
        )}
        {(view === "side" || view === "out") && (
          <figure className={`qp-pane${pending ? " pending" : ""}`}>
            <div className="qp-frame">
              {activeEstimate ? (
                <img src={activeEstimate.url} alt={t("Dönüştürülmüş önizleme")} />
              ) : (
                <span className="muted small">{t("Hesaplanıyor…")}</span>
              )}
            </div>
            <figcaption>
              <span>{t("Yaklaşık {fmt}", { fmt: targetLabel })}</span>
              <span className="muted">
                {activeEstimate ? `${activeEstimate.width}×${activeEstimate.height} · ~${formatSize(activeEstimate.size)}` : "…"}
              </span>
            </figcaption>
          </figure>
        )}
      </div>

      <p className="qp-disclaimer muted small">
        {t("Yaklaşık boyut: tarayıcı kodlayıcısı ile sunucu arasında küçük fark olabilir.")}
        {activeEstimate?.sampled && ` ${t("Büyük resim: boyut, küçültülmüş bir örnekten tahmin edildi.")}`}
      </p>
    </div>
  );
}
