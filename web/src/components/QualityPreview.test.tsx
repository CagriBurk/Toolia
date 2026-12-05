import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { formatSize } from "../api";
import QualityPreview, {
  computePreviewDimensions,
  ENCODE_MAX_PIXELS,
  encodeDimensions,
  PREVIEW_DEBOUNCE_MS,
  sizeDelta,
  targetMime,
} from "./QualityPreview";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe("QualityPreview saf yardımcıları", () => {
  it("maxSide olmadan doğal boyutları korur, maxSide ile uzun kenarı orantılı küçültür", () => {
    expect(computePreviewDimensions(2000, 1000)).toEqual({ width: 2000, height: 1000 });
    expect(computePreviewDimensions(2000, 1000, 3000)).toEqual({ width: 2000, height: 1000 });
    expect(computePreviewDimensions(2000, 1000, 1000)).toEqual({ width: 1000, height: 500 });
    expect(computePreviewDimensions(800, 1600, 800)).toEqual({ width: 400, height: 800 });
  });

  it("sizeDelta tasarruf, artış ve aynı boyut durumlarını hesaplar", () => {
    expect(sizeDelta(1000, 400)).toEqual({ percent: 60, direction: "smaller" });
    expect(sizeDelta(1000, 1250)).toEqual({ percent: 25, direction: "larger" });
    expect(sizeDelta(1000, 1002)).toEqual({ percent: 0, direction: "same" });
    expect(sizeDelta(0, 500)).toEqual({ percent: 0, direction: "same" });
  });

  it("targetMime hedef uzantıyı MIME türüne çevirir", () => {
    expect(targetMime(".jpg")).toBe("image/jpeg");
    expect(targetMime(".webp")).toBe("image/webp");
  });
});

describe("QualityPreview bileşeni", () => {
  let root: Root;
  let host: HTMLDivElement;
  let createdImages: FakeImage[];
  let origImage: typeof Image;
  let origCreateUrl: typeof URL.createObjectURL;
  let origRevokeUrl: typeof URL.revokeObjectURL;
  let fillRect: ReturnType<typeof vi.fn>;
  let drawImage: ReturnType<typeof vi.fn>;
  let toBlobMock: ReturnType<typeof vi.fn>;
  let urlCounter = 0;

  class FakeImage {
    onload: (() => void) | null = null;
    onerror: (() => void) | null = null;
    naturalWidth = 1200;
    naturalHeight = 800;
    private _src = "";
    constructor() {
      createdImages.push(this);
    }
    get src() {
      return this._src;
    }
    set src(v: string) {
      this._src = v;
    }
  }

  beforeEach(() => {
    vi.useFakeTimers();
    createdImages = [];
    urlCounter = 0;
    origImage = globalThis.Image;
    origCreateUrl = URL.createObjectURL;
    origRevokeUrl = URL.revokeObjectURL;

    globalThis.Image = FakeImage as unknown as typeof Image;
    URL.createObjectURL = vi.fn(() => `blob:preview-${++urlCounter}`);
    URL.revokeObjectURL = vi.fn();

    fillRect = vi.fn();
    drawImage = vi.fn();
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
      fillStyle: "",
      fillRect,
      drawImage,
    } as unknown as CanvasRenderingContext2D);

    toBlobMock = vi.fn((cb: BlobCallback, type?: string, quality?: number) => {
      const size = Math.round(10000 * (quality ?? 0.9));
      cb(new Blob([new Uint8Array(size)], { type: type ?? "image/jpeg" }));
    });
    vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(toBlobMock as unknown as HTMLCanvasElement["toBlob"]);

    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    globalThis.Image = origImage;
    URL.createObjectURL = origCreateUrl;
    URL.revokeObjectURL = origRevokeUrl;
    vi.useRealTimers();
  });

  it("HEIC ve TIFF kaynaklarda tarayıcıda desteklenmediğini bildirir ve resmi yüklemez", () => {
    act(() =>
      root.render(
        <QualityPreview
          file={{ id: "h1", name: "foto.heic", kind: "image", size: 50000 }}
          target=".jpg"
          quality={85}
        />,
      ),
    );
    expect(createdImages).toHaveLength(0);
    expect(host.textContent).toContain("HEIC");
    expect(host.textContent).toContain("canlı önizlenemez");

    act(() =>
      root.render(
        <QualityPreview
          file={{ id: "t1", name: "tarama.tiff", kind: "image", size: 50000 }}
          target=".webp"
          quality={85}
        />,
      ),
    );
    expect(createdImages).toHaveLength(0);
    expect(host.textContent).toContain("TIFF");
  });

  it("250 ms debounce ile kodlar, yaklaşık boyut/tasarruf ve görünüm geçişini gösterir", () => {
    const file = { id: "p1", name: "ekran.png", kind: "image" as const, size: 20000 };
    act(() => root.render(<QualityPreview file={file} target=".jpg" quality={90} background="#ffffff" />));

    expect(createdImages).toHaveLength(1);
    expect(createdImages[0].src).toBe("/api/files/p1/raw");

    // Resim yüklendi; ama debounce süresi dolmadan kodlama başlamamalı.
    act(() => createdImages[0].onload?.());
    expect(toBlobMock).not.toHaveBeenCalled();

    // Hızlı kalite değişimleri tek kodlamada birleşir.
    act(() => root.render(<QualityPreview file={file} target=".jpg" quality={70} background="#ffffff" />));
    act(() => vi.advanceTimersByTime(150));
    act(() => root.render(<QualityPreview file={file} target=".jpg" quality={50} background="#ffffff" />));
    act(() => vi.advanceTimersByTime(PREVIEW_DEBOUNCE_MS - 1));
    expect(toBlobMock).not.toHaveBeenCalled();

    act(() => vi.advanceTimersByTime(1));
    expect(toBlobMock).toHaveBeenCalledTimes(1);
    expect(toBlobMock).toHaveBeenCalledWith(expect.any(Function), "image/jpeg", 0.5);
    expect(fillRect).toHaveBeenCalledWith(0, 0, 1200, 800);
    expect(drawImage).toHaveBeenCalled();

    // Orijinal 20000 B → yaklaşık 5000 B = %75 daha küçük.
    expect(host.textContent).toContain("%75 daha küçük");
    expect(host.textContent).toContain("Yaklaşık");
    expect(host.querySelectorAll(".qp-pane")).toHaveLength(2);

    // Görünüm geçişi: yalnız dönüştürülmüş önizleme.
    const outBtn = [...host.querySelectorAll<HTMLButtonElement>(".qp-modes button")].find((b) =>
      b.textContent?.includes("Önizleme"),
    )!;
    act(() => outBtn.click());
    expect(host.querySelectorAll(".qp-pane")).toHaveLength(1);
    expect(host.querySelector("img")?.getAttribute("src")).toBe("blob:preview-1");
  });

  it("maxSide verildiğinde tuvali orantılı küçültür ve objectURL sızdırmadan temizler", () => {
    const file = { id: "p2", name: "foto.png", kind: "image" as const, size: 10000 };
    act(() => root.render(<QualityPreview file={file} target=".webp" quality={80} maxSide={600} />));
    act(() => createdImages[0].onload?.());
    act(() => vi.advanceTimersByTime(PREVIEW_DEBOUNCE_MS));

    expect(drawImage).toHaveBeenCalledWith(createdImages[0], 0, 0, 600, 400);
    expect(toBlobMock).toHaveBeenLastCalledWith(expect.any(Function), "image/webp", 0.8);
    expect(host.textContent).toContain("1200×800 → 600×400 px");
    expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
    expect(URL.revokeObjectURL).not.toHaveBeenCalled();

    // maxSide değişince yeni boyutla yeniden kodlar ve boyut bilgisini canlı günceller.
    act(() => root.render(<QualityPreview file={file} target=".webp" quality={80} maxSide={300} />));
    act(() => vi.advanceTimersByTime(PREVIEW_DEBOUNCE_MS));
    expect(drawImage).toHaveBeenLastCalledWith(createdImages[0], 0, 0, 300, 200);
    expect(host.textContent).toContain("1200×800 → 300×200 px");
    expect(URL.createObjectURL).toHaveBeenCalledTimes(2);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:preview-1");

    // Kalite değişince önceki objectURL hemen serbest bırakılır.
    act(() => root.render(<QualityPreview file={file} target=".webp" quality={40} maxSide={300} />));
    act(() => vi.advanceTimersByTime(PREVIEW_DEBOUNCE_MS));
    expect(URL.createObjectURL).toHaveBeenCalledTimes(3);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:preview-2");

    // Bileşen kaldırılınca son objectURL de serbest bırakılır.
    act(() => root.unmount());
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:preview-3");
  });

  it("maxSide orijinal uzun kenardan büyükse büyütmez ve küçültme rozeti göstermez", () => {
    const file = { id: "p3", name: "kucuk.png", kind: "image" as const, size: 10000 };
    act(() => root.render(<QualityPreview file={file} target=".jpg" quality={80} maxSide={1920} />));
    act(() => createdImages[0].onload?.());
    act(() => vi.advanceTimersByTime(PREVIEW_DEBOUNCE_MS));

    expect(drawImage).toHaveBeenCalledWith(createdImages[0], 0, 0, 1200, 800);
    expect(host.querySelector(".qp-dims")).toBeNull();
    expect(host.textContent).toContain("1200×800");
  });

  it("SVG kaynakta resmi yüklemez, desteklenmiyor notu gösterir", () => {
    act(() =>
      root.render(
        <QualityPreview file={{ id: "s1", name: "cizim.svg", kind: "image", size: 500 }} target=".jpg" quality={80} />,
      ),
    );
    expect(createdImages).toHaveLength(0);
    expect(host.textContent).toContain("canlı önizlenemez");
  });

  it("çok büyük (> 40 MP) kaynakta tuval kurmaz, bilgi notu gösterir", () => {
    const file = { id: "big", name: "dev.png", kind: "image" as const, size: 9000 };
    act(() => root.render(<QualityPreview file={file} target=".jpg" quality={80} />));
    createdImages[0].naturalWidth = 20_000;
    createdImages[0].naturalHeight = 20_000;
    act(() => createdImages[0].onload?.());
    act(() => vi.advanceTimersByTime(PREVIEW_DEBOUNCE_MS));

    expect(drawImage).not.toHaveBeenCalled();
    expect(toBlobMock).not.toHaveBeenCalled();
    expect(host.textContent).toContain("canlı önizleme için çok büyük");
    expect(host.querySelector("img")).toBeNull();
  });

  it("büyük çıktıyı küçültülmüş örnekle kodlar, boyutu piksel oranıyla tahmin eder", () => {
    const file = { id: "mid", name: "buyuk.png", kind: "image" as const, size: 1_000_000 };
    act(() => root.render(<QualityPreview file={file} target=".jpg" quality={50} />));
    createdImages[0].naturalWidth = 6000;
    createdImages[0].naturalHeight = 4000; // 24 MP > ENCODE_MAX_PIXELS
    act(() => createdImages[0].onload?.());
    act(() => vi.advanceTimersByTime(PREVIEW_DEBOUNCE_MS));

    const sample = encodeDimensions(6000, 4000);
    expect(sample.width * sample.height).toBeLessThanOrEqual(ENCODE_MAX_PIXELS);
    expect(drawImage).toHaveBeenCalledWith(createdImages[0], 0, 0, sample.width, sample.height);
    // Örnek 5000 B → 24 MP'ye oranla.
    const expected = Math.round((5000 * 6000 * 4000) / (sample.width * sample.height));
    expect(expected).toBeGreaterThan(5000);
    expect(host.textContent).toContain(`6000×4000 · ~${formatSize(expected)}`);
    expect(host.textContent).toContain("küçültülmüş bir örnekten tahmin edildi");
  });

  it("canlı bölge yalnız boyut ve yüzde metnindedir, bütün bileşende değil", () => {
    const file = { id: "a11y", name: "foto.png", kind: "image" as const, size: 20000 };
    act(() => root.render(<QualityPreview file={file} target=".jpg" quality={50} />));
    act(() => createdImages[0].onload?.());
    act(() => vi.advanceTimersByTime(PREVIEW_DEBOUNCE_MS));

    expect(host.querySelector(".quality-preview")?.hasAttribute("aria-live")).toBe(false);
    expect(host.querySelector(".qp-sizes")?.getAttribute("aria-live")).toBe("polite");
    expect(host.querySelector(".qp-stats .chip")?.getAttribute("aria-live")).toBe("polite");
  });

  it("dosya değişince eski tahmin (serbest bırakılmış adres) bir daha gösterilmez", () => {
    const a = { id: "fa", name: "a.png", kind: "image" as const, size: 20000 };
    const b = { id: "fb", name: "b.png", kind: "image" as const, size: 20000 };
    act(() => root.render(<QualityPreview file={a} target=".jpg" quality={50} />));
    act(() => createdImages[0].onload?.());
    act(() => vi.advanceTimersByTime(PREVIEW_DEBOUNCE_MS));
    expect(host.querySelector('img[src="blob:preview-1"]')).not.toBeNull();

    // A → B (B henüz yüklenmedi) → A: A'nın adresi serbest bırakıldı, yeniden kodlanana kadar gösterilmez.
    act(() => root.render(<QualityPreview file={b} target=".jpg" quality={50} />));
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:preview-1");
    act(() => root.render(<QualityPreview file={a} target=".jpg" quality={50} />));
    expect(host.querySelector('img[src="blob:preview-1"]')).toBeNull();
  });

  it("resim yükleme veya toBlob hatasında sessizce bilgi notuna düşer", () => {
    const file = { id: "bad", name: "bozuk.png", kind: "image" as const, size: 10000 };
    act(() => root.render(<QualityPreview file={file} target=".jpg" quality={80} />));
    act(() => createdImages[0].onerror?.());

    expect(host.textContent).toContain("Önizleme oluşturulamadı");
  });
});
