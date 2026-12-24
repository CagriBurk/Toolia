import { LoaderCircle, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { filesFromClipboard, isEditableTarget, useIncomingFiles } from "../incoming";
import { t } from "../i18n";
import { currentSink } from "../sink";
import { toast } from "../toast";
import Icon from "./Icon";

const PASSIVE_SECTIONS = new Set(["araclar", "isler", "ayarlar"]);
// Kendi özel yapıştırma işleyicisi olan ekranlarda genel Ctrl+V devre dışı kalır.
const CUSTOM_PASTE_SECTIONS = new Set(["md"]);

/** Araç ekranında dosyayı aracın kendi alıcısına verir; ekran değişmez. */
function giveToTool(files: File[]): void {
  const sink = currentSink();
  if (!sink) toast.info(t("Bu ekran şu an yeni dosya almıyor. Önce seçili dosyayı listeden çıkar ya da Araçlar'a dön."));
  else if (sink.busy) toast.info(t("Önceki dosyalar hâlâ yükleniyor; bitince yeniden dene."));
  else sink.take(files);
}

/** Pencerenin herhangi bir yerine dosya sürüklenince açılan manyetik bırakma perdesi ve genel
 * panodan yapıştırma (Ctrl+V) dinleyicisi. Araçlar, İşler ve Ayarlar'da dosya yüklenip uygun
 * araca gidilir. Araç ekranında perde açılmaz: kutunun dışına bırakılan ya da yapıştırılan
 * dosya açık aracın kendi listesine girer (`sink.ts`). */
export default function GlobalDropOverlay({ section }: { section: string }) {
  const [active, setActive] = useState(false);
  const depth = useRef(0);
  const { receive, uploading, progress } = useIncomingFiles();
  const dropEnabled = PASSIVE_SECTIONS.has(section);
  const pasteEnabled = !CUSTOM_PASTE_SECTIONS.has(section);

  useEffect(() => {
    if (!dropEnabled) {
      depth.current = 0;
      setActive(false);
      // Kutunun ya da sayfa ızgarasının aldığı bırakma `defaultPrevented` gelir.
      const mine = (e: DragEvent) => !e.defaultPrevented && Array.from(e.dataTransfer?.types ?? []).includes("Files");
      const onToolDragOver = (e: DragEvent) => {
        if (mine(e)) e.preventDefault();
      };
      const onToolDrop = (e: DragEvent) => {
        if (!mine(e)) return;
        e.preventDefault();
        const files = Array.from(e.dataTransfer?.files ?? []);
        if (files.length) giveToTool(files);
      };
      window.addEventListener("dragover", onToolDragOver);
      window.addEventListener("drop", onToolDrop);
      return () => {
        window.removeEventListener("dragover", onToolDragOver);
        window.removeEventListener("drop", onToolDrop);
      };
    }

    const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");
    const insideDropzone = (target: EventTarget | null) =>
      target instanceof Element && !!target.closest(".dropzone");

    const onDragEnter = (e: DragEvent) => {
      if (!hasFiles(e) || e.defaultPrevented) return; // ana ekran kendi sahnesinde karşılar
      depth.current++;
      if (!insideDropzone(e.target)) setActive(true);
    };
    const onDragOver = (e: DragEvent) => {
      if (!hasFiles(e) || e.defaultPrevented) return;
      if (insideDropzone(e.target)) {
        setActive(false);
        return;
      }
      e.preventDefault();
      setActive(true);
    };
    const onDragLeave = () => {
      depth.current = Math.max(0, depth.current - 1);
      if (depth.current === 0) setActive(false);
    };
    const onDrop = (e: DragEvent) => {
      depth.current = 0;
      setActive(false);
      if (!hasFiles(e) || insideDropzone(e.target)) return;
      e.preventDefault();
      const files = Array.from(e.dataTransfer?.files ?? []);
      if (files.length) void receive(files);
    };

    window.addEventListener("dragenter", onDragEnter);
    window.addEventListener("dragover", onDragOver);
    window.addEventListener("dragleave", onDragLeave);
    window.addEventListener("drop", onDrop);
    return () => {
      window.removeEventListener("dragenter", onDragEnter);
      window.removeEventListener("dragover", onDragOver);
      window.removeEventListener("dragleave", onDragLeave);
      window.removeEventListener("drop", onDrop);
    };
  }, [dropEnabled, receive]);

  useEffect(() => {
    if (!pasteEnabled) return;

    const onPaste = (e: ClipboardEvent) => {
      if (e.defaultPrevented) return;
      if (document.querySelector("dialog[open]")) return;
      if (isEditableTarget(e.target) || isEditableTarget(document.activeElement)) return;
      const files = filesFromClipboard(e.clipboardData);
      if (!files.length) return;
      e.preventDefault();
      if (dropEnabled) void receive(files);
      else giveToTool(files);
    };

    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [pasteEnabled, dropEnabled, receive]);

  if (!active && !uploading) return null;

  if (active) {
    return (
      <div className="global-drop" aria-hidden="true">
        <div className="global-drop-card">
          <span className="global-drop-icon">
            <Icon icon={Upload} size={28} strokeWidth={2.1} />
          </span>
          <strong>{t("Dosyayı buraya bırak")}</strong>
          <span>{t("PDF, resim, Office ya da Markdown — Toolia uygun aracı otomatik açar.")}</span>
        </div>
      </div>
    );
  }

  return (
    <div className="global-drop" role="status" aria-live="polite">
      <div className="global-drop-card">
        <span className="global-drop-icon">
          <Icon icon={LoaderCircle} size={28} strokeWidth={2.1} className="spin" />
        </span>
        <strong>
          {progress !== null && progress > 0
            ? t("Yükleniyor… %{p}", { p: Math.round(progress * 100) })
            : t("Yükleniyor…")}
        </strong>
        <span>{t("Dosya hazırlanıyor, uygun araç açılacak.")}</span>
      </div>
    </div>
  );
}
