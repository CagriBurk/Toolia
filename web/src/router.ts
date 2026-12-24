import { useEffect, useSyncExternalStore } from "react";
import { flushSync } from "react-dom";
import { t } from "./i18n";

/** Basit karma (#) yönlendirici: "#/duzenle/abc?x=1" → { path: ["duzenle", "abc"], query }
 *
 * Kaydedilmemiş iş koruması: bir ekran `useLeaveGuard(dirty)` ile kayıt olur. Uygulama içi
 * gezinmede (bağlantı, `navigate`, geri/ileri düğmeleri) "çıkılsın mı?" sorulur; vazgeçilirse
 * adres eski hâline döner ve ekran yerinde kalır. Sekme kapanırken tarayıcının kendi uyarısı
 * (`beforeunload`) çıkar. Hash değişimi `beforeunload`'u tetiklemediği için ikisi de gerekir. */
export interface Route {
  path: string[];
  query: URLSearchParams;
}

export const LEAVE_MESSAGE = t("Kaydedilmemiş değişiklikler var. Çıkarsan kaybolacak. Çıkılsın mı?");

/** Elle yazılmış ya da yarım kopyalanmış adres (`%E0%A4%A`) uygulamayı düşürmesin. */
function decode(part: string): string {
  try {
    return decodeURIComponent(part);
  } catch {
    return part;
  }
}

function parse(hash: string): Route {
  const raw = hash.replace(/^#\/?/, "");
  const [p, q = ""] = raw.split("?");
  return { path: p.split("/").filter(Boolean).map(decode), query: new URLSearchParams(q) };
}

const guards = new Set<() => boolean>();
const listeners = new Set<() => void>();
let currentHash = window.location.hash;
let current: Route = parse(currentHash);

function isDirty(): boolean {
  for (const g of guards) if (g()) return true;
  return false;
}

/** Kullanıcıya sorar; onay verilirse ya da kaydedilmemiş iş yoksa true. */
export function confirmLeave(): boolean {
  return !isDirty() || window.confirm(LEAVE_MESSAGE);
}

function commit(hash: string): void {
  const prevSection = current.path[0] ?? "araclar";
  const next = parse(hash);
  const nextSection = next.path[0] ?? "araclar";
  const apply = () => {
    currentHash = hash;
    current = next;
    listeners.forEach((l) => l());
  };
  const doc = document as Document & {
    startViewTransition?: (cb: () => void) => {
      ready?: Promise<void>;
      finished?: Promise<void>;
      updateCallbackDone?: Promise<void>;
    };
  };
  const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  if (prevSection !== nextSection && typeof doc.startViewTransition === "function" && !reduced) {
    const vt = doc.startViewTransition(() => flushSync(apply));
    // Hızlı art arda gezinmede önceki geçiş atlanır; beklenen AbortError'u sustur.
    vt?.ready?.catch(() => {});
    vt?.finished?.catch(() => {});
    vt?.updateCallbackDone?.catch(() => {});
    return;
  }
  apply();
}

window.addEventListener("hashchange", () => {
  const next = window.location.hash;
  if (next === currentHash) return;
  if (!confirmLeave()) {
    // Adres çubuğu eski ekranı göstersin; pushState hashchange tetiklemez.
    history.pushState(null, "", currentHash || "#/");
    return;
  }
  commit(next);
});

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useRoute(): Route {
  return useSyncExternalStore(subscribe, () => current);
}

/** Ekran kaydedilmemiş iş taşırken uygulama içi gezinmeyi ve sekme kapatmayı sorar. */
export function useLeaveGuard(dirty: boolean): void {
  useEffect(() => {
    if (!dirty) return;
    const guard = () => true;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    guards.add(guard);
    window.addEventListener("beforeunload", warn);
    return () => {
      guards.delete(guard);
      window.removeEventListener("beforeunload", warn);
    };
  }, [dirty]);
}

/** Uygulama içi gezinme. `force`: kaydetme bittikten sonraki gibi, bilinçli geçişlerde sormaz. */
export function navigate(path: string, query?: Record<string, string | string[]>, opts: { force?: boolean } = {}): void {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query ?? {})) {
    params.set(k, Array.isArray(v) ? v.join(",") : v);
  }
  const qs = params.toString();
  const hash = `#/${path}${qs ? `?${qs}` : ""}`;
  if (hash === currentHash) return;
  if (!opts.force && !confirmLeave()) return;
  // Onay alındı: hashchange dinleyicisi yeniden sormasın.
  commit(hash);
  window.location.hash = hash;
}

/** Açık ekranın seçimini adrese yazar; ekran yeniden çizilmez ve geçmişe kayıt eklenmez.
 * Böylece yenileme ve geri düğmesi seçimi geri getirir. Adreste yalnız dosya kimliği durur. */
export function replaceQuery(key: string, values: string[]): void {
  if (window.location.hash !== currentHash) return; // gezinme sürüyor: yeni adresin üstüne yazma
  const [path, qs = ""] = currentHash.split("?");
  const params = new URLSearchParams(qs);
  if (values.length) params.set(key, values.join(","));
  else params.delete(key);
  const next = params.size ? `${path}?${params}` : path;
  if (next === currentHash) return;
  history.replaceState(history.state, "", next);
  currentHash = next;
}

export function idsFrom(route: Route, key = "dosya"): string[] {
  return (route.query.get(key) ?? "").split(",").filter(Boolean);
}
