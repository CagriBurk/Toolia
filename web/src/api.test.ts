import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, UPLOAD_BATCH_SIZE, request, uploadFiles, type FileMeta } from "./api";

interface SentBatch {
  url: string;
  method: string;
  fileNames: string[];
}

function makeFakeFile(name: string, size: number): File {
  const f = new File([""], name, { type: "application/pdf" });
  Object.defineProperty(f, "size", { value: size });
  return f;
}

function makeMeta(name: string, index: number): FileMeta {
  return {
    id: `id-${index}`,
    name,
    kind: "pdf",
    created: 0,
    updated: 0,
    source: "upload",
    versions: [],
    version: 1,
    size: 10,
    page_count: 1,
    pinned: false,
    encrypted: false,
    job_id: null,
    tag: null,
  };
}

function installFakeXhr(options: { failOnBatch?: number; status?: number; detail?: string; errorCode?: string } = {}) {
  const sent: SentBatch[] = [];
  let counter = 0;

  class FakeXHR {
    status = 0;
    response: unknown = null;
    responseType = "";
    upload: { onprogress: ((e: ProgressEvent) => void) | null } = { onprogress: null };
    onload: (() => void) | null = null;
    onerror: (() => void) | null = null;
    private method = "";
    private url = "";

    open(method: string, url: string) {
      this.method = method;
      this.url = url;
    }

    send(body: FormData) {
      const files = body.getAll("files") as File[];
      const batchIdx = sent.length;
      sent.push({
        method: this.method,
        url: this.url,
        fileNames: files.map((f) => f.name),
      });

      const batchBytes = files.reduce((s, f) => s + f.size, 0);
      const total = Math.max(batchBytes, 1);

      queueMicrotask(() => {
        if (options.failOnBatch === batchIdx) {
          this.status = options.status ?? 413;
          this.response = {
            detail: options.detail ?? "Kota aşıldı",
            ...(options.errorCode ? { error_code: options.errorCode } : {}),
          };
          this.onload?.();
          return;
        }
        this.upload.onprogress?.({
          lengthComputable: true,
          loaded: total / 2,
          total,
        } as ProgressEvent);
        this.upload.onprogress?.({
          lengthComputable: true,
          loaded: total,
          total,
        } as ProgressEvent);
        this.status = 200;
        this.response = files.map((f) => makeMeta(f.name, counter++));
        this.onload?.();
      });
    }
  }

  vi.stubGlobal("XMLHttpRequest", FakeXHR);
  return sent;
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("uploadFiles partileme (M-02)", () => {
  it("boş listede istek atmadan boş dizi döner", async () => {
    const sent = installFakeXhr();
    const res = await uploadFiles([]);
    expect(res).toEqual([]);
    expect(sent).toHaveLength(0);
  });

  it("1050 dosyayı UPLOAD_BATCH_SIZE (200) partilerine böler, sırayı ve ilerlemeyi korur", async () => {
    expect(UPLOAD_BATCH_SIZE).toBe(200);
    const sent = installFakeXhr();
    const files = Array.from({ length: 1050 }, (_, i) => makeFakeFile(`doc-${i}.pdf`, (i % 5 + 1) * 100));
    const progress: number[] = [];

    const metas = await uploadFiles(files, (f) => progress.push(f));

    expect(sent).toHaveLength(6);
    expect(sent.map((b) => b.fileNames.length)).toEqual([200, 200, 200, 200, 200, 50]);
    expect(metas).toHaveLength(1050);
    expect(metas[0].name).toBe("doc-0.pdf");
    expect(metas[1049].name).toBe("doc-1049.pdf");

    // İlerleme 0..1 arasında ve tekdüze artan olmalı, 1'de bitmeli.
    expect(progress.length).toBeGreaterThan(6);
    for (let i = 1; i < progress.length; i++) {
      expect(progress[i]).toBeGreaterThanOrEqual(progress[i - 1]);
      expect(progress[i]).toBeLessThanOrEqual(1);
    }
    expect(progress.at(-1)).toBe(1);
  });

  it("0 baytlık dosyalarda NaN üretmeden ilerleme bildirir", async () => {
    const sent = installFakeXhr();
    const files = Array.from({ length: 250 }, (_, i) => makeFakeFile(`empty-${i}.txt`, 0));
    const progress: number[] = [];

    const metas = await uploadFiles(files, (f) => progress.push(f));
    expect(sent).toHaveLength(2);
    expect(metas).toHaveLength(250);
    expect(progress.every((p) => Number.isFinite(p) && p >= 0 && p <= 1)).toBe(true);
    expect(progress.at(-1)).toBe(1);
  });

  it("ara parti hata verince ApiError (status + code) ile durur ve kalan partileri göndermez", async () => {
    const sent = installFakeXhr({
      failOnBatch: 1,
      status: 413,
      detail: "Telefon oturumu kotası aşıldı",
      errorCode: "QUOTA_EXCEEDED",
    });
    const files = Array.from({ length: 500 }, (_, i) => makeFakeFile(`f-${i}.pdf`, 50));

    let caught: unknown;
    try {
      await uploadFiles(files);
    } catch (e) {
      caught = e;
    }

    expect(sent).toHaveLength(2);
    expect(caught).toBeInstanceOf(ApiError);
    expect((caught as ApiError).status).toBe(413);
    expect((caught as ApiError).code).toBe("QUOTA_EXCEEDED");
    expect((caught as ApiError).message).toBe("Telefon oturumu kotası aşıldı");
  });
});

describe("request error_code", () => {
  it("sunucudan gelen error_code alanını ApiError.code olarak taşır", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "Dosya bulunamadı", error_code: "FILE_NOT_FOUND" }), {
          status: 404,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    let caught: unknown;
    try {
      await request("/api/files/missing");
    } catch (e) {
      caught = e;
    }
    expect(caught).toBeInstanceOf(ApiError);
    expect((caught as ApiError).status).toBe(404);
    expect((caught as ApiError).code).toBe("FILE_NOT_FOUND");
  });
});
