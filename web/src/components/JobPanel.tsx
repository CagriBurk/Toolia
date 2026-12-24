import {
  Ban,
  Check,
  ChevronDown,
  ChevronRight,
  CircleAlert,
  Clock,
  Download,
  FileArchive,
  LoaderCircle,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type FocusEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { api, formatSize, type FileMeta, type Job } from "../api";
import { navigate, useRoute } from "../router";
import { t } from "../i18n";
import { toolForRoute } from "../tools";
import { fileType, fileTypeTone } from "./FilePicker";
import Icon from "./Icon";
import ToolGlyph from "./ToolGlyph";

interface ContinueOption {
  route: string;
  label: string;
}

const PDF_CONTINUE: ContinueOption[] = [
  { route: "sikistir", label: "Sıkıştır" },
  { route: "filigran", label: "Filigran" },
  { route: "sayfa-no", label: "Sayfa numarası" },
  { route: "donustur", label: "Biçim dönüştür" },
  { route: "guvenlik", label: "Güvenlik" },
  { route: "yazdirma", label: "Sayfa düzeni" },
];

const PDF_BULK_CONTINUE: ContinueOption[] = [
  { route: "sikistir", label: "Sıkıştır" },
  { route: "birlestir", label: "Birleştir" },
];

const IMAGE_CONTINUE: ContinueOption[] = [
  { route: "resimden", label: "PDF'e çevir" },
  { route: "donustur", label: "Başka biçime dönüştür" },
];

function continueOptionsFor(files: FileMeta[], bulk: boolean): ContinueOption[] {
  if (!files.length) return [];
  if (files.every((f) => f.kind === "pdf")) return bulk ? PDF_BULK_CONTINUE : PDF_CONTINUE;
  if (files.every((f) => f.kind === "image")) return IMAGE_CONTINUE;
  return [];
}

/** Biten çıktıyı başka bir araca tek tıkla aktaran kompakt açılır menü (`ToolMenu` / `SnippetMenu` kalıbı). */
function ContinueMenu({ files, bulk = false }: { files: FileMeta[]; bulk?: boolean }) {
  const options = continueOptionsFor(files, bulk);
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const wrap = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const inside = (n: EventTarget | null) => n instanceof Node && !!wrap.current?.contains(n);
    const onPointerDown = (e: PointerEvent) => {
      if (!inside(e.target)) setOpen(false);
    };
    const onKeyDown = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "Escape" || document.querySelector("dialog[open]")) return;
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  useLayoutEffect(() => {
    if (!open) return;
    const place = () => {
      const w = wrap.current;
      const p = panel.current;
      if (!w || !p) return;
      const left = w.getBoundingClientRect().left;
      const max = document.documentElement.clientWidth - 16 - p.offsetWidth;
      p.style.left = `${Math.max(16, Math.min(left, max)) - left}px`;
    };
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [open]);

  if (!options.length) return null;

  const items = () => Array.from(panel.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? []);

  const openAndFocus = (edge: "first" | "last") => {
    setOpen(true);
    requestAnimationFrame(() => {
      const all = items();
      (edge === "first" ? all[0] : all[all.length - 1])?.focus();
    });
  };

  const onPanelKeyDown = (e: KeyboardEvent) => {
    const all = items();
    if (!all.length) return;
    const i = all.indexOf(document.activeElement as HTMLButtonElement);
    const to =
      e.key === "ArrowDown"
        ? (i + 1) % all.length
        : e.key === "ArrowUp"
          ? i <= 0
            ? all.length - 1
            : i - 1
          : e.key === "Home"
            ? 0
            : e.key === "End"
              ? all.length - 1
              : null;
    if (to === null) return;
    e.preventDefault();
    all[to]?.focus();
  };

  const onBlur = (e: FocusEvent) => {
    const next = e.relatedTarget;
    if (next instanceof Node && wrap.current?.contains(next)) return;
    if (next) setOpen(false);
  };

  const choose = (route: string) => {
    setOpen(false);
    const ids = files.map((f) => f.id);
    navigate(route, { dosya: ids.length === 1 ? ids[0] : ids });
  };

  return (
    <div className="continue-menu" ref={wrap}>
      <button
        ref={button}
        type="button"
        className={bulk ? "continue-trigger" : "link-button continue-trigger"}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-controls={panelId}
        onClick={() => setOpen((o) => !o)}
        onBlur={onBlur}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            if (open) items()[0]?.focus();
            else openAndFocus("first");
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            if (open) items().at(-1)?.focus();
            else openAndFocus("last");
          }
        }}
      >
        {bulk ? t("Tümüyle devam et") : t("Devam et")}
        <Icon icon={ChevronDown} size={15} className={open ? "flip" : undefined} />
      </button>
      {open && (
        <div
          ref={panel}
          id={panelId}
          role="menu"
          className="continue-panel"
          onKeyDown={onPanelKeyDown}
          onBlur={onBlur}
        >
          {options.map((opt) => {
            const tool = toolForRoute(opt.route);
            return (
              <button
                key={opt.route}
                type="button"
                role="menuitem"
                className="continue-row"
                onClick={() => choose(opt.route)}
              >
                {tool && <ToolGlyph id={tool.id} size={20} />}
                <span>{t(opt.label)}</span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

const STATUS: Record<Job["status"], string> = {
  bekliyor: "Sırada",
  calisiyor: "Çalışıyor",
  bitti: "Tamamlandı",
  hata: "Hata",
  iptal: "İptal edildi",
};

const STATUS_ICON: Record<Job["status"], LucideIcon> = {
  bekliyor: Clock,
  calisiyor: LoaderCircle,
  bitti: Check,
  hata: CircleAlert,
  iptal: Ban,
};

interface Props {
  job: Job | null;
  error?: string | null;
  zipName?: string;
  /** Bitince başlığın altında gösterilen kısa sonuç (ör. "8 MB → 3 MB"). */
  summary?: ReactNode;
}

/** Çalışan işin bu ekranda geçen süresi (saniye). Sunucu saati kullanılmaz: telefon modunda
 * cihazın saati farklı olabilir. */
function useElapsed(jobId: string | undefined, running: boolean): number {
  const [since, setSince] = useState<{ id?: string; at: number }>({ at: Date.now() });
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (since.id !== jobId) setSince({ id: jobId, at: Date.now() });
  }, [jobId, since.id]);
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [running]);
  return Math.max(0, Math.round((now - since.at) / 1000));
}

export const formatElapsed = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

/** İşin ilerlemesi, uyarıları ve çıktıları (indir / düzenleyicide aç). */
export default function JobPanel({ job, error, zipName, summary }: Props) {
  const active = !!job && (job.status === "bekliyor" || job.status === "calisiyor");
  const elapsed = useElapsed(job?.id, active);
  // İş varken `error` yalnız adresteki eksik dosyadan gelir: sonucu gizlemesin.
  if (error && !job) {
    return (
      <div className="banner error" role="alert">
        {error}
      </div>
    );
  }
  if (!job) return null;
  const running = job.status === "bekliyor" || job.status === "calisiyor";

  return (
    <section className={`job-panel status-${job.status}`}>
      <div className="job-head">
        <span className="tile job-icon">
          {job.status === "bitti" ? (
            <svg className="job-check-svg" width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M5 13l4.5 4.5L19 7.5" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          ) : (
            <Icon icon={STATUS_ICON[job.status]} size={20} strokeWidth={2} className={job.status === "calisiyor" ? "spin" : undefined} />
          )}
        </span>
        <div className="job-panel-text" aria-live="polite">
          <strong>{t(STATUS[job.status])}</strong>
          {running && <span className="muted">{job.message}</span>}
          {job.status === "bitti" && summary && <span className="muted">{summary}</span>}
        </div>
        {running && elapsed >= 5 && (
          <span className="muted small job-elapsed" aria-label={t("Geçen süre {time}", { time: formatElapsed(elapsed) })}>
            {formatElapsed(elapsed)}
          </span>
        )}
        {running && (
          <button type="button" onClick={() => void api.cancelJob(job.id)}>
            {t("İptal")}
          </button>
        )}
      </div>
      {running && (
        <div
          className="progress"
          role="progressbar"
          aria-label={t("İşlem ilerlemesi")}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.max(0, Math.min(100, Math.round(job.progress * 100)))}
        >
          <div style={{ width: `${Math.max(4, job.progress * 100)}%` }} />
        </div>
      )}
      {job.error && <p className="error-text">{job.error}</p>}
      {(job.error_code === "BROKEN_PDF" || job.error?.includes("bozuk olabilir")) &&
        typeof job.request.file === "string" && (
        <button
          type="button"
          className="job-repair"
          onClick={() => navigate("guvenlik", { dosya: job.request.file as string, islem: "onar" })}
        >
          <Icon icon={Wrench} size={16} />
          {t("Onarmayı dene")}
        </button>
      )}
      {job.warnings.length > 0 && (
        <details className="warnings" open={job.warnings.length <= 5}>
          <summary>
            <Icon icon={ChevronRight} size={16} className="warnings-caret" />
            {t("{n} ayrıntı / uyarı", { n: job.warnings.length })}
          </summary>
          <ul>
            {job.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </details>
      )}
      {job.files.length > 0 && (
        <>
          <ul className="output-list">
            {job.files.map((f) => (
              <li key={f.id}>
                <span className={`ftype ${fileTypeTone(f.name, f.kind)}`} aria-hidden="true">
                  {fileType(f.name, f.kind)}
                </span>
                <span className="file-text">
                  <span className="file-name" title={f.name}>
                    {f.name}
                  </span>
                  <span className="file-meta">
                    {formatSize(f.size)}
                    {f.page_count ? ` · ${t("{n} sayfa", { n: f.page_count })}` : ""}
                  </span>
                </span>
                <span className="output-actions">
                  {f.kind === "pdf" && (
                    <>
                      <button type="button" className="link-button" onClick={() => navigate(`duzenle/${f.id}`)}>
                        {t("Düzenle")}
                      </button>
                      <button type="button" className="link-button" onClick={() => navigate(`editor/${f.id}`)}>
                        {t("İçerik ekle")}
                      </button>
                    </>
                  )}
                  {f.kind === "markdown" && (
                    <button type="button" className="link-button" onClick={() => navigate("md", { dosya: f.id })}>
                      {t("Markdown ekranında aç")}
                    </button>
                  )}
                  <ContinueMenu files={[f]} />
                  <a className="button primary output-download" href={api.downloadUrl(f.id)}>
                    <Icon icon={Download} size={17} />
                    {t("İndir")}
                  </a>
                </span>
              </li>
            ))}
          </ul>
          {job.files.length > 1 && (
            <div className="output-bulk-actions">
              <a className="button block" href={api.zipUrl(job.files.map((f) => f.id), zipName)}>
                <Icon icon={FileArchive} />
                {t("Hepsini ZIP olarak indir")}
              </a>
              <ContinueMenu files={job.files} bulk />
            </div>
          )}
        </>
      )}
    </section>
  );
}

/** Araç ekranının sağdaki eylem kartı: seçimin özeti, kısa not ve tek ana düğme. Düğmenin
 * ikonu aracın kendisi (çalışırken döner). */
export function ActionCard({
  rows,
  note,
  label,
  disabled,
  busy,
  done,
  onRun,
}: {
  rows: [string, ReactNode][];
  note?: ReactNode;
  label: string;
  disabled?: boolean;
  busy?: boolean;
  /** İş tamamlandıysa ana vurgu İndir düğmesine geçer (ekranda çift mavi CTA oluşmasın). */
  done?: boolean;
  onRun: () => void;
}) {
  const id = useId();
  const tool = toolForRoute(useRoute().path[0]);
  return (
    <section className="options" aria-labelledby={id}>
      <h2 id={id}>{t("Özet")}</h2>
      <dl className="summary">
        {rows.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      {note && <div className="side-note">{note}</div>}
      <button type="button" className={`${done ? "" : "primary "}block action`} disabled={disabled} onClick={onRun}>
        {busy ? <Icon icon={LoaderCircle} className="spin" /> : tool && <ToolGlyph id={tool.id} size={24} />}
        {label}
      </button>
    </section>
  );
}
