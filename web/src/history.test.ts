import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it } from "vitest";
import { createHistoryState, historyReducer, useHistory, type HistoryResult } from "./history";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function mountHistory<T>(initial: T, limit?: number) {
  let latest!: HistoryResult<T>;
  function Harness() {
    latest = useHistory(initial, limit !== undefined ? { limit } : undefined);
    return null;
  }
  const container = document.createElement("div");
  const root = createRoot(container);
  act(() => root.render(createElement(Harness)));
  return {
    get current() {
      return latest;
    },
    unmount: () => act(() => root.unmount()),
  };
}

describe("useHistory", () => {
  it("temel commit, undo, redo ve reset akışı", () => {
    const h = mountHistory<string[]>(["a"]);
    expect(h.current.current).toEqual(["a"]);
    expect(h.current.canUndo).toBe(false);
    expect(h.current.canRedo).toBe(false);

    act(() => h.current.commit(["a", "b"]));
    expect(h.current.current).toEqual(["a", "b"]);
    expect(h.current.canUndo).toBe(true);
    expect(h.current.canRedo).toBe(false);

    act(() => h.current.commit((prev) => [...prev, "c"]));
    expect(h.current.current).toEqual(["a", "b", "c"]);

    act(() => h.current.undo());
    expect(h.current.current).toEqual(["a", "b"]);
    expect(h.current.canUndo).toBe(true);
    expect(h.current.canRedo).toBe(true);

    act(() => h.current.undo());
    expect(h.current.current).toEqual(["a"]);
    expect(h.current.canUndo).toBe(false);
    expect(h.current.canRedo).toBe(true);

    // Boş yığında undo zararsızdır.
    act(() => h.current.undo());
    expect(h.current.current).toEqual(["a"]);

    act(() => h.current.redo());
    expect(h.current.current).toEqual(["a", "b"]);

    // Yeni commit future yığınını temizler.
    act(() => h.current.commit(["a", "b", "d"]));
    expect(h.current.canRedo).toBe(false);
    expect(h.current.current).toEqual(["a", "b", "d"]);

    // Reset geçmişi ve geleceği temizler.
    act(() => h.current.reset(["x"]));
    expect(h.current.current).toEqual(["x"]);
    expect(h.current.canUndo).toBe(false);
    expect(h.current.canRedo).toBe(false);

    h.unmount();
  });

  it("aynı turda art arda fonksiyonel güncellemelerde eski değerin üstüne yazmaz", () => {
    const h = mountHistory<number[]>([1]);
    act(() => {
      h.current.commit((prev) => [...prev, 2]);
      h.current.commit((prev) => [...prev, 3]);
    });
    expect(h.current.current).toEqual([1, 2, 3]);
    act(() => h.current.undo());
    expect(h.current.current).toEqual([1, 2]);
    act(() => h.current.undo());
    expect(h.current.current).toEqual([1]);
    h.unmount();
  });

  it("aynı referansla yapılan no-op commit geçmişi kirletmez ve future yığınını silmez", () => {
    const arr = ["a"];
    const h = mountHistory(arr);
    act(() => h.current.commit(["b"]));
    act(() => h.current.undo());
    expect(h.current.canRedo).toBe(true);

    act(() => h.current.commit((prev) => prev));
    expect(h.current.canUndo).toBe(false);
    expect(h.current.canRedo).toBe(true);
    h.unmount();
  });

  it("limit sınırını (100 ve özel limit) korur", () => {
    const h = mountHistory(0, 3);
    act(() => {
      h.current.commit(1);
      h.current.commit(2);
      h.current.commit(3);
      h.current.commit(4);
      h.current.commit(5);
    });
    expect(h.current.current).toBe(5);

    const steps: number[] = [];
    while (h.current.canUndo) {
      act(() => h.current.undo());
      steps.push(h.current.current);
    }
    expect(steps).toEqual([4, 3, 2]);
    h.unmount();
  });

  it("limit=1 olduğunda yalnızca son 1 adımı saklar", () => {
    let s = createHistoryState(0);
    s = historyReducer(s, { type: "commit", next: 1, limit: 1 });
    s = historyReducer(s, { type: "commit", next: 2, limit: 1 });
    expect(s.past).toEqual([1]);
    expect(s.current).toBe(2);
  });

  it("coalesce ile sürekli opaklık/renk/metin değişimlerini tek geri alma adımında birleştirir", () => {
    interface Box {
      id: string;
      x: number;
      opacity: number;
      color: string;
    }
    const onlyOpacity = (a: Box, b: Box) =>
      a.id === b.id && a.x === b.x && a.color === b.color && a.opacity !== b.opacity;
    const onlyColor = (a: Box, b: Box) =>
      a.id === b.id && a.x === b.x && a.opacity === b.opacity && a.color !== b.color;

    const h = mountHistory<Box>({ id: "1", x: 0, opacity: 1, color: "#000000" });

    // Önce taşıma (coalesce yok): ayrı adım.
    act(() => h.current.commit((p) => ({ ...p, x: 20 })));

    // 25 kez opaklık kaydırıcısı sürüklemesi -> tek geri alma adımı olmalı.
    for (let i = 1; i <= 25; i++) {
      const opacity = Number((1 - i * 0.02).toFixed(2));
      act(() => h.current.commit((p) => ({ ...p, opacity }), { coalesce: onlyOpacity }));
    }
    expect(h.current.current.opacity).toBe(0.5);

    // 15 kez renk seçici sürüklemesi -> opaklıktan ayrı, kendi içinde tek adım olmalı.
    for (let i = 1; i <= 15; i++) {
      const color = `#${i.toString(16).padStart(6, "0")}`;
      act(() => h.current.commit((p) => ({ ...p, color }), { coalesce: onlyColor }));
    }
    expect(h.current.current.color).toBe("#00000f");

    // 1. geri alma: renk sürüklemesinin tamamını geri alır.
    act(() => h.current.undo());
    expect(h.current.current).toEqual({ id: "1", x: 20, opacity: 0.5, color: "#000000" });

    // 2. geri alma: opaklık sürüklemesinin tamamını geri alır, taşımayı korur.
    act(() => h.current.undo());
    expect(h.current.current).toEqual({ id: "1", x: 20, opacity: 1, color: "#000000" });

    // 3. geri alma: taşımayı geri alır.
    act(() => h.current.undo());
    expect(h.current.current).toEqual({ id: "1", x: 0, opacity: 1, color: "#000000" });
    expect(h.current.canUndo).toBe(false);

    h.unmount();
  });

  it("undo sonrası yapılan yeni coalesce işlemi önceki geri alınan adımı ezmez", () => {
    const sameText = (a: { text: string }, b: { text: string }) => a.text !== b.text;
    const h = mountHistory({ text: "" });
    act(() => h.current.commit({ text: "a" }, { coalesce: sameText }));
    act(() => h.current.commit({ text: "ab" }, { coalesce: sameText }));
    act(() => h.current.commit({ text: "abc" })); // coalesce'siz ayırıcı
    act(() => h.current.undo()); // { text: "ab" }
    expect(h.current.current).toEqual({ text: "ab" });

    // Undo sonrası yazma yeni adım açmalı.
    act(() => h.current.commit({ text: "ab!" }, { coalesce: sameText }));
    act(() => h.current.commit({ text: "ab!!" }, { coalesce: sameText }));

    act(() => h.current.undo());
    expect(h.current.current).toEqual({ text: "ab" });
    act(() => h.current.undo());
    expect(h.current.current).toEqual({ text: "" });
    h.unmount();
  });

  it("geri döndürülen callback referansları renderlar arasında stabildir", () => {
    const h = mountHistory(0);
    const { commit, undo, redo, reset } = h.current;
    act(() => h.current.commit(1));
    expect(h.current.commit).toBe(commit);
    expect(h.current.undo).toBe(undo);
    expect(h.current.redo).toBe(redo);
    expect(h.current.reset).toBe(reset);
    h.unmount();
  });
});
