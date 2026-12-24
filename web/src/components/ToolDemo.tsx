import type { CSSProperties, ReactNode } from "react";
import { formatSize } from "../api";
import { t } from "../i18n";
import { convertTargets } from "../tools";
import Sheet, { type SheetFile } from "./Sheet";

type DemoFile = SheetFile & { page_count: number | null; size: number };

const MD = "# Ohm\n\n$$\nV = I \\cdot R\n$$\n\n> [!note]\n> **R** = 47 Ω\n\n![[devre.png]]\n\n- [x] 12 V\n- [ ] 24 V\n\n| V  | I    |\n|----|------|\n| 12 | 0,26 |";
const TEX = "\\section{Ohm}\n\n\\[ V = I R \\]\n\n\\SI{47}{\\ohm}\n\n\\begin{figure}\n \\includegraphics\n  {devre.pdf}\n\\end{figure}\n\n\\begin{tabular}\n {rr} V & I \\\\\n 12 & 0{,}26\n\\end{tabular}";
// Yalnız başlıklar: hücreye sayı yazılmaz, belgeden okunmuş veri sanılırdı.
const CELLS = Array.from({ length: 24 }, (_, i) => (i > 0 && i < 4 ? "ABC"[i - 1] : i > 3 && i % 4 === 0 ? String(i / 4) : ""));

// Sahnedeki dosya resim değilse: genel bir fotoğraf çizimi.
const PHOTO = (
  <svg className="demo-photo" viewBox="0 0 76 50" preserveAspectRatio="none">
    <path d="M0 0h76v50H0z" fill="#b9d3df" />
    <circle cx="58" cy="13" r="5" fill="#fff" />
    <path d="M0 50 24 18l16 20 10-11 26 23z" fill="#5d7a6a" />
  </svg>
);

const at = (left: number, top: number, width: number, height: number, extra?: CSSProperties): CSSProperties => ({
  left: `${left}cqw`,
  top: `${top}cqh`,
  width: `${width}cqw`,
  height: `${height}cqh`,
  ...extra,
});

/** Yan kulakçıklar: sola girenler, sağa çıkanlar. */
const tabs = (names: string[], side: "in" | "out") =>
  names.map((n, i) => (
    <span key={n} className={`demo-tab ${side}`} style={{ top: `${8 + i * 9}cqh`, animationDelay: `${i * 35}ms` }}>
      {n}
    </span>
  ));

/** Ana yaprağın gösterim sırasındaki yeri. */
export const DEMO_TRANSFORM: Record<string, string> = {
  pdf2img: "translate(-19%,-19%) scale(.6)",
  organize: "translate(-27%,-27%) scale(.46)",
  merge: "translate(-8%,5%) scale(.84)",
  split: "translate(-29%,0) scale(.56)",
  layout: "scale(0)",
  compress: "translate(0,-9%) scale(.8)",
  recipes: "translate(-27%,-27%) scale(.46)",
};

/** Aracın sayfaya ne yapacağını kullanıcının kendi sayfası üstünde gösterir. Yalnız görsel:
 * dosya değişmez, sunucuda iş çalışmaz. Ölçüler kâğıda göre (`cqw`/`cqh`). */
export default function ToolDemo({ tool, file }: { tool: string; file: DemoFile }) {
  const pages = file.page_count ?? 1;
  const page = (n: number) => <Sheet file={file} page={Math.min(n, pages - 1)} width={300} />;
  const sheet = (child: ReactNode, style: CSSProperties, className = "") => (
    <span className={`demo-sheet ${className}`} style={style}>
      {child}
    </span>
  );
  const half = Math.ceil(pages / 2);

  const parts: Record<string, () => ReactNode> = {
    convert: () => tabs(file.kind === "pdf" ? ["DOCX", "XLSX", "JPG", "PNG", "MD"] : ["PDF", ...convertTargets(file.name).map((x) => x.slice(1).toUpperCase())], "out"),
    office: () => tabs(["DOCX", "XLSX", "PPTX", "ODT", "HTML"], "in"),
    md: () => <span className="demo-source">{MD}</span>,
    latex: () => <span className="demo-source">{TEX}</span>,
    img2pdf: () => (
      <>
        <span className="demo-paper" style={{ inset: 0 }} />
        {sheet(file.kind === "image" ? page(0) : PHOTO, at(12, 12, 76, 50, { rotate: "-2deg" }), "photo")}
      </>
    ),
    pdf2img: () => (
      <>
        {sheet(page(0), at(38, 22, 60, 72), "photo print")}
        <span className="demo-label ink" style={{ left: "42cqw", top: "86.5cqh" }}>
          1.png
        </span>
      </>
    ),
    pdf2word: () => <span className="demo-select" style={at(8, 22, 84, 22)} />,
    ocr: () => <span className="demo-select fill" style={at(8, 7, 84, 78)} />,
    pdf2excel: () => (
      <span className="demo-cells" style={{ top: "44cqh", height: "38cqh" }}>
        {CELLS.map((c, i) => (
          <span key={i} className={i < 4 || i % 4 === 0 ? "head" : undefined}>
            {c}
          </span>
        ))}
      </span>
    ),
    organize: () => (
      <>
        {sheet(page(1), at(54, 0, 46, 46))}
        {sheet(page(2), at(0, 54, 46, 46))}
        {sheet(page(3), at(60, 55, 46, 46, { rotate: "7deg" }), "lifted")}
      </>
    ),
    merge: () => (
      <>
        {/* Boş kâğıt: araç yalnız sahnedeki dosyayla açılır, diğerleri orada eklenir. */}
        {sheet(null, at(30, -1, 70, 84), "behind")}
        {sheet(null, at(20, 5, 78, 84), "behind")}
      </>
    ),
    split: () => (
      <>
        {sheet(page(half), at(51, 22, 56, 56))}
        <span className="demo-cut" />
        {pages > 1 && (
          <>
            <span className="demo-label" style={{ left: "-7cqw", top: "80cqh" }}>
              {half > 1 ? `1–${half}` : "1"}
            </span>
            <span className="demo-label" style={{ left: "52cqw", top: "80cqh" }}>
              {half + 1 < pages ? `${half + 1}–${pages}` : pages}
            </span>
          </>
        )}
      </>
    ),
    layout: () => (
      <span className="demo-handout">
        {[0, 1].map((n) => (
          <span key={n} className="demo-sheet flat">
            {page(n)}
          </span>
        ))}
      </span>
    ),
    edit: () => (
      <>
        <span className="demo-mark" style={at(10, 25, 74, 4.5)} />
        <svg className="demo-ink" style={at(48, 86, 40, 9)} viewBox="0 0 190 60">
          <path d="M6 44C22 6 40 2 34 24S14 56 30 42 52 20 56 30s-4 18 6 8 12-12 16-4 6 8 12-2 10-22 16-22-10 34 2 28 14-16 22-14 8 12 24 0 18-8 26-8" />
        </svg>
        <svg className="demo-ink red" style={at(55, 46, 34, 11)} viewBox="0 0 100 50" preserveAspectRatio="none">
          <ellipse cx="50" cy="25" rx="46" ry="21" />
        </svg>
      </>
    ),
    watermark: () => (
      <span className="demo-clip">
        <span className="demo-stamp">{t("TASLAK")}</span>
      </span>
    ),
    pagenum: () => <span className="demo-pagenum">{t("Sayfa {n} / {N}").replace("{n}", "1").replace("{N}", String(pages))}</span>,
    compress: () => (
      <>
        <span className="demo-size old">{formatSize(file.size)}</span>
        <span className="demo-size" />
      </>
    ),
    protect: () => (
      <span className="demo-paper demo-dots" style={{ inset: 0 }}>
        {"•••••• ••• ••••••• •• •••••• •••• ••••••• •••••• •• ••••• ".repeat(12)}
      </span>
    ),
    recipes: () => (
      <>
        {sheet(page(0), at(27, 27, 46, 46), "lined")}
        {sheet(page(0), at(54, 54, 46, 46), "lined")}
        {[t("Meta veri temizle"), t("Sayfa numarası"), t("Sıkıştır")].map((name, i) => (
          <span key={name} className="demo-label step" style={{ [i === 0 ? "left" : "right"]: ["50cqw", "76cqw", "49cqw"][i], top: ["4cqh", "62cqh", "92cqh"][i], animationDelay: `${i * 90}ms` }}>
            {i + 1}<i>. {name}</i>
          </span>
        ))}
      </>
    ),
  };
  return (
    <div className="demo" aria-hidden="true">
      {parts[tool]?.()}
    </div>
  );
}

export const DEMO_IDS = ["convert", "md", "office", "latex", "img2pdf", "pdf2img", "pdf2word", "pdf2excel", "organize", "merge", "split", "layout", "edit", "watermark", "pagenum", "compress", "ocr", "protect", "recipes"];
