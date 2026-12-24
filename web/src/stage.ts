import { api, type FileMeta } from "./api";
import { TOOLS, type Tool } from "./tools";

/** Ana ekranın sahnesi: hangi araç sahnedeki dosyayı alır ve hangi adresle açılır. */
export function accepts(tool: Tool, files: Pick<FileMeta, "kind">[]): boolean {
  return files.length > 0 && files.every((f) => tool.kinds.includes(f.kind));
}

type StageFile = Pick<FileMeta, "id" | "kind" | "encrypted" | "page_count">;

/** Açılamayan PDF: şifreli değil ama sayfa sayısı da okunamamış. */
export function isBroken(file: Pick<FileMeta, "kind" | "encrypted" | "page_count">): boolean {
  return file.kind === "pdf" && !file.encrypted && !file.page_count;
}

/** Aracın adresi; dosya uygunsa araç o dosyayla açılır, değilse boş açılır. */
export function toolHref(tool: Tool, files: StageFile[]): string {
  if (!accepts(tool, files)) return `#/${tool.route}`;
  const ids = files.map((f) => encodeURIComponent(f.id));
  // Bu iki ekran dosyayı adresin yolunda taşır ve tek belgeyle çalışır.
  if (tool.id === "organize" || tool.id === "edit") return `#/${tool.route}/${ids[0]}`;
  const repair = tool.id === "protect" && isBroken(files[0]) ? "&islem=onar" : "";
  return `#/${tool.route}?dosya=${ids.join("%2C")}${repair}`;
}

/** Sahnedeki dosya için ilk akla gelen iş: `homeRoute` ile aynı kural; bozuk PDF'te onarım. */
export function defaultTool(files: StageFile[]): Tool | null {
  const id =
    files.length === 1 && isBroken(files[0])
      ? "protect"
      : files.length > 1 && files.every((f) => f.kind === "pdf")
      ? "merge"
      : ({ pdf: "organize", image: "img2pdf", office: "office", html: "office", text: "office", markdown: "md", tex: "latex", zip: "latex", other: null } as const)[
          files[0]?.kind ?? "other"
        ];
  return TOOLS.find((x) => x.id === id) ?? null;
}

/** Sayfanın sahnedeki resmi. Sürüm ve tarih adreste: kaydedilen dosyanın eski hâli önbellekten
 * gelmesin. `peek`: göstermek dosyayı kullanımda saymaz, otomatik temizlik sürer. */
export function sheetUrl(file: Pick<FileMeta, "id" | "version" | "updated">, page = 0, width = 600): string {
  return `${api.thumbUrl(file.id, page, width, true)}&v=${file.version}&t=${Math.round(file.updated)}`;
}
