import { ArrowLeftRight, Download, FileText, Star, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent } from "react";
import { api, errorMessage, formatSize, type EnginesResponse, type FileMeta } from "../api";
import DropZone from "../components/DropZone";
import Icon from "../components/Icon";
import RecentFiles, { ago } from "../components/RecentFiles";
import Sheet from "../components/Sheet";
import ToolDemo, { DEMO_TRANSFORM } from "../components/ToolDemo";
import ToolGlyph from "../components/ToolGlyph";
import { toggleFavorite, useFavorites } from "../favorites";
import { useJobActivity, useUpload } from "../hooks";
import { t } from "../i18n";
import { navigate } from "../router";
import { toast } from "../toast";
import { accepts, defaultTool, toolHref } from "../stage";
import { commonConvertTargets, GROUP_TONE, LATEX_KINDS, TOOLS, type Tool, type ToolGroup } from "../tools";

type Query = Record<string, string | string[]>;
type Dropped = Pick<FileMeta, "id" | "name" | "kind">;

/** Bırakılan dosyalar için yapılacak iş: doğrudan bir araca git, PDF ile başka biçim arasında
 * seçtir ya da birlikte işlenemediklerini söyle. */
export type HomeRoute =
  | { type: "go"; path: string; query?: Query }
  | { type: "choose"; pdfPath: string; ids: string[]; targets: string[]; what: string }
  | { type: "error"; message: string };

/** Bırakılan dosyaların türüne göre en uygun araç. Hepsi resim ya da hepsi Office belgesiyse ve
 * ortak bir dönüştürme hedefi varsa PDF ile başka biçim arasında seçim sorulur. */
export function homeRoute(files: Dropped[]): HomeRoute {
  const md = files.find((f) => f.kind === "markdown");
  if (md) {
    const ek = files.filter((f) => f.id !== md.id).map((f) => f.id);
    return { type: "go", path: "md", query: ek.length ? { dosya: md.id, ek } : { dosya: md.id } };
  }
  const ids = files.map((f) => f.id);
  const all = (...kinds: FileMeta["kind"][]) => files.every((f) => kinds.includes(f.kind));
  if (all("pdf")) {
    return ids.length === 1 ? { type: "go", path: `duzenle/${ids[0]}` } : { type: "go", path: "birlestir", query: { dosya: ids } };
  }
  // LaTeX projesi: zip ya da .tex, yanında resim / PDF şekiller / .bib / .csv / .txt (LaTeX aracının türleri).
  if (files.some((f) => f.kind === "tex" || f.kind === "zip") && all(...LATEX_KINDS)) {
    return { type: "go", path: "latex", query: { dosya: ids } };
  }
  const pdfPath = all("image") ? "resimden" : all("office", "html", "text") ? "office" : null;
  if (!pdfPath) return { type: "error", message: t("Bu dosya türleri birlikte işlenemiyor. PDF, resim, Office belgesi, Markdown ya da LaTeX bırak.") };
  // HTML / TXT'nin dönüştürme hedefi yok; yalnız saf resim ya da saf Office seçimi sorulur.
  const targets = pdfPath === "resimden" || all("office") ? commonConvertTargets(files.map((f) => f.name)) : [];
  if (!targets.length) return { type: "go", path: pdfPath, query: { dosya: ids } };
  const n = files.length;
  const what = pdfPath === "resimden" ? t("{n} resim yüklendi.", { n }) : n === 1 ? t("Belge yüklendi.") : t("{n} belge yüklendi.", { n });
  return { type: "choose", pdfPath, ids, targets, what };
}

/** Hedeflerin kısa adları: [".jpg", ".png"] → "JPG, PNG". */
export function targetNames(targets: string[]): string {
  return targets.map((t) => t.replace(/^\./, "").toUpperCase()).join(", ");
}

// Dizinin iki sütunu: uzunlukları yakın olsun diye gruplar böyle eşleşir.
const COLUMNS: ToolGroup[][] = [
  ["Dönüştür", "Ekle"],
  ["Düzenle", "Optimize ve güvenlik"],
];
// İmza kitaplığındaki resimler kullanıcının "dosyaları" değil (sunucu da ayrı listeler).
const SIGNATURE_TAG = "signature";
const RECENT_LIMIT = 6;
const A4 = 0.7071; // resmi olmayan ya da henüz yüklenmeyen kâğıdın en / boy oranı
const PEEK_DELAY = 90; // fare dizinin üstünden geçerken sahne her satırda değişmesin (ms)

const byId = (id: string | null) => TOOLS.find((x) => x.id === id) ?? null;

/** Son dosyalar (en yeniler başta). Sunucu yoklanmaz: pencereye dönülünce, bu oturumda başlatılan
 * bir iş bitince ve ana ekrandan yükleme yapılınca yenilenir. */
function useRecentFiles(refreshKey: number) {
  const [files, setFiles] = useState<FileMeta[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [focusCount, setFocusCount] = useState(0);
  const { running, done, failed } = useJobActivity();

  useEffect(() => {
    const again = () => {
      if (document.visibilityState === "visible") setFocusCount((n) => n + 1);
    };
    window.addEventListener("focus", again);
    document.addEventListener("visibilitychange", again);
    return () => {
      window.removeEventListener("focus", again);
      document.removeEventListener("visibilitychange", again);
    };
  }, []);

  useEffect(() => {
    let alive = true;
    api
      .files()
      .then((all) => {
        if (!alive) return;
        setFiles(all.filter((f) => f.tag !== SIGNATURE_TAG).sort((a, b) => b.updated - a.updated).slice(0, RECENT_LIMIT));
        setError(null);
      })
      .catch((e) => alive && setError(errorMessage(e)));
    return () => {
      alive = false;
    };
  }, [refreshKey, focusCount, running, done, failed]);

  return { files, error };
}

const fileMeta = (f: FileMeta) =>
  [f.page_count ? t("{n} sayfa", { n: f.page_count }) : null, formatSize(f.size), f.encrypted ? t("şifreli") : null, ago(f.updated)]
    .filter(Boolean)
    .join(" · ");

/** Ana ekran. Solda sahne: seçili dosyanın gerçek ilk sayfası; bir araca gelince o aracın sayfaya
 * ne yapacağı aynı sayfada görünür. Sağda son dosyalar ve bütün araçlar. */
export default function Home({ engines, onSearch }: { engines: EnginesResponse | null; onSearch: () => void }) {
  const { upload, uploading, progress, error } = useUpload();
  const [notice, setNotice] = useState<string | null>(null);
  const [choice, setChoice] = useState<Extract<HomeRoute, { type: "choose" }> | null>(null);
  const [uploads, setUploads] = useState(0);
  const recent = useRecentFiles(uploads);
  const [picked, setPicked] = useState<FileMeta[] | null>(null);
  const [peek, setPeek] = useState<string | null>(null);
  // Dokunmatikte simgeye dokununca açık kalır; sahne listenin üstüne yapışır.
  const [pinned, setPinned] = useState(false);
  const [dock, setDock] = useState("");
  const [dragging, setDragging] = useState(false);
  const [shape, setShape] = useState({ id: "", ratio: A4 });
  const favorites = useFavorites();
  const stage = useRef<HTMLElement>(null);
  const toPdf = useRef<HTMLButtonElement>(null);
  const timer = useRef(0);
  const touch = useRef(false);

  // Sahne: kullanıcının seçtiği, yoksa en son dosya. Silinen dosya sahnede kalmaz.
  const files = useMemo(() => {
    if (!recent.files) return picked ?? [];
    if (picked?.length && (choice || picked.every((p) => recent.files!.some((f) => f.id === p.id)))) return picked;
    return recent.files.slice(0, 1);
  }, [picked, recent.files, choice]);
  const file = files[0] ?? null;
  // Liste gelmeden bırakma kutusu çizilmez: kutu kâğıttan başlığa taşınırken açık olan dosya
  // penceresinin seçimi kayboluyordu.
  const loading = !recent.files && !recent.error && !picked;

  const standard = defaultTool(files);
  const peeked = byId(peek);
  const tool = peeked ?? standard;
  const tone = tool?.tone ?? "g2";

  // Dar ekranda sahne liste gezilirken görünmez olur; gösterim sürerken ekranın, satırın olmadığı
  // yarısına yanaşır (satırı örtse imleç satırdan çıkar, gösterim titrerdi). Akıştaki yeri
  // `--stage-h` kadar boş kalır: liste kaymaz.
  const apply = (id: string | null) => {
    const home = stage.current?.parentElement;
    if (id && home && stage.current) {
      if (!home.className.includes("dock")) home.style.setProperty("--stage-h", `${stage.current.offsetHeight}px`);
      const rowEl = home.querySelector(`.tool-item[data-tool="${id}"]`);
      const bar = document.querySelector(".topbar")?.getBoundingClientRect().bottom ?? 0;
      const visible = home.getBoundingClientRect().top >= bar - 8;
      setDock(visible || !rowEl ? "" : rowEl.getBoundingClientRect().top > window.innerHeight / 2 ? "dock-top" : "dock-below");
    } else setDock("");
    setPeek(id);
  };
  const show = (id: string | null, delay = 0) => {
    window.clearTimeout(timer.current);
    if (!delay) apply(id);
    else timer.current = window.setTimeout(() => apply(id), delay);
  };
  const unpin = useCallback(() => {
    window.clearTimeout(timer.current);
    setPinned(false);
    setDock("");
    setPeek(null);
  }, []);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      window.clearTimeout(timer.current);
    };
  }, []);

  // "/" araç aramasını (komut paleti) açar; yazı alanında ya da açık pencerede değilken.
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        if (document.querySelector("dialog[open], .modal")) return;
        const target = e.target as HTMLElement | null;
        const tag = target?.tagName;
        if ((tag === "INPUT" && (target as HTMLInputElement).type !== "radio") || tag === "TEXTAREA" || tag === "SELECT" || target?.isContentEditable) {
          return;
        }
        e.preventDefault();
        onSearch();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onSearch]);

  const closeChoice = useCallback(() => {
    // Odak karttaysa kaybolmasın: bırakma alanına döner.
    const inside = stage.current?.querySelector(".home-choice")?.contains(document.activeElement);
    setChoice(null);
    if (inside) stage.current?.querySelector<HTMLElement>(".dropzone")?.focus();
  }, []);

  // Seçim kartı: odak birincil düğmede (Enter = PDF'e çevir); Esc kapatır.
  useEffect(() => {
    if (choice) toPdf.current?.focus();
  }, [choice]);
  useEffect(() => {
    if (!choice && !pinned) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented || document.querySelector("dialog[open], .modal")) return;
      e.preventDefault();
      if (choice) closeChoice();
      else unpin();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [choice, closeChoice, pinned, unpin]);

  const missing = (item: Tool) =>
    engines ? engines.engines.filter((e) => item.needs?.includes(e.key) && !e.ok).map((e) => e.name) : [];

  /** `target`: dosya doğrudan bir aracın üstüne bırakıldıysa o araç; yoksa türüne göre. */
  const onFiles = async (list: File[], target: Tool | null = null) => {
    setNotice(null);
    setChoice(null);
    unpin();
    const metas = await upload(list);
    // Yükleme sürerken başka ekrana geçildiyse oradan koparma: dosya son dosyalarda durur.
    if (!metas.length || !alive.current) return;
    if (target) {
      const fit = metas.filter((m) => target.kinds.includes(m.kind));
      const good = target.multiple ? fit : fit.slice(0, 1);
      if (good.length) {
        const rest = metas.filter((m) => !good.includes(m)).map((m) => m.name);
        if (rest.length) toast.info(t("{tool} şunları almadı: {names}. İşler ve dosyalar'da duruyorlar.", { tool: t(target.title), names: rest.join(", ") }));
        window.location.hash = toolHref(target, good);
        return;
      }
      setUploads((n) => n + 1);
      setPicked(metas.slice(0, 1));
      setNotice(t("{tool} bu dosyayı almıyor. Uygun araçlar koyu yazıyla görünüyor.", { tool: t(target.title) }));
      return;
    }
    const next = homeRoute(metas);
    if (next.type === "go") return navigate(next.path, next.query);
    setPicked(metas);
    setUploads((n) => n + 1);
    if (next.type === "choose") setChoice(next);
    else setNotice(next.message);
  };

  // Pencerenin her yerine bırakılabilir; bir aracın satırına bırakılırsa dosya o araçla açılır.
  const drop = useRef(onFiles);
  drop.current = onFiles;
  const busy = useRef(uploading);
  busy.current = uploading;
  useEffect(() => {
    const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");
    const rowTool = (e: DragEvent) =>
      byId((e.target instanceof Element ? e.target.closest<HTMLElement>("[data-tool]")?.dataset.tool : null) ?? null);
    const over = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      e.stopPropagation(); // kutunun kendi 'üzerinde' hâli takılı kalmasın
      setDragging(true);
      setPeek(rowTool(e)?.id ?? null);
    };
    const leave = (e: DragEvent) => {
      if (e.relatedTarget) return; // pencerenin içinde öğe değiştirdi
      setDragging(false);
      setPeek(null);
    };
    const dropped = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      e.stopPropagation();
      setDragging(false);
      setPeek(null);
      const list = Array.from(e.dataTransfer?.files ?? []);
      if (list.length && !busy.current) void drop.current(list, rowTool(e));
    };
    window.addEventListener("dragenter", over, true);
    window.addEventListener("dragover", over, true);
    window.addEventListener("dragleave", leave, true);
    window.addEventListener("drop", dropped, true);
    return () => {
      window.removeEventListener("dragenter", over, true);
      window.removeEventListener("dragover", over, true);
      window.removeEventListener("dragleave", leave, true);
      window.removeEventListener("drop", dropped, true);
    };
  }, []);

  const onIndexPointerOver = (e: ReactPointerEvent) => {
    if (e.pointerType === "touch" || dragging) return;
    const id = (e.target as Element).closest<HTMLElement>("[data-tool]")?.dataset.tool;
    if (id) show(id, PEEK_DELAY);
  };

  const row = (item: Tool) => {
    const lacking = missing(item);
    const isFav = favorites.includes(item.id);
    const title = t(item.title);
    const off = files.length > 0 && !accepts(item, files);
    return (
      <li key={item.id} className="tool-item" data-tool={item.id}>
        <a
          className={`tool-card active${off ? " off" : ""}${tool?.id === item.id ? " on" : ""}`}
          href={toolHref(item, files)}
          aria-describedby={`arac-${item.id}`}
          onPointerDown={(e) => (touch.current = e.pointerType === "touch")}
          onClick={(e) => {
            // Dokunmatikte üzerine gelme yok: simgeye dokunmak gösterir, ada dokunmak açar.
            if (!touch.current || !(e.target as Element).closest(".tool-peek")) return;
            e.preventDefault();
            if (pinned && peek === item.id) unpin();
            else {
              setPinned(true);
              show(item.id);
            }
          }}
        >
          <span className="tool-peek">
            <ToolGlyph id={item.id} />
          </span>
          <span className="tool-card-title">
            {title}
            {isFav && <Icon icon={Star} size={13} fill="currentColor" className="tool-fav-mark" />}
            {lacking.length > 0 && <span className="tool-lacking">{t("Eksik: {list}", { list: lacking.join(", ") })}</span>}
          </span>
        </a>
        <span id={`arac-${item.id}`} hidden>
          {t(item.description)}
        </span>
        <button
          type="button"
          className={`tool-fav${isFav ? " on" : ""}`}
          aria-label={isFav ? t("{tool} sık kullanılanlardan çıkar", { tool: title }) : t("{tool} sık kullanılanlara ekle", { tool: title })}
          aria-pressed={isFav}
          title={isFav ? t("Sık kullanılanlardan çıkar") : t("Sık kullanılanlara ekle")}
          onClick={() => toggleFavorite(item.id)}
        >
          <Icon icon={Star} size={16} fill={isFav ? "currentColor" : "none"} />
        </button>
      </li>
    );
  };

  const percent = Math.round((progress ?? 0) * 100);
  const fits = !!tool && accepts(tool, files);
  const favTools = TOOLS.filter((x) => favorites.includes(x.id));
  // Dokunmatikte sürükleyip bırakma yok.
  const coarse = window.matchMedia?.("(pointer: coarse)").matches ?? false;
  const dropTitle = uploading ? t("Yükleniyor… %{p}", { p: percent }) : coarse ? t("Başka dosya seç") : t("Dosyayı buraya bırak");

  return (
    <div className={`home${pinned ? " pinned" : dock ? ` ${dock}` : ""}${dragging ? " dragging" : ""}`}>
      <section ref={stage} className={`stage ${tone}${file ? "" : " empty"}`} aria-labelledby="home-baslik">
        <div className="stage-head">
          <div className="stage-file">
            <h1 id="home-baslik">{file ? file.name : t("Dosyanı seç, sonucu sayfanda gör")}</h1>
            <p>
              {!file
                ? t("Hiçbir dosya bu bilgisayardan çıkmaz.")
                : files.length > 1
                  ? t("ve {n} dosya daha", { n: files.length - 1 })
                  : fileMeta(file)}
            </p>
          </div>
          {file && (
            <div className="stage-actions">
              {files.length === 1 && (
                <a className="icon-button" href={api.downloadUrl(file.id)} aria-label={t("{name} dosyasını indir", { name: file.name })} title={t("İndir")}>
                  <Icon icon={Download} size={20} />
                </a>
              )}
              <DropZone compact onFiles={(l) => void onFiles(l)} disabled={uploading} title={dropTitle} hint={t("ya da tıklayıp seç")} />
            </div>
          )}
        </div>

        <div className="stage-table">
          {file ? (
            <div className="stage-sheet" style={{ "--ratio": shape.id === file.id ? shape.ratio : A4 } as CSSProperties}>
              <div className="stage-page" style={peeked ? { transform: DEMO_TRANSFORM[peeked.id] } : undefined}>
                <Sheet file={file} onRatio={(r) => setShape({ id: file.id, ratio: Math.min(1.9, Math.max(0.5, r)) })} note />
              </div>
              {peeked && <ToolDemo key={`${peeked.id}-${file.id}`} tool={peeked.id} file={file} />}
            </div>
          ) : loading ? (
            <div className="stage-sheet" style={{ "--ratio": A4 } as CSSProperties}>
              <div className="stage-page" />
            </div>
          ) : (
            <DropZone sheet onFiles={(l) => void onFiles(l)} disabled={uploading} title={coarse && !uploading ? t("Başlamak için dosya seç") : dropTitle} hint={t("PDF, Word, Excel, PowerPoint, Markdown ya da fotoğraf · birden çok dosya olur")} />
          )}
        </div>

        {choice ? (
          <section className="home-choice" aria-labelledby="home-secim">
            <div className="home-choice-head">
              <div>
                <h2 id="home-secim">{t("Ne yapmak istiyorsun?")}</h2>
                <p>{choice.what}</p>
              </div>
              <button type="button" className="icon-button" aria-label={t("Kapat (Esc)")} title={t("Kapat (Esc)")} onClick={closeChoice}>
                <Icon icon={X} />
              </button>
            </div>
            <div className="home-choice-actions">
              <button ref={toPdf} type="button" className="primary" onClick={() => navigate(choice.pdfPath, { dosya: choice.ids })}>
                <Icon icon={FileText} />
                {t("PDF'e çevir")}
              </button>
              <button type="button" aria-describedby="home-secim-hedef" onClick={() => navigate("donustur", { dosya: choice.ids })}>
                <Icon icon={ArrowLeftRight} />
                {t("Başka biçime dönüştür")}
              </button>
            </div>
            <div id="home-secim-hedef" className="home-choice-quick">
              <span>{t("Hızlı hedef:")}</span>
              {choice.targets.map((target) => (
                <button key={target} type="button" className="small" onClick={() => navigate("donustur", { dosya: choice.ids, hedef: target })}>
                  {target.replace(/^\./, "").toUpperCase()}
                </button>
              ))}
            </div>
          </section>
        ) : (
          <div className="stage-caption">
            <div className="stage-tool">
              <p className="stage-tool-name">
                {dragging
                  ? peeked
                    ? t("Bırak: {tool} açılır", { tool: t(peeked.title) })
                    : t("Bırak, uygun araç açılsın")
                  : tool
                    ? t(tool.title)
                    : t("Uygun araç kendiliğinden açılır")}
              </p>
              <p>
                {tool
                  ? t(tool.description)
                  : t("Tek PDF düzenleyicide açılır, birden çok PDF birleştirilir, Markdown ve Word PDF olur. Dosyayı bir aracın üstüne de bırakabilirsin.")}
                {peeked && file && !fits && !dragging && `. ${t("Sahnedeki dosyayı almaz, boş açılır.")}`}
              </p>
            </div>
            {tool && (
              <div className={`stage-go${peeked && !pinned ? " idle" : ""}`}>
                {pinned && (
                  <button
                    type="button"
                    className="icon-button"
                    aria-pressed={favorites.includes(tool.id)}
                    aria-label={
                      favorites.includes(tool.id)
                        ? t("{tool} sık kullanılanlardan çıkar", { tool: t(tool.title) })
                        : t("{tool} sık kullanılanlara ekle", { tool: t(tool.title) })
                    }
                    onClick={() => toggleFavorite(tool.id)}
                  >
                    <Icon icon={Star} size={20} fill={favorites.includes(tool.id) ? "currentColor" : "none"} />
                  </button>
                )}
                <a className="button primary" href={toolHref(tool, files)} aria-label={t("{tool} aracını aç", { tool: t(tool.title) })}>
                  {t("Aç")}
                </a>
                {pinned && (
                  <button type="button" className="icon-button" aria-label={t("Kapat")} onClick={unpin}>
                    <Icon icon={X} size={20} />
                  </button>
                )}
              </div>
            )}
          </div>
        )}
        {(error || notice) && (
          <p className="stage-notice" role="alert">
            {error ?? notice}
          </p>
        )}
        {uploading && <span className="stage-progress" style={{ transform: `scaleX(${Math.max(0.03, progress ?? 0)})` }} aria-hidden="true" />}
      </section>

      <div className="home-side">
        <RecentFiles
          files={recent.files}
          error={recent.error}
          selected={choice ? null : (file?.id ?? null)}
          retentionHours={engines?.retention_hours}
          onSelect={(f) => {
            unpin();
            setChoice(null);
            setNotice(null);
            setPicked([f]);
          }}
        />
        <section
          className="tool-index"
          aria-labelledby="home-araclar"
          onFocus={(e) => {
            // Klavye: araç, yıldızı ve sık kullanılan bağlantısı aynı gösterimi açık tutar.
            const id = e.target.closest<HTMLElement>("[data-tool]")?.dataset.tool;
            if (id && e.target.matches(":focus-visible")) show(id);
          }}
          onBlur={(e) => {
            if (!pinned && !(e.relatedTarget as Element | null)?.closest("[data-tool]")) show(null);
          }}
          onPointerOver={onIndexPointerOver}
          onPointerLeave={(e) => e.pointerType !== "touch" && !dragging && show(null)}
        >
          <h2 id="home-araclar" className="sr-only">
            {t("Tüm araçlar")}
          </h2>
          {file && (
            <p className="hint">
              {coarse ? t("Simgeye dokun: ne yaptığını sayfanda gör. Ada dokun: aç.") : t("Bir aracın üstüne gel: sayfana ne yapacağını solda gör.")}
            </p>
          )}
          {favTools.length > 0 && (
            <div className="fav-strip">
              <h3 id="sik">{t("Sık kullanılanlar")}</h3>
              <ul aria-labelledby="sik">
                {favTools.map((x) => (
                  <li key={x.id} data-tool={x.id}>
                    <a className={`fav-link ${x.tone}`} href={toolHref(x, files)}>
                      {t(x.title)}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div className="tool-columns">
            {COLUMNS.map((groups) => (
              <div key={groups[0]}>
                {groups.map((group) => (
                  <div key={group} className={`tool-group tone-${GROUP_TONE[group]}`}>
                    <h3 id={`grup-${GROUP_TONE[group]}`}>{t(group)}</h3>
                    <ul aria-labelledby={`grup-${GROUP_TONE[group]}`}>{TOOLS.filter((x) => x.group === group).map(row)}</ul>
                  </div>
                ))}
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
