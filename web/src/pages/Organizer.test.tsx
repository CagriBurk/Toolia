import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { FileMeta } from "../api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let deferredUpload: { resolve: (metas: FileMeta[]) => void } | null = null;
const apiFileMock = vi.fn<(id: string) => Promise<FileMeta>>();

vi.mock("../api", async (orig) => ({
  ...(await orig<typeof import("../api")>()),
  api: {
    file: (id: string) => apiFileMock(id),
    info: vi.fn(async () => ({ has_text: true })),
    checkPassword: vi.fn(async () => ({ page_count: 1 })),
    downloadUrl: (id: string) => `/api/files/${id}/download`,
    undo: vi.fn(async () => undefined),
  },
}));

vi.mock("../hooks", () => ({
  useJob: () => ({ job: null, error: null, running: false, start: vi.fn(), reset: vi.fn() }),
  useKeepAlive: () => undefined,
  useUpload: () => ({
    uploading: false,
    progress: null,
    upload: () =>
      new Promise<FileMeta[]>((resolve) => {
        deferredUpload = { resolve };
      }),
  }),
}));

vi.mock("../router", () => ({
  navigate: vi.fn(),
  useLeaveGuard: () => undefined,
  useRoute: () => ({ path: ["duzenle"], params: {} }),
}));

vi.mock("../components/Thumb", () => ({
  default: ({ page }: { page: number }) => <div className="thumb-box" data-page={page} />,
}));

const { default: Organizer } = await import("./Organizer");

function pdfMeta(id: string, name: string, page_count: number): FileMeta {
  return {
    id,
    name,
    kind: "pdf",
    created: 1,
    updated: 1,
    source: "upload",
    versions: [],
    version: 1,
    size: 1024,
    page_count,
    pinned: false,
    encrypted: false,
    job_id: null,
    tag: null,
  };
}

async function flush() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

describe("Organizer", () => {
  let unmount: (() => void) | null = null;
  let container: HTMLDivElement | null = null;

  afterEach(() => {
    unmount?.();
    unmount = null;
    container?.remove();
    container = null;
    deferredUpload = null;
    apiFileMock.mockReset();
  });

  function mount(fileId: string) {
    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);
    act(() => root.render(<Organizer fileId={fileId} />));
    unmount = () => act(() => root.unmount());
    return container;
  }

  it("addPdfs beklerken yapılan kullanıcı düzenlemelerini ezmez (stale closure yok)", async () => {
    apiFileMock.mockResolvedValue(pdfMeta("f1", "ana.pdf", 2));
    const el = mount("f1");
    await flush();
    expect(el.querySelectorAll(".page-tile").length).toBe(2);

    // Dosya eklemeyi başlat (upload henüz tamamlanmadı).
    const fileInput = el.querySelector<HTMLInputElement>('input[type="file"]')!;
    const pdfFile = new File(["%PDF"], "ek.pdf", { type: "application/pdf" });
    Object.defineProperty(fileInput, "files", { value: [pdfFile], configurable: true });
    act(() => {
      fileInput.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(deferredUpload).not.toBeNull();

    // Yükleme sürerken kullanıcı boş sayfa ekler (toplam 3 sayfa olur).
    const addBlankBtn = Array.from(el.querySelectorAll("button")).find((b) => b.textContent?.includes("Boş sayfa"))!;
    act(() => addBlankBtn.click());
    expect(el.querySelectorAll(".page-tile").length).toBe(3);

    // Şimdi ek PDF yüklemesi tamamlanır (2 sayfa daha gelir -> toplam 5 olmalı, boş sayfa kaybolmamalı).
    await act(async () => {
      deferredUpload!.resolve([pdfMeta("f2", "ek.pdf", 2)]);
      await Promise.resolve();
    });

    const tiles = Array.from(el.querySelectorAll(".page-tile"));
    expect(tiles.length).toBe(5);
    expect(tiles.some((t) => t.textContent?.includes("boş"))).toBe(true);
  });

  it("500+ sayfalık PDF'te pencereleme uygular ve End tuşuyla son sayfaya geçer", async () => {
    apiFileMock.mockResolvedValue(pdfMeta("big", "buyuk.pdf", 520));
    const el = mount("big");
    await flush();

    // 520 sayfanın tamamı DOM'a basılmamalı.
    const initialCount = el.querySelectorAll(".page-tile").length;
    expect(initialCount).toBeGreaterThan(0);
    expect(initialCount).toBeLessThan(120);

    // İlk karoda End tuşuna basınca son sayfa (520) pencereye girip seçilmeli.
    const firstTile = el.querySelector<HTMLElement>(".page-tile")!;
    act(() => {
      firstTile.dispatchEvent(new KeyboardEvent("keydown", { key: "End", bubbles: true }));
    });

    const labels = Array.from(el.querySelectorAll(".page-label-text")).map((n) => n.textContent);
    expect(labels).toContain("520");
    const lastTile = el.querySelector<HTMLElement>('.page-tile[aria-posinset="520"]');
    expect(lastTile?.getAttribute("aria-selected")).toBe("true");
  });

  it("klavye dinleyicisi renderlarda tekrar tekrar sökülüp takılmaz", async () => {
    const addSpy = vi.spyOn(window, "addEventListener");
    const removeSpy = vi.spyOn(window, "removeEventListener");
    apiFileMock.mockResolvedValue(pdfMeta("f1", "a.pdf", 3));
    const el = mount("f1");
    await flush();

    const initialKeydownAdds = addSpy.mock.calls.filter(([ev]) => ev === "keydown").length;
    const initialKeydownRemoves = removeSpy.mock.calls.filter(([ev]) => ev === "keydown").length;

    // Birkaç seçim/düzenleme tetikle (yeniden render).
    const tiles = el.querySelectorAll<HTMLElement>(".page-tile");
    act(() => tiles[0].click());
    act(() => tiles[1].click());
    act(() => tiles[2].click());

    expect(addSpy.mock.calls.filter(([ev]) => ev === "keydown").length).toBe(initialKeydownAdds);
    expect(removeSpy.mock.calls.filter(([ev]) => ev === "keydown").length).toBe(initialKeydownRemoves);
  });
});
