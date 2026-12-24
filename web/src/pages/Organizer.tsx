import {
  closestCenter,
  DndContext,
  DragOverlay,
  PointerSensor,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragStartEvent,
} from "@dnd-kit/core";
import {
  arrayMove,
  rectSortingStrategy,
  SortableContext,
  useSortable,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import {
  ArrowDownUp,
  Check,
  Download,
  FilePlus2,
  History,
  PenLine,
  Plus,
  Redo2,
  RotateCcw,
  RotateCw,
  Save,
  Trash2,
  Undo2,
} from "lucide-react";
import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api, errorMessage, type FileMeta } from "../api";
import DropZone from "../components/DropZone";
import Icon from "../components/Icon";
import JobPanel from "../components/JobPanel";
import Modal from "../components/Modal";
import PageHeader from "../components/PageHeader";
import PasswordDialog from "../components/PasswordDialog";
import Thumb from "../components/Thumb";
import { useHistory } from "../history";
import { useJob, useKeepAlive, useUpload } from "../hooks";
import { useFileSink } from "../sink";
import { t } from "../i18n";
import { columnsOf, focusAfterDelete, moveSelected, nextIndex, rangeKeys } from "../organizer";
import { passwords } from "../passwords";
import { forgetPdf } from "../pdf";
import { navigate, useLeaveGuard } from "../router";
import { ACCEPT } from "../tools";

interface Item {
  key: string;
  file?: string;
  page: number;
  rotate: number;
  blank?: boolean;
}

// Kaynak dosya renkleri (birden çok PDF birleşince sayfanın nereden geldiği).
const COLORS = ["var(--g1-fg)", "var(--g3-fg)", "var(--g4-fg)", "var(--g2-fg)", "var(--bad)"];
const VIRTUAL_THRESHOLD = 80;
const DEFAULT_COLS = 4;
const DEFAULT_ROW_STRIDE = 252;
const OVERSCAN_ROWS = 4;

let seq = 0;
const newKey = () => `p${++seq}`;

function pagesOf(meta: FileMeta): Item[] {
  return Array.from({ length: meta.page_count ?? 0 }, (_, page) => ({ key: newKey(), file: meta.id, page, rotate: 0 }));
}

function insertIndex(list: Item[], sel: Set<string>): number {
  const idx = list.reduce((m, it, i) => (sel.has(it.key) ? i : m), -1);
  return idx === -1 ? list.length : idx + 1;
}

export default function Organizer({ fileId }: { fileId?: string }) {
  const [base, setBase] = useState<FileMeta | null>(null);
  const [sources, setSources] = useState<Record<string, FileMeta>>({});
  const {
    current: items,
    canUndo,
    canRedo,
    commit,
    undo,
    redo,
    reset: resetHistory,
  } = useHistory<Item[]>([], { limit: 100 });
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [anchor, setAnchor] = useState<string | null>(null);
  // Klavye: odaktaki sayfa (tek sekme durağı) ve ekran okuyucuya duyurulan son işlem.
  const [focusKey, setFocusKey] = useState<string | null>(null);
  const [announce, setAnnounce] = useState("");
  const wantFocus = useRef(false);
  const grid = useRef<HTMLUListElement>(null);
  const [locked, setLocked] = useState<FileMeta | null>(null); // şifre bekleyen dosya
  const pendingUnlock = useRef<((ok: boolean) => void) | null>(null);
  const [preview, setPreview] = useState<Item | null>(null);
  const [dragging, setDragging] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [noText, setNoText] = useState(false);
  const [gridMetrics, setGridMetrics] = useState({ cols: DEFAULT_COLS, rowStride: DEFAULT_ROW_STRIDE });
  const [rowWindow, setRowWindow] = useState({ startRow: 0, endRow: 12 });
  const addInput = useRef<HTMLInputElement>(null);
  const { upload, uploading, progress } = useUpload({ toastErrors: true });
  const saveJob = useJob();
  const dirty = canUndo;
  const isVirtualized = items.length > VIRTUAL_THRESHOLD;

  // Asenkron işlemler ve stabil karo geri çağrıları her zaman en güncel durumu okur.
  const itemsRef = useRef(items);
  const selectedRef = useRef(selected);
  const anchorRef = useRef(anchor);
  const gridMetricsRef = useRef(gridMetrics);
  const rowWindowRef = useRef(rowWindow);
  const isVirtualizedRef = useRef(isVirtualized);

  useLayoutEffect(() => {
    itemsRef.current = items;
    selectedRef.current = selected;
    anchorRef.current = anchor;
    gridMetricsRef.current = gridMetrics;
    rowWindowRef.current = rowWindow;
    isVirtualizedRef.current = isVirtualized;
  });

  // Şifreli dosyada şifre sorar; doğru girilene ya da vazgeçilene kadar bekler.
  const unlock = useCallback(
    (meta: FileMeta) =>
      new Promise<boolean>((resolve) => {
        if (!meta.encrypted || passwords.get(meta.id)) return resolve(true);
        pendingUnlock.current = resolve;
        setLocked(meta);
      }),
    [],
  );

  const withPageCount = useCallback(
    async (meta: FileMeta): Promise<FileMeta | null> => {
      if (!(await unlock(meta))) return null;
      if (meta.page_count == null) {
        const r = await api.checkPassword(meta.id, passwords.get(meta.id) ?? "");
        return { ...meta, page_count: r.page_count };
      }
      return meta;
    },
    [unlock],
  );

  const load = useCallback(
    async (id: string) => {
      setError(null);
      try {
        const meta = await api.file(id);
        if (meta.kind !== "pdf") throw new Error(t("'{name}' bir PDF değil.", { name: meta.name }));
        const ready = await withPageCount(meta);
        if (!ready) return navigate("araclar");
        setBase(ready);
        setNoText(false);
        if (!ready.encrypted) {
          api
            .info(ready.id)
            .then((i) => setNoText(i.has_text === false))
            .catch(() => undefined);
        }
        setSources({ [ready.id]: ready });
        resetHistory(pagesOf(ready));
        setSelected(new Set());
        setAnchor(null);
        setFocusKey(null);
        setRowWindow({ startRow: 0, endRow: 12 });
      } catch (e) {
        setError(errorMessage(e));
      }
    },
    [resetHistory, withPageCount],
  );

  useEffect(() => {
    if (fileId) void load(fileId);
  }, [fileId, load]);

  // Kaydedilmemiş değişiklik: başka ekrana geçerken ve sekmeyi kapatırken sorulur.
  useLeaveGuard(dirty);
  useKeepAlive(Object.keys(sources)); // açıkken otomatik temizlik silmesin

  // Büyük PDF'lerde görünür satır penceresi: sütun sayısı ve satır yüksekliğini DOM'dan ölçer.
  const measureGrid = useCallback(() => {
    const ul = grid.current;
    if (!ul) return;
    const style = window.getComputedStyle(ul);
    const templateCols = style.gridTemplateColumns
      .trim()
      .split(/\s+/)
      .filter((s) => s && s !== "none").length;
    const gap = parseFloat(style.rowGap) || 16;
    const firstTile = ul.querySelector<HTMLElement>(".page-tile");
    const tileHeight = firstTile?.offsetHeight || 0;
    const tops = Array.from(ul.children).map((c) => (c as HTMLElement).offsetTop);
    const measuredCols =
      templateCols > 0
        ? templateCols
        : tops.length > 0 && ul.clientWidth > 0
          ? columnsOf(tops)
          : ul.clientWidth > 0
            ? Math.max(1, Math.floor((ul.clientWidth + gap) / (164 + gap)))
            : DEFAULT_COLS;
    const measuredStride = tileHeight > 0 ? tileHeight + gap : DEFAULT_ROW_STRIDE;
    setGridMetrics((prev) =>
      prev.cols === measuredCols && Math.abs(prev.rowStride - measuredStride) < 2
        ? prev
        : { cols: measuredCols, rowStride: measuredStride },
    );
  }, []);

  const syncWindow = useCallback(() => {
    const ul = grid.current;
    const total = itemsRef.current.length;
    if (!ul || total <= VIRTUAL_THRESHOLD) return;
    const { cols, rowStride } = gridMetricsRef.current;
    const totalRows = Math.ceil(total / cols);
    const rect = ul.getBoundingClientRect();
    const viewH = window.innerHeight || 800;
    const viewTop = Math.max(0, -rect.top);
    const viewBottom = Math.max(0, viewH - rect.top);
    const startRow = Math.max(0, Math.floor(viewTop / rowStride) - OVERSCAN_ROWS);
    const endRow = Math.min(totalRows, Math.max(startRow + 1, Math.ceil(viewBottom / rowStride) + OVERSCAN_ROWS));
    setRowWindow((prev) => (prev.startRow === startRow && prev.endRow === endRow ? prev : { startRow, endRow }));
  }, []);

  const ensureIndexVisible = useCallback((index: number, totalCount: number) => {
    if (totalCount <= VIRTUAL_THRESHOLD || index < 0) return;
    const { cols } = gridMetricsRef.current;
    const totalRows = Math.ceil(totalCount / cols);
    const row = Math.floor(index / cols);
    const cur = rowWindowRef.current;
    if (row >= cur.startRow && row < cur.endRow) return;
    const span = Math.max(8, cur.endRow - cur.startRow);
    const half = Math.ceil(span / 2);
    const startRow = Math.max(0, row - half);
    const endRow = Math.min(totalRows, startRow + span);
    setRowWindow({ startRow, endRow });
  }, []);

  useEffect(() => {
    if (!isVirtualized) return;
    let raf = 0;
    const schedule = () => {
      if (raf) return;
      raf = window.requestAnimationFrame(() => {
        raf = 0;
        measureGrid();
        syncWindow();
      });
    };
    measureGrid();
    syncWindow();
    const ul = grid.current;
    const ro = ul && typeof ResizeObserver !== "undefined" ? new ResizeObserver(schedule) : null;
    if (ul && ro) ro.observe(ul);
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule, { passive: true });
    return () => {
      if (raf) window.cancelAnimationFrame(raf);
      ro?.disconnect();
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
    };
  }, [isVirtualized, measureGrid, syncWindow]);

  useEffect(() => {
    if (isVirtualized) syncWindow();
  }, [isVirtualized, items.length, gridMetrics, syncWindow]);

  const gridHasFocus = () => !!grid.current?.contains(document.activeElement);

  const rotateSel = useCallback(
    (deg: number) => {
      const sel = selectedRef.current;
      if (!sel.size) return;
      commit((prev) => prev.map((i) => (sel.has(i.key) ? { ...i, rotate: (i.rotate + deg + 360) % 360 } : i)));
      setAnnounce(
        deg > 0 ? t("{n} sayfa sağa döndürüldü", { n: sel.size }) : t("{n} sayfa sola döndürüldü", { n: sel.size }),
      );
    },
    [commit],
  );

  const deleteSel = useCallback(() => {
    const curItems = itemsRef.current;
    const curSel = selectedRef.current;
    const next = curItems.filter((i) => !curSel.has(i.key));
    if (!next.length) return setError(t("Bütün sayfalar silinemez; en az bir sayfa kalmalı."));
    const focusNext = focusAfterDelete(curItems, next, curSel);
    if (gridHasFocus()) wantFocus.current = true;
    commit((prev) => {
      const filtered = prev.filter((i) => !curSel.has(i.key));
      return filtered.length ? filtered : prev;
    });
    setAnnounce(t("{n} sayfa silindi. {m} sayfa kaldı.", { n: curSel.size, m: next.length }));
    setSelected(new Set());
    setFocusKey(focusNext);
    if (focusNext) ensureIndexVisible(next.findIndex((i) => i.key === focusNext), next.length);
  }, [commit, ensureIndexVisible]);

  /** Seçili sayfaları bir konum taşır (Alt+ok). */
  const moveSel = useCallback(
    (sel: Set<string>, delta: -1 | 1) => {
      const curItems = itemsRef.current;
      const next = moveSelected(curItems, sel, delta);
      if (!next) return setAnnounce(delta < 0 ? t("Seçim zaten başta") : t("Seçim zaten sonda"));
      commit((prev) => moveSelected(prev, sel, delta) ?? prev);
      wantFocus.current = true;
      const firstMoved = next.findIndex((i) => sel.has(i.key));
      ensureIndexVisible(firstMoved, next.length);
      setAnnounce(t("{n} sayfa taşındı: {p}. konum", { n: sel.size, p: firstMoved + 1 }));
    },
    [commit, ensureIndexVisible],
  );

  const addBlank = useCallback(() => {
    const blank: Item = { key: newKey(), page: 0, rotate: 0, blank: true };
    commit((prev) => {
      const next = [...prev];
      next.splice(insertIndex(prev, selectedRef.current), 0, blank);
      return next;
    });
  }, [commit]);

  const reverse = useCallback(() => {
    const sel = selectedRef.current;
    commit((prev) => {
      if (sel.size < 2) return [...prev].reverse();
      const picked = prev.filter((i) => sel.has(i.key)).reverse();
      let k = 0;
      return prev.map((i) => (sel.has(i.key) ? picked[k++] : i));
    });
  }, [commit]);

  const selectWhere = useCallback((pred: (index: number) => boolean) => {
    setSelected(new Set(itemsRef.current.filter((_, i) => pred(i)).map((i) => i.key)));
  }, []);

  const addPdfs = useCallback(
    async (files: File[]) => {
      const metas = await upload(files);
      const added: Item[] = [];
      const addedSources: Record<string, FileMeta> = {};
      for (const m of metas) {
        if (m.kind !== "pdf") {
          setError(t("'{name}' bir PDF değil, eklenmedi.", { name: m.name }));
          continue;
        }
        const ready = await withPageCount(m);
        if (!ready) continue;
        addedSources[ready.id] = ready;
        added.push(...pagesOf(ready));
      }
      if (!added.length) return;
      setSources((prev) => ({ ...prev, ...addedSources }));
      commit((prev) => {
        const next = [...prev];
        next.splice(insertIndex(prev, selectedRef.current), 0, ...added);
        return next;
      });
      setSelected(new Set(added.map((a) => a.key)));
    },
    [commit, upload, withPageCount],
  );

  const onItemClick = useCallback((e: React.MouseEvent, key: string) => {
    const curItems = itemsRef.current;
    const curSelected = selectedRef.current;
    const curAnchor = anchorRef.current;
    setFocusKey(key);
    if (e.shiftKey && curAnchor) {
      const a = curItems.findIndex((i) => i.key === curAnchor);
      const b = curItems.findIndex((i) => i.key === key);
      if (a !== -1 && b !== -1) {
        const [lo, hi] = a < b ? [a, b] : [b, a];
        setSelected(new Set(curItems.slice(lo, hi + 1).map((i) => i.key)));
        return;
      }
    }
    if (e.ctrlKey || e.metaKey) {
      const next = new Set(curSelected);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      setSelected(next);
    } else {
      setSelected(new Set([key]));
    }
    setAnchor(key);
  }, []);

  // Izgarada klavyeyle gezinme ve seçim (bkz. organizer.ts).
  const onTileKey = useCallback(
    (e: React.KeyboardEvent, key: string, index: number) => {
      const curItems = itemsRef.current;
      const curSelected = selectedRef.current;
      const curAnchor = anchorRef.current;
      if (e.key === "Enter") {
        e.preventDefault();
        const it = curItems[index];
        if (it && !it.blank) setPreview(it);
        return;
      }
      if (e.key === " ") {
        e.preventDefault();
        const next = new Set(curSelected);
        if (next.has(key)) next.delete(key);
        else next.add(key);
        setSelected(next);
        setAnchor(key);
        setAnnounce(
          next.has(key)
            ? t("Sayfa {p} seçildi ({n} seçili)", { p: index + 1, n: next.size })
            : t("Sayfa {p} seçimden çıkarıldı ({n} seçili)", { p: index + 1, n: next.size }),
        );
        return;
      }
      if (e.altKey && ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) {
        e.preventDefault(); // Alt+← tarayıcıda "geri"dir: sayfa taşırken gezinme olmasın
        const sel = curSelected.has(key) ? curSelected : new Set([key]);
        if (sel !== curSelected) setSelected(sel);
        moveSel(sel, e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 1);
        return;
      }
      const tops = Array.from(grid.current?.children ?? []).map((c) => (c as HTMLElement).offsetTop);
      const cols = isVirtualizedRef.current ? gridMetricsRef.current.cols : columnsOf(tops);
      const to = nextIndex(e.key, index, curItems.length, cols);
      if (to === null) return;
      e.preventDefault();
      const target = curItems[to].key;
      setFocusKey(target);
      wantFocus.current = true;
      ensureIndexVisible(to, curItems.length);
      if (e.shiftKey) {
        setSelected(new Set(rangeKeys(curItems, curAnchor ?? key, target)));
        if (!curAnchor) setAnchor(key);
      } else if (!(e.ctrlKey || e.metaKey)) {
        setSelected(new Set([target]));
        setAnchor(target);
      }
    },
    [ensureIndexVisible, moveSel],
  );

  const onOpenTile = useCallback((item: Item) => {
    setPreview(item);
  }, []);

  // Görünür pencere hesabı (büyük dosyalarda yalnızca ekrandaki + tampon satırlar çizilir).
  const totalRows = Math.ceil(items.length / gridMetrics.cols);
  let renderStartRow = 0;
  let renderEndRow = totalRows;
  if (isVirtualized) {
    renderStartRow = Math.min(rowWindow.startRow, Math.max(0, totalRows - 1));
    renderEndRow = Math.min(totalRows, Math.max(renderStartRow + 1, rowWindow.endRow));
    if (dragging) {
      const dragIdx = items.findIndex((i) => i.key === dragging);
      if (dragIdx >= 0) {
        const dragRow = Math.floor(dragIdx / gridMetrics.cols);
        renderStartRow = Math.min(renderStartRow, dragRow);
        renderEndRow = Math.max(renderEndRow, dragRow + 1);
      }
    }
  }
  const startIndex = renderStartRow * gridMetrics.cols;
  const endIndex = Math.min(items.length, renderEndRow * gridMetrics.cols);
  const visibleItems = useMemo(
    () => (isVirtualized ? items.slice(startIndex, endIndex) : items),
    [endIndex, isVirtualized, items, startIndex],
  );
  const visibleKeys = useMemo(() => visibleItems.map((i) => i.key), [visibleItems]);

  // Odak, klavyeyle seçilen sayfaya (yeniden çizimden sonra).
  const tabKey = items.some((i) => i.key === focusKey) ? focusKey : (items[0]?.key ?? null);
  const activeTabKey = visibleItems.some((i) => i.key === tabKey) ? tabKey : (visibleItems[0]?.key ?? null);
  useEffect(() => {
    if (!wantFocus.current || !tabKey) return;
    const el = grid.current?.querySelector<HTMLElement>(`[data-key="${tabKey}"]`);
    if (!el) return;
    wantFocus.current = false;
    el.focus();
    el.scrollIntoView?.({ block: "nearest" });
  });

  // Klavye kısayolları (yazı alanında değilken); dinleyici tek sefer kurulur.
  const onKeyRef = useRef<(e: KeyboardEvent) => void>(() => undefined);
  useLayoutEffect(() => {
    onKeyRef.current = (e: KeyboardEvent) => {
      const target = e.target instanceof Element ? e.target : null;
      if (target?.closest("input, textarea, select, dialog")) return;
      const mod = e.ctrlKey || e.metaKey;
      const key = e.key.toLowerCase();
      let action: (() => void) | null = null;
      if (mod && key === "z" && !e.shiftKey) action = undo;
      else if (mod && (key === "y" || (e.shiftKey && key === "z"))) action = redo;
      else if (mod && key === "a") action = () => selectWhere(() => true);
      else if (!selectedRef.current.size) return;
      else if (e.key === "Delete" || e.key === "Backspace") action = deleteSel;
      else if (key === "r" && !mod && !e.altKey) action = () => rotateSel(e.shiftKey ? -90 : 90);
      else if (e.key === "Escape") action = () => setSelected(new Set());
      if (action) {
        e.preventDefault();
        action();
      }
    };
  });
  useEffect(() => {
    const handler = (e: KeyboardEvent) => onKeyRef.current(e);
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  // --- sürükle-bırak (seçili sayfalar blok hâlinde taşınır) ---
  const sensors = useSensors(
    // Klavyeyle taşıma dnd-kit'in sensörüyle değil Alt+ok ile (onTileKey): Boşluk seçim içindir.
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
  );
  const keys = useMemo(() => items.map((i) => i.key), [items]);
  const onDragStart = ({ active }: DragStartEvent) => {
    const id = String(active.id);
    setDragging(id);
    if (!selectedRef.current.has(id)) setSelected(new Set([id]));
  };
  const onDragEnd = ({ active, over }: DragEndEvent) => {
    setDragging(null);
    if (!over || active.id === over.id) return;
    const activeId = String(active.id);
    const overId = String(over.id);
    const sel = selectedRef.current;
    commit((prev) => {
      const from = prev.findIndex((i) => i.key === activeId);
      const to = prev.findIndex((i) => i.key === overId);
      if (from === -1 || to === -1) return prev;
      if (sel.size < 2 || !sel.has(activeId)) return arrayMove(prev, from, to);
      if (sel.has(overId)) return prev;
      const moving = prev.filter((i) => sel.has(i.key));
      const rest = prev.filter((i) => !sel.has(i.key));
      let idx = rest.findIndex((i) => i.key === overId);
      if (to > from) idx += 1;
      rest.splice(idx, 0, ...moving);
      return rest;
    });
  };

  const colorOf = useMemo(() => {
    const ids = Object.keys(sources);
    return (id?: string) => (id ? COLORS[ids.indexOf(id) % COLORS.length] : undefined);
  }, [sources]);
  const multiSource = Object.keys(sources).length > 1;

  const save = async (target: "version" | "new") => {
    if (!base) return;
    const job = await saveJob.start({
      type: "compose",
      target,
      base_file: target === "version" ? base.id : undefined,
      items: items.map((i) =>
        i.blank ? { blank: true } : { file: i.file, page: i.page, rotate: i.rotate },
      ),
      passwords: passwords.forFiles(Object.keys(sources)),
    });
    if (!job) return;
  };

  // Kaydetme bitince: yeni sürümü / yeni dosyayı yükle.
  useEffect(() => {
    const j = saveJob.job;
    if (j?.status !== "bitti" || !j.outputs[0]) return;
    const out = j.outputs[0];
    if (base && out === base.id) {
      forgetPdf(base.id);
      void load(base.id);
    } else {
      navigate(`duzenle/${out}`, undefined, { force: true }); // değişiklikler yeni dosyada
    }
    saveJob.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [saveJob.job?.status]);

  const undoVersion = async () => {
    if (!base) return;
    try {
      await api.undo(base.id);
      forgetPdf(base.id);
      await load(base.id);
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const openFirst = async (files: File[]) => {
    const [m] = await upload(files.slice(0, 1));
    if (m) navigate(`duzenle/${m.id}`);
  };
  useFileSink((files) => void (fileId ? addPdfs(files) : openFirst(files)), uploading);

  if (!fileId) {
    return (
      <>
        <PageHeader title="Sayfa Düzenle" />
        <DropZone
          multiple={false}
          accept={ACCEPT.pdf}
          disabled={uploading}
          title={
            uploading
              ? t("Yükleniyor… %{p}", { p: Math.round((progress ?? 0) * 100) })
              : t("Düzenlenecek PDF'i bırak")
          }
          onFiles={openFirst}
        />
      </>
    );
  }

  const label = (item: Item, index: number) => {
    if (item.blank) return t("{i} · boş", { i: index + 1 });
    const src = item.file ? sources[item.file] : undefined;
    return multiSource && src
      ? t("{i} · {name} s.{p}", { i: index + 1, name: src.name.replace(/\.pdf$/i, ""), p: item.page + 1 })
      : `${index + 1}`;
  };

  const gridStyle = isVirtualized
    ? {
        paddingTop: `${2 + renderStartRow * gridMetrics.rowStride}px`,
        paddingBottom: `${24 + Math.max(0, totalRows - renderEndRow) * gridMetrics.rowStride}px`,
      }
    : undefined;

  return (
    <>
      <PageHeader title="Sayfa Düzenle">
        {base && (
          <>
            <span className="chip meta-chip">
              {t("{name} · {n} sayfa · sürüm {v}", { name: base.name, n: items.length, v: base.version })}
            </span>
            {base.version > 1 && (
              <button type="button" onClick={undoVersion} disabled={dirty}>
                <Icon icon={History} size={16} />
                {t("Önceki sürüme dön")}
              </button>
            )}
            <button
              type="button"
              onClick={() => navigate(`editor/${base.id}`)}
              disabled={dirty}
            >
              <Icon icon={PenLine} size={16} />
              {t("İçerik ekle")}
            </button>
            {!dirty && (
              <a className="button" href={api.downloadUrl(base.id)}>
                <Icon icon={Download} size={16} />
                {t("İndir")}
              </a>
            )}
          </>
        )}
      </PageHeader>

      <div className="toolbar" role="toolbar" aria-label={t("Sayfa işlemleri")}>
        <div className="tool-groups">
          <div className="tool-cluster">
            <button type="button" onClick={() => rotateSel(-90)} disabled={!selected.size} title={t("Sola döndür (Shift+R)")}>
              <Icon icon={RotateCcw} size={17} />
              {t("Sola")}
            </button>
            <button type="button" onClick={() => rotateSel(90)} disabled={!selected.size} title={t("Sağa döndür (R)")}>
              <Icon icon={RotateCw} size={17} />
              {t("Sağa")}
            </button>
            <button type="button" onClick={deleteSel} disabled={!selected.size} title={t("Sil (Delete)")}>
              <Icon icon={Trash2} size={17} />
              {t("Sil")}
            </button>
          </div>
          <div className="tool-cluster">
            <button type="button" onClick={addBlank} title={t("Seçimden sonra (yoksa sona) boş sayfa")}>
              <Icon icon={FilePlus2} size={17} />
              {t("Boş sayfa")}
            </button>
            <button type="button" onClick={reverse} title={t("Seçili sayfaların (yoksa tümünün) sırasını ters çevir")}>
              <Icon icon={ArrowDownUp} size={17} />
              {t("Ters çevir")}
            </button>
            <button type="button" onClick={() => addInput.current?.click()} disabled={uploading}>
              <Icon icon={Plus} size={17} />
              {uploading ? t("Yükleniyor…") : t("PDF ekle")}
            </button>
            <input
              ref={addInput}
              type="file"
              accept={ACCEPT.pdf}
              multiple
              hidden
              onChange={(e) => {
                void addPdfs(Array.from(e.target.files ?? []));
                e.target.value = "";
              }}
            />
          </div>
          <div className="tool-cluster">
            <select
              aria-label={t("Seçim")}
              value=""
              onChange={(e) => {
                const v = e.target.value;
                if (v === "all") selectWhere(() => true);
                if (v === "none") setSelected(new Set());
                if (v === "odd") selectWhere((i) => i % 2 === 0);
                if (v === "even") selectWhere((i) => i % 2 === 1);
                e.target.value = "";
              }}
            >
              <option value="">{t("Seç…")}</option>
              <option value="all">{t("Tümü (Ctrl+A)")}</option>
              <option value="none">{t("Hiçbiri (Esc)")}</option>
              <option value="odd">{t("Tek sayfalar")}</option>
              <option value="even">{t("Çift sayfalar")}</option>
            </select>
            <button type="button" onClick={undo} disabled={!canUndo} title={t("Geri al (Ctrl+Z)")}>
              <Icon icon={Undo2} size={17} />
              {t("Geri")}
            </button>
            <button type="button" onClick={redo} disabled={!canRedo} title={t("İleri al (Ctrl+Y)")}>
              <Icon icon={Redo2} size={17} />
              {t("İleri")}
            </button>
          </div>
        </div>
        <div className="tool-cluster end">
          <button type="button" onClick={() => save("new")} disabled={!dirty || saveJob.running}>
            {t("Yeni dosya olarak kaydet")}
          </button>
          <button type="button" className="primary" onClick={() => save("version")} disabled={!dirty || saveJob.running}>
            <Icon icon={Save} size={17} />
            {saveJob.running ? t("Kaydediliyor…") : t("Kaydet")}
          </button>
        </div>
      </div>

      {error && (
        <div className="banner error" role="alert">
          {error}
          <button type="button" className="link-button" onClick={() => setError(null)}>
            {t("Kapat")}
          </button>
        </div>
      )}
      {noText && base && (
        <div className="banner warn">
          {t("Bu PDF'te seçilebilir metin yok; taranmış görünüyor.")}{" "}
          <button type="button" className="link-button" onClick={() => navigate("ocr", { dosya: base.id })}>
            {t("OCR ile aranabilir yap")}
          </button>
        </div>
      )}
      <JobPanel job={saveJob.job?.status === "hata" ? saveJob.job : null} error={saveJob.error} />
      {/* Seçim yoksa ipucu: satır hep yerinde durur, sayfalar seçimle aşağı kaymaz. */}
      {selected.size > 0 ? (
        <p className="small selection-line">
          <strong className="chip accent">{t("{n} sayfa seçili", { n: selected.size })}</strong>
          <span className="muted">
            {t("sürükleyerek ya da Alt+oklarla taşı, R ile döndür, Delete ile sil")}
          </span>
        </p>
      ) : (
        <p className="muted small hint-line">
          {t(
            "Başka PDF'leri bu alana sürükleyerek sayfalarını ekleyebilirsin. Çift tıklayınca (ya da Enter) sayfa büyür. Klavye: oklar gezer, Boşluk seçer, Alt+oklar taşır.",
          )}
        </p>
      )}
      <p className="sr-only" id="sayfa-ipucu">
        {t(
          "Oklarla sayfalar arasında gez. Boşluk seçer ya da seçimden çıkarır, Shift ile oklar seçimi genişletir, Ctrl ile oklar yalnızca odağı taşır. Alt ve oklar seçili sayfaları taşır. Enter büyütür, Delete siler, R döndürür.",
        )}
      </p>
      <p className="sr-only" aria-live="polite">
        {announce}
      </p>

      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragStart={onDragStart} onDragEnd={onDragEnd}>
        <SortableContext items={isVirtualized ? visibleKeys : keys} strategy={rectSortingStrategy}>
          <ul
            ref={grid}
            className="page-grid"
            style={gridStyle}
            role="listbox"
            aria-multiselectable="true"
            aria-label={t("Sayfalar")}
            onClick={(e) => e.target === e.currentTarget && setSelected(new Set())}
            onDragOver={(e) => e.dataTransfer.types.includes("Files") && e.preventDefault()}
            onDrop={(e) => {
              if (!e.dataTransfer.files.length) return;
              e.preventDefault();
              void addPdfs(Array.from(e.dataTransfer.files));
            }}
          >
            {visibleItems.map((item, offset) => {
              const index = startIndex + offset;
              const src = item.file ? sources[item.file] : undefined;
              return (
                <PageTile
                  key={item.key}
                  item={item}
                  index={index}
                  total={items.length}
                  file={src}
                  selected={selected.has(item.key)}
                  hidden={dragging !== null && dragging !== item.key && selected.size > 1 && selected.has(item.key)}
                  color={multiSource ? colorOf(item.file) : undefined}
                  label={label(item, index)}
                  focusable={item.key === activeTabKey}
                  onSelect={onItemClick}
                  onKeyDown={onTileKey}
                  onOpen={onOpenTile}
                />
              );
            })}
          </ul>
        </SortableContext>
        <DragOverlay>
          {dragging && selected.size > 1 ? (
            <div className="drag-badge">
              <Icon icon={Check} size={15} strokeWidth={2.6} />
              {t("{n} sayfa", { n: selected.size })}
            </div>
          ) : null}
        </DragOverlay>
      </DndContext>

      {preview && !preview.blank && preview.file && (
        <Modal title={label(preview, items.indexOf(preview))} onClose={() => setPreview(null)} wide>
          <div className="preview-page">
            {sources[preview.file] && (
              <Thumb file={sources[preview.file]} page={preview.page} rotate={preview.rotate} width={720} />
            )}
          </div>
        </Modal>
      )}
      {locked && (
        <PasswordDialog
          file={locked}
          onDone={(ok) => {
            setLocked(null);
            pendingUnlock.current?.(ok);
            pendingUnlock.current = null;
          }}
        />
      )}
    </>
  );
}

interface TileProps {
  item: Item;
  index: number;
  total: number;
  file?: FileMeta;
  selected: boolean;
  hidden: boolean;
  color?: string;
  label: string;
  focusable: boolean;
  onSelect: (e: React.MouseEvent, key: string) => void;
  onKeyDown: (e: React.KeyboardEvent, key: string, index: number) => void;
  onOpen: (item: Item) => void;
}

const PageTile = memo(function PageTile({
  item,
  index,
  total,
  file,
  selected,
  hidden,
  color,
  label,
  focusable,
  onSelect,
  onKeyDown,
  onOpen,
}: TileProps) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: item.key });
  return (
    <li
      ref={setNodeRef}
      className={`page-tile${selected ? " selected" : ""}${isDragging ? " dragging" : ""}${hidden ? " ghost" : ""}`}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      {...attributes}
      {...listeners}
      // dnd-kit "sürüklenebilir düğme" der; burada seçim listesinin öğesidir (tek sekme durağı).
      role="option"
      tabIndex={focusable ? 0 : -1}
      aria-roledescription={undefined}
      aria-pressed={undefined}
      aria-describedby="sayfa-ipucu"
      aria-selected={selected}
      aria-setsize={total}
      aria-posinset={index + 1}
      aria-label={
        item.rotate
          ? t("Sayfa {label}, {deg}° döndürülmüş", { label, deg: item.rotate })
          : t("Sayfa {label}", { label })
      }
      data-key={item.key}
      onClick={(e) => onSelect(e, item.key)}
      onKeyDown={(e) => onKeyDown(e, item.key, index)}
      onDoubleClick={() => onOpen(item)}
    >
      {item.blank || !file ? (
        <div className="thumb-box">
          <span className="blank-page" style={{ transform: `rotate(${item.rotate}deg)` }}>
            {t("Boş sayfa")}
          </span>
        </div>
      ) : (
        <Thumb file={file} page={item.page} rotate={item.rotate} />
      )}
      <span className="page-label">
        {color && <span className="src-dot" style={{ background: color }} />}
        <span className="page-label-text" title={label}>
          {label}
        </span>
        {item.rotate ? (
          <span className="rot-badge">
            <Icon icon={RotateCw} size={12} strokeWidth={2.4} />
            {item.rotate}°
          </span>
        ) : null}
      </span>
      {selected && (
        <span className="tile-check">
          <Icon icon={Check} size={14} strokeWidth={3} />
        </span>
      )}
    </li>
  );
});
