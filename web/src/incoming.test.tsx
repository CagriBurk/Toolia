import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FileMeta } from "./api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const uploadMock = vi.fn();
const mdPreviewMock = vi.fn(async () => ({
  html: "<p>ok</p>",
  title: "Yeni not",
  warnings: [],
  options: { theme: "ders", paper: "A4" },
}));
const snippetsMock = vi.fn(async () => ({ folder: "", items: [] }));
const fileMock = vi.fn();
const textMock = vi.fn();
const toastInfoMock = vi.fn();
const navigateMock = vi.fn();

vi.mock("./api", async (orig) => ({
  ...(await orig<typeof import("./api")>()),
  api: {
    ...(await orig<typeof import("./api")>()).api,
    upload: uploadMock,
    mdPreview: mdPreviewMock,
    snippets: snippetsMock,
    file: fileMock,
    text: textMock,
  },
}));

vi.mock("./toast", async (orig) => {
  const real = await orig<typeof import("./toast")>();
  return { ...real, toast: { ...real.toast, info: toastInfoMock } };
});

vi.mock("./router", async (orig) => ({
  ...(await orig<typeof import("./router")>()),
  navigate: navigateMock,
}));

const { filesFromClipboard, formatPasteStamp, isEditableTarget, normalizePastedFile, wikiSafeName } = await import(
  "./incoming"
);
const { default: GlobalDropOverlay } = await import("./components/GlobalDropOverlay");
const { default: FilePicker } = await import("./components/FilePicker");
const { default: Markdown } = await import("./pages/Markdown");

function makeMeta(file: File, id = "f1"): FileMeta {
  const kind = file.name.endsWith(".pdf") ? "pdf" : "image";
  return {
    id,
    name: file.name,
    size: file.size || 100,
    kind,
    page_count: kind === "pdf" ? 2 : null,
    encrypted: false,
    version: 1,
    versions: [],
    created: 0,
    updated: 0,
    source: "upload",
    pinned: false,
    job_id: null,
    tag: null,
  };
}

function fakeClipboardData(files: File[], useItems = true, text = ""): DataTransfer {
  const items = useItems
    ? files.map((f) => ({ kind: "file", type: f.type, getAsFile: () => f }))
    : [];
  return {
    items: items as unknown as DataTransferItemList,
    files: (useItems ? [] : files) as unknown as FileList,
    getData: (type: string) => (type === "text/plain" ? text : ""),
  } as DataTransfer;
}

function dispatchPaste(target: EventTarget, files: File[], useItems = true, text = ""): Event {
  const evt = new Event("paste", { bubbles: true, cancelable: true });
  Object.defineProperty(evt, "clipboardData", { value: fakeClipboardData(files, useItems, text) });
  target.dispatchEvent(evt);
  return evt;
}

describe("incoming yardımcıları", () => {
  const fixedDate = new Date(2026, 10, 29, 9, 5, 7); // 2026-11-29 09:05:07

  it("zaman damgasını YYYYMMDD-HHMMSS biçiminde üretir", () => {
    expect(formatPasteStamp(fixedDate)).toBe("20261129-090507-000");
    // Aynı saniyede iki yapıştırma farklı ad alır (milisaniye).
    expect(formatPasteStamp(new Date(2026, 10, 29, 9, 5, 7, 42))).toBe("20261129-090507-042");
  });

  it("isimsiz ekran görüntülerini (image.png / boş ad) zaman damgalı adla yeniden adlandırır", () => {
    const shot = new File(["x"], "image.png", { type: "image/png" });
    expect(normalizePastedFile(shot, fixedDate).name).toBe("ekran-goruntusu-20261129-090507-000.png");

    const nameless = new File(["x"], "", { type: "image/jpeg" });
    expect(normalizePastedFile(nameless, fixedDate).name).toBe("ekran-goruntusu-20261129-090507-000.jpg");

    const second = new File(["x"], "image.png", { type: "image/png" });
    expect(normalizePastedFile(second, fixedDate, 1).name).toBe("ekran-goruntusu-20261129-090507-000-2.png");

    const named = new File(["x"], "rapor.pdf", { type: "application/pdf" });
    expect(normalizePastedFile(named, fixedDate).name).toBe("rapor.pdf");
  });

  it("clipboardData.items ve fallback clipboardData.files üzerinden dosyaları okur", () => {
    const f1 = new File(["a"], "image.png", { type: "image/png" });
    expect(filesFromClipboard(fakeClipboardData([f1], true), fixedDate)[0].name).toBe(
      "ekran-goruntusu-20261129-090507-000.png",
    );
    expect(filesFromClipboard(fakeClipboardData([f1], false), fixedDate)[0].name).toBe(
      "ekran-goruntusu-20261129-090507-000.png",
    );
    expect(filesFromClipboard(fakeClipboardData([], true), fixedDate)).toEqual([]);
  });

  it("panoda metin de varsa (Excel/OneNote) dosyaları yapıştırma saymaz", () => {
    const png = new File(["a"], "image.png", { type: "image/png" });
    expect(filesFromClipboard(fakeClipboardData([png], true, "A1\tB1"), fixedDate)).toEqual([]);
    expect(filesFromClipboard(fakeClipboardData([png], true, "  \n "), fixedDate)).toHaveLength(1);
  });

  it("![[ad]] gömmesini bozan karakterleri addan atar", () => {
    expect(wikiSafeName("foto.png")).toBe("foto.png");
    expect(wikiSafeName("a]]b|c#d^e.png")).toBe("a-b-c-d-e.png");
    expect(wikiSafeName("satir\nsonu[1].png")).toBe("satir-sonu-1-.png");
    expect(wikiSafeName("]]")).toBe("resim");
  });

  it("input, textarea, select ve contenteditable hedeflerini tanır", () => {
    const input = document.createElement("input");
    const textarea = document.createElement("textarea");
    const select = document.createElement("select");
    const editable = document.createElement("div");
    editable.setAttribute("contenteditable", "true");
    const child = document.createElement("span");
    editable.append(child);
    const nonEditable = document.createElement("div");
    nonEditable.setAttribute("contenteditable", "false");
    const button = document.createElement("button");

    expect(isEditableTarget(input)).toBe(true);
    expect(isEditableTarget(textarea)).toBe(true);
    expect(isEditableTarget(select)).toBe(true);
    expect(isEditableTarget(editable)).toBe(true);
    expect(isEditableTarget(child)).toBe(true);
    expect(isEditableTarget(nonEditable)).toBe(false);
    expect(isEditableTarget(button)).toBe(false);
    expect(isEditableTarget(null)).toBe(false);
  });
});

describe("GlobalDropOverlay Ctrl+V yapıştırma ve yükleme göstergesi", () => {
  let host: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    uploadMock.mockReset();
    navigateMock.mockReset();
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
  });

  it("pasif ekranda yapıştırılan ekran görüntüsünü yeniden adlandırır, yüklerken gösterge açar ve yönlendirir", async () => {
    let resolveUpload!: (metas: FileMeta[]) => void;
    let uploadedFiles: File[] = [];
    uploadMock.mockImplementationOnce((files: File[], onProgress?: (p: number) => void) => {
      uploadedFiles = files;
      onProgress?.(0.4);
      return new Promise<FileMeta[]>((resolve) => {
        resolveUpload = resolve;
      });
    });

    act(() => root.render(<GlobalDropOverlay section="araclar" />));

    const shot = new File(["img"], "image.png", { type: "image/png" });
    let evt!: Event;
    await act(async () => {
      evt = dispatchPaste(window, [shot]);
    });

    expect(evt.defaultPrevented).toBe(true);
    expect(uploadedFiles).toHaveLength(1);
    expect(uploadedFiles[0].name).toMatch(/^ekran-goruntusu-\d{8}-\d{6}-\d{3}\.png$/);

    // Yüklenirken durum göstergesi görünür (ölü satır temizlendi).
    const status = host.querySelector('.global-drop[role="status"]');
    expect(status).toBeTruthy();
    expect(status?.textContent).toContain("Yükleniyor");

    await act(async () => {
      resolveUpload([makeMeta(uploadedFiles[0], "img-42")]);
      await new Promise((r) => setTimeout(r, 0));
    });

    expect(host.querySelector(".global-drop")).toBeNull();
    expect(navigateMock).toHaveBeenCalledWith("donustur", { dosya: ["img-42"] });
  });

  it("yapıştırılan tek PDF'i düzenleyicide açar", async () => {
    uploadMock.mockImplementationOnce(async (files: File[]) => [makeMeta(files[0], "pdf-7")]);
    act(() => root.render(<GlobalDropOverlay section="isler" />));

    await act(async () => {
      dispatchPaste(window, [new File(["%PDF"], "ders.pdf", { type: "application/pdf" })]);
      await new Promise((r) => setTimeout(r, 0));
    });

    expect(navigateMock).toHaveBeenCalledWith("duzenle/pdf-7", undefined);
  });

  it("input, textarea, select veya contenteditable odaktayken genel yapıştırmayı atlar", async () => {
    act(() => root.render(<GlobalDropOverlay section="araclar" />));

    for (const tag of ["input", "textarea", "select"] as const) {
      const el = document.createElement(tag);
      document.body.append(el);
      el.focus();
      const evt = dispatchPaste(el, [new File(["img"], "image.png", { type: "image/png" })]);
      expect(evt.defaultPrevented).toBe(false);
      el.remove();
    }

    const editable = document.createElement("div");
    editable.setAttribute("contenteditable", "true");
    document.body.append(editable);
    const evt = dispatchPaste(editable, [new File(["img"], "image.png", { type: "image/png" })]);
    expect(evt.defaultPrevented).toBe(false);
    editable.remove();

    expect(uploadMock).not.toHaveBeenCalled();
  });

  it("Markdown ekranında (özel paste işleyicisi olan ekranda) genel yapıştırmayı atlar", () => {
    act(() => root.render(<GlobalDropOverlay section="md" />));
    const evt = dispatchPaste(window, [new File(["img"], "image.png", { type: "image/png" })]);
    expect(evt.defaultPrevented).toBe(false);
    expect(uploadMock).not.toHaveBeenCalled();
  });

  it("panoda metin de varsa genel yapıştırma dosya yüklemez", () => {
    act(() => root.render(<GlobalDropOverlay section="araclar" />));
    const evt = dispatchPaste(window, [new File(["img"], "image.png", { type: "image/png" })], true, "Hücre metni");
    expect(evt.defaultPrevented).toBe(false);
    expect(uploadMock).not.toHaveBeenCalled();
  });

  it("yükleme sürerken ikinci yapıştırma sessizce yutulmaz, bildirim gösterilir", async () => {
    toastInfoMock.mockReset();
    uploadMock.mockImplementationOnce(() => new Promise<FileMeta[]>(() => undefined));
    act(() => root.render(<GlobalDropOverlay section="araclar" />));
    await act(async () => {
      dispatchPaste(window, [new File(["img"], "image.png", { type: "image/png" })]);
    });
    await act(async () => {
      dispatchPaste(window, [new File(["img2"], "image.png", { type: "image/png" })]);
    });
    expect(uploadMock).toHaveBeenCalledTimes(1);
    expect(toastInfoMock).toHaveBeenCalledWith(expect.stringContaining("hâlâ yükleniyor"));
  });

  it("dosya içermeyen düz metin yapıştırmasına karışmaz", () => {
    act(() => root.render(<GlobalDropOverlay section="araclar" />));
    const evt = dispatchPaste(window, []);
    expect(evt.defaultPrevented).toBe(false);
    expect(uploadMock).not.toHaveBeenCalled();
  });
});

describe("Araç ekranında kutunun dışına bırakma ve yapıştırma", () => {
  let host: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    uploadMock.mockReset();
    navigateMock.mockReset();
    toastInfoMock.mockReset();
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });
  afterEach(() => {
    act(() => root.unmount());
    host.remove();
  });

  function drag(type: "dragover" | "drop", target: EventTarget, files: File[]): Event {
    const evt = new Event(type, { bubbles: true, cancelable: true });
    Object.defineProperty(evt, "dataTransfer", { value: { types: ["Files"], files, dropEffect: "" } });
    target.dispatchEvent(evt);
    return evt;
  }
  const pdf = () => new File(["%PDF"], "ders.pdf", { type: "application/pdf" });
  const tick = () => new Promise((r) => setTimeout(r, 0));

  function renderTool(onAdd: (f: FileMeta[]) => void, multiple = true, extra?: React.ReactNode) {
    act(() =>
      root.render(
        <>
          <h1>Sıkıştır</h1>
          <FilePicker accept=".pdf" kind="pdf" multiple={multiple} title="PDF bırak" onAdd={onAdd} />
          {extra}
          <GlobalDropOverlay section="sikistir" />
        </>,
      ),
    );
  }

  it("kutunun dışına bırakılan dosya tarayıcıda açılmaz, aracın listesine girer", async () => {
    const onAdd = vi.fn();
    uploadMock.mockImplementationOnce(async (files: File[]) => [makeMeta(files[0], "p1")]);
    renderTool(onAdd);
    const h1 = host.querySelector("h1")!;
    await act(async () => {
      expect(drag("dragover", h1, [pdf()]).defaultPrevented).toBe(true);
      expect(drag("drop", h1, [pdf()]).defaultPrevented).toBe(true);
      await tick();
    });
    expect(onAdd).toHaveBeenCalledTimes(1);
    expect(onAdd.mock.calls[0][0][0].id).toBe("p1");
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("kutunun içine bırakılan dosya iki kez yüklenmez", async () => {
    uploadMock.mockImplementation(async (files: File[]) => [makeMeta(files[0], "p1")]);
    renderTool(vi.fn());
    await act(async () => {
      drag("drop", host.querySelector(".dropzone")!, [pdf()]);
      await tick();
    });
    expect(uploadMock).toHaveBeenCalledTimes(1);
  });

  it("yapıştırılan dosya ekranı değiştirmez; tek dosyalık araç yalnız ilkini alır", async () => {
    const onAdd = vi.fn();
    uploadMock.mockImplementationOnce(async (files: File[]) => files.map((f, i) => makeMeta(f, `p${i}`)));
    renderTool(onAdd, false);
    await act(async () => {
      expect(dispatchPaste(window, [pdf(), pdf()]).defaultPrevented).toBe(true);
      await tick();
    });
    expect(uploadMock.mock.calls[0][0]).toHaveLength(1);
    expect(onAdd).toHaveBeenCalledTimes(1);
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("yan dosya kutusu (filigran resmi) ana seçim yerine geçmez", async () => {
    const onAdd = vi.fn();
    const onImage = vi.fn();
    uploadMock.mockImplementationOnce(async (files: File[]) => [makeMeta(files[0], "p1")]);
    renderTool(onAdd, true, <FilePicker accept=".png" kind="image" secondary title="Resim" onAdd={onImage} />);
    await act(async () => {
      drag("drop", host.querySelector("h1")!, [pdf()]);
      await tick();
    });
    expect(onAdd).toHaveBeenCalledTimes(1);
    expect(onImage).not.toHaveBeenCalled();
  });

  it("alacak kutu yoksa dosya yüklenmez, nedeni söylenir ve ekran kalır", async () => {
    act(() => root.render(<GlobalDropOverlay section="sikistir" />));
    await act(async () => {
      expect(drag("drop", document.body, [pdf()]).defaultPrevented).toBe(true);
      expect(dispatchPaste(window, [pdf()]).defaultPrevented).toBe(true);
      await tick();
    });
    expect(uploadMock).not.toHaveBeenCalled();
    expect(navigateMock).not.toHaveBeenCalled();
    expect(toastInfoMock).toHaveBeenCalledTimes(2);
  });

  it("pencerede sürüklenen dosya olmayan şeye (sayfa taşıma) karışmaz", () => {
    renderTool(vi.fn());
    const evt = new Event("dragover", { bubbles: true, cancelable: true });
    Object.defineProperty(evt, "dataTransfer", { value: { types: ["text/plain"], files: [] } });
    host.dispatchEvent(evt);
    expect(evt.defaultPrevented).toBe(false);
  });
});

describe("Markdown metin alanına resim yapıştırma", () => {
  let host: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    uploadMock.mockReset();
    mdPreviewMock.mockClear();
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
  });

  it("resim yapıştırıldığında ek olarak yükler ve imleç konumuna ![[<ad>]] ekler", async () => {
    uploadMock.mockImplementationOnce(async (files: File[]) => [makeMeta(files[0], "ek-1")]);

    await act(async () => {
      root.render(<Markdown route={{ path: ["md"], query: new URLSearchParams() }} engines={null} />);
    });

    const startBtn = [...host.querySelectorAll<HTMLButtonElement>("button")].find((b) =>
      b.textContent?.includes("boş bir notla başla"),
    )!;
    await act(async () => startBtn.click());

    const textarea = host.querySelector<HTMLTextAreaElement>("textarea.md-editor")!;
    expect(textarea).toBeTruthy();

    // Metnin ortasına imleci koy.
    const cursorPos = textarea.value.indexOf("# Başlık");
    textarea.focus();
    textarea.setSelectionRange(cursorPos, cursorPos);

    await act(async () => {
      const evt = dispatchPaste(textarea, [new File(["png"], "image.png", { type: "image/png" })]);
      expect(evt.defaultPrevented).toBe(true);
      await new Promise((r) => setTimeout(r, 0));
    });

    expect(uploadMock).toHaveBeenCalledTimes(1);
    const uploadedName = (uploadMock.mock.calls[0][0] as File[])[0].name;
    expect(uploadedName).toMatch(/^ekran-goruntusu-\d{8}-\d{6}-\d{3}\.png$/);

    expect(textarea.value.slice(cursorPos, cursorPos + uploadedName.length + 5)).toBe(`![[${uploadedName}]]`);
    expect(host.querySelector(".md-attach .chips")?.textContent).toContain(uploadedName);
  });

  async function startBlankNote(): Promise<HTMLTextAreaElement> {
    await act(async () => {
      root.render(<Markdown route={{ path: ["md"], query: new URLSearchParams() }} engines={null} />);
    });
    const startBtn = [...host.querySelectorAll<HTMLButtonElement>("button")].find((b) =>
      b.textContent?.includes("boş bir notla başla"),
    )!;
    await act(async () => startBtn.click());
    return host.querySelector<HTMLTextAreaElement>("textarea.md-editor")!;
  }

  it("panoda metin de varsa (Excel/OneNote) metin yapıştırmasına karışmaz", async () => {
    const textarea = await startBlankNote();
    textarea.focus();
    await act(async () => {
      const evt = dispatchPaste(textarea, [new File(["png"], "image.png", { type: "image/png" })], true, "A1\tB1");
      expect(evt.defaultPrevented).toBe(false);
    });
    expect(uploadMock).not.toHaveBeenCalled();
  });

  it("adı gömme sözdizimini bozan resmi güvenli adla yükler ve bağlar", async () => {
    uploadMock.mockImplementationOnce(async (files: File[]) => [makeMeta(files[0], "ek-2")]);
    const textarea = await startBlankNote();
    textarea.focus();
    textarea.setSelectionRange(0, 0);
    await act(async () => {
      dispatchPaste(textarea, [new File(["png"], "plan]]|v2#.png", { type: "image/png" })]);
      await new Promise((r) => setTimeout(r, 0));
    });
    const uploadedName = (uploadMock.mock.calls[0][0] as File[])[0].name;
    expect(uploadedName).toBe("plan-v2-.png");
    expect(textarea.value.startsWith("![[plan-v2-.png]]")).toBe(true);
  });

  it("yükleme sürerken başka not açılırsa bağlantıyı yeni nota eklemez", async () => {
    toastInfoMock.mockReset();
    let resolveUpload!: (metas: FileMeta[]) => void;
    let uploaded: File[] = [];
    uploadMock.mockImplementationOnce((files: File[]) => {
      uploaded = files;
      return new Promise<FileMeta[]>((resolve) => {
        resolveUpload = resolve;
      });
    });
    const other = { ...makeMeta(new File(["x"], "diger.md"), "n2"), kind: "markdown" as const };
    fileMock.mockResolvedValue(other);
    textMock.mockResolvedValue({ text: "# Diğer not\n", note: null });

    const textarea = await startBlankNote();
    textarea.focus();
    await act(async () => {
      dispatchPaste(textarea, [new File(["png"], "image.png", { type: "image/png" })]);
    });
    // Yükleme sürerken başka not açıldı.
    await act(async () => {
      root.render(
        <Markdown route={{ path: ["md"], query: new URLSearchParams({ dosya: "n2" }) }} engines={null} />,
      );
      await new Promise((r) => setTimeout(r, 0));
    });
    const editor = host.querySelector<HTMLTextAreaElement>("textarea.md-editor")!;
    expect(editor.value).toBe("# Diğer not\n");

    await act(async () => {
      resolveUpload([makeMeta(uploaded[0], "ek-3")]);
      await new Promise((r) => setTimeout(r, 0));
    });
    expect(editor.value).toBe("# Diğer not\n");
    expect(editor.value).not.toContain("![[");
    expect(toastInfoMock).toHaveBeenCalledWith(expect.stringContaining("başka bir not"));
  });
});
