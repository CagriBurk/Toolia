import {
  Check,
  ChevronLeft,
  ChevronRight,
  Circle,
  Download,
  Eraser,
  EyeOff,
  Highlighter,
  History,
  ImagePlus,
  LayoutGrid,
  Minus,
  MousePointer2,
  MoveUpRight,
  Redo2,
  Signature,
  Square,
  Trash2,
  TriangleAlert,
  Type,
  Undo2,
  ZoomIn,
  type LucideIcon,
} from "lucide-react";
import type { PDFDocumentProxy } from "pdfjs-dist/legacy/build/pdf.mjs";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { api, errorMessage, type FileMeta, type FontInfo } from "../api";
import FilePicker from "../components/FilePicker";
import Icon from "../components/Icon";
import JobPanel from "../components/JobPanel";
import PageHeader from "../components/PageHeader";
import PasswordDialog from "../components/PasswordDialog";
import Thumb from "../components/Thumb";
import {
  canRotate,
  isBox,
  KIND_LABELS,
  measureText,
  newId,
  toOps,
  TOOL_LABELS,
  type Align,
  type EditorObj,
  type TextObj,
  type Tool,
} from "../editor/model";
import { loadBundledFonts } from "../fonts";
import PageCanvas from "../editor/PageCanvas";
import SignatureDialog from "../editor/SignatureDialog";
import { useHistory } from "../history";
import { useJob, useKeepAlive, useUpload } from "../hooks";
import { useFileSink } from "../sink";
import { passwords } from "../passwords";
import { forgetPdf, openPdf } from "../pdf";
import { navigate, useLeaveGuard } from "../router";
import { ACCEPT } from "../tools";
import { t } from "../i18n";

const TOOL_GROUPS: Tool[][] = [
  ["select"],
  ["text", "image", "signature"],
  ["highlight", "rect", "ellipse", "line", "arrow"],
  ["redact", "whiteout"],
];
const TOOL_ICONS: Record<Tool, LucideIcon> = {
  select: MousePointer2,
  text: Type,
  image: ImagePlus,
  signature: Signature,
  highlight: Highlighter,
  rect: Square,
  ellipse: Circle,
  line: Minus,
  arrow: MoveUpRight,
  redact: EyeOff,
  whiteout: Eraser,
};
// Bu araçlar art arda kullanılır; nesne çizildikten sonra seçili kalır.
const STICKY: Tool[] = ["highlight", "redact", "whiteout"];
const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];

function loadImageSize(url: string): Promise<{ w: number; h: number }> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve({ w: img.naturalWidth, h: img.naturalHeight });
    img.onerror = () => reject(new Error(t("Resim açılamadı.")));
    img.src = url;
  });
}

/** İki nesne dizisi arasında yalnızca tek bir nesnenin izin verilen alanları değişmişse true. */
export function sameObjFieldEdit(
  prev: EditorObj[],
  next: EditorObj[],
  id: string,
  allowedKeys: readonly string[],
): boolean {
  if (prev.length !== next.length) return false;
  let changed = false;
  for (let i = 0; i < prev.length; i++) {
    const a = prev[i];
    const b = next[i];
    if (a === b) continue;
    if (a.id !== id || b.id !== id || a.kind !== b.kind) return false;
    const aRec = a as unknown as Record<string, unknown>;
    const bRec = b as unknown as Record<string, unknown>;
    const keys = new Set([...Object.keys(aRec), ...Object.keys(bRec)]);
    for (const k of keys) {
      if (aRec[k] !== bRec[k]) {
        if (!allowedKeys.includes(k)) return false;
        changed = true;
      }
    }
  }
  return changed;
}

export default function Editor({ fileId }: { fileId?: string }) {
  const [meta, setMeta] = useState<FileMeta | null>(null);
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null);
  const [locked, setLocked] = useState<FileMeta | null>(null);
  const [pageIndex, setPageIndex] = useState(0);
  const [pageSize, setPageSize] = useState<{ w: number; h: number }>({ w: 595, h: 842 });
  const {
    current: objects,
    canUndo,
    canRedo,
    commit,
    undo,
    redo,
    reset: resetHistory,
  } = useHistory<EditorObj[]>([], { limit: 100 });
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [tool, setTool] = useState<Tool>("select");
  const [zoom, setZoom] = useState(1);
  const [fit, setFit] = useState(1);
  const [fonts, setFonts] = useState<FontInfo[]>([]);
  const [signing, setSigning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mainRef = useRef<HTMLDivElement>(null);
  const toolbarRef = useRef<HTMLDivElement>(null);
  const shellRef = useRef<HTMLDivElement>(null);
  const imageInput = useRef<HTMLInputElement>(null);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const { upload, uploading } = useUpload({ toastErrors: true });
  const job = useJob();
  const dirty = objects.length > 0;
  const pageCount = meta?.page_count ?? doc?.numPages ?? 0;
  const selected = objects.find((o) => o.id === selectedId) ?? null;

  // Asenkron resim yerleştirme ve klavye dinleyicisi güncel değerleri okur.
  const pageIndexRef = useRef(pageIndex);
  const pageSizeRef = useRef(pageSize);
  const toolRef = useRef(tool);
  const selectedRef = useRef(selected);
  useLayoutEffect(() => {
    pageIndexRef.current = pageIndex;
    pageSizeRef.current = pageSize;
    toolRef.current = tool;
    selectedRef.current = selected;
  });

  const open = useCallback(async (m: FileMeta) => {
    try {
      const d = await openPdf(m, passwords.get(m.id));
      setDoc(d);
      setMeta(m);
      const count = m.page_count ?? d.numPages ?? 0;
      setPageIndex((p) => (count > 0 && p >= count ? Math.max(0, count - 1) : p));
    } catch (e) {
      setError(errorMessage(e));
    }
  }, []);

  const load = useCallback(
    async (id: string) => {
      setError(null);
      try {
        const m = await api.file(id);
        if (m.kind !== "pdf") throw new Error(t("'{name}' bir PDF değil.", { name: m.name }));
        if (m.encrypted && !passwords.get(m.id)) return setLocked(m);
        await open(m);
      } catch (e) {
        setError(errorMessage(e));
      }
    },
    [open],
  );

  useEffect(() => {
    if (fileId) void load(fileId);
  }, [fileId, load]);

  useEffect(() => {
    // Gömülü fontlar yüklenmeden çizilen önizleme yedek fonta düşerdi.
    Promise.all([api.fonts(), loadBundledFonts()])
      .then(([f]) => setFonts(f))
      .catch(() => undefined);
  }, []);

  // Yapışkan araç çubuğu iki satıra sarılırsa yan sütunların üstünü örtmesin.
  useEffect(() => {
    const bar = toolbarRef.current;
    const shell = shellRef.current;
    if (!bar || !shell || typeof ResizeObserver === "undefined") return;
    const sync = () => shell.style.setProperty("--editor-bar-h", `${Math.ceil(bar.getBoundingClientRect().height)}px`);
    sync();
    const ro = new ResizeObserver(sync);
    ro.observe(bar);
    return () => ro.disconnect();
  }, [fileId]);

  // Sayfa genişliğine sığdır; pencere boyu değişince yeniden hesapla.
  useEffect(() => {
    const el = mainRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => setFit(Math.min(1.6, Math.max(0.3, (el.clientWidth - 32) / pageSize.w))));
    ro.observe(el);
    return () => ro.disconnect();
  }, [pageSize.w, doc]);

  // Uygulanmamış nesneler: başka ekrana geçerken ve sekmeyi kapatırken sorulur.
  useLeaveGuard(dirty);
  useKeepAlive([meta?.id]); // açıkken otomatik temizlik silmesin

  // Sayfa silinmesi/değişmesi sonrası sayfa indeksi sınırını koru
  useEffect(() => {
    if (pageCount > 0 && pageIndex >= pageCount) {
      setPageIndex(Math.max(0, pageCount - 1));
    }
  }, [pageCount, pageIndex]);

  const update = useCallback(
    (o: EditorObj, coalesceKeys?: readonly string[]) => {
      commit(
        (prev) => prev.map((x) => (x.id === o.id ? o : x)),
        coalesceKeys
          ? { coalesce: (prev, next) => sameObjFieldEdit(prev, next, o.id, coalesceKeys) }
          : undefined,
      );
    },
    [commit],
  );
  const add = useCallback(
    (o: EditorObj) => {
      commit((prev) => [...prev, o]);
      setSelectedId(o.id);
      if (!STICKY.includes(toolRef.current)) setTool("select");
      if (o.kind === "text") setTimeout(() => textRef.current?.select(), 0);
    },
    [commit],
  );
  const remove = useCallback(
    (id: string) => {
      commit((prev) => prev.filter((o) => o.id !== id));
      setSelectedId((prev) => (prev === id ? null : prev));
    },
    [commit],
  );

  const placeImage = useCallback(
    async (asset: string, signature: boolean) => {
      try {
        const { w, h } = await loadImageSize(api.rawUrl(asset));
        const curPageSize = pageSizeRef.current;
        const curPageIndex = pageIndexRef.current;
        const width = Math.min(signature ? 160 : 240, curPageSize.w * 0.6);
        const height = (width * h) / w;
        add({
          id: newId(),
          page: curPageIndex,
          kind: "image",
          asset,
          signature,
          opacity: 1,
          rotation: 0,
          w: width,
          h: height,
          x: (curPageSize.w - width) / 2,
          y: signature ? curPageSize.h * 0.75 - height / 2 : (curPageSize.h - height) / 2,
        });
      } catch (e) {
        setError(errorMessage(e));
      }
    },
    [add],
  );

  const chooseTool = (next: Tool) => {
    setSelectedId(null);
    if (next === "image") imageInput.current?.click();
    else if (next === "signature") setSigning(true);
    else setTool(next);
  };

  // Klavye: Delete sil, Esc bırak, Ctrl+Z / Ctrl+Y, oklar 1 nokta (Shift: 10) kaydırır.
  const onKeyRef = useRef<(e: KeyboardEvent) => void>(() => undefined);
  useLayoutEffect(() => {
    onKeyRef.current = (e: KeyboardEvent) => {
      const el = e.target instanceof Element ? e.target : null;
      if (el?.closest("input, textarea, select, dialog")) return;
      const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key.toLowerCase() === "z") return e.preventDefault(), e.shiftKey ? redo() : undo();
      if (mod && e.key.toLowerCase() === "y") return e.preventDefault(), redo();
      if (e.key === "Escape") return setSelectedId(null), setTool("select");
      const curSelected = selectedRef.current;
      if (!curSelected) return;
      if (e.key === "Delete" || e.key === "Backspace") return e.preventDefault(), remove(curSelected.id);
      const step = e.shiftKey ? 10 : 1;
      const d = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
      if (!d) return;
      e.preventDefault();
      if (isBox(curSelected)) {
        update({ ...curSelected, x: curSelected.x + d[0], y: curSelected.y + d[1] }, ["x", "y"]);
      } else {
        const [a, b, c, f] = curSelected.points;
        update({ ...curSelected, points: [a + d[0], b + d[1], c + d[0], f + d[1]] }, ["points"]);
      }
    };
  });
  useEffect(() => {
    const handler = (e: KeyboardEvent) => onKeyRef.current(e);
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  const apply = (target: "version" | "new") => {
    if (!meta || !objects.length) return;
    void job.start({
      type: "apply",
      file: meta.id,
      target,
      ops: toOps(objects),
      passwords: passwords.forFiles([meta.id]),
    });
  };

  // Uygulama bitince yeni sürümü aç (ya da yeni dosyaya geç).
  useEffect(() => {
    const j = job.job;
    if (j?.status !== "bitti" || !j.outputs[0] || !meta) return;
    const out = j.outputs[0];
    resetHistory([]);
    setSelectedId(null);
    if (out === meta.id) {
      forgetPdf(meta.id);
      void load(meta.id);
    } else {
      navigate(`editor/${out}`, undefined, { force: true }); // değişiklikler yeni dosyada
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.job?.status]);

  const undoVersion = async () => {
    if (!meta) return;
    try {
      await api.undo(meta.id);
      forgetPdf(meta.id);
      job.reset();
      await load(meta.id);
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const addImage = async (files: File[]) => {
    const [m] = await upload(files.slice(0, 1));
    if (m?.kind === "image") await placeImage(m.id, false);
    else if (m) setError(t("'{name}' bir resim değil.", { name: m.name }));
  };
  // Açık belgeye bırakılan ya da yapıştırılan resim sayfaya konur (dosya yokken kutu alır).
  useFileSink(fileId ? (files) => void addImage(files) : null, uploading);

  if (!fileId) {
    return (
      <>
        <PageHeader title="İçerik Ekle" />
        <FilePicker
          accept={ACCEPT.pdf}
          kind="pdf"
          multiple={false}
          title={t("Düzenlenecek PDF'i bırak")}
          onAdd={([f]) => navigate(`editor/${f.id}`)}
        />
      </>
    );
  }

  const counts = objects.reduce<Record<number, number>>((acc, o) => ((acc[o.page] = (acc[o.page] ?? 0) + 1), acc), {});
  const scale = fit * zoom;
  const showJob = job.job && (job.job.status !== "bitti" || job.job.warnings.length > 0);

  return (
    <div ref={shellRef} className="editor-shell">
      <PageHeader title="İçerik Ekle">
        {meta && (
          <>
            <span className="chip meta-chip">
              {t("{name} · sürüm {version}", { name: meta.name, version: meta.version })}
            </span>
            {meta.version > 1 && (
              <button type="button" onClick={() => void undoVersion()} disabled={dirty}>
                <Icon icon={History} size={16} />
                {t("Önceki sürüme dön")}
              </button>
            )}
            <button type="button" onClick={() => navigate(`duzenle/${meta.id}`)} disabled={dirty}>
              <Icon icon={LayoutGrid} size={16} />
              {t("Sayfa düzenleyicide aç")}
            </button>
            {dirty ? (
              <button type="button" disabled title={t("İndirmeden önce değişiklikleri uygula")}>
                <Icon icon={Download} size={16} />
                {t("İndir")}
              </button>
            ) : (
              <a className="button" href={api.downloadUrl(meta.id)}>
                <Icon icon={Download} size={16} />
                {t("İndir")}
              </a>
            )}
          </>
        )}
      </PageHeader>

      <div ref={toolbarRef} className="toolbar" role="toolbar" aria-label={t("Editör araçları")}>
        <div className="tool-groups">
          {TOOL_GROUPS.map((group, i) => (
            <div key={i} className="tool-cluster">
              {group.map((tk) => (
                <button
                  key={tk}
                  type="button"
                  className={`tool-button${tool === tk ? " on" : ""}${tk === "redact" ? " danger" : ""}`}
                  aria-pressed={tool === tk}
                  onClick={() => chooseTool(tk)}
                  disabled={!doc || (tk === "image" && uploading)}
                >
                  <Icon icon={TOOL_ICONS[tk]} size={17} />
                  {t(TOOL_LABELS[tk])}
                </button>
              ))}
            </div>
          ))}
          <div className="tool-cluster">
            <button type="button" onClick={undo} disabled={!canUndo} title={t("Geri al (Ctrl+Z)")}>
              <Icon icon={Undo2} size={17} />
              {t("Geri")}
            </button>
            <button type="button" onClick={redo} disabled={!canRedo} title={t("İleri (Ctrl+Y)")}>
              <Icon icon={Redo2} size={17} />
              {t("İleri")}
            </button>
          </div>
        </div>
      </div>

      {tool === "redact" && (
        <p className="banner warn ed-note">
          <Icon icon={TriangleAlert} />
          <span>
            <strong>{t("Karartma")}</strong>
            {t(': işaretlediğin alandaki yazı, resim pikselleri ve çizimler "Uygula" ile dosyadan kalıcı olarak silinir. Şekillerle siyah kutu çizmek karartma değildir; alttaki yazı kopyalanabilir kalır.')}
          </span>
        </p>
      )}
      {tool === "whiteout" && (
        <p className="banner warn ed-note">
          <Icon icon={TriangleAlert} />
          <span>
            <strong>{t("Beyazla kapat")}</strong>
            {t(": alandaki yazı silinir ve üstü boyanır (resim ve çizgiler yalnızca örtülür). Düzeltilmiş metni Yazı aracıyla üstüne ekle. Bu, mevcut yazıyı yerinde düzenleme değildir.")}
          </span>
        </p>
      )}
      {error && (
        <div className="banner error" role="alert">
          {error}{" "}
          <button type="button" className="link-button" onClick={() => setError(null)}>
            {t("Kapat")}
          </button>
        </div>
      )}
      {showJob && <JobPanel job={job.job} error={job.error} />}
      {job.error && !job.job && <JobPanel job={null} error={job.error} />}

      <div className="editor-layout">
        <aside className="editor-pages" aria-label={t("Sayfalar")}>
          {meta &&
            Array.from({ length: pageCount }, (_, i) => (
              <button
                key={`${meta.version}-${i}`}
                type="button"
                className={`editor-thumb${i === pageIndex ? " on" : ""}`}
                onClick={() => setPageIndex(i)}
                aria-current={i === pageIndex}
              >
                <Thumb file={meta} page={i} rotate={0} width={110} />
                <span className="page-label">
                  {i + 1}
                  {counts[i] ? <span className="badge">{counts[i]}</span> : null}
                </span>
              </button>
            ))}
        </aside>

        <section className="editor-main" ref={mainRef}>
          {doc && (
            <>
              <div className="stage-bar">
                <div className="page-nav">
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={t("Önceki sayfa")}
                    onClick={() => setPageIndex((p) => Math.max(0, p - 1))}
                    disabled={pageIndex === 0}
                  >
                    <Icon icon={ChevronLeft} />
                  </button>
                  <span>
                    {pageIndex + 1} / {pageCount}
                  </span>
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={t("Sonraki sayfa")}
                    onClick={() => setPageIndex((p) => Math.min(pageCount - 1, p + 1))}
                    disabled={pageIndex >= pageCount - 1}
                  >
                    <Icon icon={ChevronRight} />
                  </button>
                </div>
                <span className="zoom">
                  <Icon icon={ZoomIn} size={16} />
                  <select
                    className="input narrow"
                    value={zoom}
                    onChange={(e) => setZoom(Number(e.target.value))}
                    aria-label={t("Yakınlaştırma")}
                  >
                    {ZOOMS.map((z) => (
                      <option key={z} value={z}>
                        %{Math.round(z * 100)}
                      </option>
                    ))}
                  </select>
                </span>
              </div>
              <PageCanvas
                doc={doc}
                pageIndex={pageIndex}
                scale={scale}
                objects={objects}
                selectedId={selectedId}
                tool={tool}
                onSelect={setSelectedId}
                onChange={update}
                onCreate={add}
                onEditText={() => textRef.current?.focus()}
                onPageSize={(w, h) => setPageSize((s) => (s.w === w && s.h === h ? s : { w, h }))}
              />
            </>
          )}
        </section>

        <div className="editor-side">
          <div className="editor-apply">
            <button
              type="button"
              className="primary block"
              onClick={() => apply("version")}
              disabled={!dirty || job.running}
            >
              <Icon icon={Check} />
              {job.running
                ? t("Uygulanıyor…")
                : dirty
                  ? t("Uygula ({n})", { n: objects.length })
                  : t("Uygula")}
            </button>
            <button type="button" className="block" onClick={() => apply("new")} disabled={!dirty || job.running}>
              {t("Yeni dosya olarak")}
            </button>
          </div>
          <aside className="editor-props options">
            {selected ? (
              <Properties
                obj={selected}
                fonts={fonts}
                textRef={textRef}
                onChange={update}
                onRemove={() => remove(selected.id)}
              />
            ) : (
              <div className="editor-props-empty">
                <h2>{t("Özellikler")}</h2>
                <div className="muted small">
                  <p>
                    {t(
                      "Bir araç seç ve sayfaya tıkla ya da sürükleyerek alan çiz. Nesneyi seçip taşı, köşelerinden boyutlandır; özellikleri burada değişir.",
                    )}
                  </p>
                  <p>{t("Delete: sil · Esc: bırak · oklar: kaydır (Shift ile 10) · Ctrl+Z / Ctrl+Y")}</p>
                  {dirty && <p>{t("{n} değişiklik henüz uygulanmadı.", { n: objects.length })}</p>}
                </div>
              </div>
            )}
          </aside>
        </div>
      </div>

      <input
        ref={imageInput}
        type="file"
        accept={ACCEPT.images}
        hidden
        onChange={async (e) => {
          const files = Array.from(e.target.files ?? []);
          e.target.value = "";
          await addImage(files);
        }}
      />
      {signing && (
        <SignatureDialog
          onClose={() => setSigning(false)}
          onPick={(sig) => {
            setSigning(false);
            void placeImage(sig.id, true);
          }}
        />
      )}
      {locked && (
        <PasswordDialog
          file={locked}
          onDone={(ok) => {
            setLocked(null);
            if (ok) void open(locked);
            else navigate("araclar");
          }}
        />
      )}
    </div>
  );
}

interface PropsPanel {
  obj: EditorObj;
  fonts: FontInfo[];
  textRef: React.RefObject<HTMLTextAreaElement | null>;
  onChange: (o: EditorObj, coalesceKeys?: readonly string[]) => void;
  onRemove: () => void;
}

function Properties({ obj, fonts, textRef, onChange, onRemove }: PropsPanel) {
  const setText = (patch: Partial<TextObj>, coalesceKeys?: readonly string[]) => {
    const next = { ...(obj as TextObj), ...patch };
    onChange({ ...next, h: measureText(next) }, coalesceKeys);
  };
  const opacity = "opacity" in obj && (
    <label className="field">
      {t("Opaklık %{p}", { p: Math.round(obj.opacity * 100) })}
      <input
        type="range"
        min={0.05}
        max={1}
        step={0.05}
        value={obj.opacity}
        onChange={(e) => onChange({ ...obj, opacity: Number(e.target.value) }, ["opacity"])}
      />
    </label>
  );
  const fontInfo = obj.kind === "text" ? fonts.find((f) => f.key === obj.font) : undefined;

  return (
    <div className="props">
      <h2>{obj.kind === "image" && obj.signature ? t("İmza") : t(KIND_LABELS[obj.kind])}</h2>
      {obj.kind === "text" && (
        <>
          <label className="field">
            {t("Metin")}
            <textarea
              ref={textRef}
              className="input"
              rows={4}
              value={obj.text}
              onChange={(e) => setText({ text: e.target.value }, ["text", "h"])}
            />
          </label>
          <label className="field">
            {t("Font")}
            <select className="input" value={obj.font} onChange={(e) => setText({ font: e.target.value })}>
              {(fonts.length ? fonts : [{ key: obj.font, name: obj.font, bold: true }]).map((f) => (
                <option key={f.key} value={f.key}>
                  {f.name}
                </option>
              ))}
            </select>
          </label>
          <div className="field-row">
            <label className="field">
              {t("Boyut")}
              <input
                className="input narrow"
                type="number"
                min={4}
                max={400}
                value={obj.size}
                onChange={(e) => Number(e.target.value) >= 4 && setText({ size: Number(e.target.value) }, ["size", "h"])}
              />
            </label>
            <label className="field">
              {t("Renk")}
              <input type="color" value={obj.color} onChange={(e) => setText({ color: e.target.value }, ["color"])} />
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={obj.bold}
                disabled={fontInfo ? !fontInfo.bold : false}
                onChange={(e) => setText({ bold: e.target.checked })}
              />
              {t("Kalın")}
            </label>
          </div>
          <div className="segmented seg-track" role="group" aria-label={t("Hizalama")}>
            {(
              [
                ["left", t("Sol")],
                ["center", t("Orta")],
                ["right", t("Sağ")],
                ["justify", t("İki yana")],
              ] as [Align, string][]
            ).map(([a, label]) => (
              <button key={a} type="button" className={obj.align === a ? "on" : undefined} onClick={() => setText({ align: a })}>
                {label}
              </button>
            ))}
          </div>
          {opacity}
        </>
      )}
      {obj.kind === "image" && opacity}
      {(obj.kind === "highlight" || obj.kind === "redact" || obj.kind === "whiteout") && (
        <label className="field">
          {t("Renk")}
          <input type="color" value={obj.color} onChange={(e) => onChange({ ...obj, color: e.target.value }, ["color"])} />
        </label>
      )}
      {obj.kind === "highlight" && (
        <p className="muted small">{t("Altındaki yazı satırları vurgulanır; yazı yoksa kutunun kendisi.")}</p>
      )}
      {obj.kind === "redact" && (
        <p className="muted small">{t("Uygulandığında bu alandaki içerik dosyadan kalıcı olarak silinir.")}</p>
      )}
      {(obj.kind === "rect" || obj.kind === "ellipse") && (
        <>
          <div className="field-row">
            <label className="field">
              {t("Çizgi")}
              <input
                type="color"
                value={obj.stroke ?? "#d00000"}
                disabled={!obj.stroke}
                onChange={(e) => onChange({ ...obj, stroke: e.target.value }, ["stroke"])}
              />
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={!obj.stroke}
                disabled={!obj.fill}
                onChange={(e) => onChange({ ...obj, stroke: e.target.checked ? null : "#d00000" })}
              />
              {t("Yok")}
            </label>
          </div>
          <div className="field-row">
            <label className="field">
              {t("Dolgu")}
              <input
                type="color"
                value={obj.fill ?? "#ffffff"}
                disabled={!obj.fill}
                onChange={(e) => onChange({ ...obj, fill: e.target.value }, ["fill"])}
              />
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={!obj.fill}
                disabled={!obj.stroke}
                onChange={(e) => onChange({ ...obj, fill: e.target.checked ? null : "#ffe066" })}
              />
              {t("Yok")}
            </label>
          </div>
        </>
      )}
      {(obj.kind === "rect" || obj.kind === "ellipse" || obj.kind === "line" || obj.kind === "arrow") && (
        <>
          {(obj.kind === "line" || obj.kind === "arrow") && (
            <label className="field">
              {t("Renk")}
              <input type="color" value={obj.stroke} onChange={(e) => onChange({ ...obj, stroke: e.target.value }, ["stroke"])} />
            </label>
          )}
          <label className="field">
            {t("Kalınlık")}
            <input
              className="input narrow"
              type="number"
              min={0.5}
              max={50}
              step={0.5}
              value={obj.width}
              onChange={(e) => Number(e.target.value) > 0 && onChange({ ...obj, width: Number(e.target.value) }, ["width"])}
            />
          </label>
          {opacity}
        </>
      )}
      {canRotate(obj) && isBox(obj) && (
        <label className="field">
          {t("Açı (saat yönünde)")}
          <input
            className="input narrow"
            type="number"
            step={1}
            value={obj.rotation}
            onChange={(e) => onChange({ ...obj, rotation: Number(e.target.value) || 0 }, ["rotation"])}
          />
        </label>
      )}
      <button type="button" className="danger block" onClick={onRemove}>
        <Icon icon={Trash2} size={17} />
        {t("Sil")}
      </button>
    </div>
  );
}
