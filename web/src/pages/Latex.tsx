import { useEffect, useState } from "react";
import type { EnginesResponse, FileMeta, Job } from "../api";
import FilePicker, { FileRow, FilesCard, filesSummary } from "../components/FilePicker";
import { InstallEngine } from "../components/InstallLibreOffice";
import JobPanel, { ActionCard } from "../components/JobPanel";
import PageHeader from "../components/PageHeader";
import { useFiles, useJob, useSelectionInUrl } from "../hooks";
import { t } from "../i18n";
import { idsFrom, type Route } from "../router";
import { ACCEPT, LATEX_KINDS as KINDS } from "../tools";

type TexEngine = "auto" | "pdflatex" | "xelatex" | "lualatex";
const ENGINES: [TexEngine, string][] = [
  ["auto", "Otomatik"],
  ["pdflatex", "pdfLaTeX"],
  ["xelatex", "XeLaTeX"],
  ["lualatex", "LuaLaTeX"],
];

export interface LatexContextBlock {
  header: string;
  lines: { text: string; isError: boolean }[];
}

const CONTEXT_PREFIX = "Kaynak bağlamı (";

function parseContextBlock(raw: string): LatexContextBlock | null {
  if (!raw.startsWith(CONTEXT_PREFIX)) return null;
  const rows = raw.split(/\r?\n/);
  if (rows.length < 2) return null;
  const [header, ...rest] = rows;
  return {
    header,
    lines: rest.map((line) => ({ text: line, isError: line.startsWith(">") })),
  };
}

/** Hata metni ve uyarılardaki kaynak satır bağlamlarını ayırır; monospace blokta temiz gösterilir. */
export function splitLatexContexts(job: Job | null): { displayJob: Job | null; contexts: LatexContextBlock[] } {
  if (!job) return { displayJob: null, contexts: [] };
  const contexts: LatexContextBlock[] = [];

  let cleanError = job.error;
  if (cleanError) {
    const marker = `\n\n${CONTEXT_PREFIX}`;
    const idx = cleanError.indexOf(marker);
    if (idx !== -1) {
      const tail = cleanError.slice(idx + 2);
      const parsed = tail
        .split(/\r?\n\r?\n/)
        .map(parseContextBlock)
        .filter((b): b is LatexContextBlock => b !== null);
      if (parsed.length > 0) {
        contexts.push(...parsed);
        cleanError = cleanError.slice(0, idx);
      }
    }
  }

  const cleanWarnings: string[] = [];
  for (const w of job.warnings) {
    const block = parseContextBlock(w);
    if (block) contexts.push(block);
    else cleanWarnings.push(w);
  }

  if (contexts.length === 0) return { displayJob: job, contexts };
  return {
    displayJob: { ...job, error: cleanError, warnings: cleanWarnings },
    contexts,
  };
}

interface Props {
  route: Route;
  engines: EnginesResponse | null;
  /** Bilgisayarın kendisinden mi açıldı; telefonda false (derleme ve kurulum kapalı), ayarlar gelene dek undefined. */
  local?: boolean;
  onEnginesChanged: () => void;
}

/** Ana dosya alanının ipucu: zip'te otomatik, tek .tex'te gereksiz. */
function mainHint(files: FileMeta[]): string {
  const texs = files.filter((f) => f.name.toLowerCase().endsWith(".tex"));
  if (files.some((f) => f.kind === "zip")) return t("Boş bırakılırsa \\documentclass içeren dosya (öncelik main.tex) seçilir.");
  if (texs.length > 1) return t("Birden çok .tex var; boş bırakılırsa \\documentclass içeren dosya seçilir.");
  return "";
}

export default function Latex({ route, engines, local, onEnginesChanged }: Props) {
  const initial = useFiles(idsFrom(route));
  const [files, setFiles] = useState<FileMeta[]>([]);
  useSelectionInUrl(files, route);
  const [engine, setEngine] = useState<TexEngine>("auto");
  const [main, setMain] = useState("");
  const [name, setName] = useState("");
  const [offline, setOffline] = useState(false);
  const job = useJob();
  const { displayJob, contexts } = splitLatexContexts(job.job);
  const tex = engines?.engines.find((e) => e.key === "latex");
  const hasSource = files.some((f) => f.kind === "zip" || f.name.toLowerCase().endsWith(".tex"));
  const hint = mainHint(files);
  const phone = local === false;

  useEffect(() => {
    if (initial.files.length) setFiles(initial.files.filter((f) => KINDS.includes(f.kind)));
  }, [initial.files]);

  return (
    <>
      <PageHeader title="LaTeX → PDF" />
      <div className="tool-layout">
        <div className="tool-main">
          {phone && (
            <div className="banner error" role="alert">
              {t("LaTeX derlemesi yalnızca bu bilgisayardan yapılabilir; telefon modunda kapalı.")}
            </div>
          )}
          {!phone && tex && !tex.ok && (
            <div className="banner error" role="alert">
              {tex.available ? tex.problems[0] : t("LaTeX (MiKTeX ya da TeX Live) bulunamadı; .tex dosyaları derlenemez.")}
              {local && engines?.windows && !tex.available ? (
                <InstallEngine engine="miktex" onInstalled={onEnginesChanged} />
              ) : (
                tex.install_hint && <code className="small">{tex.install_hint}</code>
              )}
            </div>
          )}
          <FilesCard
            count={files.length}
            hint={
              files.length > 0 &&
              !hasSource &&
              t("Derlenecek bir .tex dosyası ya da proje .zip'i ekle.")
            }
          >
            {files.length > 0 &&
              files.map((f) => <FileRow key={f.id} file={f} onRemove={() => setFiles((all) => all.filter((x) => x.id !== f.id))} />)}
            <FilePicker
              accept={ACCEPT.latex}
              kind={KINDS}
              compact={files.length > 0}
              title={
                files.length
                  ? t("Dosya ekle")
                  : t("Overleaf'ten indirdiğin proje .zip'ini ya da .tex dosyasını (yanındaki resim ve .bib dosyalarıyla) bırak")
              }
              onAdd={(added) => setFiles((f) => [...f, ...added])}
            />
          </FilesCard>
          <section className="card">
            <h2>{t("Seçenekler")}</h2>
            <label className="field">
              {t("Derleyici")}
              <select
                className="input"
                value={engine}
                aria-describedby="latex-derleyici-ipucu"
                onChange={(e) => setEngine(e.target.value as TexEngine)}
              >
                {ENGINES.map(([value, label]) => (
                  <option key={value} value={value}>
                    {t(label)}
                  </option>
                ))}
              </select>
            </label>
            <p id="latex-derleyici-ipucu" className="muted small">
              {t("Otomatik: belgedeki % !TEX program satırına, yoksa paketlere bakar (fontspec → XeLaTeX). Overleaf'te Menü → Derleyici'de ne seçiliyse onu seçebilirsin.")}
            </p>
            {hint && (
              <label className="field">
                {t("Ana dosya")}
                <input
                  className="input"
                  placeholder={t("otomatik (ör. main.tex)")}
                  value={main}
                  aria-describedby="latex-ana-dosya-ipucu"
                  onChange={(e) => setMain(e.target.value)}
                />
                <span id="latex-ana-dosya-ipucu" className="muted small">
                  {hint}
                </span>
              </label>
            )}
            <label className="field">
              {t("Çıktı adı")}
              <input className="input" placeholder={t("otomatik")} value={name} onChange={(e) => setName(e.target.value)} />
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={offline}
                onChange={(e) => setOffline(e.target.checked)}
              />
              <span>{t("Çevrimdışı derle (eksik paket indirme)")}</span>
            </label>
          </section>
        </div>
        <aside className="tool-side">
          <ActionCard
            rows={[
              [t("Dosya"), filesSummary(files)],
              [t("Çıktı"), hasSource ? "1 PDF" : "—"],
            ]}
            note={t("Hata olsa da PDF üretilebiliyorsa üretilir ve hatalar uyarı olarak gösterilir. İlk derlemede eksik paketler indirileceği için biraz uzun sürebilir.")}
            label={job.running ? t("Derleniyor…") : t("PDF'e derle")}
            disabled={phone || !hasSource || job.running || (tex !== undefined && !tex.ok)}
            busy={job.running}
            done={job.job?.status === "bitti"}
            onRun={() =>
              job.start({
                type: "tex_to_pdf",
                files: files.map((f) => f.id),
                engine,
                main: main.trim() || undefined,
                name: name.trim() || undefined,
                offline,
              })
            }
          />
          <JobPanel job={displayJob} error={job.error ?? initial.error} />
          {contexts.length > 0 && (
            <section className="card latex-context-panel" aria-label={t("Hata satırı bağlamı")}>
              <h3>{t("Hata satırı bağlamı")}</h3>
              {contexts.map((ctx, i) => (
                <div key={`${i}-${ctx.header}`} className="latex-context-item">
                  <div className="latex-context-head">{ctx.header}</div>
                  <pre className="latex-context-code">
                    <code>
                      {ctx.lines.map((ln, idx) => (
                        <span
                          key={idx}
                          className={ln.isError ? "latex-context-line is-error" : "latex-context-line"}
                        >
                          {ln.text}
                        </span>
                      ))}
                    </code>
                  </pre>
                </div>
              ))}
            </section>
          )}
        </aside>
      </div>
    </>
  );
}
