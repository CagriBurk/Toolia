import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FileMeta, Job } from "../api";
import { navigate, useRoute } from "../router";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const MB = 1024 * 1024;
const meta = (id: string, size: number): FileMeta => ({
  id, name: `${id}.pdf`, size, kind: "pdf", page_count: 3, encrypted: false, version: 1, versions: [],
  created: 0, updated: 0, source: "upload", pinned: false, job_id: null, tag: null,
});
const store: Record<string, FileMeta> = { a: meta("a", 10 * MB), b: meta("b", 90 * MB) };
const uploadMock = vi.fn(async (_files: File[]) => [store.b]);

vi.mock("../api", async (orig) => {
  const real = await orig<typeof import("../api")>();
  return {
    ...real,
    api: {
      ...real.api,
      upload: uploadMock,
      file: async (id: string) => {
        if (!store[id]) throw new Error("Dosya bulunamadı");
        return store[id];
      },
      submitJob: async (): Promise<Job> => ({
        id: "j1", type: "compress", status: "bitti", created: 0, started: null, finished: null, progress: 1,
        message: "", outputs: ["c"], warnings: [], error: null, request: {}, files: [meta("c", 5 * MB)],
      }),
    },
    watchJob: () => () => undefined,
  };
});

const { default: Compress } = await import("./Compress");
function Screen() {
  return <Compress route={useRoute()} />;
}

describe("Sıkıştır ekranı", () => {
  let host: HTMLDivElement;
  let root: Root;
  const tick = () => act(async () => void (await new Promise((r) => setTimeout(r, 0))));
  const open = async (ids: string[]) => {
    act(() => navigate("sikistir", { dosya: ids }));
    await act(async () => root.render(<Screen />));
    await tick();
  };
  const add = async () => {
    const input = host.querySelector<HTMLInputElement>("input[type=file]")!;
    Object.defineProperty(input, "files", { value: [new File(["x"], "b.pdf")], configurable: true });
    await act(async () => void input.dispatchEvent(new Event("change", { bubbles: true })));
    await tick();
  };
  const names = () => [...host.querySelectorAll(".file-list .file-name")].map((e) => e.textContent);

  beforeEach(() => {
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });
  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    navigate("araclar", undefined, { force: true });
  });

  it("kazanç işin kendi dosyalarına göre kalır; sonradan eklenen dosya onu değiştirmez", async () => {
    await open(["a"]);
    await act(async () => host.querySelector<HTMLButtonElement>("button.action")!.click());
    await tick();
    expect(host.querySelector(".savings-pct")?.textContent).toBe("-%50");
    await add();
    expect(names()).toEqual(["a.pdf", "b.pdf"]);
    expect(host.querySelector(".savings-pct")?.textContent).toBe("-%50");
  });

  it("eklenen ve çıkarılan dosya adrese yazılır (yenilemede seçim kaybolmaz)", async () => {
    await open(["a"]);
    await add();
    expect(window.location.hash).toBe("#/sikistir?dosya=a%2Cb");
    expect(names()).toEqual(["a.pdf", "b.pdf"]);
    await act(async () => host.querySelector<HTMLButtonElement>(".file-list button")!.click());
    expect(window.location.hash).toBe("#/sikistir?dosya=b");
    await act(async () => host.querySelector<HTMLButtonElement>(".file-list button")!.click());
    expect(window.location.hash).toBe("#/sikistir");
  });

  it("adresteki dosyalardan biri silinmişse sağlam olan açılır, sonuç da görünür", async () => {
    await open(["a", "yok"]);
    expect(names()).toEqual(["a.pdf"]);
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("bulunamadı");
    await act(async () => host.querySelector<HTMLButtonElement>("button.action")!.click());
    await tick();
    expect(host.querySelector(".savings-pct")).toBeTruthy();
  });
});
