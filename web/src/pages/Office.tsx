import { useEffect, useState } from "react";
import type { EnginesResponse, FileMeta } from "../api";
import FilePicker, { FileRow, FilesCard, filesSummary } from "../components/FilePicker";
import JobPanel, { ActionCard } from "../components/JobPanel";
import InstallLibreOffice from "../components/InstallLibreOffice";
import PageHeader from "../components/PageHeader";
import SortableList from "../components/SortableList";
import { useFiles, useJob, useSelectionInUrl } from "../hooks";
import { t } from "../i18n";
import { idsFrom, type Route } from "../router";
import { ACCEPT } from "../tools";

const KINDS: FileMeta["kind"][] = ["office", "html", "text"];

interface Props {
  route: Route;
  engines: EnginesResponse | null;
  /** Bilgisayarın kendisinden mi açıldı; kurulum düğmesi yalnız o zaman (telefondan kurulamaz). */
  local?: boolean;
  onEnginesChanged: () => void;
}

export default function Office({ route, engines, local, onEnginesChanged }: Props) {
  const initial = useFiles(idsFrom(route));
  const [files, setFiles] = useState<FileMeta[]>([]);
  useSelectionInUrl(files, route);
  const [merge, setMerge] = useState(false);
  const [pdfa, setPdfa] = useState(false);
  const [name, setName] = useState("");
  const job = useJob();
  const lo = engines?.engines.find((e) => e.key === "libreoffice");
  const needsLo = files.some((f) => f.kind === "office");

  useEffect(() => {
    if (initial.files.length) setFiles(initial.files.filter((f) => KINDS.includes(f.kind)));
  }, [initial.files]);

  return (
    <>
      <PageHeader title="Office → PDF" />
      <div className="tool-layout">
        <div className="tool-main">
          {lo && !lo.ok && needsLo && (
            <div className="banner error">
              {t("LibreOffice bulunamadı; Word/Excel/PowerPoint dosyaları çevrilemez. HTML ve TXT çevrilebilir.")}
              {local && engines?.windows ? (
                <InstallLibreOffice onInstalled={onEnginesChanged} />
              ) : (
                lo.install_hint && <code className="small">{lo.install_hint}</code>
              )}
            </div>
          )}
          <FilesCard
            count={files.length}
            hint={
              files.length > 0 &&
              (merge ? t("Birleştirme sırası bu listedeki sıradır; sürükleyerek değiştir.") : t("Her dosya ayrı bir PDF olur."))
            }
          >
            {files.length > 0 && (
              <SortableList
                items={files}
                getKey={(f) => f.id}
                onChange={setFiles}
                render={(f) => (
                  <FileRow draggable={merge} file={f} onRemove={() => setFiles((all) => all.filter((x) => x.id !== f.id))} />
                )}
              />
            )}
            <FilePicker
              accept={ACCEPT.office}
              kind={KINDS}
              compact={files.length > 0}
              title={files.length ? t("Dosya ekle") : t("Word, Excel, PowerPoint, ODT, RTF, HTML ya da TXT dosyalarını bırak")}
              onAdd={(added) => setFiles((f) => [...f, ...added])}
            />
          </FilesCard>
          <section className="card">
            <h2>{t("Seçenekler")}</h2>
            <label className="check">
              <input type="checkbox" checked={merge} onChange={(e) => setMerge(e.target.checked)} />
              {t("Hepsini tek PDF'te birleştir (her dosya için yer imi)")}
            </label>
            {merge && (
              <label className="field">
                {t("Çıktı adı")}
                <input className="input" placeholder={t("otomatik")} value={name} onChange={(e) => setName(e.target.value)} />
              </label>
            )}
            <label className="check">
              <input type="checkbox" checked={pdfa} onChange={(e) => setPdfa(e.target.checked)} />
              {t("Arşiv için PDF/A (Office dosyaları)")}
            </label>
          </section>
        </div>
        <aside className="tool-side">
          <ActionCard
            rows={[
              [t("Dosya"), filesSummary(files)],
              [t("Çıktı"), files.length ? (merge ? "1 PDF" : `${files.length} PDF`) : "—"],
            ]}
            note={t("Bozuk ya da parolalı bir dosya diğerlerini durdurmaz; uyarı olarak bildirilir. Bilgisayarda olmayan fontlar da uyarılır.")}
            label={
              job.running
                ? t("Dönüştürülüyor…")
                : files.length > 1
                  ? t("{n} dosyayı dönüştür", { n: files.length })
                  : t("PDF'e dönüştür")
            }
            disabled={!files.length || job.running}
            busy={job.running}
            done={job.job?.status === "bitti"}
            onRun={() =>
              job.start({ type: "office_to_pdf", files: files.map((f) => f.id), merge, pdfa, name: name || undefined })
            }
          />
          <JobPanel job={job.job} error={job.error ?? initial.error} zipName="pdfler" />
        </aside>
      </div>
    </>
  );
}
