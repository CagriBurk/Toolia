import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { FileMeta } from "../api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const jobStartMock = vi.fn();
const jobResetMock = vi.fn();

const SAMPLE_PDF: FileMeta = {
  id: "a".repeat(32),
  name: "ders.pdf",
  kind: "pdf",
  created: 1,
  updated: 1,
  source: "upload",
  versions: [],
  version: 1,
  size: 2048,
  page_count: 6,
  pinned: false,
  encrypted: false,
  job_id: null,
  tag: null,
};

const INITIAL_FILES = [SAMPLE_PDF];

vi.mock("../hooks", () => ({
  useFiles: () => ({ files: INITIAL_FILES, error: null }),
  useSelectionInUrl: () => undefined,
  useJob: () => ({ job: null, error: null, running: false, start: jobStartMock, reset: jobResetMock }),
  useUpload: () => ({ upload: vi.fn(), uploading: false, progress: null, error: null, setError: vi.fn() }),
  useUnlockQueue: ({ onUnlock }: { onUnlock: (files: FileMeta[]) => void }) => ({
    locked: null,
    queue: (files: FileMeta[]) => onUnlock(files),
    onDone: vi.fn(),
  }),
}));

vi.mock("../router", () => ({
  idsFrom: () => [SAMPLE_PDF.id],
  navigate: vi.fn(),
  useRoute: () => ({ path: ["yazdirma"], query: new URLSearchParams() }),
}));

const { default: LayoutTool } = await import("./LayoutTool");

describe("LayoutTool Kitapçık sekmesi", () => {
  let unmount: (() => void) | null = null;
  let container: HTMLDivElement | null = null;

  afterEach(() => {
    unmount?.();
    unmount = null;
    container?.remove();
    container = null;
    jobStartMock.mockReset();
    jobResetMock.mockReset();
  });

  function mount() {
    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);
    act(() => root.render(<LayoutTool route={{ path: ["yazdirma"], query: new URLSearchParams() }} />));
    unmount = () => act(() => root.unmount());
    return container;
  }

  it("Kitapçık sekmesini açar, kısa kenar ipucunu gösterir ve doğru isteği gönderir", () => {
    const el = mount();

    const bookletTab = Array.from(el.querySelectorAll<HTMLButtonElement>('[role="tab"]')).find((b) =>
      b.textContent?.includes("Kitapçık"),
    );
    expect(bookletTab).toBeTruthy();

    act(() => bookletTab!.click());

    // Yazıcı çift yüzlü ipucu görünmeli.
    expect(el.textContent).toContain("Çift yüzlü — kısa kenardan çevir");
    // Yön seçicisi kitapçıkta gizli olmalı (her zaman yatay).
    const labels = Array.from(el.querySelectorAll("label")).map((l) => l.textContent ?? "");
    expect(labels.some((t) => t.startsWith("Kağıt boyutu"))).toBe(true);
    expect(labels.some((t) => t.startsWith("Yön"))).toBe(false);

    // Ciltleme yönünü Sağ yap ve çerçeveyi aç.
    const sagBtn = Array.from(el.querySelectorAll<HTMLButtonElement>('[role="group"] button')).find(
      (b) => b.textContent?.trim() === "Sağ",
    );
    expect(sagBtn).toBeTruthy();
    expect(sagBtn!.getAttribute("aria-pressed")).toBe("false");
    act(() => sagBtn!.click());
    // Seçili yön ekran okuyucuya da bildirilir.
    expect(sagBtn!.getAttribute("aria-pressed")).toBe("true");
    const solBtn = Array.from(el.querySelectorAll<HTMLButtonElement>('[role="group"] button')).find(
      (b) => b.textContent?.trim() === "Sol",
    );
    expect(solBtn!.getAttribute("aria-pressed")).toBe("false");

    const borderCheckbox = el.querySelector<HTMLInputElement>('input[type="checkbox"]')!;
    expect(borderCheckbox.checked).toBe(false);
    act(() => borderCheckbox.click());
    expect(borderCheckbox.checked).toBe(true);

    const runBtn = el.querySelector<HTMLButtonElement>("button.action")!;
    act(() => runBtn.click());

    expect(jobStartMock).toHaveBeenCalledTimes(1);
    expect(jobStartMock).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "layout",
        file: SAMPLE_PDF.id,
        mode: "booklet",
        paper: "A4",
        binding: "sag",
        border: true,
      }),
    );
  });
});
