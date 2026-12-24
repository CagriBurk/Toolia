import { act, useCallback, useRef } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FileMeta } from "../api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const jobStartMock = vi.fn();
const jobResetMock = vi.fn();

const SAMPLE_PDF: FileMeta = {
  id: "a".repeat(32),
  name: "ders-notu.pdf",
  kind: "pdf",
  created: 1,
  updated: 1,
  source: "upload",
  versions: [],
  version: 1,
  size: 2048,
  page_count: 4,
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
  useUnlockQueue: ({ onUnlock }: { onUnlock: (files: FileMeta[]) => void }) => {
    const ref = useRef(onUnlock);
    ref.current = onUnlock;
    const queue = useCallback((files: FileMeta[]) => ref.current(files), []);
    return { locked: null, queue, onDone: vi.fn() };
  },
}));

vi.mock("../router", () => ({
  idsFrom: () => [SAMPLE_PDF.id],
  navigate: vi.fn(),
  useRoute: () => ({ path: ["donustur"], query: new URLSearchParams() }),
}));

const { default: Convert } = await import("./Convert");

describe("Convert PDF → Markdown akışı", () => {
  let host: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    jobStartMock.mockReset();
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
  });

  it("PDF yüklendiğinde Markdown (.md) hedefini gösterir ve pdf_to_md işini başlatır", () => {
    const route = { path: ["donustur"], query: new URLSearchParams() };
    act(() => {
      root.render(<Convert route={route} engines={null} onEnginesChanged={vi.fn()} />);
    });

    const mdBtn = [...host.querySelectorAll<HTMLButtonElement>(".convert-targets button")].find(
      (b) => b.textContent === "Markdown (.md)",
    );
    expect(mdBtn).toBeTruthy();

    act(() => mdBtn!.click());

    const checkbox = host.querySelector<HTMLInputElement>('input[type="checkbox"]');
    expect(checkbox).toBeTruthy();
    expect(checkbox!.checked).toBe(true);
    expect(host.textContent).toContain("Görselleri de çıkar (ZIP paketi)");

    // Onay kutusunu kapatıp Dönüştür'e bas.
    act(() => checkbox!.click());
    expect(checkbox!.checked).toBe(false);

    const runBtn = host.querySelector<HTMLButtonElement>("button.action")!;
    act(() => runBtn.click());

    expect(jobStartMock).toHaveBeenCalledWith({
      type: "pdf_to_md",
      file: SAMPLE_PDF.id,
      pages: "",
      extract_images: false,
      passwords: {},
    });
  });
});
