import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EnginesResponse, FileMeta } from "./api";
import { TOOLS } from "./tools";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const meta = (id: string, name: string, kind: FileMeta["kind"], extra: Partial<FileMeta> = {}): FileMeta => ({
  id, name, size: 1024, kind, page_count: kind === "pdf" ? 24 : null, encrypted: false, version: 2, versions: [],
  created: 0, updated: 100, source: "upload", pinned: false, job_id: null, tag: null, ...extra,
});
const tool = (id: string) => TOOLS.find((x) => x.id === id)!;
const pdf = meta("p1", "tez.pdf", "pdf", { updated: 300 });
const md = meta("m1", "notlar.md", "markdown", { updated: 200 });
const broken = meta("b1", "yarim.pdf", "pdf", { page_count: null });
const locked = meta("s1", "sifreli.pdf", "pdf", { page_count: null, encrypted: true });

const filesMock = vi.fn(async () => [md, pdf, meta("i1", "imza.png", "image", { tag: "signature", updated: 999 })]);
const uploadMock = vi.fn(async (_f: File[]): Promise<FileMeta[]> => [pdf]);
const navigateMock = vi.fn();
const toastInfoMock = vi.fn();
vi.mock("./api", async (orig) => {
  const real = await orig<typeof import("./api")>();
  return { ...real, api: { ...real.api, files: filesMock, upload: uploadMock } };
});
vi.mock("./toast", async (orig) => {
  const real = await orig<typeof import("./toast")>();
  return { ...real, toast: { ...real.toast, info: toastInfoMock } };
});
vi.mock("./router", async (orig) => ({ ...(await orig<typeof import("./router")>()), navigate: navigateMock }));
const { DEMO_IDS } = await import("./components/ToolDemo");
const { GLYPH_IDS } = await import("./components/ToolGlyph");
const { accepts, defaultTool, sheetUrl, toolHref } = await import("./stage");
const { default: Home } = await import("./pages/Home");

describe("sahne kuralları", () => {
  it("her aracın simgesi ve gösterimi var", () => {
    const ids = TOOLS.map((x) => x.id).sort();
    expect([...GLYPH_IDS].sort()).toEqual(ids);
    expect([...DEMO_IDS].sort()).toEqual(ids);
  });

  it("araç sahnedeki dosyayla açılır; uymuyorsa boş açılır", () => {
    expect(toolHref(tool("compress"), [pdf])).toBe("#/sikistir?dosya=p1");
    expect(toolHref(tool("organize"), [pdf])).toBe("#/duzenle/p1");
    expect(toolHref(tool("edit"), [pdf])).toBe("#/editor/p1");
    expect(toolHref(tool("merge"), [pdf, broken])).toBe("#/birlestir?dosya=p1%2Cb1");
    expect(toolHref(tool("md"), [pdf])).toBe("#/md");
    expect(toolHref(tool("md"), [])).toBe("#/md");
    expect(accepts(tool("compress"), [pdf, md])).toBe(false);
  });

  it("ilk iş türe göre: bozuk PDF'te onarım, şifrelide düzenleme", () => {
    expect(defaultTool([pdf])?.id).toBe("organize");
    expect(defaultTool([pdf, broken])?.id).toBe("merge");
    expect(defaultTool([md])?.id).toBe("md");
    expect(defaultTool([broken])?.id).toBe("protect");
    expect(toolHref(tool("protect"), [broken])).toBe("#/guvenlik?dosya=b1&islem=onar");
    expect(defaultTool([locked])?.id).toBe("organize");
    expect(defaultTool([])).toBeNull();
  });

  it("sahne resmi dosyayı kullanımda saymaz ve sürümle değişir", () => {
    expect(sheetUrl(pdf)).toBe("/api/files/p1/thumb/0?w=600&peek=1&v=2&t=300");
  });
});

describe("ana ekran", () => {
  let host: HTMLDivElement;
  let root: Root;
  const tick = (ms = 0) => act(async () => void (await new Promise((r) => setTimeout(r, ms))));
  const row = (id: string) => host.querySelector<HTMLElement>(`[data-tool="${id}"]`)!;
  const link = (id: string) => row(id).querySelector<HTMLAnchorElement>("a.tool-card")!;
  const caption = () => host.querySelector(".stage-tool-name")?.textContent;
  const pointer = (type: string, target: Element, pointerType: string) => {
    const e = new MouseEvent(type, { bubbles: true, cancelable: true });
    Object.defineProperty(e, "pointerType", { value: pointerType });
    target.dispatchEvent(e);
    return e;
  };
  const drag = (type: string, target: Element, files: File[]) => {
    const e = new Event(type, { bubbles: true, cancelable: true });
    Object.defineProperty(e, "dataTransfer", { value: { types: ["Files"], files } });
    target.dispatchEvent(e);
    return e;
  };

  const open = async (engines: EnginesResponse | null = null) => {
    await act(async () => root.render(<Home engines={engines} onSearch={() => undefined} />));
    await tick();
  };
  beforeEach(() => {
    navigateMock.mockReset();
    uploadMock.mockClear();
    window.location.hash = "#/araclar";
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });
  afterEach(() => {
    act(() => root.unmount());
    host.remove();
  });

  it("en son dosya sahnede; imza kitaplığı listede yok; son dosyadan başka dosya seçilir", async () => {
    await open();
    expect(host.querySelector("h1")?.textContent).toBe("tez.pdf");
    expect([...host.querySelectorAll(".recent-name")].map((e) => e.textContent)).toEqual(["tez.pdf", "notlar.md"]);
    expect(link("compress").getAttribute("href")).toBe("#/sikistir?dosya=p1");
    expect(link("md").classList.contains("off")).toBe(true);
    await act(async () => host.querySelectorAll<HTMLInputElement>(".recent-item input")[1].click());
    expect(host.querySelector("h1")?.textContent).toBe("notlar.md");
    expect(link("md").getAttribute("href")).toBe("#/md?dosya=m1");
    expect(link("compress").getAttribute("href")).toBe("#/sikistir");
    expect(caption()).toBe("Markdown → PDF");
  });

  it("son dosyalar gelmeden dosya kutusu çizilmez (seçim taşınan kutuda kaybolmasın)", async () => {
    let done!: (f: FileMeta[]) => void;
    filesMock.mockImplementationOnce(() => new Promise((r) => (done = r)));
    await open();
    expect(host.querySelector("input[type=file]")).toBeNull();
    await act(async () => done([pdf]));
    expect(host.querySelectorAll("input[type=file]")).toHaveLength(1);
  });

  it("fareyle üzerine gelince gösterir, ayrılınca varsayılana döner", async () => {
    await open();
    expect(host.querySelector(".demo")).toBeNull();
    act(() => void pointer("pointerover", link("watermark"), "mouse"));
    await tick(130);
    expect(caption()).toBe("Filigran");
    expect(host.querySelector(".demo-stamp")).toBeTruthy();
    act(() => void pointer("pointerout", host.querySelector(".tool-index")!, "mouse"));
    await tick();
    expect(caption()).toBe("Sayfa Düzenle");
  });

  it("dokunmatikte simge gösterir ve kalır; ada dokunmak engellenmez", async () => {
    await open();
    const glyph = link("compress").querySelector(".tool-peek")!;
    await act(async () => void pointer("pointerdown", glyph, "touch"));
    let click!: MouseEvent;
    await act(async () => void (click = pointer("click", glyph, "touch")));
    expect(click.defaultPrevented).toBe(true);
    expect(host.querySelector(".home")?.classList.contains("pinned")).toBe(true);
    expect(host.querySelector(".stage-go a")?.getAttribute("href")).toBe("#/sikistir?dosya=p1");
    await act(async () => void window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", cancelable: true })));
    expect(host.querySelector(".home")?.classList.contains("pinned")).toBe(false);
    const name = link("compress").querySelector(".tool-card-title")!;
    await act(async () => void pointer("pointerdown", name, "touch"));
    await act(async () => void (click = pointer("click", name, "touch")));
    expect(click.defaultPrevented).toBe(false);
  });

  it("dosya bir aracın üstüne bırakılınca o araçla, başka yere bırakılınca türüne göre açılır", async () => {
    await open();
    const f = new File(["%PDF"], "tez.pdf", { type: "application/pdf" });
    await act(async () => void drag("dragover", link("compress"), [f]));
    expect(caption()).toBe("Bırak: Sıkıştır açılır");
    await act(async () => void drag("drop", link("compress"), [f]));
    await tick();
    expect(window.location.hash).toBe("#/sikistir?dosya=p1");
    await act(async () => void drag("drop", host.querySelector(".stage")!, [f]));
    await tick();
    expect(navigateMock).toHaveBeenCalledWith("duzenle/p1", undefined);
  });

  it("araç bırakılan dosyayı almıyorsa ekran kalır ve nedeni yazılır", async () => {
    await open();
    await act(async () => void drag("drop", link("md"), [new File(["%PDF"], "tez.pdf")]));
    await tick();
    expect(window.location.hash).toBe("#/araclar");
    expect(host.querySelector('.stage [role="alert"]')?.textContent).toContain("almıyor");
  });

  it("aracın almadığı dosyalar sessizce düşmez: adları söylenir", async () => {
    const second = meta("p2", "ek.pdf", "pdf");
    await open();
    uploadMock.mockResolvedValueOnce([pdf, second, md]);
    await act(async () => void drag("drop", link("merge"), [new File(["x"], "a")]));
    await tick();
    expect(window.location.hash).toBe("#/birlestir?dosya=p1%2Cp2");
    expect(toastInfoMock).toHaveBeenLastCalledWith(expect.stringContaining("notlar.md"));
    uploadMock.mockResolvedValueOnce([pdf, second]);
    await act(async () => void drag("drop", link("watermark"), [new File(["x"], "a")]));
    await tick();
    expect(window.location.hash).toBe("#/filigran?dosya=p1");
    expect(toastInfoMock).toHaveBeenLastCalledWith(expect.stringContaining("ek.pdf"));
  });

  it("klavyede araçtan yıldızına geçince gösterim kapanmaz", async () => {
    await open();
    const matches = vi.spyOn(HTMLElement.prototype, "matches").mockReturnValue(true);
    act(() => link("split").focus());
    expect(caption()).toBe("Böl");
    act(() => row("split").querySelector<HTMLElement>(".tool-fav")!.focus());
    expect(caption()).toBe("Böl");
    act(() => host.querySelector<HTMLElement>(".dropzone")!.focus());
    expect(caption()).toBe("Sayfa Düzenle");
    matches.mockRestore();
  });

  it("gösterim belgede olmayan veri yazmaz: tabloda yalnız başlık, dönüştürmede gerçek hedefler", async () => {
    filesMock.mockResolvedValueOnce([meta("x1", "butce.xlsx", "office")]);
    await open();
    act(() => void pointer("pointerover", link("convert"), "mouse"));
    await tick(130);
    expect([...host.querySelectorAll(".demo-tab")].map((e) => e.textContent)).toEqual(["PDF", "ODS", "CSV"]);
    act(() => void pointer("pointerover", link("pdf2excel"), "mouse"));
    await tick(130);
    expect(host.querySelector(".demo-cells")?.textContent).toBe("ABC12345");
  });

  it("şifreli ve bozuk PDF: resim istenmez ya da hata yerine açıklama görünür", async () => {
    filesMock.mockResolvedValueOnce([locked]);
    await open();
    expect(host.querySelector(".stage-page img")).toBeNull();
    expect(host.querySelector(".stage-page")?.textContent).toContain("Şifreli");
    act(() => root.unmount());
    root = createRoot(host);
    filesMock.mockResolvedValueOnce([broken]);
    await open();
    await act(async () => void host.querySelector(".stage-page img")!.dispatchEvent(new Event("error")));
    expect(host.querySelector(".stage-page")?.textContent).toContain("Önizleme açılamadı");
    expect(host.querySelector(".stage-go a")?.getAttribute("href")).toBe("#/guvenlik?dosya=b1&islem=onar");
  });

  it("dosya yokken kâğıt bırakma alanıdır; eksik motor satırında yazar", async () => {
    filesMock.mockResolvedValueOnce([]);
    await open({ retention_hours: 24, engines: [{ key: "libreoffice", name: "LibreOffice", ok: false }] } as unknown as EnginesResponse);
    expect(host.querySelector(".dropzone.sheet")?.textContent).toContain("Dosyayı buraya bırak");
    expect(link("office").textContent).toContain("Eksik: LibreOffice");
    expect(link("compress").textContent).not.toContain("Eksik");
  });
});
