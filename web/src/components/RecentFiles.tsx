import { type FileMeta } from "../api";
import { locale, t } from "../i18n";
import Sheet from "./Sheet";

/** "3 dk önce", "dün", "12 Kas" gibi kısa zaman. */
export function ago(seconds: number, now = Date.now()): string {
  const diff = Math.max(0, now / 1000 - seconds);
  if (diff < 60) return t("az önce");
  if (diff < 3600) return t("{n} dk önce", { n: Math.floor(diff / 60) });
  if (diff < 86400) return t("{n} sa önce", { n: Math.floor(diff / 3600) });
  if (diff < 2 * 86400) return t("dün");
  if (diff < 7 * 86400) return t("{n} gün önce", { n: Math.floor(diff / 86400) });
  return new Date(seconds * 1000).toLocaleDateString(locale(), { day: "numeric", month: "short" });
}

function retentionText(hours: number | undefined): string {
  if (!hours) return t("Bir süre açılmayan");
  return hours % 24 === 0
    ? t("{n} gün açılmayan", { n: hours / 24 })
    : t("{n} saat açılmayan", { n: hours });
}

/** Son dosyalar şeridi: gerçek ilk sayfalar. Seçilen dosya sahneye gelir; tek sekme durağı, ok
 * tuşlarıyla gezilir. İndirme ve araçlar sahnededir. */
export default function RecentFiles({
  files,
  error,
  selected,
  onSelect,
  retentionHours,
}: {
  files: FileMeta[] | null;
  error: string | null;
  selected: string | null;
  onSelect: (file: FileMeta) => void;
  retentionHours?: number;
}) {
  return (
    <section className="recent" aria-labelledby="son-dosyalar">
      <div className="recent-head">
        <h2 id="son-dosyalar">{t("Son dosyalar")}</h2>
        <p className="recent-note">{t("{text} silinir", { text: retentionText(retentionHours) })}</p>
        <a href="#/isler" className="text-link">
          {t("Tümünü gör")}
        </a>
      </div>
      {error ? (
        <p className="recent-empty error-text">{t("Son dosyalar alınamadı: {error}", { error })}</p>
      ) : files === null ? (
        <p className="recent-empty muted">{t("Yükleniyor…")}</p>
      ) : files.length === 0 ? (
        <p className="recent-empty muted">{t("Henüz dosya yok. İlk dosyanı bırak; en son çalıştıkların burada görünür.")}</p>
      ) : (
        <div className="recent-strip" role="radiogroup" aria-labelledby="son-dosyalar">
          {files.map((f) => (
            <label key={f.id} className="recent-item" title={f.name}>
              <input type="radio" name="sahne" className="sr-only" checked={f.id === selected} onChange={() => onSelect(f)} />
              <span className="recent-sheet" aria-hidden="true">
                <Sheet file={f} width={200} />
              </span>
              <span>
                <span className="recent-name">{f.name}</span> <span className="recent-ago">{ago(f.updated)}</span>
              </span>
            </label>
          ))}
        </div>
      )}
    </section>
  );
}
