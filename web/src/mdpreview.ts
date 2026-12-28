/** Markdown canlı önizlemesinin yardımcıları (tarayıcı API'si gerektirmeyenler; vitest'li).
 *
 * Önizleme her güncellemede yeniden yüklenirse (`srcdoc`) kaydırma başa atlar. Bunun yerine:
 * belgenin "kabuğu" (tema CSS'i, makrolar, kağıt yönü) aynıysa yalnızca gövde yerinde değiştirilir,
 * formüller çerçevenin kendi KaTeX'iyle çizilir; kabuk değiştiyse çerçeve yeniden yüklenir ve
 * kaydırma oranı korunur. Her yanıt bir sıra numarası taşır: geç gelen eski yanıt yenisinin
 * üstüne yazılmaz. */

/** Kabuğu karşılaştırmak için: her istekte değişen nonce'lar çıkarılır. */
export function shellKey(html: string): string {
  const head = html.split(/<body[\s>]/i)[0] ?? "";
  const bodyTag = /<body([^>]*)>/i.exec(html)?.[1] ?? "";
  // CSP öznitelikte kaçışlı gelir (`&#x27;nonce-…&#x27;`); ikisi de silinir.
  return (head + "|" + bodyTag)
    .replace(/ nonce="[^"]*"/g, "")
    .replace(/'nonce-[^']*'/g, "")
    .replace(/&#x27;nonce-[^&]*&#x27;/g, "");
}

/** Gövdenin içeriği (son KaTeX başlatıcısı hariç: yerinde güncellemede çerçeve zaten çizer). */
export function bodyInner(html: string): string {
  const m = /<body[^>]*>([\s\S]*)<\/body>/i.exec(html);
  const inner = m ? m[1] : "";
  const lastScript = inner.lastIndexOf("<script");
  return lastScript === -1 ? inner : inner.slice(0, lastScript);
}

/** Kaydırma oranı (0–1): yükseklik değişse de aynı yere yakın dönülür. */
export function scrollRatio(top: number, scrollHeight: number, clientHeight: number): number {
  const max = scrollHeight - clientHeight;
  return max > 0 ? Math.min(1, Math.max(0, top / max)) : 0;
}

/** Sıra denetimi: yalnızca en son gönderilen isteğin yanıtı kabul edilir. */
export function createSequencer() {
  let latest = 0;
  return {
    next: () => ++latest,
    isLatest: (n: number) => n === latest,
  };
}

/** Aynı anda tek istek: önceki dönmeden gelen iş bekler, bekleyenlerden yalnız sonuncusu çalışır.
 * Uzun notta her duraklamada yeni istek gidiyor, sunucu hepsini sonuna kadar işliyordu. Takılan
 * istek `maxWaitMs` sonra beklenmez (sıra denetimi eski yanıtı yine eler). */
export function createBackpressure(maxWaitMs: number) {
  type Task = () => Promise<void>;
  let current = 0;
  let busy = false;
  let pending: Task | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const start = (task: Task) => {
    const id = ++current;
    busy = true;
    const finish = () => {
      if (id !== current) return;
      busy = false;
      flush();
    };
    task().then(finish, finish);
  };
  const flush = () => {
    clearTimeout(timer);
    timer = undefined;
    const task = pending;
    pending = null;
    if (task) start(task);
  };
  return (task: Task) => {
    if (!busy) return start(task);
    pending = task;
    timer ??= setTimeout(flush, maxWaitMs);
  };
}

export interface PreviewBundle {
  katexCss: string;
  katexJs: string;
  mhchemJs: string;
  mermaidJs: string;
}

const ASSET_SRC_RE = /src="((?:https?:\/\/[^"]*)?(\/api\/md\/asset\/[0-9a-f]+))"/gi;
const KATEX_LINK_RE = /<link\s+rel="stylesheet"\s+href="[^"]*\/katex\.min\.css"\s*\/?>/i;
const EXT_PREVIEW_SCRIPT_RE =
  /<script\b[^>]*\bsrc="[^"]*\/(?:katex\.min\.js|contrib\/mhchem\.min\.js|mermaid-offline\.js)"[^>]*><\/script>\s*/gi;
const FONT_FALLBACK_RE = /,url\(fonts\/[^)]+\.(?:woff|ttf)\) format\("[^"]+"\)/gi;

/** HTML içindeki `/api/md/asset/<belirteç>` yollarını tekilleştirerek çıkarır. */
export function extractAssetUrls(html: string): string[] {
  const seen = new Set<string>();
  for (const m of html.matchAll(ASSET_SRC_RE)) {
    if (m[2]) seen.add(m[2]);
  }
  return [...seen];
}

/** `/api/md/asset/<belirteç>` adreslerini ebeveynin çektiği `data:` URL'leriyle değiştirir. */
export function replaceAssetUrls(html: string, map: ReadonlyMap<string, string>): string {
  if (map.size === 0) return html;
  return html.replace(ASSET_SRC_RE, (full, _orig: string, path: string) => {
    const dataUrl = map.get(path);
    return dataUrl ? `src="${dataUrl}"` : full;
  });
}

/** KaTeX CSS içindeki `.woff2` yazı tiplerini `data:` URL'ye çevirir, kullanılmayan `.woff`/`.ttf`
 * yedeklerini kaldırır (sandbox çerçevesi ağ isteği atmaz). */
export function inlineCssFonts(css: string, fontDataUrls: ReadonlyMap<string, string>): string {
  const withoutFallbacks = css.replace(FONT_FALLBACK_RE, "");
  return withoutFallbacks.replace(/url\((fonts\/[^)]+\.woff2)\)/gi, (full, rel: string) => {
    const dataUrl = fontDataUrls.get(rel);
    return dataUrl ? `url(${dataUrl})` : full;
  });
}

/** Önizleme HTML'ini `sandbox="allow-scripts"` (opaque `null` köken) çerçevesi için kendi
 * kendine yeten `srcDoc` belgesine dönüştürür: dış `<link>`/`<script>` kaldırılır, KaTeX CSS
 * gömülür ve KaTeX + mhchem + Mermaid + başlatıcı tek satır içi `<script nonce="...">` olarak
 * birleştirilir (özeti sunucunun `katex_script_hash()` değeriyle birebir aynıdır). */
export function buildSandboxedSrcDoc(html: string, bundle: PreviewBundle): string {
  let out = html.replace(KATEX_LINK_RE, () => `<style>${bundle.katexCss}</style>`);
  out = out.replace(EXT_PREVIEW_SCRIPT_RE, "");

  const closeBody = out.toLowerCase().lastIndexOf("</body>");
  const searchEnd = closeBody === -1 ? out.length : closeBody;
  const openScript = out.lastIndexOf("<script", searchEnd);
  if (openScript === -1) return out;
  const openEnd = out.indexOf(">", openScript);
  const closeScript = out.indexOf("</script>", openEnd);
  if (openEnd === -1 || closeScript === -1) return out;

  const initScript = out.slice(openEnd + 1, closeScript);
  const combined = [bundle.katexJs, bundle.mhchemJs, bundle.mermaidJs, initScript]
    .filter((s) => s.length > 0)
    .map((s) => s.replace(/\r\n/g, "\n"))
    .join("\n;\n");
  return out.slice(0, openEnd + 1) + combined + out.slice(closeScript);
}
