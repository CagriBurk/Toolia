import { ImageIcon, Type } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type FileMeta, type FontInfo } from "../api";
import FilePicker, { FileRow, FilesCard } from "../components/FilePicker";
import Icon from "../components/Icon";
import ToolGlyph from "../components/ToolGlyph";
import JobPanel from "../components/JobPanel";
import PagePreview from "../components/PagePreview";
import PageHeader from "../components/PageHeader";
import PasswordDialog from "../components/PasswordDialog";
import { FONT_CSS, loadBundledFonts } from "../fonts";
import { useFiles, useJob, useSelectionInUrl, useUnlockQueue } from "../hooks";
import { t } from "../i18n";
import { passwords } from "../passwords";
import { idsFrom, type Route } from "../router";
import { ACCEPT, toolForRoute } from "../tools";

const stem = (name: string) => name.replace(/\.pdf$/i, "");

export default function Watermark({ route }: { route: Route }) {
  const initial = useFiles(idsFrom(route));
  const [file, setFile] = useState<FileMeta | null>(null);
  useSelectionInUrl(file, route);
  const [mode, setMode] = useState<"text" | "image">("text");
  const [text, setText] = useState(t("TASLAK"));
  const [image, setImage] = useState<FileMeta | null>(null);
  const [font, setFont] = useState("noto-sans");
  const [bold, setBold] = useState(true);
  const [size, setSize] = useState(72);
  const [color, setColor] = useState("#888888");
  const [opacity, setOpacity] = useState(0.2);
  const [angle, setAngle] = useState(45);
  const [layer, setLayer] = useState<"front" | "back">("front");
  const [scale, setScale] = useState(0.5);
  const [pages, setPages] = useState("");
  const [fonts, setFonts] = useState<FontInfo[]>([]);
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

  useEffect(() => {
    // Gömülü fontlar yüklenmeden çizilen önizleme yedek fonta düşerdi.
    Promise.all([api.fonts(), loadBundledFonts()])
      .then(([f]) => setFonts(f))
      .catch(() => undefined);
  }, []);

  const ready = file && (mode === "text" ? text.trim() : image);

  const start = () => {
    if (!file) return;
    const common = { type: "watermark", opacity, angle, layer, pages };
    const op =
      mode === "text" ? { ...common, text, font, bold, size, color } : { ...common, asset: image?.id, scale };
    void job.start({
      type: "apply",
      file: file.id,
      target: "new",
      name: `${stem(file.name)}_filigranli`,
      ops: [op],
      passwords: passwords.forFiles([file.id]),
    });
  };

  return (
    <>
      <PageHeader title="Filigran" />
      <div className="tool-layout">
        <div className="tool-main">
          <FilesCard title={t("Dosya")}>
            {file ? (
              <FileRow file={file} onRemove={() => (setFile(null), job.reset())} />
            ) : (
              <FilePicker accept={ACCEPT.pdf} kind="pdf" multiple={false} title={t("Filigran eklenecek PDF'i bırak")} onAdd={([f]) => setFile(f)} />
            )}
          </FilesCard>
          {file && (
            <div className="preview-wrap">
              <PagePreview file={file} width={400}>
                {(s) =>
                  mode === "text" ? (
                    <span
                      className="wm-preview"
                      style={{
                        fontFamily: FONT_CSS[font],
                        fontWeight: bold ? 700 : 400,
                        fontSize: size * s,
                        color,
                        opacity,
                        transform: `translate(-50%, -50%) rotate(${-angle}deg)`,
                      }}
                    >
                      {text}
                    </span>
                  ) : image ? (
                    <img
                      className="wm-preview"
                      src={api.rawUrl(image.id)}
                      alt=""
                      style={{ width: `${scale * 100}%`, opacity, transform: `translate(-50%, -50%) rotate(${-angle}deg)` }}
                    />
                  ) : null
                }
              </PagePreview>
              <p className="muted small">{t("İlk sayfanın yaklaşık önizlemesi.")}</p>
            </div>
          )}
        </div>
        <aside className="options" aria-labelledby="filigran-secenekler">
          <h2 id="filigran-secenekler">{t("Seçenekler")}</h2>
          <div className="segmented seg-track" role="group" aria-label={t("Filigran türü")}>
            <button type="button" className={mode === "text" ? "on" : undefined} onClick={() => setMode("text")}>
              <Icon icon={Type} size={16} />
              {t("Yazı")}
            </button>
            <button type="button" className={mode === "image" ? "on" : undefined} onClick={() => setMode("image")}>
              <Icon icon={ImageIcon} size={16} />
              {t("Resim")}
            </button>
          </div>
          {mode === "text" ? (
            <>
              <label className="field">
                {t("Yazı")}
                <input className="input" value={text} maxLength={200} onChange={(e) => setText(e.target.value)} />
              </label>
              <label className="field">
                {t("Font")}
                <select className="input" value={font} onChange={(e) => setFont(e.target.value)}>
                  {fonts.map((f) => (
                    <option key={f.key} value={f.key}>
                      {f.name}
                    </option>
                  ))}
                </select>
              </label>
              <div className="field-row">
                <label className="field">
                  {t("Boyut")}
                  <input className="input narrow" type="number" min={6} max={400} value={size} onChange={(e) => setSize(Number(e.target.value))} />
                </label>
                <label className="field">
                  {t("Renk")}
                  <input type="color" value={color} onChange={(e) => setColor(e.target.value)} />
                </label>
                <label className="check">
                  <input type="checkbox" checked={bold} onChange={(e) => setBold(e.target.checked)} />
                  {t("Kalın")}
                </label>
              </div>
            </>
          ) : (
            <>
              {image ? (
                <FileRow file={image} onRemove={() => setImage(null)} />
              ) : (
                <FilePicker accept={ACCEPT.images} kind="image" multiple={false} compact secondary title={t("Filigran resmini bırak (PNG önerilir)")} onAdd={([f]) => setImage(f)} />
              )}
              <label className="field">
                {t("Genişlik: sayfanın %{p}", { p: Math.round(scale * 100) })}
                <input type="range" min={0.1} max={1} step={0.05} value={scale} onChange={(e) => setScale(Number(e.target.value))} />
              </label>
            </>
          )}
          <label className="field">
            {t("Opaklık %{p}", { p: Math.round(opacity * 100) })}
            <input type="range" min={0.05} max={1} step={0.05} value={opacity} onChange={(e) => setOpacity(Number(e.target.value))} />
          </label>
          <label className="field">
            {t("Açı (derece)")}
            <input className="input narrow" type="number" min={-180} max={180} value={angle} onChange={(e) => setAngle(Number(e.target.value))} />
          </label>
          <fieldset className="field plain">
            <legend>{t("Konum")}</legend>
            <label className="check">
              <input type="radio" name="layer" checked={layer === "front"} onChange={() => setLayer("front")} />
              {t("İçeriğin önünde")}
            </label>
            <label className="check">
              <input type="radio" name="layer" checked={layer === "back"} onChange={() => setLayer("back")} />
              {t("Arkasında (taranmış sayfalarda görünmeyebilir)")}
            </label>
          </fieldset>
          <label className="field">
            {t("Sayfalar")}
            <input className="input" placeholder={t("hepsi (ör. 1-3, 5)")} value={pages} onChange={(e) => setPages(e.target.value)} />
          </label>
          <button
            type="button"
            className={`${job.job?.status === "bitti" ? "" : "primary "}block action`}
            disabled={!ready || job.running}
            onClick={start}
          >
            <ToolGlyph id={toolForRoute("filigran")!.id} size={24} />
            {t("Filigran ekle")}
          </button>
          <JobPanel job={job.job} error={job.error ?? initial.error} />
        </aside>
      </div>
      {unlock.locked && <PasswordDialog file={unlock.locked} onDone={unlock.onDone} />}
    </>
  );
}
