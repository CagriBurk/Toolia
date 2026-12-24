import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FileMeta, Recipe } from "../api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// jsdom'da <dialog> yöntemleri eksik olabilir.
if (!HTMLDialogElement.prototype.showModal) {
  HTMLDialogElement.prototype.showModal = function (this: HTMLDialogElement) {
    this.setAttribute("open", "");
  };
}

const jobStartMock = vi.fn();
const jobResetMock = vi.fn();
const recipesMock = vi.fn();
const saveRecipeMock = vi.fn();
const deleteRecipeMock = vi.fn();

const SAMPLE_PDF: FileMeta = {
  id: "b".repeat(32),
  name: "notlar.pdf",
  kind: "pdf",
  created: 1,
  updated: 1,
  source: "upload",
  versions: [],
  version: 1,
  size: 4096,
  page_count: 4,
  pinned: false,
  encrypted: false,
  job_id: null,
  tag: null,
};

const BUILTIN_RECIPES: Recipe[] = [
  {
    id: "paylasima-hazirla",
    name: "Paylaşıma hazırla",
    description: "Meta verileri temizler ve paylaşım için dengeli sıkıştırır.",
    steps: [{ type: "clean_metadata" }, { type: "compress", level: "dengeli" }],
    builtin: true,
  },
  {
    id: "arsiv-belgesi",
    name: "Arşiv belgesi",
    description: "Sayfa numarası ekler, meta verileri temizler ve dengeli sıkıştırır.",
    steps: [
      { type: "page_numbers", position: "bottom-center", start: 1, skip_first: false },
      { type: "clean_metadata" },
      { type: "compress", level: "dengeli" },
    ],
    builtin: true,
  },
  {
    id: "ozel-abc123",
    name: "Benim reçetem",
    description: "Özel akış",
    steps: [{ type: "repair" }],
    builtin: false,
  },
];

const INITIAL_FILES = [SAMPLE_PDF];

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      recipes: (...args: unknown[]) => recipesMock(...args),
      saveRecipe: (...args: unknown[]) => saveRecipeMock(...args),
      deleteRecipe: (...args: unknown[]) => deleteRecipeMock(...args),
    },
  };
});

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
  useRoute: () => ({ path: ["receteler"], query: new URLSearchParams() }),
}));

const { default: Recipes } = await import("./Recipes");

describe("Recipes sayfası", () => {
  let unmount: (() => void) | null = null;
  let container: HTMLDivElement | null = null;

  beforeEach(() => {
    recipesMock.mockResolvedValue({ recipes: BUILTIN_RECIPES, local: true });
    saveRecipeMock.mockResolvedValue({
      id: "ozel-yeni",
      name: "Yeni reçete",
      description: "",
      steps: [{ type: "clean_metadata" }, { type: "compress", level: "dengeli" }],
      builtin: false,
    });
    deleteRecipeMock.mockResolvedValue({ ok: true });
  });

  afterEach(() => {
    unmount?.();
    unmount = null;
    container?.remove();
    container = null;
    jobStartMock.mockReset();
    jobResetMock.mockReset();
    recipesMock.mockReset();
    saveRecipeMock.mockReset();
    deleteRecipeMock.mockReset();
  });

  async function mount(local: boolean | null = true) {
    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);
    await act(async () => {
      root.render(
        <Recipes
          route={{ path: ["receteler"], query: new URLSearchParams() }}
          engines={null}
          local={local ?? undefined}
        />,
      );
      await Promise.resolve();
    });
    unmount = () => act(() => root.unmount());
    return container;
  }

  it("reçeteleri listeler, seçilen reçetenin adımlarını yükler ve pipeline işini başlatır", async () => {
    const el = await mount(true);

    expect(el.textContent).toContain("Paylaşıma hazırla");
    expect(el.textContent).toContain("Arşiv belgesi");
    expect(el.textContent).toContain("Benim reçetem");

    // "Arşiv belgesi" kartına tıkla → 3 adım yüklenir.
    const archiveBtn = Array.from(el.querySelectorAll<HTMLButtonElement>(".recipe-card-main")).find((b) =>
      b.textContent?.includes("Arşiv belgesi"),
    );
    expect(archiveBtn).toBeTruthy();
    act(() => archiveBtn!.click());

    const stepItems = el.querySelectorAll(".recipe-step");
    expect(stepItems.length).toBe(3);

    // Reçeteyi çalıştır.
    const runBtn = el.querySelector<HTMLButtonElement>("button.action")!;
    expect(runBtn.disabled).toBe(false);
    act(() => runBtn.click());

    expect(jobStartMock).toHaveBeenCalledTimes(1);
    expect(jobStartMock).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "pipeline",
        file: SAMPLE_PDF.id,
        recipe_name: "Arşiv belgesi",
        steps: BUILTIN_RECIPES[1].steps,
      }),
    );
  });

  it("adım ekleme, sıralama ve özel reçete kaydetme/silme işlemlerini yapar", async () => {
    const el = await mount(true);

    // Başlangıçta Paylaşıma hazırla (2 adım). Yeni adım ekle → 3 adım.
    const addBtn = Array.from(el.querySelectorAll<HTMLButtonElement>("button")).find((b) =>
      b.textContent?.includes("Adım ekle"),
    )!;
    act(() => addBtn.click());
    expect(el.querySelectorAll(".recipe-step").length).toBe(3);

    // 2. adımı yukarı taşı.
    const moveUpBtns = el.querySelectorAll<HTMLButtonElement>('button[aria-label="Adımı yukarı taşı"]');
    act(() => moveUpBtns[1].click());
    const titles = Array.from(el.querySelectorAll(".recipe-step-title")).map((s) => s.textContent);
    expect(titles[0]).toBe("Sıkıştır");

    // Özel reçeteyi sil: önce onay sorulur; Vazgeç silmez.
    const delBtn = el.querySelector<HTMLButtonElement>('button[aria-label="Benim reçetem reçetesini sil"]')!;
    act(() => delBtn.click());
    expect(deleteRecipeMock).not.toHaveBeenCalled();
    const dialog = el.querySelector("dialog.modal")!;
    expect(dialog.textContent).toContain("Reçete silinsin mi?");
    expect(dialog.textContent).toContain("Benim reçetem");
    const cancel = [...dialog.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent === "Vazgeç")!;
    act(() => cancel.click());
    expect(el.querySelector("dialog.modal")).toBeNull();
    expect(deleteRecipeMock).not.toHaveBeenCalled();

    act(() => delBtn.click());
    const confirm = el.querySelector<HTMLButtonElement>("dialog.modal button.danger")!;
    await act(async () => {
      confirm.click();
      await Promise.resolve();
    });
    expect(deleteRecipeMock).toHaveBeenCalledWith("ozel-abc123");
    expect(el.textContent).not.toContain("Benim reçetem");

    // Yeni özel reçete kaydet.
    const nameInput = el.querySelector<HTMLInputElement>('input[placeholder="Örn. Haftalık rapor paketi"]')!;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    act(() => {
      setter.call(nameInput, "Yeni reçete");
      nameInput.dispatchEvent(new Event("input", { bubbles: true }));
    });
    const saveBtn = Array.from(el.querySelectorAll<HTMLButtonElement>("button")).find((b) =>
      b.textContent?.includes("Reçeteyi kaydet"),
    )!;
    await act(async () => {
      saveBtn.click();
      await Promise.resolve();
    });
    expect(saveRecipeMock).toHaveBeenCalledTimes(1);
    expect(el.textContent).toContain("Yeni reçete");
  });

  it("local verilmezse sunucu yanıtı gelene kadar (ve hata olursa) kaydet/sil gizlidir", async () => {
    recipesMock.mockRejectedValue(new Error("ağ yok"));
    const el = await mount(null); // App ayarları henüz gelmedi
    await act(async () => {
      await Promise.resolve();
    });
    expect(el.querySelector(".recipe-save-box")).toBeNull();
    expect(el.querySelector(".recipe-delete")).toBeNull();
    expect(el.textContent).toContain("Telefon modunda reçete kaydetme ve silme kapalıdır");
  });

  it("geç gelen reçete listesi kullanıcının değiştirdiği adımları ezmez", async () => {
    let resolveRecipes!: (v: { recipes: Recipe[]; local: boolean }) => void;
    recipesMock.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveRecipes = resolve;
        }),
    );
    const el = await mount(true);
    expect(el.querySelectorAll(".recipe-step").length).toBe(2);
    const addBtn = Array.from(el.querySelectorAll<HTMLButtonElement>("button")).find((b) =>
      b.textContent?.includes("Adım ekle"),
    )!;
    act(() => addBtn.click());
    expect(el.querySelectorAll(".recipe-step").length).toBe(3);

    await act(async () => {
      resolveRecipes({ recipes: BUILTIN_RECIPES, local: true });
      await Promise.resolve();
    });
    expect(el.textContent).toContain("Arşiv belgesi");
    expect(el.querySelectorAll(".recipe-step").length).toBe(3);
  });

  it("sayı alanı yazarken ham metni korur, odaktan çıkınca sınıra çeker", async () => {
    const el = await mount(true);
    const watermarkSelect = Array.from(el.querySelectorAll<HTMLSelectElement>("select")).find((s) =>
      Array.from(s.options).some((o) => o.value === "watermark"),
    )!;
    const selSetter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")!.set!;
    act(() => {
      selSetter.call(watermarkSelect, "watermark");
      watermarkSelect.dispatchEvent(new Event("change", { bubbles: true }));
    });
    const addBtn = Array.from(el.querySelectorAll<HTMLButtonElement>("button")).find((b) =>
      b.textContent?.includes("Adım ekle"),
    )!;
    act(() => addBtn.click());

    const opacity = Array.from(el.querySelectorAll<HTMLLabelElement>("label.field"))
      .find((l) => l.textContent?.includes("Opaklık"))!
      .querySelector<HTMLInputElement>("input")!;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    const type = (v: string) =>
      act(() => {
        setter.call(opacity, v);
        opacity.dispatchEvent(new Event("input", { bubbles: true }));
      });

    // "0" aralık dışı (en az 0,05) ama yazarken 0,05'e atlamaz.
    type("0");
    expect(opacity.value).toBe("0");
    type("0.5");
    expect(opacity.value).toBe("0.5");
    type("7");
    expect(opacity.value).toBe("7");
    act(() => {
      opacity.focus();
      opacity.blur();
    });
    expect(opacity.value).toBe("1");
  });

  it("telefon modunda (local=false) kaydetme ve silme denetimlerini gizler", async () => {
    recipesMock.mockResolvedValue({ recipes: BUILTIN_RECIPES, local: false });
    const el = await mount(false);

    expect(el.textContent).toContain("Telefon modunda reçete kaydetme ve silme kapalıdır");
    expect(el.querySelector(".recipe-save-box")).toBeNull();
    expect(el.querySelector(".recipe-delete")).toBeNull();
    // Çalıştırma yine açık.
    const runBtn = el.querySelector<HTMLButtonElement>("button.action")!;
    expect(runBtn.disabled).toBe(false);
  });
});
