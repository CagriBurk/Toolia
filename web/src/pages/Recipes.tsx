import { ArrowDown, ArrowUp, BookmarkPlus, Plus, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import {
  api,
  errorMessage,
  type EnginesResponse,
  type FileMeta,
  type PipelineStep,
  type Recipe,
} from "../api";
import FilePicker, { FileRow, FilesCard, fileSummary } from "../components/FilePicker";
import Icon from "../components/Icon";
import Modal from "../components/Modal";
import JobPanel, { ActionCard } from "../components/JobPanel";
import PageHeader from "../components/PageHeader";
import PasswordDialog from "../components/PasswordDialog";
import { useFiles, useJob, useSelectionInUrl, useUnlockQueue } from "../hooks";
import { t } from "../i18n";
import { passwords } from "../passwords";
import { idsFrom, type Route } from "../router";
import { toast } from "../toast";
import { ACCEPT, PAPERS } from "../tools";

type StepType = PipelineStep["type"];
type Position = Extract<PipelineStep, { type: "page_numbers" }>["position"];

interface StepEntry {
  uid: number;
  step: PipelineStep;
}

const MAX_STEPS = 8;
const PER_SHEET_OPTIONS = [1, 2, 4, 6, 9, 16] as const;

const STEP_LABELS: Record<StepType, string> = {
  ocr: "OCR (metin tanıma)",
  compress: "Sıkıştır",
  clean_metadata: "Meta veri temizle",
  repair: "Onar",
  watermark: "Filigran",
  page_numbers: "Sayfa numarası",
  nup: "Çoklu sayfa (N-up)",
  booklet: "Kitapçık",
};

const STEP_OPTIONS: StepType[] = [
  "ocr",
  "compress",
  "clean_metadata",
  "repair",
  "watermark",
  "page_numbers",
  "nup",
  "booklet",
];

const POSITIONS: { value: Position; label: string }[] = [
  { value: "top-left", label: "Üst sol" },
  { value: "top-center", label: "Üst orta" },
  { value: "top-right", label: "Üst sağ" },
  { value: "bottom-left", label: "Alt sol" },
  { value: "bottom-center", label: "Alt orta" },
  { value: "bottom-right", label: "Alt sağ" },
];

function defaultStep(type: StepType): PipelineStep {
  switch (type) {
    case "ocr":
      return { type: "ocr", lang: "tur+eng" };
    case "compress":
      return { type: "compress", level: "dengeli" };
    case "clean_metadata":
      return { type: "clean_metadata" };
    case "repair":
      return { type: "repair" };
    case "watermark":
      return { type: "watermark", text: t("TASLAK"), opacity: 0.2, angle: 45 };
    case "page_numbers":
      return { type: "page_numbers", position: "bottom-center", start: 1, skip_first: false };
    case "nup":
      return { type: "nup", per_sheet: 2, notes_side: false, paper: "A4" };
    case "booklet":
      return { type: "booklet", paper: "A4", binding: "sol" };
  }
}

let nextUid = 1;
const toEntries = (steps: PipelineStep[]): StepEntry[] =>
  steps.map((step) => ({ uid: nextUid++, step: { ...step } }));

export default function Recipes({
  route,
  engines,
  local,
}: {
  route: Route;
  engines: EnginesResponse | null;
  local?: boolean;
}) {
  const initial = useFiles(idsFrom(route));
  const [file, setFile] = useState<FileMeta | null>(null);
  useSelectionInUrl(file, route);
  const [recipes, setRecipes] = useState<Recipe[]>([]);
  // Sunucu yanıtı gelene kadar telefon modu varsayılır: kaydet/sil denetimleri gizli (K4).
  const [apiLocal, setApiLocal] = useState<boolean>(local ?? false);
  const [loadingRecipes, setLoadingRecipes] = useState(true);
  const [recipeError, setRecipeError] = useState<string | null>(null);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [activeName, setActiveName] = useState<string | null>(null);
  const [entries, setEntries] = useState<StepEntry[]>(() =>
    toEntries([
      { type: "clean_metadata" },
      { type: "compress", level: "dengeli" },
    ]),
  );
  const [newStepType, setNewStepType] = useState<StepType>("compress");
  const [saveName, setSaveName] = useState("");
  const [saveDesc, setSaveDesc] = useState("");
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState<Recipe | null>(null);
  // Kullanıcı adımlara dokundu (ya da reçete seçti): geç gelen reçete listesi onları ezmez.
  const touched = useRef(false);
  const job = useJob();

  const isLocal = local ?? apiLocal;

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
    let alive = true;
    api
      .recipes()
      .then((res) => {
        if (!alive) return;
        setRecipes(res.recipes);
        setApiLocal(res.local);
        setRecipeError(null);
        const first = res.recipes.find((r) => r.id === "paylasima-hazirla") ?? res.recipes[0];
        if (first && !touched.current) {
          setSelectedId(first.id);
          setActiveName(first.name);
          setEntries(toEntries(first.steps));
        }
      })
      .catch((e) => {
        if (!alive) return;
        setRecipeError(errorMessage(e));
      })
      .finally(() => {
        if (alive) setLoadingRecipes(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  const steps = entries.map((e) => e.step);
  const hasOcr = steps.some((s) => s.type === "ocr");
  const missingTesseract =
    hasOcr && !!engines?.engines.some((e) => e.key === "tesseract" && !e.ok);
  const invalidWatermark = steps.some((s) => s.type === "watermark" && !s.text.trim());

  const loadRecipe = (recipe: Recipe) => {
    touched.current = true;
    setSelectedId(recipe.id);
    setActiveName(recipe.name);
    setEntries(toEntries(recipe.steps));
    job.reset();
  };

  const markCustom = () => {
    touched.current = true;
    setSelectedId(null);
    setActiveName(null);
  };

  const addStep = () => {
    if (entries.length >= MAX_STEPS) return;
    markCustom();
    setEntries((prev) => [...prev, { uid: nextUid++, step: defaultStep(newStepType) }]);
  };

  const updateStep = (uid: number, step: PipelineStep) => {
    markCustom();
    setEntries((prev) => prev.map((e) => (e.uid === uid ? { ...e, step } : e)));
  };

  const moveStep = (index: number, delta: -1 | 1) => {
    const target = index + delta;
    if (target < 0 || target >= entries.length) return;
    markCustom();
    setEntries((prev) => {
      const next = [...prev];
      const [item] = next.splice(index, 1);
      next.splice(target, 0, item);
      return next;
    });
  };

  const removeStep = (uid: number) => {
    markCustom();
    setEntries((prev) => prev.filter((e) => e.uid !== uid));
  };

  const handleSave = async () => {
    const trimmed = saveName.trim();
    if (!trimmed || !steps.length || invalidWatermark) return;
    setSaving(true);
    try {
      const created = await api.saveRecipe({
        name: trimmed,
        description: saveDesc.trim(),
        steps,
      });
      setRecipes((prev) => [...prev, created]);
      setSelectedId(created.id);
      setActiveName(created.name);
      setSaveName("");
      setSaveDesc("");
      setRecipeError(null);
      toast.ok(t("Reçete kaydedildi: {name}", { name: created.name }));
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (recipe: Recipe) => {
    try {
      await api.deleteRecipe(recipe.id);
      setRecipes((prev) => prev.filter((r) => r.id !== recipe.id));
      if (selectedId === recipe.id) {
        setSelectedId(null);
        setActiveName(null);
      }
      toast.ok(t("Reçete silindi: {name}", { name: recipe.name }));
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const canRun = !!file && steps.length > 0 && !invalidWatermark && !missingTesseract;
  const chainSummary = steps.length
    ? steps.map((s) => t(STEP_LABELS[s.type])).join(" → ")
    : "—";

  const runPipeline = () => {
    if (!file || !canRun) return;
    void job.start({
      type: "pipeline",
      file: file.id,
      steps,
      recipe_name: activeName ?? undefined,
      passwords: passwords.forFiles([file.id]),
    });
  };

  return (
    <>
      <PageHeader title="İş Akışı Reçeteleri" />
      <div className="tool-layout">
        <div className="tool-main">
          {missingTesseract && (
            <div className="banner warn">
              {t("OCR adımı için Tesseract gerekli. Ayarlar sayfasındaki motor durumuna bak.")}
            </div>
          )}

          <FilesCard title={t("Dosya")}>
            {file ? (
              <FileRow file={file} onRemove={() => (setFile(null), job.reset())} />
            ) : (
              <FilePicker
                accept={ACCEPT.pdf}
                kind="pdf"
                multiple={false}
                title={t("İşlenecek PDF'i bırak")}
                onAdd={([f]) => (setFile(f), job.reset())}
              />
            )}
          </FilesCard>

          <section className="card">
            <div className="card-head">
              <h2>{t("Hazır ve kayıtlı reçeteler")}</h2>
              {recipes.length > 0 && <span className="chip small">{recipes.length}</span>}
            </div>
            {recipeError && <div className="banner error">{recipeError}</div>}
            {!isLocal && (
              <p className="muted small card-hint">
                {t("Telefon modunda reçete kaydetme ve silme kapalıdır; mevcut reçeteleri çalıştırabilirsin.")}
              </p>
            )}
            {loadingRecipes ? (
              <p className="muted small">{t("Reçeteler yükleniyor…")}</p>
            ) : (
              <div className="recipe-grid">
                {recipes.map((r) => {
                  const selected = selectedId === r.id;
                  const titleText = r.builtin ? t(r.name) : r.name;
                  const descText = r.builtin ? t(r.description) : r.description;
                  return (
                    <div key={r.id} className={`recipe-card${selected ? " on" : ""}`}>
                      <button
                        type="button"
                        className="recipe-card-main"
                        aria-pressed={selected}
                        onClick={() => loadRecipe(r)}
                      >
                        <span className="recipe-card-head">
                          <strong>{titleText}</strong>
                          <span className={`chip small${r.builtin ? "" : " ok"}`}>
                            {r.builtin ? t("Yerleşik") : t("Özel")}
                          </span>
                        </span>
                        {descText && <span className="muted small">{descText}</span>}
                        <span className="recipe-chain">
                          {r.steps.map((s) => t(STEP_LABELS[s.type])).join(" → ")}
                        </span>
                      </button>
                      {!r.builtin && isLocal && (
                        <button
                          type="button"
                          className="icon-button recipe-delete"
                          aria-label={t("{name} reçetesini sil", { name: r.name })}
                          onClick={() => setDeleting(r)}
                        >
                          <Icon icon={Trash2} size={15} />
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          <section className="card">
            <div className="card-head">
              <h2>{t("Adım düzenleyici")}</h2>
              <span className="chip small">{`${entries.length} / ${MAX_STEPS}`}</span>
            </div>

            {entries.length === 0 ? (
              <p className="muted small">{t("Henüz adım yok. Aşağıdan en az bir adım ekle.")}</p>
            ) : (
              <ol className="recipe-steps">
                {entries.map((entry, idx) => (
                  <li key={entry.uid} className="recipe-step">
                    <div className="recipe-step-head">
                      <span className="recipe-step-num" aria-hidden="true">
                        {idx + 1}
                      </span>
                      <strong className="recipe-step-title">{t(STEP_LABELS[entry.step.type])}</strong>
                      <div className="recipe-step-actions">
                        <button
                          type="button"
                          className="icon-button"
                          disabled={idx === 0}
                          aria-label={t("Adımı yukarı taşı")}
                          onClick={() => moveStep(idx, -1)}
                        >
                          <Icon icon={ArrowUp} size={15} />
                        </button>
                        <button
                          type="button"
                          className="icon-button"
                          disabled={idx === entries.length - 1}
                          aria-label={t("Adımı aşağı taşı")}
                          onClick={() => moveStep(idx, 1)}
                        >
                          <Icon icon={ArrowDown} size={15} />
                        </button>
                        <button
                          type="button"
                          className="icon-button"
                          aria-label={t("Adımı kaldır")}
                          onClick={() => removeStep(entry.uid)}
                        >
                          <Icon icon={Trash2} size={15} />
                        </button>
                      </div>
                    </div>
                    <StepParams
                      step={entry.step}
                      onChange={(updated) => updateStep(entry.uid, updated)}
                    />
                  </li>
                ))}
              </ol>
            )}

            <div className="recipe-add-bar">
              <label className="field recipe-add-select">
                <span>{t("Yeni adım")}</span>
                <select
                  className="input"
                  value={newStepType}
                  onChange={(e) => setNewStepType(e.target.value as StepType)}
                >
                  {STEP_OPTIONS.map((st) => (
                    <option key={st} value={st}>
                      {t(STEP_LABELS[st])}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                disabled={entries.length >= MAX_STEPS}
                onClick={addStep}
              >
                <Icon icon={Plus} size={16} />
                {t("Adım ekle")}
              </button>
            </div>

            {isLocal && (
              <div className="recipe-save-box">
                <h3>{t("Özel reçete olarak kaydet")}</h3>
                <div className="recipe-save-fields">
                  <label className="field">
                    <span>{t("Reçete adı")}</span>
                    <input
                      className="input"
                      type="text"
                      maxLength={80}
                      placeholder={t("Örn. Haftalık rapor paketi")}
                      value={saveName}
                      onChange={(e) => setSaveName(e.target.value)}
                    />
                  </label>
                  <label className="field">
                    <span>{t("Açıklama (isteğe bağlı)")}</span>
                    <input
                      className="input"
                      type="text"
                      maxLength={240}
                      placeholder={t("Kısa not")}
                      value={saveDesc}
                      onChange={(e) => setSaveDesc(e.target.value)}
                    />
                  </label>
                </div>
                <div className="recipe-save-actions">
                  <button
                    type="button"
                    disabled={saving || !saveName.trim() || !steps.length || invalidWatermark}
                    onClick={() => void handleSave()}
                  >
                    <Icon icon={BookmarkPlus} size={16} />
                    {saving ? t("Kaydediliyor…") : t("Reçeteyi kaydet")}
                  </button>
                </div>
              </div>
            )}
          </section>
        </div>

        <aside className="tool-side">
          <ActionCard
            rows={[
              [t("Dosya"), fileSummary(file)],
              [t("Reçete"), activeName ? (recipes.find((r) => r.id === selectedId)?.builtin ? t(activeName) : activeName) : t("Özel zincir")],
              [t("Adım"), t("{n} adım", { n: steps.length })],
              [t("Zincir"), chainSummary],
            ]}
            note={t("Adımlar geçici klasörde arka arkaya çalışır; yalnızca son çıktı depoya eklenir.")}
            label={t("Reçeteyi çalıştır")}
            disabled={!canRun || job.running}
            busy={job.running}
            done={job.job?.status === "bitti"}
            onRun={runPipeline}
          />
          <JobPanel job={job.job} error={job.error ?? initial.error} />
        </aside>
      </div>
      {unlock.locked && <PasswordDialog file={unlock.locked} onDone={unlock.onDone} />}
      {deleting && (
        <Modal title={t("Reçete silinsin mi?")} onClose={() => setDeleting(null)}>
          <p>
            <strong className="break">{deleting.name}</strong> {t("kalıcı olarak silinecek; geri alınamaz.")}
          </p>
          <div className="modal-actions">
            <button type="button" data-autofocus onClick={() => setDeleting(null)}>
              {t("Vazgeç")}
            </button>
            <button
              type="button"
              className="danger"
              onClick={() => {
                const target = deleting;
                setDeleting(null);
                void handleDelete(target);
              }}
            >
              <Icon icon={Trash2} size={17} />
              {t("Sil")}
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}

/** Sayı alanı: yazarken ham metin korunur (ör. "0," ya da boş), aralık dışı değer odaktan çıkınca
 * sınıra çekilir. Her tuşta sınırlamak "0.5" yazmayı ("0" → 0,05) imkânsız kılıyordu. */
function NumberInput({
  value,
  min,
  max,
  step,
  integer = false,
  onCommit,
}: {
  value: number;
  min: number;
  max: number;
  step?: number;
  integer?: boolean;
  onCommit: (next: number) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const parse = (raw: string) => {
    const v = integer ? Number.parseInt(raw, 10) : Number(raw.replace(",", "."));
    return raw.trim() === "" || Number.isNaN(v) ? null : v;
  };
  return (
    <input
      className="input"
      type="number"
      min={min}
      max={max}
      step={step}
      value={draft ?? String(value)}
      onChange={(e) => {
        const raw = e.target.value;
        setDraft(raw);
        const v = parse(raw);
        if (v !== null && v >= min && v <= max) onCommit(v);
      }}
      onBlur={() => {
        if (draft === null) return;
        const v = parse(draft);
        if (v !== null) onCommit(Math.min(max, Math.max(min, v)));
        setDraft(null);
      }}
    />
  );
}

function StepParams({
  step,
  onChange,
}: {
  step: PipelineStep;
  onChange: (next: PipelineStep) => void;
}) {
  switch (step.type) {
    case "ocr":
      return (
        <div className="recipe-step-params">
          <label className="field">
            <span>{t("Dil")}</span>
            <select
              className="input"
              value={step.lang}
              onChange={(e) => onChange({ ...step, lang: e.target.value as "tur+eng" | "tur" | "eng" })}
            >
              <option value="tur+eng">{t("Türkçe + İngilizce")}</option>
              <option value="tur">{t("Türkçe")}</option>
              <option value="eng">{t("İngilizce")}</option>
            </select>
          </label>
        </div>
      );
    case "compress":
      return (
        <div className="recipe-step-params">
          <label className="field">
            <span>{t("Seviye")}</span>
            <select
              className="input"
              value={step.level}
              onChange={(e) =>
                onChange({ ...step, level: e.target.value as "kayipsiz" | "dengeli" | "guclu" })
              }
            >
              <option value="kayipsiz">{t("Kayıpsız")}</option>
              <option value="dengeli">{t("Dengeli")}</option>
              <option value="guclu">{t("Güçlü")}</option>
            </select>
          </label>
        </div>
      );
    case "clean_metadata":
      return (
        <p className="muted small recipe-step-note">
          {t("Yazar, program, XMP, gömülü dosyalar ve belge JavaScript'i temizlenir.")}
        </p>
      );
    case "repair":
      return (
        <p className="muted small recipe-step-note">
          {t("Hatalı PDF yapısı qpdf veya MuPDF ile yeniden yazılır.")}
        </p>
      );
    case "watermark":
      return (
        <div className="recipe-step-params recipe-step-grid">
          <label className="field">
            <span>{t("Filigran metni")}</span>
            <input
              className="input"
              type="text"
              maxLength={200}
              value={step.text}
              onChange={(e) => onChange({ ...step, text: e.target.value })}
            />
          </label>
          <label className="field">
            <span>{t("Opaklık")}</span>
            <NumberInput
              min={0.05}
              max={1}
              step={0.05}
              value={step.opacity}
              onCommit={(v) => onChange({ ...step, opacity: v })}
            />
          </label>
          <label className="field">
            <span>{t("Açı (°)")}</span>
            <NumberInput
              min={-180}
              max={180}
              step={5}
              value={step.angle}
              onCommit={(v) => onChange({ ...step, angle: v })}
            />
          </label>
        </div>
      );
    case "page_numbers":
      return (
        <div className="recipe-step-params recipe-step-grid">
          <label className="field">
            <span>{t("Konum")}</span>
            <select
              className="input"
              value={step.position}
              onChange={(e) => onChange({ ...step, position: e.target.value as Position })}
            >
              {POSITIONS.map((p) => (
                <option key={p.value} value={p.value}>
                  {t(p.label)}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>{t("Başlangıç")}</span>
            <NumberInput
              integer
              min={0}
              max={1000000}
              value={step.start}
              onCommit={(v) => onChange({ ...step, start: v })}
            />
          </label>
          <label className="check recipe-step-check">
            <input
              type="checkbox"
              checked={step.skip_first}
              onChange={(e) => onChange({ ...step, skip_first: e.target.checked })}
            />
            {t("İlk sayfayı atla")}
          </label>
        </div>
      );
    case "nup":
      return (
        <div className="recipe-step-params recipe-step-grid">
          <label className="field">
            <span>{t("Yaprak başına")}</span>
            <select
              className="input"
              value={step.per_sheet}
              onChange={(e) =>
                onChange({
                  ...step,
                  per_sheet: Number(e.target.value) as 1 | 2 | 4 | 6 | 9 | 16,
                })
              }
            >
              {PER_SHEET_OPTIONS.map((n) => (
                <option key={n} value={n}>
                  {t("{n} sayfa", { n })}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>{t("Kağıt")}</span>
            <select
              className="input"
              value={step.paper}
              onChange={(e) => onChange({ ...step, paper: e.target.value })}
            >
              {PAPERS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>
          <label className="check recipe-step-check">
            <input
              type="checkbox"
              checked={step.notes_side}
              onChange={(e) => onChange({ ...step, notes_side: e.target.checked })}
            />
            {t("Sağda not çizgileri")}
          </label>
        </div>
      );
    case "booklet":
      return (
        <div className="recipe-step-params recipe-step-grid">
          <label className="field">
            <span>{t("Kağıt")}</span>
            <select
              className="input"
              value={step.paper}
              onChange={(e) => onChange({ ...step, paper: e.target.value })}
            >
              {PAPERS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>{t("Ciltleme")}</span>
            <select
              className="input"
              value={step.binding}
              onChange={(e) => onChange({ ...step, binding: e.target.value as "sol" | "sag" })}
            >
              <option value="sol">{t("Sol")}</option>
              <option value="sag">{t("Sağ")}</option>
            </select>
          </label>
        </div>
      );
  }
}
