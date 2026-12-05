import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { FileKind, FileMeta } from "../api";
import type { EditorObj, ShapeObj } from "../editor/model";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function makeMeta(id: string, name: string, kind: FileKind, page_count: number | null = 1): FileMeta {
  return {
    id,
    name,
    kind,
    created: 1,
    updated: 1,
    source: "upload",
    versions: [],
    version: 1,
    size: 100,
    page_count,
    pinned: false,
    encrypted: false,
    job_id: null,
    tag: null,
  };
}

let uploadResult: FileMeta[] = [];
let latestCanvasProps: {
  objects: EditorObj[];
  onCreate: (o: EditorObj) => void;
  onSelect: (id: string | null) => void;
} | null = null;

const fakeDoc = { numPages: 1, getPage: vi.fn() };

vi.mock("../api", async (orig) => ({
  ...(await orig<typeof import("../api")>()),
  api: {
    file: vi.fn(async (id: string): Promise<FileMeta> => makeMeta(id, "test.pdf", "pdf", 1)),
    fonts: vi.fn(async () => [{ key: "noto-sans", name: "Noto Sans", bold: true }]),
    rawUrl: (id: string) => `/api/files/${id}/raw`,
    downloadUrl: (id: string) => `/api/files/${id}/download`,
    undo: vi.fn(async () => undefined),
  },
}));

vi.mock("../fonts", () => ({
  FONT_CSS: { "noto-sans": "sans-serif" },
  loadBundledFonts: vi.fn(async () => undefined),
}));

vi.mock("../pdf", () => ({
  openPdf: vi.fn(async () => fakeDoc),
  forgetPdf: vi.fn(),
  thumbnail: vi.fn(async () => ""),
}));

vi.mock("../hooks", () => ({
  useJob: () => ({ job: null, error: null, running: false, start: vi.fn(), reset: vi.fn() }),
  useKeepAlive: () => undefined,
  useUpload: () => ({
    uploading: false,
    upload: vi.fn(async () => uploadResult),
  }),
}));

vi.mock("../router", () => ({
  navigate: vi.fn(),
  useLeaveGuard: () => undefined,
  useRoute: () => ({ path: ["editor"], params: {} }),
}));

vi.mock("../components/Thumb", () => ({
  default: () => <div className="thumb-box" />,
}));

vi.mock("../editor/PageCanvas", () => ({
  default: (props: {
    objects: EditorObj[];
    onCreate: (o: EditorObj) => void;
    onSelect: (id: string | null) => void;
  }) => {
    latestCanvasProps = props;
    return <div data-testid="canvas" data-count={props.objects.length} />;
  },
}));

vi.mock("../editor/SignatureDialog", () => ({
  default: () => null,
}));

const { _setLangForTest } = await import("../i18n");
const { default: Editor, sameObjFieldEdit } = await import("./Editor");

async function flush() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

describe("Editor", () => {
  let unmount: (() => void) | null = null;
  let container: HTMLDivElement | null = null;

  afterEach(() => {
    unmount?.();
    unmount = null;
    container?.remove();
    container = null;
    latestCanvasProps = null;
    uploadResult = [];
    _setLangForTest("tr");
    vi.unstubAllGlobals();
  });

  function mount(fileId: string) {
    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);
    act(() => root.render(<Editor fileId={fileId} />));
    unmount = () => act(() => root.unmount());
    return container;
  }

  it("sameObjFieldEdit yalnızca hedef nesnenin izin verilen alanları değiştiğinde true döner", () => {
    const a: EditorObj = {
      id: "o1",
      page: 0,
      kind: "rect",
      x: 10,
      y: 10,
      w: 50,
      h: 40,
      rotation: 0,
      stroke: "#d00000",
      fill: null,
      width: 2,
      opacity: 1,
    };
    const b: EditorObj = { ...a, opacity: 0.5 };
    const c: EditorObj = { ...a, stroke: "#00ff00" };
    expect(sameObjFieldEdit([a], [b], "o1", ["opacity"])).toBe(true);
    expect(sameObjFieldEdit([a], [c], "o1", ["opacity"])).toBe(false);
    expect(sameObjFieldEdit([a], [c], "o1", ["stroke"])).toBe(true);
  });

  it("opaklık kaydırıcısı ve renk seçici sürüklemeleri tek geri alma adımında birleşir", async () => {
    const el = mount("pdf1");
    await flush();

    const rect: EditorObj = {
      id: "r1",
      page: 0,
      kind: "rect",
      x: 10,
      y: 20,
      w: 100,
      h: 50,
      rotation: 0,
      stroke: "#d00000",
      fill: null,
      width: 2,
      opacity: 1,
    };
    act(() => latestCanvasProps!.onCreate(rect));

    const range = el.querySelector<HTMLInputElement>('input[type="range"]')!;
    const color = el.querySelector<HTMLInputElement>('input[type="color"]')!;
    const nativeInputSetter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;

    // 10 kez opaklık kaydırıcısı değiştir.
    for (let i = 1; i <= 10; i++) {
      act(() => {
        nativeInputSetter.call(range, String(Number((1 - i * 0.05).toFixed(2))));
        range.dispatchEvent(new Event("input", { bubbles: true }));
        range.dispatchEvent(new Event("change", { bubbles: true }));
      });
    }
    expect((latestCanvasProps!.objects[0] as ShapeObj).opacity).toBe(0.5);

    // 8 kez renk seçici sürükle.
    for (let i = 1; i <= 8; i++) {
      act(() => {
        nativeInputSetter.call(color, `#${i.toString(16).padStart(6, "0")}`);
        color.dispatchEvent(new Event("input", { bubbles: true }));
        color.dispatchEvent(new Event("change", { bubbles: true }));
      });
    }
    expect((latestCanvasProps!.objects[0] as ShapeObj).stroke).toBe("#000008");

    const undoBtn = Array.from(el.querySelectorAll("button")).find((b) => b.textContent?.trim() === "Geri")!;

    // 1. Geri: tüm renk sürüklemesi tek adımda geri alınır.
    act(() => undoBtn.click());
    expect((latestCanvasProps!.objects[0] as ShapeObj).stroke).toBe("#d00000");
    expect((latestCanvasProps!.objects[0] as ShapeObj).opacity).toBe(0.5);

    // 2. Geri: tüm opaklık sürüklemesi tek adımda geri alınır.
    act(() => undoBtn.click());
    expect((latestCanvasProps!.objects[0] as ShapeObj).opacity).toBe(1);

    // 3. Geri: nesnenin kendisi silinir.
    act(() => undoBtn.click());
    expect(latestCanvasProps!.objects).toHaveLength(0);
  });

  it("placeImage beklerken eklenen nesneleri ezmez ve resim olmayan dosyada çevrilmiş hata gösterir", async () => {
    let triggerImageLoad: (() => void) | null = null;
    class FakeImage {
      naturalWidth = 200;
      naturalHeight = 100;
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      set src(_v: string) {
        triggerImageLoad = () => this.onload?.();
      }
    }
    vi.stubGlobal("Image", FakeImage);

    _setLangForTest("en");
    const el = mount("pdf1");
    await flush();

    // Resim olmayan dosya -> İngilizce çevrilmiş hata mesajı.
    uploadResult = [makeMeta("bad", "not-img.txt", "pdf", null)];
    const input = el.querySelector<HTMLInputElement>('input[type="file"]')!;
    act(() => {
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await flush();
    expect(el.querySelector('[role="alert"]')?.textContent).toContain("'not-img.txt' is not an image.");

    // Resim yüklemesini başlat, yükleme bitmeden başka nesne ekle.
    uploadResult = [makeMeta("img1", "foto.png", "image", null)];
    act(() => {
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await flush();
    expect(triggerImageLoad).not.toBeNull();

    // Resim henüz yüklenmeden kullanıcı dikdörtgen çiziyor.
    act(() =>
      latestCanvasProps!.onCreate({
        id: "r-concurrent",
        page: 0,
        kind: "rect",
        x: 5,
        y: 5,
        w: 40,
        h: 40,
        rotation: 0,
        stroke: "#000000",
        fill: null,
        width: 1,
        opacity: 1,
      }),
    );
    expect(latestCanvasProps!.objects).toHaveLength(1);

    // Şimdi resim yüklemesi tamamlanıyor -> iki nesne de korunmalı.
    await act(async () => {
      triggerImageLoad!();
      await Promise.resolve();
    });
    expect(latestCanvasProps!.objects).toHaveLength(2);
    expect(latestCanvasProps!.objects.map((o) => o.kind)).toEqual(["rect", "image"]);
  });

  it("klavye dinleyicisi renderlarda tekrar kurulmaz", async () => {
    const addSpy = vi.spyOn(window, "addEventListener");
    const removeSpy = vi.spyOn(window, "removeEventListener");
    mount("pdf1");
    await flush();

    const adds = addSpy.mock.calls.filter(([ev]) => ev === "keydown").length;
    const removes = removeSpy.mock.calls.filter(([ev]) => ev === "keydown").length;

    act(() =>
      latestCanvasProps!.onCreate({
        id: "r2",
        page: 0,
        kind: "rect",
        x: 1,
        y: 1,
        w: 20,
        h: 20,
        rotation: 0,
        stroke: "#000",
        fill: null,
        width: 1,
        opacity: 1,
      }),
    );
    act(() => latestCanvasProps!.onSelect(null));

    expect(addSpy.mock.calls.filter(([ev]) => ev === "keydown").length).toBe(adds);
    expect(removeSpy.mock.calls.filter(([ev]) => ev === "keydown").length).toBe(removes);
  });
});
