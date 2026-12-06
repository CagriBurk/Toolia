import { locale } from "./i18n";
/** Markdown taslakları: sayfa yenilenirse ya da başka ekrana geçilip dönülürse yazılan not
 * kaybolmasın.
 *
 * Güvenlik (D-01): tarayıcının oturum deposunda (`sessionStorage`) tutulur; ortak tarayıcı
 * profilinde sekme/tarayıcı kapanınca kendiliğinden silinir, sunucuya gönderilmez. Eski
 * sürümlerden `localStorage`'da kalmış bir taslak varsa okunurken `sessionStorage`'a taşınıp
 * `localStorage`'dan silinir. Depo kapalı/dolu olabilir: her çağrı try/catch ile korunur. */
export interface Draft {
  text: string;
  at: number; // ms
  name: string;
}

const PREFIX = "pa-md-taslak:";

function parseDraft(raw: string | null): Draft | null {
  if (!raw) return null;
  try {
    const d = JSON.parse(raw) as Draft;
    return typeof d?.text === "string" ? d : null;
  } catch {
    return null;
  }
}

function clearLegacy(fullKey: string): void {
  try {
    window.localStorage.removeItem(fullKey);
  } catch {
    /* depo kapalı */
  }
}

export const drafts = {
  get(key: string): Draft | null {
    const fullKey = PREFIX + key;
    try {
      const current = parseDraft(window.sessionStorage.getItem(fullKey));
      if (current) {
        clearLegacy(fullKey);
        return current;
      }
    } catch {
      /* depo kapalı */
    }
    try {
      const legacyRaw = window.localStorage.getItem(fullKey);
      if (legacyRaw !== null) {
        clearLegacy(fullKey);
        const migrated = parseDraft(legacyRaw);
        if (migrated) {
          try {
            window.sessionStorage.setItem(fullKey, JSON.stringify(migrated));
          } catch {
            /* sessionStorage kapalı/dolu */
          }
          return migrated;
        }
      }
    } catch {
      /* depo kapalı */
    }
    return null;
  },
  set(key: string, draft: Draft): boolean {
    const fullKey = PREFIX + key;
    clearLegacy(fullKey);
    try {
      window.sessionStorage.setItem(fullKey, JSON.stringify(draft));
      return true;
    } catch {
      return false;
    }
  },
  remove(key: string): void {
    const fullKey = PREFIX + key;
    try {
      window.sessionStorage.removeItem(fullKey);
    } catch {
      /* depo kapalı */
    }
    clearLegacy(fullKey);
  },
};

export const draftKey = (fileId: string | null | undefined) => fileId ?? "yeni";

export function formatDraftTime(at: number): string {
  return new Date(at).toLocaleString(locale(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
