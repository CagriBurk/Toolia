import {
  ChevronDown,
  CircleDot,
  Download,
  FileDown,
  FileText,
  History,
  Info,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Paperclip,
  Plus,
  SlidersHorizontal,
  Sun,
  WandSparkles,
  X,
} from "lucide-react";
import { useEffect, useRef, useState, type ClipboardEvent } from "react";
import { fixAiNote, FORMULA_FIX_HINT, formulaFixMessage } from "../aiNote";
import { api, errorMessage, type EnginesResponse, type FileMeta, type MdPreview } from "../api";
import DropZone from "../components/DropZone";
import Icon from "../components/Icon";
import JobPanel from "../components/JobPanel";
import PageHeader from "../components/PageHeader";
import PreviewFrame from "../components/PreviewFrame";
import SnippetMenu, { type InsertableSnippet, type SnippetSource } from "../components/SnippetMenu";
import { useJob, useKeepAlive, useUpload } from "../hooks";
import { useFileSink } from "../sink";
import { filesFromClipboard, isImageFile, wikiSafeName } from "../incoming";
import { drafts, draftKey, formatDraftTime, type Draft } from "../drafts";
import { createBackpressure, createSequencer } from "../mdpreview";
import { idsFrom, LEAVE_MESSAGE, useLeaveGuard, type Route } from "../router";
import { planInsertion } from "../snippets";
import { useTheme } from "../theme";
import { t } from "../i18n";
import { toast } from "../toast";
import { PAPERS } from "../tools";

interface Options {
  theme: string;
  paper: string;
  landscape: boolean;
  toc: boolean;
  cover: boolean;
  page_numbers: boolean;
  margin_mm: number;
  font_size_pt: number | null;
}

// "otomatik" = notun ön bilgisindeki (pdf:) değer, o da yoksa varsayılan.
type Override<T> = { [K in keyof T]: T[K] | null };
const AUTO: Override<Options> = {
  theme: null, paper: null, landscape: null, toc: null, cover: null, page_numbers: null,
  margin_mm: null, font_size_pt: null,
};

const SAMPLE = `---
title: Yeni not
---

# Başlık

Formül: $E = mc^2$ ve blok:

$$
\\int_0^1 x^2\\,dx = \\frac{1}{3}
$$

> [!tip] İpucu
> Obsidian callout'ları desteklenir.
`;

const triState = (v: boolean | null) => (v === null ? "" : v ? "1" : "0");
const fromTri = (v: string) => (v === "" ? null : v === "1");

export default function Markdown({ route, engines }: { route: Route; engines: EnginesResponse | null }) {
  const [mdFile, setMdFile] = useState<FileMeta | null>(null);
  const [attachments, setAttachments] = useState<FileMeta[]>([]);
  const [text, setText] = useState<string | null>(null);
  // Kaydedilmiş sayılan metin: dosyadan okunan, son PDF'i üretilen ya da indirilen hâli.
  const [saved, setSaved] = useState<string | null>(null);
  const [encodingNote, setEncodingNote] = useState<string | null>(null);
  const [draftOffer, setDraftOffer] = useState<Draft | null>(null);
  const [opts, setOpts] = useState<Override<Options>>(AUTO);
  const [preview, setPreview] = useState<MdPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [showEditor, setShowEditor] = useState(true);
  const [showMoreOpts, setShowMoreOpts] = useState(false);
  const [brightPaper, setBrightPaper] = useState(false);
  const appTheme = useTheme();
  const extraOptsCount = (
    [opts.landscape, opts.toc, opts.cover, opts.page_numbers, opts.margin_mm, opts.font_size_pt] as const
  ).filter((v) => v !== null).length;
  const { upload, uploading, error: uploadError, setError } = useUpload();
  const job = useJob();
  const timer = useRef<number>(undefined);
  const previewSeq = useRef(createSequencer());
  const [sendPreview] = useState(() => createBackpressure(5000));
  const builtText = useRef<string | null>(null);
  const editorRef = useRef<HTMLTextAreaElement>(null);
  // Her not açılışında artar: yükleme sürerken başka not açıldıysa bağlantı oraya eklenmez.
  const noteSession = useRef(0);
  const browserMissing = engines?.engines.find((e) => e.key === "browser")?.ok === false;
  const dirty = text !== null && saved !== null && text !== saved;
  const key = draftKey(mdFile?.id);

  // Kaydedilmemiş not: başka ekrana geçerken / sekmeyi kapatırken sorulur.
  useLeaveGuard(dirty);
  useKeepAlive([mdFile?.id, ...attachments.map((a) => a.id)]);

  /** Not açıldı: metin ve (varsa) bu not için kalmış taslak. */
  const opened = (meta: FileMeta | null, body: string, note: string | null) => {
    noteSession.current++;
    setMdFile(meta);
    setText(body);
    setSaved(body);
    setEncodingNote(note);
    const d = drafts.get(draftKey(meta?.id));
    setDraftOffer(d && d.text !== body ? d : null);
  };

  // Yeni not ekranında: önceki oturumdan kalmış adsız taslak var mı?
  useEffect(() => {
    if (!idsFrom(route)[0]) setDraftOffer(drafts.get(draftKey(null)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Taslak: her değişiklikte (biraz bekleyerek) oturum deposuna (sessionStorage, D-01);
  // kaydedilmiş hâle dönünce silinir.
  useEffect(() => {
    if (text === null) return;
    if (!dirty) {
      if (!draftOffer) drafts.remove(key);
      return;
    }
    const timerId = window.setTimeout(
      () => drafts.set(key, { text, at: Date.now(), name: mdFile?.name ?? `${preview?.title ?? t("belge")}.md` }),
      600,
    );
    return () => window.clearTimeout(timerId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text, dirty, key]);

  // PDF üretildi: o anki metin kaydedilmiş sayılır.
  useEffect(() => {
    if (job.job?.status === "bitti" && builtText.current !== null) setSaved(builtText.current);
  }, [job.job?.status]);

  // URL'den gelen dosyalar (ana sayfadan yönlendirme ya da sayfa yenileme).
  const mainId = idsFrom(route)[0];
  const extraIds = idsFrom(route, "ek").join(",");
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        if (mainId) {
          const meta = await api.file(mainId);
          const body = await api.text(mainId);
          if (!alive) return;
          opened(meta, body.text, body.note);
        }
        if (extraIds) {
          const ek = await Promise.all(extraIds.split(",").map((id) => api.file(id)));
          if (alive) setAttachments(ek);
        }
      } catch (e) {
        setError(errorMessage(e));
      }
    })();
    return () => {
      alive = false;
    };
  }, [mainId, extraIds, setError]);

  const options = Object.fromEntries(Object.entries(opts).filter(([, v]) => v !== null));
  const optionsKey = JSON.stringify(options);
  const attachmentIds = attachments.map((a) => a.id);
  const attachmentKey = attachmentIds.join(",");

  // Yazdıkça önizleme (yarım saniye bekleyerek). Yanıtlar sırasız gelebilir (büyük not, yavaş
  // istek): yalnızca en son isteğin yanıtı gösterilir.
  useEffect(() => {
    if (text === null) return;
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      sendPreview(async () => {
        const n = previewSeq.current.next();
        try {
          const result = await api.mdPreview(text, attachmentIds, options);
          if (!previewSeq.current.isLatest(n)) return;
          setPreview(result);
          setPreviewError(null);
        } catch (e) {
          if (previewSeq.current.isLatest(n)) setPreviewError(errorMessage(e));
        }
      });
    }, 450);
    return () => window.clearTimeout(timer.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text, optionsKey, attachmentKey]);

  const onFiles = async (files: File[]) => {
    const metas = await upload(files);
    const md = metas.find((m) => m.kind === "markdown" || m.kind === "text");
    const rest = metas.filter((m) => m !== md);
    if (md) {
      if (dirty && !window.confirm(LEAVE_MESSAGE)) return;
      try {
        const body = await api.text(md.id);
        opened(md, body.text, body.note);
      } catch (e) {
        setError(errorMessage(e));
        return;
      }
      job.reset();
    }
    if (rest.length) setAttachments((a) => [...a, ...rest.filter((r) => !a.some((x) => x.name === r.name))]);
  };
  useFileSink((files) => void onFiles(files), uploading);

  const set = <K extends keyof Options>(key: K, value: Options[K] | null) => setOpts((o) => ({ ...o, [key]: value }));
  const noteName = mdFile?.name ?? `${preview?.title ?? t("belge")}.md`;

  /** Düzenlenmiş notu .md olarak indirir (UTF-8); indirilen hâl kaydedilmiş sayılır. */
  const downloadNote = () => {
    if (text === null) return;
    const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${noteName.replace(/\.(md|markdown|txt)$/i, "")}.md`;
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
    setSaved(text);
  };

  /** Metni seçili aralıkta günceller; tarayıcı geri alma (Ctrl+Z) geçmişini korumaya çalışır. */
  const applyEditorEdit = (replacement: string, start: number, end: number, fullNext: string) => {
    const el = editorRef.current;
    if (el) {
      el.focus();
      el.setSelectionRange(start, end);
      if (typeof document.execCommand === "function") {
        document.execCommand("insertText", false, replacement);
      }
      if (el.value === fullNext) {
        setText(fullNext);
        const cursor = start + replacement.length;
        window.requestAnimationFrame(() => el.setSelectionRange(cursor, cursor));
        return;
      }
    }
    setText(fullNext);
  };

  /** Metin alanına panodan resim yapıştırıldığında ek olarak yükler ve imlece `![[<ad>]]` ekler.
   * Panoda metin de varsa (Excel, OneNote) karışmaz: `filesFromClipboard` boş döner. */
  const onEditorPaste = async (e: ClipboardEvent<HTMLTextAreaElement>) => {
    const images = filesFromClipboard(e.clipboardData)
      .filter(isImageFile)
      // `![[ad]]` sözdizimini bozan karakterler (`]]`, `|`, `#`, `^`, satır sonu) addan atılır.
      .map((f) => {
        const safe = wikiSafeName(f.name);
        return safe === f.name ? f : new File([f], safe, { type: f.type, lastModified: f.lastModified });
      });
    if (!images.length || text === null) return;
    e.preventDefault();
    const session = noteSession.current;
    const el = editorRef.current;
    const start = el?.selectionStart ?? text.length;
    const end = el?.selectionEnd ?? text.length;
    const metas = await upload(images);
    const uploadedImages = metas.filter((m) => m.kind === "image");
    if (!uploadedImages.length) return;
    if (session !== noteSession.current) {
      // Yükleme sürerken başka bir not açıldı: bağlantı o nota eklenmez.
      toast.info(t("Resim yüklendi ama bu arada başka bir not açıldığı için nota eklenmedi."));
      return;
    }
    setAttachments((prev) => {
      const names = new Set(uploadedImages.map((u) => u.name));
      return [...prev.filter((x) => !names.has(x.name)), ...uploadedImages];
    });
    const snippet = uploadedImages.map((m) => `![[${wikiSafeName(m.name)}]]`).join("\n");
    const curEl = editorRef.current;
    const current = curEl?.value ?? text;
    const safeStart = curEl ? curEl.selectionStart : Math.min(start, current.length);
    const safeEnd = curEl ? curEl.selectionEnd : Math.min(end, current.length);
    const next = `${current.slice(0, safeStart)}${snippet}${current.slice(safeEnd)}`;
    applyEditorEdit(snippet, safeStart, safeEnd, next);
    toast.ok(
      uploadedImages.length === 1
        ? t("\"{ad}\" eklendi.", { ad: uploadedImages[0].name })
        : t("{n} resim eklendi.", { n: uploadedImages.length }),
    );
  };

  const onFixFormulas = () => {
    if (text === null) return;
    const result = fixAiNote(text);
    if (result.changed) applyEditorEdit(result.text, 0, text.length, result.text);
    const message = formulaFixMessage(result);
    toast[message.kind](message.text);
  };

  /** Şablon imlece (seçim varsa yerine) eklenir; ön bilgili şablonun kuralı `planInsertion`'da. */
  const onInsertSnippet = (snippet: InsertableSnippet) => {
    if (text === null) return;
    const el = editorRef.current;
    const plan = planInsertion(
      text,
      el?.selectionStart ?? text.length,
      el?.selectionEnd ?? text.length,
      snippet.body,
      snippet.bodyWithFrontMatter,
    );
    if (!plan) {
      toast.info(t("Notta zaten ön bilgi var; \"{ad}\" şablonunda eklenecek başka bir şey yok.", { ad: t(snippet.label) }));
      return;
    }
    const next = `${text.slice(0, plan.start)}${plan.insertion}${text.slice(plan.end)}`;
    applyEditorEdit(plan.insertion, plan.start, plan.end, next);
    toast.ok(
      plan.droppedFrontMatter
        ? t("\"{ad}\" şablonu eklendi; notta zaten ön bilgi olduğu için şablonun ön bilgisi (--- arası) atlandı.", { ad: t(snippet.label) })
        : t("\"{ad}\" şablonu eklendi.", { ad: t(snippet.label) }),
    );
  };

  /** Şablon olarak kaydedilecek metin: seçim varsa seçili kısım, yoksa notun tamamı. */
  const snippetSource = (): SnippetSource => {
    const el = editorRef.current;
    const all = text ?? "";
    if (el && el.selectionEnd > el.selectionStart) {
      const selected = all.slice(el.selectionStart, el.selectionEnd);
      if (selected.trim()) return { text: selected, selection: true };
    }
    return { text: all, selection: false };
  };

  const effective = preview?.options;

  return (
    <>
      <PageHeader title="Markdown → PDF">
        {mdFile && (
          <span className="chip meta-chip">
            <Icon icon={FileText} size={15} />
            {mdFile.name}
          </span>
        )}
      </PageHeader>
      {browserMissing && (
        <div className="banner error">{t("Edge/Chrome bulunamadı; PDF oluşturulamaz. Ayarlar sayfasına bak.")}</div>
      )}
      {draftOffer && (
        <div className="banner warn md-band" role="status">
          <Icon icon={History} />
          <span className="md-band-text">
            {t("{zaman} tarihli kaydedilmemiş bir taslak var ({ad}).", { zaman: formatDraftTime(draftOffer.at), ad: draftOffer.name })}
          </span>
          <span className="md-band-actions">
            <button
              type="button"
              className="small"
              onClick={() => {
                // Yeni not ekranından açılırsa "kaydedilmiş" hâl örnek nottur: taslak kirli sayılır.
                if (text === null) setSaved(SAMPLE);
                setText(draftOffer.text);
                setDraftOffer(null);
              }}
            >
              {t("Taslağı aç")}
            </button>
            <button
              type="button"
              className="link-button"
              onClick={() => {
                drafts.remove(key);
                setDraftOffer(null);
              }}
            >
              {t("Sil")}
            </button>
          </span>
        </div>
      )}
      {encodingNote && (
        <div className="banner warn md-band">
          <Icon icon={Info} />
          <span className="md-band-text">{t("{not} İndirirken UTF-8 kullanılır.", { not: encodingNote })}</span>
        </div>
      )}

      {text === null ? (
        <>
          <DropZone
            onFiles={onFiles}
            accept=".md,.markdown,.txt,.png,.jpg,.jpeg,.gif,.webp,.svg"
            disabled={uploading}
            title={uploading ? t("Yükleniyor…") : t("Markdown notunu (ve kullandığı resimleri) bırak")}
            hint={t("Notta ![[resim.png]] varsa resmi de birlikte bırak; ya da Ayarlar'da Obsidian kasası yolunu tanımla.")}
          />
          <p className="center md-start">
            <button type="button" className="link-button" onClick={() => opened(null, SAMPLE, null)}>
              {t("ya da boş bir notla başla")}
            </button>
          </p>
          {uploadError && <p className="error-text">{uploadError}</p>}
        </>
      ) : (
        <div className="md-studio">
          <div className="md-bar">
            <div className="md-bar-row">
              <div className="md-tools">
                <button type="button" onClick={() => setShowEditor((s) => !s)}>
                  <Icon icon={showEditor ? PanelLeftClose : PanelLeftOpen} size={17} />
                  {showEditor ? t("Düzenleyiciyi gizle") : t("Düzenleyiciyi göster")}
                </button>
                <button
                  type="button"
                  onClick={onFixFormulas}
                  title={FORMULA_FIX_HINT}
                  aria-describedby="formul-onar-aciklama"
                >
                  <Icon icon={WandSparkles} size={17} />
                  {t("Formülleri onar")}
                </button>
                <span id="formul-onar-aciklama" className="sr-only">
                  {FORMULA_FIX_HINT}
                </span>
                <SnippetMenu getSource={snippetSource} onInsert={onInsertSnippet} />
                <label className="md-inline-select">
                  <span className="sr-only">{t("Tema")}</span>
                  <select aria-label={t("Belge teması")} value={opts.theme ?? ""} onChange={(e) => set("theme", e.target.value || null)}>
                    <option value="">{t("Tema: {tema}", { tema: effective?.theme ?? "ders" })}</option>
                    <option value="ders">{t("Ders notu")}</option>
                    <option value="rapor">{t("Rapor")}</option>
                    <option value="sade">{t("Sade")}</option>
                  </select>
                </label>
                <label className="md-inline-select">
                  <span className="sr-only">{t("Kağıt")}</span>
                  <select aria-label={t("Kağıt boyutu")} value={opts.paper ?? ""} onChange={(e) => set("paper", e.target.value || null)}>
                    <option value="">{t("Kağıt: {deger}", { deger: effective?.paper ?? "A4" })}</option>
                    {PAPERS.map((p) => (
                      <option key={p} value={p}>
                        {p}
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  type="button"
                  className={showMoreOpts ? "on" : undefined}
                  aria-expanded={showMoreOpts}
                  onClick={() => setShowMoreOpts((v) => !v)}
                >
                  <Icon icon={SlidersHorizontal} size={16} />
                  {t("Belge ayarları")}
                  {extraOptsCount > 0 && <span className="chip accent small">{extraOptsCount}</span>}
                  <Icon icon={ChevronDown} size={15} className={showMoreOpts ? "flip" : undefined} />
                </button>
                {appTheme === "dark" && (
                  <button
                    type="button"
                    onClick={() => setBrightPaper((b) => !b)}
                    title={brightPaper ? t("Önizlemeyi koyu tema için yumuşat") : t("Gerçek beyaz baskı kağıdı görünümü")}
                  >
                    <Icon icon={brightPaper ? Moon : Sun} size={16} />
                    {brightPaper ? t("Yumuşat") : t("Parlak kağıt")}
                  </button>
                )}
              </div>
              <button
                type="button"
                className="primary md-build"
                disabled={job.running || browserMissing}
                onClick={() => {
                  builtText.current = text;
                  void job.start({
                    type: "md_to_pdf",
                    file: mdFile?.id,
                    text,
                    name: noteName,
                    attachments: attachmentIds,
                    options,
                  });
                }}
              >
                <Icon icon={FileDown} />
                {job.running ? t("PDF oluşturuluyor…") : t("PDF oluştur")}
              </button>
            </div>
            {showMoreOpts && (
              <div className="md-options">
                {(
                  [
                    ["landscape", t("Yön"), t("Yatay"), t("Dikey")],
                    ["toc", t("İçindekiler"), t("Var"), t("Yok")],
                    ["cover", t("Kapak"), t("Var"), t("Yok")],
                    ["page_numbers", t("Sayfa no"), t("Var"), t("Yok")],
                  ] as const
                ).map(([key, label, on, off]) => (
                  <label className="field" key={key}>
                    {label}
                    <select value={triState(opts[key])} onChange={(e) => set(key, fromTri(e.target.value))}>
                      <option value="">{t("Otomatik")}</option>
                      <option value="1">{on}</option>
                      <option value="0">{off}</option>
                    </select>
                  </label>
                ))}
                <label className="field">
                  {t("Kenar (mm)")}
                  <input
                    className="input"
                    type="number"
                    min={0}
                    max={60}
                    placeholder="18"
                    value={opts.margin_mm ?? ""}
                    onChange={(e) => set("margin_mm", e.target.value === "" ? null : Number(e.target.value))}
                  />
                </label>
                <label className="field">
                  {t("Yazı (pt)")}
                  <input
                    className="input"
                    type="number"
                    min={6}
                    max={24}
                    step={0.5}
                    placeholder={t("tema")}
                    value={opts.font_size_pt ?? ""}
                    onChange={(e) => set("font_size_pt", e.target.value === "" ? null : Number(e.target.value))}
                  />
                </label>
              </div>
            )}
          </div>
          {uploadError && (
            <div className="banner error" role="alert">
              {uploadError}
            </div>
          )}
          <JobPanel job={job.job} error={job.error} />

          <div className={`md-layout${showEditor ? "" : " solo"}`}>
            <section className="md-left">
              <div className="md-attach">
                {attachments.length > 0 && (
                  <ul className="chips" aria-label={t("Ekler")}>
                    {attachments.map((a) => (
                      <li key={a.id}>
                        <Icon icon={Paperclip} size={15} />
                        <span className="chip-name">{a.name}</span>
                        <button
                          type="button"
                          className="icon-button"
                          aria-label={t("{ad} çıkar", { ad: a.name })}
                          onClick={() => setAttachments((all) => all.filter((x) => x.id !== a.id))}
                        >
                          <Icon icon={X} size={16} />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
                <DropZone
                  compact
                  onFiles={onFiles}
                  accept=".md,.markdown,.txt,.png,.jpg,.jpeg,.gif,.webp,.svg"
                  disabled={uploading}
                  title={
                    uploading ? (
                      t("Yükleniyor…")
                    ) : (
                      <>
                        <Icon icon={Plus} size={16} />
                        {t("Resim / başka not ekle")}
                      </>
                    )
                  }
                />
              </div>
              {showEditor && (
                <textarea
                  ref={editorRef}
                  className="md-editor"
                  spellCheck={false}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  onPaste={(e) => void onEditorPaste(e)}
                  aria-label={t("Markdown metni")}
                />
              )}
              <p className="md-save-line small">
                {dirty ? (
                  <span className="warn-line">
                    <Icon icon={CircleDot} size={14} />
                    {t("Kaydedilmemiş değişiklik var (taslak bu tarayıcıda tutuluyor).")}
                  </span>
                ) : (
                  <span className="muted">{t("Değişiklik yok.")}</span>
                )}
                <button type="button" className="link-button" onClick={downloadNote}>
                  <Icon icon={Download} size={15} />
                  {t("Notu indir (.md)")}
                </button>
              </p>
            </section>

            <section className={`md-preview${brightPaper ? " bright-paper" : ""}`} aria-label={t("Önizleme")}>
              {previewError && <div className="banner error">{previewError}</div>}
              {preview && preview.warnings.length > 0 && (
                <details className="warnings">
                  <summary>{t("{n} uyarı", { n: preview.warnings.length })}</summary>
                  <ul>
                    {preview.warnings.map((w) => (
                      <li key={w}>{w}</li>
                    ))}
                  </ul>
                </details>
              )}
              {/* Önizleme HTML'i içerik güvenlik politikası taşır: yalnızca sunucunun nonce verdiği
                  KaTeX betikleri çalışır, notun içindeki betikler ve ağ istekleri engellenir. */}
              <PreviewFrame html={preview?.html ?? ""} />
            </section>
          </div>
        </div>
      )}
    </>
  );
}
