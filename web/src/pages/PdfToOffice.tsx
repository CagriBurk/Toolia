import { useEffect, useState, type ReactNode } from "react";
import type { FileMeta } from "../api";
import FilePicker, { FileRow, FilesCard, fileSummary } from "../components/FilePicker";
import JobPanel, { ActionCard } from "../components/JobPanel";
import PageHeader from "../components/PageHeader";
import PasswordDialog from "../components/PasswordDialog";
import { useFiles, useJob, useSelectionInUrl, useUnlockQueue } from "../hooks";
import { t } from "../i18n";
import { passwords } from "../passwords";
import { idsFrom, type Route } from "../router";
import { ACCEPT } from "../tools";

/** Tek PDF alan dönüştürme ekranlarının ortak iskeleti (PDF → Word, PDF → Excel). */
function SinglePdfTool({
  route,
  title,
  intro,
  action,
  options,
  request,
}: {
  route: Route;
  title: string;
  intro: ReactNode;
  action: string;
  options?: ReactNode;
  request: (file: FileMeta) => Record<string, unknown>;
}) {
  const initial = useFiles(idsFrom(route));
  const [file, setFile] = useState<FileMeta | null>(null);
  useSelectionInUrl(file, route);
  const [spec, setSpec] = useState("");
  const job = useJob();

  const unlock = useUnlockQueue({
    onUnlock: ([accepted]) => {
      if (accepted) setFile(accepted);
    },
    onCancel: (cancelled) => {
      setFile((curr) => (curr?.id === cancelled.id ? null : curr));
    },
  });
  const queueUnlock = unlock.queue;

  useEffect(() => {
    const pdf = initial.files.find((f) => f.kind === "pdf");
    if (pdf) queueUnlock([pdf]);
  }, [initial.files, queueUnlock]);

  return (
    <>
      <PageHeader title={title} />
      <div className="tool-layout">
        <div className="tool-main">
          <FilesCard title={t("Dosya")}>
            {file ? (
              <FileRow file={file} onRemove={() => (setFile(null), job.reset())} />
            ) : (
              <FilePicker accept={ACCEPT.pdf} kind="pdf" multiple={false} title={t("PDF'i bırak")} onAdd={([f]) => setFile(f)} />
            )}
          </FilesCard>
          <section className="card">
            <h2>{t("Seçenekler")}</h2>
            <label className="field">
              {t("Sayfalar")}
              <input className="input" placeholder={t("hepsi (ör. 1-3, 5)")} value={spec} onChange={(e) => setSpec(e.target.value)} />
            </label>
            {options}
          </section>
          <div className="muted small tool-intro">{intro}</div>
        </div>
        <aside className="tool-side">
          <ActionCard
            rows={[
              [t("Dosya"), fileSummary(file)],
              [t("Sayfalar"), spec.trim() || t("hepsi")],
            ]}
            label={action}
            disabled={!file || job.running}
            busy={job.running}
            done={job.job?.status === "bitti"}
            onRun={() => file && job.start({ ...request(file), file: file.id, spec, passwords: passwords.forFiles([file.id]) })}
          />
          <JobPanel job={job.job} error={job.error ?? initial.error} />
        </aside>
      </div>
      {unlock.locked && <PasswordDialog file={unlock.locked} onDone={unlock.onDone} />}
    </>
  );
}

export function PdfToWord({ route }: { route: Route }) {
  return (
    <SinglePdfTool
      route={route}
      title="PDF → Word"
      action={t("Word'e dönüştür")}
      request={() => ({ type: "pdf_to_word" })}
      intro={
        <>
          <p>
            {t("Yazılar, paragraflar, tablolar ve resimler düzenlenebilir bir Word belgesine (.docx) aktarılır. Sayfa yerleşimi korunmaya çalışılır; karmaşık sayfalarda (çok sütun, iç içe kutular) küçük kaymalar olabilir.")}
          </p>
          <p>{t("Taranmış (fotoğraf gibi) bir PDF'te metin yoktur: önce OCR ile metni tanıt.")}</p>
        </>
      }
    />
  );
}

export function PdfToExcel({ route }: { route: Route }) {
  const [layout, setLayout] = useState("tek");
  const [numbers, setNumbers] = useState(true);
  return (
    <SinglePdfTool
      route={route}
      title="PDF → Excel"
      action={t("Excel'e dönüştür")}
      request={() => ({ type: "pdf_to_excel", layout, numbers })}
      intro={
        <>
          <p>
            {t("PDF'teki tablolar bulunur ve Excel dosyasına (.xlsx) yazılır: banka dökümü, fatura, fiyat listesi gibi. Çizgisiz tablolar yazıların hizasından tanınır. Tablo dışındaki düz yazı aktarılmaz; onun için PDF → Word.")}
          </p>
          <p>{t("Taranmış (fotoğraf gibi) bir PDF'te metin yoktur: önce OCR ile metni tanıt.")}</p>
        </>
      }
      options={
        <>
          <label className="field">
            {t("Düzen")}
            <select value={layout} onChange={(e) => setLayout(e.target.value)}>
              <option value="tek">{t("Hepsi tek sayfada")}</option>
              <option value="ayri">{t("Her tablo ayrı sayfada")}</option>
            </select>
          </label>
          <p className="muted small">
            {layout === "tek"
              ? t("Tablolar alt alta yazılır; sayfadan sayfaya süren tablo tek tablo olur.")
              : t("Her tablo Excel'de kendi çalışma sayfasında (S3-T1: 3. sayfanın tablosu).")}
          </p>
          <label className="check">
            <input type="checkbox" checked={numbers} onChange={(e) => setNumbers(e.target.checked)} />
            {t("Sayıları sayıya çevir (1.234,56 → toplanabilir sayı)")}
          </label>
        </>
      }
    />
  );
}
