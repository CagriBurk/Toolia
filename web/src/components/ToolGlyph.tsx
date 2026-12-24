import type { ReactNode } from "react";

/** Araç simgeleri: her biri aracın bir sayfaya ne yaptığını gösterir. Ortak dil: 18 × 26'lık sayfa,
 * tek çizgi kalınlığı, dolu yerler `.d`. Sahnedeki gösterimin (`ToolDemo`) küçük hâli. */
const PAGE = <rect x="3" y="2" width="18" height="26" />;
const GLYPHS: Record<string, ReactNode> = {
  convert: <>{PAGE}<path d="M7 11h9l-3-3M17 19H8l3 3" /></>,
  md: <>{PAGE}<path d="M9.5 9 8.5 17M14 9l-1 8M7 11.5h9M6.5 14.5h9M7 22h10" /></>,
  office: <>{PAGE}<path d="m7 9 2 8 3-7 3 7 2-8M7 22h10" /></>,
  latex: <>{PAGE}<path d="M16 9H8l4 5-4 5h8" /></>,
  img2pdf: <>{PAGE}<path className="d" d="m6 20 4-7 3 4.5 2-2.5 3 5z" /><circle className="d" cx="15.5" cy="9.5" r="1.7" /></>,
  pdf2img: <path d="M3 2h18v26H3zM6 5h12v16H6zM6 18l4-5 3 3.5 2-2 3 3.5" />,
  pdf2word: <>{PAGE}<path d="M7 9h10M7 13h10M7 17h4M14 16v7M12.5 16h3M12.5 23h3" /></>,
  pdf2excel: <>{PAGE}<path d="M3 9h18M3 15h18M3 21h18M9 9v19M15 9v19" /></>,
  organize: <><path d="M2 3h8v11H2zM2 17h8v11H2zM14 17h8v11h-8z" /><path d="m14.5 4 7-1.5 2 9.5-7 1.5z" /></>,
  merge: <path d="M2 7h13v19H2zM6 7V4h13v19h-4M10 4V1h13v19h-4" />,
  split: <><path d="M9 3H1v24h8M15 3h8v24h-8" /><path d="M12 1v28" strokeDasharray="3 3" /></>,
  layout: <path d="M1 6h22v18H1zM4 9h7v5H4zM4 16h7v5H4zM14 10h6M14 13h6M14 17h6M14 20h6" />,
  edit: <>{PAGE}<path d="M7 9h10M7 13h6M6 23c2-5 4-5 3-1s3-5 4-2 3 0 5-1" /></>,
  watermark: <>{PAGE}<path d="M5 23 19 7M5 17l9-10.5M10 24l9-10.5" /></>,
  pagenum: <>{PAGE}<path d="m10.5 19 2-1.5V25M10 25h5" /></>,
  compress: <><path d="M3 2h18v26H3z" strokeDasharray="2.5 3" /><path d="M3 13h11v15H3z" /></>,
  ocr: <>{PAGE}<path className="d" d="M6 7h12v3H6zM6 12.5h12v3H6zM6 18h7v3H6z" /></>,
  protect: <>{PAGE}<path className="d" d="M6 13.5h3v3H6zM10.5 13.5h3v3h-3zM15 13.5h3v3h-3z" /></>,
  recipes: <path d="M1 2h9v12H1zM14 9h9v12h-9zM1 17h9v12H1zM10 8h4M14 18l-4 3" />,
};

export default function ToolGlyph({ id, size = 30 }: { id: string; size?: number }) {
  return (
    <svg className="tool-glyph" width={size * 0.8} height={size} viewBox="0 0 24 30" aria-hidden="true">
      {GLYPHS[id] ?? PAGE}
    </svg>
  );
}

export const GLYPH_IDS = Object.keys(GLYPHS);
