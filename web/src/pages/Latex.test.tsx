import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { EnginesResponse, FileMeta, Job } from "../api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const jobStartMock = vi.fn();
let mockJob: Job | null = null;

const SAMPLE_TEX: FileMeta = {
  id: "b".repeat(32),
  name: "main.tex",
  kind: "text",
  created: 1,
  updated: 1,
  source: "upload",
  versions: [],
  version: 1,
  size: 512,
  page_count: null,
  pinned: false,
  encrypted: false,
  job_id: null,
  tag: null,
};

const ENGINES_OK: EnginesResponse = {
  windows: true,
  libraries: {},
  data_dir: "C:/data",
  config_file: null,
  vault_path: null,
  retention_hours: 24,
  log_file: "C:/data/toolia.log",
  version: "0.15.0",
  installed: false,
  install_dir: null,
  engines: [
    {
      key: "latex",
      name: "LaTeX",
      available: true,
      ok: true,
      version: "MiKTeX",
      path: "C:/MiKTeX/pdflatex.exe",
      needed_for: "LaTeX",
      optional: true,
      problems: [],
      install_hint: "",
    },
  ],
};

const INITIAL_FILES = [SAMPLE_TEX];

vi.mock("../hooks", () => ({
  useFiles: () => ({ files: INITIAL_FILES, error: null }),
  useSelectionInUrl: () => undefined,
  useJob: () => ({ job: mockJob, error: null, running: false, start: jobStartMock, reset: vi.fn() }),
  useUpload: () => ({ upload: vi.fn(), uploading: false, progress: null, error: null, setError: vi.fn() }),
}));

vi.mock("../router", () => ({
  idsFrom: () => [SAMPLE_TEX.id],
  navigate: vi.fn(),
  useRoute: () => ({ path: ["latex"], query: new URLSearchParams() }),
}));

const { default: Latex, splitLatexContexts } = await import("./Latex");

describe("Latex UX (çevrimdışı derle + hata satırı bağlamı)", () => {
  let unmount: (() => void) | null = null;
  let container: HTMLDivElement | null = null;

  afterEach(() => {
    unmount?.();
    unmount = null;
    container?.remove();
    container = null;
    mockJob = null;
    jobStartMock.mockReset();
  });

  function mount() {
    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);
    act(() =>
      root.render(
        <Latex
          route={{ path: ["latex"], query: new URLSearchParams() }}
          engines={ENGINES_OK}
          local={true}
          onEnginesChanged={vi.fn()}
        />,
      ),
    );
    unmount = () => act(() => root.unmount());
    return container;
  }

  it("çevrimdışı derle onay kutusu kapalı başlar, açılınca offline: true gönderir", () => {
    const el = mount();
    const checkbox = el.querySelector<HTMLInputElement>('input[type="checkbox"]')!;
    expect(checkbox).toBeTruthy();
    expect(checkbox.checked).toBe(false);
    expect(el.textContent).toContain("Çevrimdışı derle (eksik paket indirme)");

    const runBtn = el.querySelector<HTMLButtonElement>("button.action")!;
    act(() => runBtn.click());
    expect(jobStartMock).toHaveBeenLastCalledWith(expect.objectContaining({ type: "tex_to_pdf", offline: false }));

    act(() => checkbox.click());
    expect(checkbox.checked).toBe(true);
    act(() => runBtn.click());
    expect(jobStartMock).toHaveBeenLastCalledWith(expect.objectContaining({ type: "tex_to_pdf", offline: true }));
  });

  it("hata satırı bağlamını monospace blokta ve vurgulanan satırla gösterir", () => {
    mockJob = {
      id: "job-1",
      type: "tex_to_pdf",
      status: "hata",
      progress: 1,
      message: "",
      request: { type: "tex_to_pdf", files: [SAMPLE_TEX.id] },
      outputs: [],
      files: [],
      warnings: [],
      error:
        "LaTeX derlenemedi. main.tex, satır 4: Tanımsız komut\n\n" +
        "Kaynak bağlamı (main.tex, satır 4): Tanımsız komut\n" +
        "  2 | \\begin{document}\n" +
        "  3 | Merhaba\n" +
        "> 4 | Burada \\foo bar\n" +
        "  5 | \\end{document}",
      created: 1,
      started: 1,
      finished: 2,
    };

    const el = mount();
    const panel = el.querySelector(".latex-context-panel");
    expect(panel).not.toBeNull();
    expect(panel!.querySelector("pre.latex-context-code")).not.toBeNull();
    const highlighted = panel!.querySelector(".latex-context-line.is-error");
    expect(highlighted?.textContent).toBe("> 4 | Burada \\foo bar");

    // JobPanel içindeki hata metni ham kaynak bloğunu tekrarlamamalı.
    const errText = el.querySelector(".error-text")?.textContent ?? "";
    expect(errText).toContain("LaTeX derlenemedi.");
    expect(errText).not.toContain("Kaynak bağlamı");
  });

  it("splitLatexContexts uyarılardaki bağlam bloklarını ayırır", () => {
    const { displayJob, contexts } = splitLatexContexts({
      id: "job-2",
      type: "tex_to_pdf",
      status: "bitti",
      progress: 1,
      message: "",
      request: {},
      outputs: [],
      files: [],
      warnings: [
        "Belgede 1 hata var; PDF yine de üretildi.",
        "Kaynak bağlamı (bolum.tex, satır 7): Eksik $\n  6 | a\n> 7 | x_1\n  8 | b",
      ],
      error: null,
      created: 1,
      started: 1,
      finished: 2,
    });
    expect(contexts).toHaveLength(1);
    expect(contexts[0].header).toContain("bolum.tex, satır 7");
    expect(contexts[0].lines.find((l) => l.isError)?.text).toBe("> 7 | x_1");
    expect(displayJob?.warnings).toEqual(["Belgede 1 hata var; PDF yine de üretildi."]);
  });
});
