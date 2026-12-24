import { BookOpen, Crop, Grid2x2, LayoutGrid, Scaling, type LucideIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { FileMeta } from "../api";
import FilePicker, { FileRow, FilesCard, fileSummary } from "../components/FilePicker";
import Icon from "../components/Icon";
import JobPanel, { ActionCard } from "../components/JobPanel";
import PageHeader from "../components/PageHeader";
import PasswordDialog from "../components/PasswordDialog";
import { useFiles, useJob, useSelectionInUrl, useUnlockQueue } from "../hooks";
import { t } from "../i18n";
import { passwords } from "../passwords";
import { idsFrom, type Route } from "../router";
import { toast } from "../toast";
import { ACCEPT, PAPERS } from "../tools";

type LayoutMode = "nup" | "crop" | "poster" | "resize" | "booklet";
type Orientation = "otomatik" | "dikey" | "yatay";
type Binding = "sol" | "sag";
type PerSheet = 1 | 2 | 4 | 6 | 9 | 16;
type CropMode = "auto" | "manual";

const MODES: { value: LayoutMode; label: string; hint: string; icon: LucideIcon }[] = [
  {
    value: "nup",
    icon: LayoutGrid,
    label: "Çoklu Sayfa (N\u2011up)",
    hint: "Birden fazla sayfayı ya da ders slaytını tek kağıda sığdır; istersen sağda not çizgileri aç.",
  },
  {
    value: "booklet",
    icon: BookOpen,
    label: "Kitapçık",
    hint: "Sayfaları sırt dikişli çift yüzlü kitapçık sırasıyla yatay kağıda ikili yerleştir; 4'ün katına boş sayfayla tamamlar.",
  },
  {
    value: "crop",
    icon: Crop,
    label: "Kenar Kırpma",
    hint: "Boş kenarlıkları otomatik kırp veya üst, sağ, alt ve sol kenarlardan milimetre cinsinden kes.",
  },
  {
    value: "poster",
    icon: Grid2x2,
    label: "Poster Bölme",
    hint: "Büyük bir sayfayı sütun ve satırlara bölerek birden çok kağıda dağıt.",
  },
  {
    value: "resize",
    icon: Scaling,
    label: "Sayfa Boyutu",
    hint: "Tüm sayfaları seçilen kağıt boyutuna orantılı şekilde ortalayarak yeniden boyutlandır.",
  },
];

const PER_SHEET_OPTIONS: PerSheet[] = [1, 2, 4, 6, 9, 16];

function clampNum(raw: string, min: number, max: number, fallback: number, integer = false): number {
  const n = Number(raw);
  if (!Number.isFinite(n)) return fallback;
  const clamped = Math.min(max, Math.max(min, n));
  return integer ? Math.round(clamped) : clamped;
}

export default function LayoutTool({ route }: { route: Route }) {
  const initial = useFiles(idsFrom(route));
  const [file, setFile] = useState<FileMeta | null>(null);
  useSelectionInUrl(file, route);
  const [mode, setMode] = useState<LayoutMode>("nup");
  const [spec, setSpec] = useState("");
  const [paper, setPaper] = useState("A4");
  const [orientation, setOrientation] = useState<Orientation>("otomatik");
  const [perSheet, setPerSheet] = useState<PerSheet>(2);
  const [notesSide, setNotesSide] = useState(false);
  const [marginMm, setMarginMm] = useState(6);
  const [gapMm, setGapMm] = useState(4);
  const [border, setBorder] = useState(true);
  const [binding, setBinding] = useState<Binding>("sol");
  const [bookletBorder, setBookletBorder] = useState(false);
  const [cropMode, setCropMode] = useState<CropMode>("auto");
  const [cropTopMm, setCropTopMm] = useState(0);
  const [cropRightMm, setCropRightMm] = useState(0);
  const [cropBottomMm, setCropBottomMm] = useState(0);
  const [cropLeftMm, setCropLeftMm] = useState(0);
  const [posterCols, setPosterCols] = useState(2);
  const [posterRows, setPosterRows] = useState(2);
  const [overlapMm, setOverlapMm] = useState(5);
  const job = useJob();
  const notifiedId = useRef<string | null>(null);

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

  useEffect(() => {
    const current = job.job;
    if (current?.status === "bitti" && notifiedId.current !== current.id) {
      notifiedId.current = current.id;
      toast.ok(t("Sayfa düzeni hazır."));
    }
  }, [job.job]);

  const activeMode = MODES.find((m) => m.value === mode) ?? MODES[0];

  const start = () => {
    if (!file) return;
    void job.start({
      type: "layout",
      file: file.id,
      mode,
      spec,
      paper,
      orientation,
      binding,
      per_sheet: perSheet,
      notes_side: notesSide,
      margin_mm: marginMm,
      gap_mm: gapMm,
      border: mode === "booklet" ? bookletBorder : border,
      crop_mode: cropMode,
      crop_top_mm: cropTopMm,
      crop_right_mm: cropRightMm,
      crop_bottom_mm: cropBottomMm,
      crop_left_mm: cropLeftMm,
      poster_cols: posterCols,
      poster_rows: posterRows,
      overlap_mm: overlapMm,
      passwords: passwords.forFiles([file.id]),
    });
  };

  return (
    <>
      <PageHeader title="Sayfa Düzeni ve Yazdırma" />
      <div className="tool-layout">
        <div className="tool-main">
          <FilesCard title={t("Dosya")}>
            {file ? (
              <FileRow file={file} onRemove={() => (setFile(null), job.reset())} />
            ) : (
              <FilePicker
                accept={ACCEPT.pdf}
                kind="pdf"
                multiple={false}
                title={t("Düzenlenecek PDF'i bırak")}
                onAdd={([f]) => (setFile(f), job.reset())}
              />
            )}
          </FilesCard>

          <section className="card layout-card">
            <h2>{t("Mod")}</h2>
            <div className="tabs layout-tabs" role="tablist" aria-label={t("Sayfa düzeni modları")}>
              {MODES.map((m) => (
                <button
                  key={m.value}
                  type="button"
                  role="tab"
                  aria-selected={mode === m.value}
                  className={mode === m.value ? "on" : undefined}
                  onClick={() => (setMode(m.value), job.reset())}
                >
                  <Icon icon={m.icon} />
                  {t(m.label)}
                </button>
              ))}
            </div>

            <p className="muted small layout-mode-hint">{t(activeMode.hint)}</p>

            {mode === "nup" && (
              <>
                <fieldset className="field plain">
                  <legend>{t("Kağıt başına sayfa sayısı")}</legend>
                  <div className="segmented seg-track" role="group" aria-label={t("Kağıt başına sayfa sayısı")}>
                    {PER_SHEET_OPTIONS.map((n) => (
                      <button
                        key={n}
                        type="button"
                        className={perSheet === n ? "on" : undefined}
                        onClick={() => setPerSheet(n)}
                      >
                        {n}
                      </button>
                    ))}
                  </div>
                </fieldset>

                <label className="check">
                  <input
                    type="checkbox"
                    checked={notesSide}
                    onChange={(e) => setNotesSide(e.target.checked)}
                  />
                  <span>
                    <strong>{t("Ders slaytı not alanı")}</strong>
                    <span className="muted small layout-check-sub">
                      {t("Slaytları sol yarıya (%55) sıralar, sağ tarafta (%45) çizgili not alanı bırakır.")}
                    </span>
                  </span>
                </label>

                <div className="fields">
                  <label className="field">
                    {t("Kenar boşluğu (mm)")}
                    <input
                      className="input"
                      type="number"
                      min={0}
                      max={50}
                      step={1}
                      value={marginMm}
                      onChange={(e) => setMarginMm(clampNum(e.target.value, 0, 50, 6))}
                    />
                  </label>
                  <label className="field">
                    {t("Sayfalar arası boşluk (mm)")}
                    <input
                      className="input"
                      type="number"
                      min={0}
                      max={30}
                      step={1}
                      value={gapMm}
                      onChange={(e) => setGapMm(clampNum(e.target.value, 0, 30, 4))}
                    />
                  </label>
                </div>

                <label className="check">
                  <input type="checkbox" checked={border} onChange={(e) => setBorder(e.target.checked)} />
                  <span>{t("Her sayfa hücresinin etrafına ince çerçeve çiz")}</span>
                </label>
              </>
            )}

            {mode === "booklet" && (
              <>
                <fieldset className="field plain">
                  <legend>{t("Ciltleme yönü")}</legend>
                  <div className="segmented seg-track" role="group" aria-label={t("Ciltleme yönü")}>
                    <button
                      type="button"
                      className={binding === "sol" ? "on" : undefined}
                      aria-pressed={binding === "sol"}
                      onClick={() => setBinding("sol")}
                    >
                      {t("Sol")}
                    </button>
                    <button
                      type="button"
                      className={binding === "sag" ? "on" : undefined}
                      aria-pressed={binding === "sag"}
                      onClick={() => setBinding("sag")}
                    >
                      {t("Sağ")}
                    </button>
                  </div>
                </fieldset>

                <div className="fields">
                  <label className="field">
                    {t("Kenar boşluğu (mm)")}
                    <input
                      className="input"
                      type="number"
                      min={0}
                      max={50}
                      step={1}
                      value={marginMm}
                      onChange={(e) => setMarginMm(clampNum(e.target.value, 0, 50, 6))}
                    />
                  </label>
                  <label className="field">
                    {t("Sayfalar arası boşluk (mm)")}
                    <input
                      className="input"
                      type="number"
                      min={0}
                      max={30}
                      step={1}
                      value={gapMm}
                      onChange={(e) => setGapMm(clampNum(e.target.value, 0, 30, 4))}
                    />
                  </label>
                </div>

                <label className="check">
                  <input
                    type="checkbox"
                    checked={bookletBorder}
                    onChange={(e) => setBookletBorder(e.target.checked)}
                  />
                  <span>{t("Her sayfa hücresinin etrafına ince çerçeve çiz")}</span>
                </label>

                <p className="muted small layout-booklet-tip">
                  {t("Yazdırırken: Çift yüzlü — kısa kenardan çevir (short-edge flip) seçeneğini aç.")}
                </p>
              </>
            )}

            {mode === "crop" && (
              <>
                <fieldset className="field plain">
                  <legend>{t("Kırpma yöntemi")}</legend>
                  <div className="segmented seg-track" role="group" aria-label={t("Kırpma yöntemi")}>
                    <button
                      type="button"
                      className={cropMode === "auto" ? "on" : undefined}
                      onClick={() => setCropMode("auto")}
                    >
                      {t("Otomatik (içeriğe göre)")}
                    </button>
                    <button
                      type="button"
                      className={cropMode === "manual" ? "on" : undefined}
                      onClick={() => setCropMode("manual")}
                    >
                      {t("Elle (mm)")}
                    </button>
                  </div>
                </fieldset>

                {cropMode === "auto" ? (
                  <label className="field">
                    {t("İçerik çevresinde bırakılacak pay (mm)")}
                    <input
                      className="input narrow"
                      type="number"
                      min={0}
                      max={50}
                      step={1}
                      value={marginMm}
                      onChange={(e) => setMarginMm(clampNum(e.target.value, 0, 50, 6))}
                    />
                  </label>
                ) : (
                  <div className="fields">
                    <label className="field">
                      {t("Üstten kes (mm)")}
                      <input
                        className="input"
                        type="number"
                        min={0}
                        max={150}
                        step={1}
                        value={cropTopMm}
                        onChange={(e) => setCropTopMm(clampNum(e.target.value, 0, 150, 0))}
                      />
                    </label>
                    <label className="field">
                      {t("Sağdan kes (mm)")}
                      <input
                        className="input"
                        type="number"
                        min={0}
                        max={150}
                        step={1}
                        value={cropRightMm}
                        onChange={(e) => setCropRightMm(clampNum(e.target.value, 0, 150, 0))}
                      />
                    </label>
                    <label className="field">
                      {t("Alttan kes (mm)")}
                      <input
                        className="input"
                        type="number"
                        min={0}
                        max={150}
                        step={1}
                        value={cropBottomMm}
                        onChange={(e) => setCropBottomMm(clampNum(e.target.value, 0, 150, 0))}
                      />
                    </label>
                    <label className="field">
                      {t("Soldan kes (mm)")}
                      <input
                        className="input"
                        type="number"
                        min={0}
                        max={150}
                        step={1}
                        value={cropLeftMm}
                        onChange={(e) => setCropLeftMm(clampNum(e.target.value, 0, 150, 0))}
                      />
                    </label>
                  </div>
                )}
              </>
            )}

            {mode === "poster" && (
              <>
                <div className="fields">
                  <label className="field">
                    {t("Sütun sayısı (yatay parça)")}
                    <input
                      className="input"
                      type="number"
                      min={1}
                      max={6}
                      step={1}
                      value={posterCols}
                      onChange={(e) => setPosterCols(clampNum(e.target.value, 1, 6, 2, true))}
                    />
                  </label>
                  <label className="field">
                    {t("Satır sayısı (dikey parça)")}
                    <input
                      className="input"
                      type="number"
                      min={1}
                      max={6}
                      step={1}
                      value={posterRows}
                      onChange={(e) => setPosterRows(clampNum(e.target.value, 1, 6, 2, true))}
                    />
                  </label>
                </div>
                <label className="field">
                  {t("Yapıştırma bindirme payı (mm)")}
                  <input
                    className="input narrow"
                    type="number"
                    min={0}
                    max={40}
                    step={1}
                    value={overlapMm}
                    onChange={(e) => setOverlapMm(clampNum(e.target.value, 0, 40, 5))}
                  />
                </label>
                <p className="muted small layout-note">
                  {t("Her kaynak sayfa {n} parçaya ({c} × {r}) bölünür.", { n: posterCols * posterRows, c: posterCols, r: posterRows })}
                </p>
              </>
            )}

            {mode === "resize" && (
              <label className="field">
                {t("Kenar boşluğu (mm)")}
                <input
                  className="input narrow"
                  type="number"
                  min={0}
                  max={50}
                  step={1}
                  value={marginMm}
                  onChange={(e) => setMarginMm(clampNum(e.target.value, 0, 50, 6))}
                />
              </label>
            )}
          </section>

          <section className="card">
            <h2>{t("Seçenekler")}</h2>
            <div className="fields">
              {mode !== "crop" && (
                <label className="field">
                  {t("Kağıt boyutu")}
                  <select value={paper} onChange={(e) => setPaper(e.target.value)}>
                    {PAPERS.map((p) => (
                      <option key={p} value={p}>
                        {p}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {mode !== "crop" && mode !== "booklet" && (
                <label className="field">
                  {t("Yön")}
                  <select value={orientation} onChange={(e) => setOrientation(e.target.value as Orientation)}>
                    <option value="otomatik">{t("Otomatik")}</option>
                    <option value="dikey">{t("Dikey")}</option>
                    <option value="yatay">{t("Yatay")}</option>
                  </select>
                </label>
              )}
              <label className="field">
                {t("Sayfalar")}
                <input
                  className="input"
                  placeholder={t("hepsi (ör. 1-3, 5)")}
                  value={spec}
                  onChange={(e) => setSpec(e.target.value)}
                />
              </label>
            </div>
          </section>
        </div>

        <aside className="tool-side">
          <ActionCard
            rows={[
              [t("Dosya"), fileSummary(file)],
              [t("Mod"), t(activeMode.label)],
              ...(mode !== "crop" ? ([[t("Kağıt"), paper]] as [string, string][]) : []),
              ...(mode === "booklet"
                ? ([[t("Ciltleme"), binding === "sag" ? t("Sağ") : t("Sol")]] as [string, string][])
                : []),
            ]}
            label={job.running ? t("İşleniyor…") : t("Uygula")}
            disabled={!file || job.running}
            busy={job.running}
            done={job.job?.status === "bitti"}
            onRun={start}
          />
          <JobPanel
            job={job.job}
            error={job.error ?? initial.error}
            zipName={file ? `${file.name.replace(/\.pdf$/i, "")}_duzen` : undefined}
          />
        </aside>
      </div>
      {unlock.locked && <PasswordDialog file={unlock.locked} onDone={unlock.onDone} />}
    </>
  );
}
