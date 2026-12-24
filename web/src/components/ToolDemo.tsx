import type { CSSProperties, ReactNode } from "react";
import { t } from "../i18n";
import Sheet, { type SheetFile } from "./Sheet";

type DemoFile = SheetFile & { page_count: number | null };

const MD = "# Ohm\n\n$$\nV = I \\cdot R\n$$\n\n> [!note]\n> **R** = 47 Ω\n\n![[devre.png]]\n\n- [x] 12 V\n- [ ] 24 V\n\n| V  | I    |\n|----|------|\n| 12 | 0,26 |";
const TEX = "\\section{Ohm}\n\n\\[ V = I R \\]\n\n\\SI{47}{\\ohm}\n\n\\begin{figure}\n \\includegraphics\n  {devre.pdf}\n\\end{figure}\n\n\\begin{tabular}\n {rr} V & I \\\\\n 12 & 0{,}26\n\\end{tabular}";
const CELLS = ["", "A", "B", "C", "1", "20", "88,1", "81,7", "2", "40", "93,4", "90,2", "3", "60", "95,0", "93,6", "4", "80", "95,3", "94,9", "5", "100", "94,8", "95,1"];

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
  compress: "translate(-20%,20%) scale(.6)",
  recipes: "translate(-27%,-27%) scale(.46)",
};

/** Aracın sayfaya ne yapacağını kullanıcının kendi sayfası üstünde gösterir. Yalnız görsel:
 * dosya değişmez, sunucuda iş çalışmaz. Ölçüler kâğıda göre (`cqw`/`cqh`). */
export default function ToolDemo({ tool, file, others }: { tool: string; file: DemoFile; others: DemoFile[] }) {
  const pages = file.page_count ?? 1;
  const page = (n: number) => <Sheet file={file} page={Math.min(n, pages - 1)} width={300} />;
  const other = (n: number) => (others[n] ? <Sheet file={others[n]} width={300} /> : page(n + 1));
  const sheet = (child: ReactNode, style: CSSProperties, className = "") => (
    <span className={`demo-sheet ${className}`} style={style}>
      {child}
    </span>
  );
  const half = Math.ceil(pages / 2);

  const parts: Record<string, () => ReactNode> = {
    convert: () => tabs(file.kind === "pdf" ? ["DOCX", "XLSX", "JPG", "PNG", "MD"] : file.kind === "image" ? ["JPG", "PNG", "WEBP", "TIFF", "PDF"] : ["PDF", "DOCX", "ODT", "RTF", "TXT"], "out"),
    office: () => tabs(["DOCX", "XLSX", "PPTX", "ODT", "HTML"], "in"),
    md: () => <span className="demo-source">{MD}</span>,
    latex: () => <span className="demo-source">{TEX}</span>,
    img2pdf: () => (
      <>
        <span className="demo-paper" style={{ inset: 0 }} />
        {sheet(file.kind === "image" ? page(0) : other(0), at(12, 12, 76, 60, { rotate: "-2deg" }), "photo")}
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
        {sheet(other(1), at(30, -1, 70, 84), "behind")}
        {sheet(other(0), at(20, 5, 78, 84), "behind")}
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
          <span key={n} className="demo-handout-row">
            <span className="demo-sheet flat">{page(n)}</span>
            <span className="demo-rules" />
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
    pagenum: () => <span className="demo-pagenum">{`1 / ${pages}`}</span>,
    compress: () => <span className="demo-ghost" />,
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
            {i + 1}. {name}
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
