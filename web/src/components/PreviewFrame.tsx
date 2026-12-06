import { useEffect, useRef, useState } from "react";
import { t } from "../i18n";
import {
  bodyInner,
  buildSandboxedSrcDoc,
  extractAssetUrls,
  inlineCssFonts,
  replaceAssetUrls,
  shellKey,
  type PreviewBundle,
} from "../mdpreview";

const MAX_ASSET_CACHE = 200;
const assetCache = new Map<string, string>();
let bundlePromise: Promise<PreviewBundle> | null = null;

function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : "");
    reader.onerror = () => reject(reader.error ?? new Error("Okunamadı"));
    reader.readAsDataURL(blob);
  });
}

async function fetchText(url: string): Promise<string> {
  const res = await fetch(url, { credentials: "same-origin" });
  if (!res.ok) throw new Error(`${url}: ${res.status}`);
  return (await res.text()).replace(/\r\n/g, "\n");
}

async function fetchDataUrl(url: string): Promise<string | null> {
  try {
    const res = await fetch(url, { credentials: "same-origin" });
    if (!res.ok) return null;
    const dataUrl = await blobToDataUrl(await res.blob());
    return dataUrl || null;
  } catch {
    return null;
  }
}

async function loadBundle(): Promise<PreviewBundle> {
  if (!bundlePromise) {
    bundlePromise = (async () => {
      const [rawCss, katexJs, mhchemJs, mermaidJs] = await Promise.all([
        fetchText("/api/md/katex/katex.min.css"),
        fetchText("/api/md/katex/katex.min.js"),
        fetchText("/api/md/katex/contrib/mhchem.min.js"),
        fetchText("/api/md/mermaid/mermaid-offline.js").catch(() => ""),
      ]);
      const fontRefs = [...new Set([...rawCss.matchAll(/url\((fonts\/[^)]+\.woff2)\)/gi)].map((m) => m[1]))];
      const fontMap = new Map<string, string>();
      await Promise.all(
        fontRefs.map(async (rel) => {
          const dataUrl = await fetchDataUrl(`/api/md/katex/${rel}`);
          if (dataUrl) fontMap.set(rel, dataUrl);
        }),
      );
      return { katexCss: inlineCssFonts(rawCss, fontMap), katexJs, mhchemJs, mermaidJs };
    })().catch((err) => {
      bundlePromise = null;
      throw err;
    });
  }
  return bundlePromise;
}

async function resolveAssets(html: string): Promise<string> {
  const urls = extractAssetUrls(html);
  if (urls.length === 0) return html;
  const missing = urls.filter((u) => !assetCache.has(u));
  if (missing.length > 0) {
    await Promise.all(
      missing.map(async (url) => {
        const dataUrl = await fetchDataUrl(url);
        if (!dataUrl) return;
        if (assetCache.size >= MAX_ASSET_CACHE) {
          const oldest = assetCache.keys().next().value;
          if (oldest !== undefined) assetCache.delete(oldest);
        }
        assetCache.set(url, dataUrl);
      }),
    );
  }
  return replaceAssetUrls(html, assetCache);
}

/** Markdown önizleme çerçevesi.
 *
 * Güvenlik (G-06, K8): çerçeve yalnızca `sandbox="allow-scripts"` taşır (`allow-same-origin`
 * YOKTUR; opak `null` köken). Uygulama kökenine, çerezlere ve depoya erişemez; sunucuya alt
 * kaynak isteği atmaz. Ebeveyn pencere KaTeX/Mermaid dosyalarını bir kez, `/api/md/asset/...`
 * resimlerini kendi oturumuyla (cihaz yalıtımı korunarak) çekip gömer; canlı gövde güncellemesi
 * ve kaydırma konumu yalnızca `postMessage` (`e.source === frame.contentWindow`) ile yürür. */
export default function PreviewFrame({ html }: { html: string }) {
  const ref = useRef<HTMLIFrameElement>(null);
  const shell = useRef<string | null>(null);
  const loading = useRef(false);
  const ready = useRef(false);
  const lastRatio = useRef(0);
  const restoreRatio = useRef<number | null>(null);
  const pendingBody = useRef<string | null>(null);
  const [srcDoc, setSrcDoc] = useState("");

  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      const win = ref.current?.contentWindow;
      if (!win || e.source !== win) return;
      const msg = e.data;
      if (!msg || typeof msg !== "object") return;
      if (msg.type === "toolia:scroll") {
        const ratio = Number(msg.ratio);
        if (Number.isFinite(ratio)) lastRatio.current = Math.min(1, Math.max(0, ratio));
      } else if (msg.type === "toolia:ready") {
        ready.current = true;
        if (pendingBody.current !== null) {
          win.postMessage({ type: "toolia:update", html: pendingBody.current }, "*");
          pendingBody.current = null;
        }
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []);

  useEffect(() => {
    if (!html) return;
    let cancelled = false;
    (async () => {
      const withAssets = await resolveAssets(html);
      if (cancelled) return;
      const key = shellKey(html);
      const win = ref.current?.contentWindow;
      if (shell.current === key) {
        const inner = bodyInner(withAssets);
        if (!loading.current && ready.current && win) {
          win.postMessage({ type: "toolia:update", html: inner }, "*");
        } else {
          pendingBody.current = inner;
        }
        return;
      }
      if (!loading.current) restoreRatio.current = lastRatio.current;
      const bundle = await loadBundle();
      if (cancelled) return;
      shell.current = key;
      loading.current = true;
      ready.current = false;
      pendingBody.current = null;
      setSrcDoc(buildSandboxedSrcDoc(withAssets, bundle));
    })().catch(() => {
      /* ağ/önbellek hatası: bir sonraki güncellemede yeniden denenir */
    });
    return () => {
      cancelled = true;
    };
  }, [html]);

  const onLoad = () => {
    loading.current = false;
    const ratio = restoreRatio.current;
    restoreRatio.current = null;
    if (ratio && ratio > 0) {
      ref.current?.contentWindow?.postMessage({ type: "toolia:restore-scroll", ratio }, "*");
    }
  };

  return <iframe ref={ref} title={t("Önizleme")} sandbox="allow-scripts" srcDoc={srcDoc} onLoad={onLoad} />;
}
