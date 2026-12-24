import { Upload } from "lucide-react";
import { useId, useRef, useState, type ReactNode } from "react";
import { t } from "../i18n";
import Icon from "./Icon";

interface Props {
  onFiles: (files: File[]) => void;
  accept?: string;
  multiple?: boolean;
  title?: ReactNode;
  hint?: ReactNode;
  compact?: boolean;
  /** Boş ana ekran: bırakma alanı sahnedeki kâğıdın kendisi. */
  sheet?: boolean;
  disabled?: boolean;
}

/** Sürükle-bırak ya da tıklayıp seç. Klavyeyle de açılır (Enter/Boşluk). */
export default function DropZone({ onFiles, accept, multiple = true, title, hint, compact, sheet, disabled }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const depth = useRef(0);
  const id = useId();

  const take = (list: FileList | null) => {
    if (!list || disabled) return;
    const files = Array.from(list);
    if (files.length) onFiles(multiple ? files : files.slice(0, 1));
  };

  return (
    <div
      className={`dropzone${over ? " over" : ""}${compact ? " compact" : ""}${sheet ? " sheet" : ""}${disabled ? " disabled" : ""}`}
      role="button"
      tabIndex={disabled ? -1 : 0}
      aria-disabled={disabled}
      aria-labelledby={`${id}-t`}
      aria-describedby={hint ? `${id}-h` : undefined}
      onClick={() => !disabled && input.current?.click()}
      onKeyDown={(e) => {
        if (disabled) return;
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          input.current?.click();
        }
      }}
      onDragEnter={(e) => {
        e.preventDefault();
        if (disabled) return;
        depth.current++;
        setOver(true);
      }}
      onDragOver={(e) => e.preventDefault()}
      onDragLeave={() => {
        depth.current = Math.max(0, depth.current - 1);
        if (depth.current === 0) setOver(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        depth.current = 0;
        setOver(false);
        take(e.dataTransfer.files);
      }}
    >
      <div>
        <p id={`${id}-t`} className="dropzone-title">
          {title ?? t("Dosyaları buraya bırak ya da tıklayıp seç")}
        </p>
        {hint && (
          <p id={`${id}-h`} className="muted">
            {hint}
          </p>
        )}
      </div>
      {/* Bütün alan zaten düğme: bu yalnızca görünüm (iç içe düğme olmasın). */}
      {sheet && (
        <span className="dropzone-cta" aria-hidden="true">
          <Icon icon={Upload} size={18} strokeWidth={2.2} />
          {t("Dosya seç")}
        </span>
      )}
      <input
        ref={input}
        type="file"
        hidden
        accept={accept}
        multiple={multiple}
        onClick={(e) => e.stopPropagation()}
        onChange={(e) => {
          take(e.target.files);
          e.target.value = "";
        }}
      />
    </div>
  );
}
