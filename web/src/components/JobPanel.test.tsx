import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FileMeta, Job } from "../api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const navigateMock = vi.fn();
vi.mock("../router", async (orig) => ({
  ...(await orig<typeof import("../router")>()),
  navigate: navigateMock,
}));

const { default: JobPanel } = await import("./JobPanel");

function makeFile(overrides: Partial<FileMeta> = {}): FileMeta {
  return {
    id: "f1",
    name: "belge.pdf",
    size: 1024,
    kind: "pdf",
    page_count: 3,
    encrypted: false,
    version: 1,
    versions: [],
    created: 0,
    updated: 0,
    source: "job",
    pinned: false,
    job_id: "j1",
    tag: null,
    ...overrides,
  };
}

function makeJob(overrides: Partial<Job> = {}): Job {
  return {
    id: "j1",
    type: "compress",
    status: "bitti",
    created: 0,
    started: 1,
    finished: 2,
    progress: 1,
    message: "Tamamlandı",
    outputs: [],
    warnings: [],
    error: null,
    request: {},
    files: [],
    ...overrides,
  };
}

let host: HTMLDivElement;
let root: Root;

const render = (node: React.ReactNode) => act(() => root.render(node));
const nextFrame = () =>
  act(async () => {
    await new Promise((r) => requestAnimationFrame(() => r(null)));
  });

beforeEach(() => {
  navigateMock.mockReset();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

describe("JobPanel erişilebilirlik", () => {
  it("aria-live yalnızca durum metnindedir, tüm panelde değil ve progressbar erişilebilir özellikler taşır", () => {
    vi.useFakeTimers();
    try {
      const runningJob = makeJob({ status: "calisiyor", progress: 0.45, message: "Sayfalar sıkıştırılıyor" });
      render(<JobPanel job={runningJob} />);
      act(() => {
        vi.advanceTimersByTime(6000);
      });

      const section = host.querySelector("section.job-panel")!;
      expect(section.getAttribute("aria-live")).toBeNull();

      const textBox = host.querySelector(".job-panel-text")!;
      expect(textBox.getAttribute("aria-live")).toBe("polite");

      const elapsed = host.querySelector(".job-elapsed")!;
      expect(elapsed).toBeTruthy();
      expect(textBox.contains(elapsed)).toBe(false);

      const bar = host.querySelector('[role="progressbar"]')!;
      expect(bar.getAttribute("aria-label")).toBe("İşlem ilerlemesi");
      expect(bar.getAttribute("aria-valuemin")).toBe("0");
      expect(bar.getAttribute("aria-valuemax")).toBe("100");
      expect(bar.getAttribute("aria-valuenow")).toBe("45");
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("JobPanel Devam et menüsü", () => {
  it("PDF çıktısı için 6 aracı listeler ve doğru rotaya yönlendirir", () => {
    const pdf = makeFile({ id: "pdf-1", name: "cikti.pdf", kind: "pdf" });
    render(<JobPanel job={makeJob({ files: [pdf] })} />);

    const trigger = host.querySelector<HTMLButtonElement>(".continue-trigger")!;
    expect(trigger.textContent).toContain("Devam et");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");

    act(() => trigger.click());
    expect(trigger.getAttribute("aria-expanded")).toBe("true");

    const items = [...host.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')];
    expect(items.map((el) => el.textContent)).toEqual([
      "Sıkıştır",
      "Filigran",
      "Sayfa numarası",
      "Biçim dönüştür",
      "Güvenlik",
      "Sayfa düzeni",
    ]);

    const expectedRoutes = ["sikistir", "filigran", "sayfa-no", "donustur", "guvenlik", "yazdirma"];
    expectedRoutes.forEach((expectedRoute, idx) => {
      if (!host.querySelector('[role="menu"]')) act(() => trigger.click());
      const item = host.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')[idx];
      act(() => item.click());
      expect(navigateMock).toHaveBeenLastCalledWith(expectedRoute, { dosya: "pdf-1" });
      expect(host.querySelector('[role="menu"]')).toBeNull();
    });
  });

  it("resim çıktısı için PDF'e çevir ve Başka biçime dönüştür seçeneklerini sunar", () => {
    const img = makeFile({ id: "img-1", name: "sayfa.png", kind: "image", page_count: null });
    render(<JobPanel job={makeJob({ files: [img] })} />);

    const trigger = host.querySelector<HTMLButtonElement>(".continue-trigger")!;
    act(() => trigger.click());
    const items = [...host.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')];
    expect(items.map((el) => el.textContent)).toEqual(["PDF'e çevir", "Başka biçime dönüştür"]);

    act(() => items[0].click());
    expect(navigateMock).toHaveBeenCalledWith("resimden", { dosya: "img-1" });

    act(() => trigger.click());
    act(() => host.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')[1].click());
    expect(navigateMock).toHaveBeenCalledWith("donustur", { dosya: "img-1" });
  });

  it("çoklu çıktıda dosya: ids dizisiyle yönlendirir", () => {
    const imgs = [
      makeFile({ id: "i1", name: "p1.png", kind: "image", page_count: null }),
      makeFile({ id: "i2", name: "p2.png", kind: "image", page_count: null }),
    ];
    render(<JobPanel job={makeJob({ files: imgs })} />);

    const bulkTrigger = host.querySelector<HTMLButtonElement>(".output-bulk-actions .continue-trigger")!;
    expect(bulkTrigger.textContent).toContain("Tümüyle devam et");
    act(() => bulkTrigger.click());

    const toPdf = host.querySelectorAll<HTMLButtonElement>(".output-bulk-actions [role='menuitem']")[0];
    act(() => toPdf.click());
    expect(navigateMock).toHaveBeenCalledWith("resimden", { dosya: ["i1", "i2"] });
  });

  it("çoklu PDF çıktısında Tümüyle devam et yalnızca Sıkıştır ve Birleştir sunar", () => {
    const pdfs = [
      makeFile({ id: "p1", name: "bolum-1.pdf", kind: "pdf" }),
      makeFile({ id: "p2", name: "bolum-2.pdf", kind: "pdf" }),
    ];
    render(<JobPanel job={makeJob({ files: pdfs })} />);

    const bulkTrigger = host.querySelector<HTMLButtonElement>(".output-bulk-actions .continue-trigger")!;
    expect(bulkTrigger.textContent).toContain("Tümüyle devam et");
    act(() => bulkTrigger.click());

    const items = [...host.querySelectorAll<HTMLButtonElement>(".output-bulk-actions [role='menuitem']")];
    expect(items.map((el) => el.textContent)).toEqual(["Sıkıştır", "Birleştir"]);

    act(() => items[0].click());
    expect(navigateMock).toHaveBeenCalledWith("sikistir", { dosya: ["p1", "p2"] });

    act(() => bulkTrigger.click());
    act(() => host.querySelectorAll<HTMLButtonElement>(".output-bulk-actions [role='menuitem']")[1].click());
    expect(navigateMock).toHaveBeenCalledWith("birlestir", { dosya: ["p1", "p2"] });
  });

  it("klavye (ok tuşları, Home, End, Esc) ve dışa tıklamayla düzgün çalışır", async () => {
    const pdf = makeFile({ id: "pdf-2", name: "not.pdf", kind: "pdf" });
    render(<JobPanel job={makeJob({ files: [pdf] })} />);

    const trigger = host.querySelector<HTMLButtonElement>(".continue-trigger")!;
    trigger.focus();

    act(() => {
      trigger.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true }));
    });
    await nextFrame();

    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    expect(document.activeElement?.textContent).toBe("Sıkıştır");

    act(() => {
      document.activeElement!.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true }));
    });
    expect(document.activeElement?.textContent).toBe("Filigran");

    act(() => {
      document.activeElement!.dispatchEvent(new KeyboardEvent("keydown", { key: "End", bubbles: true }));
    });
    expect(document.activeElement?.textContent).toBe("Sayfa düzeni");

    act(() => {
      document.activeElement!.dispatchEvent(new KeyboardEvent("keydown", { key: "Home", bubbles: true }));
    });
    expect(document.activeElement?.textContent).toBe("Sıkıştır");

    act(() => {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    });
    expect(host.querySelector('[role="menu"]')).toBeNull();
    expect(document.activeElement).toBe(trigger);

    // Dışa tıklayınca kapanır.
    act(() => trigger.click());
    expect(host.querySelector('[role="menu"]')).toBeTruthy();
    act(() => {
      document.body.dispatchEvent(new Event("pointerdown", { bubbles: true }));
    });
    expect(host.querySelector('[role="menu"]')).toBeNull();
  });

  it("PDF veya resim dışındaki çıktılarda Devam et menüsü göstermez", () => {
    const docx = makeFile({
      id: "d1",
      name: "rapor.docx",
      kind: "office",
      page_count: null,
    });
    render(<JobPanel job={makeJob({ files: [docx] })} />);
    expect(host.querySelector(".continue-trigger")).toBeNull();
    expect(host.textContent).not.toContain("Markdown ekranında aç");
  });

  it("Markdown çıktısı için Markdown ekranında aç düğmesini gösterir ve md rotasına yönlendirir", () => {
    const md = makeFile({
      id: "md-1",
      name: "ders-notu.md",
      kind: "markdown",
      page_count: null,
    });
    render(<JobPanel job={makeJob({ type: "pdf_to_md", files: [md] })} />);

    const openBtn = [...host.querySelectorAll<HTMLButtonElement>(".output-actions button")].find(
      (b) => b.textContent === "Markdown ekranında aç",
    );
    expect(openBtn).toBeTruthy();
    act(() => openBtn!.click());
    expect(navigateMock).toHaveBeenCalledWith("md", { dosya: "md-1" });
  });
});
