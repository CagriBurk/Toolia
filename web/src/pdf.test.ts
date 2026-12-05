import { afterEach, describe, expect, it, vi } from "vitest";

interface FakeDoc {
  id: string;
  destroy: ReturnType<typeof vi.fn>;
  getPage: ReturnType<typeof vi.fn>;
}

const createdDocs = new Map<string, { doc: FakeDoc; taskDestroy: ReturnType<typeof vi.fn> }>();

vi.mock("pdfjs-dist/legacy/build/pdf.mjs", () => ({
  GlobalWorkerOptions: { workerSrc: "" },
  getDocument: vi.fn((opts: { url: string }) => {
    const doc: FakeDoc = {
      id: opts.url,
      destroy: vi.fn(async () => undefined),
      getPage: vi.fn(async () => ({
        getViewport: ({ scale }: { scale: number }) => ({ width: 100 * scale, height: 150 * scale }),
        render: () => ({ promise: Promise.resolve() }),
        cleanup: vi.fn(),
      })),
    };
    const taskDestroy = vi.fn(async () => undefined);
    createdDocs.set(opts.url, { doc, taskDestroy });
    return {
      promise: Promise.resolve(doc),
      destroy: taskDestroy,
    };
  }),
}));

vi.mock("pdfjs-dist/legacy/build/pdf.worker.min.mjs?url", () => ({
  default: "/worker.mjs",
}));

const { forgetPdf, holdThumb, MAX_DOCS, MAX_THUMBS, openPdf, thumbnail, type: _unused } = await import("./pdf").then((m) => ({
  ...m,
  type: undefined,
}));
void _unused;

describe("pdf önbelleği ve küçük resimler", () => {
  const openedIds: string[] = [];

  afterEach(() => {
    for (const id of openedIds) forgetPdf(id);
    openedIds.length = 0;
    createdDocs.clear();
  });

  const ref = (id: string, version = 1, updated = 1) => {
    openedIds.push(id);
    return { id, version, updated };
  };

  it("docs önbelleğinde LRU sınırını (8) korur ve düşen belgede doc.destroy() çağırır", async () => {
    const refs = Array.from({ length: MAX_DOCS + 1 }, (_, i) => ref(`doc-${i}`));

    // İlk 8 belgeyi aç.
    for (let i = 0; i < MAX_DOCS; i++) {
      await openPdf(refs[i]);
    }
    // doc-0'a tekrar eriş -> LRU sırasının sonuna taşınmalı, böylece doc-1 en eski kalır.
    await openPdf(refs[0]);

    // 9. belgeyi aç -> doc-1 düşmeli, doc-0 kalmalı.
    await openPdf(refs[MAX_DOCS]);

    const doc0 = createdDocs.get(`/api/files/doc-0/raw?v=1`)!.doc;
    const doc1 = createdDocs.get(`/api/files/doc-1/raw?v=1`)!.doc;
    expect(doc0.destroy).not.toHaveBeenCalled();
    expect(doc1.destroy).toHaveBeenCalledTimes(1);
  });

  it("toBlob + URL.createObjectURL kullanır ve forgetPdf sırasında revokeObjectURL çağırır", async () => {
    let seq = 0;
    const createSpy = vi.fn(() => `blob:thumb-${++seq}`);
    const revokeSpy = vi.fn();
    vi.stubGlobal("URL", { ...URL, createObjectURL: createSpy, revokeObjectURL: revokeSpy });

    const origCreate = document.createElement.bind(document);
    vi.spyOn(document, "createElement").mockImplementation(((tag: string) => {
      const el = origCreate(tag);
      if (tag === "canvas") {
        (el as HTMLCanvasElement).toBlob = ((cb: BlobCallback) => {
          cb(new Blob(["jpeg"], { type: "image/jpeg" }));
        }) as HTMLCanvasElement["toBlob"];
      }
      return el;
    }) as typeof document.createElement);

    const r = ref("blob-pdf");
    const url = await thumbnail(r, 0, 150);
    expect(url).toBe("blob:thumb-1");
    expect(createSpy).toHaveBeenCalledTimes(1);

    // Önbellek isabeti yeniden oluşturmaz.
    const url2 = await thumbnail(r, 0, 150);
    expect(url2).toBe("blob:thumb-1");
    expect(createSpy).toHaveBeenCalledTimes(1);

    // forgetPdf hem belgeyi kapatır hem blob URL'sini serbest bırakır.
    forgetPdf("blob-pdf");
    await Promise.resolve();
    expect(revokeSpy).toHaveBeenCalledWith("blob:thumb-1");

    vi.unstubAllGlobals();
  });

  it("ekranda tutulan küçük resim önbellekten düşünce son bırakana kadar serbest bırakılmaz", async () => {
    let seq = 0;
    const revokeSpy = vi.fn();
    vi.stubGlobal("URL", { ...URL, createObjectURL: vi.fn(() => `blob:held-${++seq}`), revokeObjectURL: revokeSpy });
    const origCreate = document.createElement.bind(document);
    const createEl = vi.spyOn(document, "createElement").mockImplementation(((tag: string) => {
      const el = origCreate(tag);
      if (tag === "canvas") {
        (el as HTMLCanvasElement).toBlob = ((cb: BlobCallback) => {
          cb(new Blob(["jpeg"], { type: "image/jpeg" }));
        }) as HTMLCanvasElement["toBlob"];
      }
      return el;
    }) as typeof document.createElement);

    // Önbellek sınırını aşan sayfa sayısı: ilk sayfanın adresi LRU'dan düşer.
    const r = ref("held-pdf");
    const first = await thumbnail(r, 0, 150);
    const releaseA = holdThumb(first);
    const releaseB = holdThumb(first);
    for (let i = 1; i <= MAX_THUMBS; i++) await thumbnail(r, i, 150);
    await Promise.resolve();
    await Promise.resolve();
    expect(revokeSpy).not.toHaveBeenCalledWith(first);

    releaseA();
    releaseA(); // ikinci çağrı sayılmaz
    expect(revokeSpy).not.toHaveBeenCalledWith(first);
    releaseB();
    expect(revokeSpy).toHaveBeenCalledWith(first);

    // Düşen sayfa yeniden istenince yeni adres üretilir (kırık adres verilmez).
    const again = await thumbnail(r, 0, 150);
    expect(again).not.toBe(first);

    vi.unstubAllGlobals();
    createEl.mockRestore();
  });

  it("toBlob null döndürdüğünde jsdom için toDataURL yedeğine düşer", async () => {
    const origCreate = document.createElement.bind(document);
    vi.spyOn(document, "createElement").mockImplementation(((tag: string) => {
      const el = origCreate(tag);
      if (tag === "canvas") {
        (el as HTMLCanvasElement).toBlob = ((cb: BlobCallback) => cb(null)) as HTMLCanvasElement["toBlob"];
        (el as HTMLCanvasElement).toDataURL = vi.fn(() => "data:image/jpeg;base64,FALLBACK");
      }
      return el;
    }) as typeof document.createElement);

    const url = await thumbnail(ref("fallback-pdf"), 0, 150);
    expect(url).toBe("data:image/jpeg;base64,FALLBACK");
  });
});
