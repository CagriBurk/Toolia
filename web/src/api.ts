import { locale, t } from "./i18n";

export type EngineKey = "libreoffice" | "browser" | "tesseract" | "ghostscript" | "latex";

export interface EngineStatus {
  key: EngineKey;
  name: string;
  available: boolean;
  ok: boolean;
  needed_for: string;
  path: string | null;
  version: string | null;
  problems: string[];
  install_hint: string | null;
  /** Yalnız tek bir araç için (LaTeX): ilk açılışta "eksik" diye gösterilmez. */
  optional?: boolean;
}

export interface EnginesResponse {
  engines: EngineStatus[];
  libraries: Record<string, string | null>;
  data_dir: string;
  config_file: string | null;
  vault_path: string | null;
  retention_hours: number;
  log_file: string;
  version: string;
  installed: boolean;
  install_dir: string | null;
  windows: boolean;
}

export interface SettingsValues {
  retention_hours: number;
  vault_path: string;
  default_theme: string;
  default_paper: string;
  port: number;
  lan: boolean;
  welcome_done: boolean;
}

export interface SettingsResponse {
  values: SettingsValues;
  running: { port: number; lan: boolean };
  restart_pending: boolean;
  restart_available: boolean;
  config_file: string;
  local: boolean;
  /** Bu bilgisayardan ve Windows'ta: klasör seçme penceresi, Gezgin'de gösterme. */
  desktop: boolean;
  themes: string[];
  papers: string[];
}

export interface UpdateInfo {
  current: string;
  latest: string | null;
  newer: boolean;
  url: string;
  message: string;
}

export interface LanInfo {
  enabled: boolean;
  urls?: string[];
  ips?: string[];
  selected_ip?: string | null;
  port?: number;
  qr_svg?: string | null;
  devices?: { ip: string; paired_at: number }[];
}

export type FileKind = "pdf" | "image" | "markdown" | "text" | "office" | "html" | "tex" | "zip" | "other";

export interface FileVersion {
  n: number;
  note: string;
  created: number;
  size: number;
  page_count: number | null;
}

export interface FileMeta {
  id: string;
  name: string;
  kind: FileKind;
  created: number;
  updated: number;
  source: "upload" | "job";
  versions: FileVersion[];
  version: number;
  size: number;
  page_count: number | null;
  pinned: boolean;
  encrypted: boolean;
  job_id: string | null;
  tag: string | null;
}

export type JobStatus = "bekliyor" | "calisiyor" | "bitti" | "hata" | "iptal";

export interface Job {
  id: string;
  type: string;
  status: JobStatus;
  created: number;
  started: number | null;
  finished: number | null;
  progress: number;
  message: string;
  outputs: string[];
  warnings: string[];
  error: string | null;
  error_code?: string | null;
  request: Record<string, unknown>;
  files: FileMeta[];
}

export interface MdPreview {
  html: string;
  warnings: string[];
  title: string | null;
  options: { theme: string; paper: string; toc: boolean; cover: boolean; landscape: boolean };
}

/** Markdown "Şablon ekle" menüsündeki kullanıcı şablonu: veri klasöründe `sablonlar/<ad>.md`. */
export interface UserSnippet {
  name: string;
  body: string;
  updated: number;
}

export interface SnippetList {
  /** Şablonların durduğu klasör (elle .md dosyası da atılabilir). */
  folder: string;
  items: UserSnippet[];
}

export interface PdfInfo {
  file_size: number;
  encrypted: boolean;
  needs_password: boolean;
  page_count: number;
  has_text: boolean | null;
  bookmark_count: number;
  metadata: Record<string, string>;
  pdf_version: string | null;
}

export interface FontInfo {
  key: string;
  name: string;
  bold: boolean;
}

export type PipelineStep =
  | { type: "ocr"; lang: "tur+eng" | "tur" | "eng" }
  | { type: "compress"; level: "kayipsiz" | "dengeli" | "guclu" }
  | { type: "clean_metadata" }
  | { type: "repair" }
  | { type: "watermark"; text: string; opacity: number; angle: number }
  | {
      type: "page_numbers";
      position: "top-left" | "top-center" | "top-right" | "bottom-left" | "bottom-center" | "bottom-right";
      start: number;
      skip_first: boolean;
    }
  | { type: "nup"; per_sheet: 1 | 2 | 4 | 6 | 9 | 16; notes_side: boolean; paper: string }
  | { type: "booklet"; paper: string; binding: "sol" | "sag" };

export interface Recipe {
  id: string;
  name: string;
  description: string;
  steps: PipelineStep[];
  builtin: boolean;
}

export interface RecipeListResponse {
  recipes: Recipe[];
  local: boolean;
}

export interface RecipeCreateInput {
  name: string;
  description?: string;
  steps: PipelineStep[];
}

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code?: string,
  ) {
    super(message);
  }
}

export async function request<T>(url: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(url, {
    credentials: "same-origin",
    ...init,
    headers: { Accept: "application/json", ...(init.headers ?? {}) },
  });
  if (!res.ok) {
    let detail = t("Sunucu {status} döndürdü", { status: res.status });
    let code: string | undefined;
    try {
      const body = await res.json();
      if (body?.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      if (typeof body?.error_code === "string") code = body.error_code;
    } catch {
      /* gövde JSON değil */
    }
    throw new ApiError(detail, res.status, code);
  }
  return (await res.json()) as T;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** Starlette'in `max_files=1000` sınırına takılmamak için büyük yüklemeler partilere bölünür (M-02). */
export const UPLOAD_BATCH_SIZE = 200;

/** Tek bir yükleme partisini XHR ile gönderir. */
function uploadBatch(files: File[], onProgress?: (fraction: number) => void): Promise<FileMeta[]> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f, f.name));
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/files");
    xhr.responseType = "json";
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && e.total > 0) {
        onProgress?.(Math.max(0, Math.min(1, e.loaded / e.total)));
      }
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(xhr.response as FileMeta[]);
      } else {
        const code = typeof xhr.response?.error_code === "string" ? xhr.response.error_code : undefined;
        reject(
          new ApiError(
            xhr.response?.detail ?? t("Yükleme başarısız ({status})", { status: xhr.status }),
            xhr.status,
            code,
          ),
        );
      }
    };
    xhr.onerror = () => reject(new ApiError(t("Sunucuya ulaşılamadı"), 0));
    xhr.send(form);
  });
}

/** Yükleme ilerlemesini bildirebilmek için fetch yerine XMLHttpRequest; 200'den fazla dosyada
 * Starlette sınırına çarpmamak için partiler hâlinde sırayla gönderir. */
export async function uploadFiles(files: File[], onProgress?: (fraction: number) => void): Promise<FileMeta[]> {
  if (files.length === 0) return [];
  const totalBytes = files.reduce((sum, f) => sum + f.size, 0);
  const results: FileMeta[] = [];
  let uploadedBytes = 0;
  let completedFiles = 0;

  for (let i = 0; i < files.length; i += UPLOAD_BATCH_SIZE) {
    const batch = files.slice(i, i + UPLOAD_BATCH_SIZE);
    const batchBytes = batch.reduce((sum, f) => sum + f.size, 0);
    const batchResult = await uploadBatch(batch, (batchFrac) => {
      const frac =
        totalBytes > 0
          ? (uploadedBytes + batchBytes * batchFrac) / totalBytes
          : (completedFiles + batch.length * batchFrac) / files.length;
      onProgress?.(Math.max(0, Math.min(1, frac)));
    });
    results.push(...batchResult);
    uploadedBytes += batchBytes;
    completedFiles += batch.length;
    if (files.length > UPLOAD_BATCH_SIZE) {
      const doneFrac = totalBytes > 0 ? uploadedBytes / totalBytes : completedFiles / files.length;
      onProgress?.(Math.max(0, Math.min(1, doneFrac)));
    }
  }
  return results;
}

export const api = {
  session: () => request<{ ok: boolean; version: string }>("/api/session"),
  engines: (refresh = false) => request<EnginesResponse>(`/api/engines${refresh ? "?refresh=true" : ""}`),

  upload: uploadFiles,
  files: () => request<FileMeta[]>("/api/files"),
  file: (id: string) => request<FileMeta>(`/api/files/${id}`),
  /** Not / metin dosyası; kod çözümü sunucuda (UTF-8 değilse Windows-1254 ve `note`). */
  text: (id: string) => request<{ text: string; note: string | null }>(`/api/files/${id}/text`),
  undo: (id: string) => request<FileMeta>(`/api/files/${id}/undo`, { method: "POST" }),
  pin: (id: string, pinned: boolean) => request<FileMeta>(`/api/files/${id}/pin`, json({ pinned })),
  rename: (id: string, name: string) => request<FileMeta>(`/api/files/${id}/rename`, json({ name })),
  remove: (id: string) => request<{ ok: boolean }>(`/api/files/${id}`, { method: "DELETE" }),
  checkPassword: (id: string, password: string) =>
    request<{ ok: boolean; page_count: number }>(`/api/files/${id}/password`, json({ password })),

  rawUrl: (id: string, version?: number) => `/api/files/${id}/raw${version ? `?v=${version}` : ""}`,
  /** Küçük resim (PDF sayfası ya da küçültülmüş resim). `peek`: dosya listesi rozetleri içindir,
   * sunucu dosyayı kullanımda saymaz (otomatik temizlik yalnız listelendi diye ertelenmesin). */
  thumbUrl: (id: string, page = 0, w = 120, peek = false) =>
    `/api/files/${id}/thumb/${page}?w=${w}${peek ? "&peek=1" : ""}`,
  downloadUrl: (id: string, version?: number) => `/api/files/${id}/download${version ? `?v=${version}` : ""}`,
  zipUrl: (ids: string[], name = "dosyalar") =>
    `/api/zip?ids=${ids.join(",")}&name=${encodeURIComponent(name)}`,

  submitJob: (payload: Record<string, unknown>) => request<Job>("/api/jobs", json(payload)),
  job: (id: string) => request<Job>(`/api/jobs/${id}`),
  jobs: (limit = 50) => request<Job[]>(`/api/jobs?limit=${limit}`),
  cancelJob: (id: string) => request<Job>(`/api/jobs/${id}/cancel`, { method: "POST" }),

  mdPreview: (text: string, attachments: string[], options: Record<string, unknown>) =>
    request<MdPreview>("/api/md/preview", json({ text, attachments, options })),
  snippets: () => request<SnippetList>("/api/md/snippets"),
  addSnippet: (name: string, body: string) => request<UserSnippet>("/api/md/snippets", json({ name, body })),
  /** Yeniden adlandırır (`new_name`) ve/veya içeriğin üzerine yazar (`body`). */
  updateSnippet: (name: string, change: { new_name?: string; body?: string }) =>
    request<UserSnippet>(`/api/md/snippets/${encodeURIComponent(name)}`, { ...json(change), method: "PUT" }),
  removeSnippet: (name: string) =>
    request<{ ok: boolean }>(`/api/md/snippets/${encodeURIComponent(name)}`, { method: "DELETE" }),

  settings: () => request<SettingsResponse>("/api/settings"),
  saveSettings: (changes: Partial<SettingsValues>) =>
    request<SettingsResponse>("/api/settings", { ...json(changes), method: "PUT" }),
  restart: () => request<{ url: string }>("/api/restart", { method: "POST" }),
  pickFolder: (initial?: string) => request<{ path: string | null }>("/api/pick-folder", json({ initial })),
  reveal: (id: string) => request<{ path: string }>(`/api/files/${id}/reveal`, { method: "POST" }),
  clientError: (body: { message: string; stack?: string; where?: string }) =>
    request<{ id: string }>("/api/client-error", json(body)),
  health: () =>
    request<{ app: string; version: string; instance: string }>("/api/health", { cache: "no-store" }),

  lan: (ip?: string) => request<LanInfo>(ip ? `/api/lan?ip=${encodeURIComponent(ip)}` : "/api/lan"),
  checkUpdate: () => request<UpdateInfo>("/api/update"),
  revokeDevices: () => request<{ revoked: number }>("/api/lan/devices", { method: "DELETE" }),
  info: (id: string) => request<PdfInfo>(`/api/files/${id}/info`),
  fonts: () => request<FontInfo[]>("/api/fonts"),
  signatures: () => request<FileMeta[]>("/api/signatures"),
  addSignature: (file: Blob, name: string) => {
    const form = new FormData();
    form.append("file", file, name);
    return request<FileMeta>("/api/signatures", { method: "POST", body: form });
  },

  recipes: () => request<RecipeListResponse>("/api/recipes"),
  saveRecipe: (body: RecipeCreateInput) => request<Recipe>("/api/recipes", json(body)),
  deleteRecipe: (id: string) =>
    request<{ ok: boolean }>(`/api/recipes/${encodeURIComponent(id)}`, { method: "DELETE" }),
};

/** İşi canlı izler (SSE). Bağlantı koparsa yoklamaya düşer; yoklama da art arda başarısız olursa
 * (ör. sunucu kapandı) bırakır ve `onLost` çağrılır. Dönen fonksiyon izlemeyi durdurur. */
export function watchJob(id: string, onUpdate: (job: Job) => void, onLost?: () => void): () => void {
  let stopped = false;
  let timer: number | undefined;
  let consecutiveErrors = 0;
  let delay = 700;
  const source = new EventSource(`/api/jobs/${id}/events`);
  const done = (j: Job) => ["bitti", "hata", "iptal"].includes(j.status);

  const poll = async () => {
    if (stopped) return;
    try {
      const j = await api.job(id);
      consecutiveErrors = 0;
      delay = 700;
      onUpdate(j);
      if (done(j)) return;
    } catch {
      consecutiveErrors++;
      if (consecutiveErrors >= 20) {
        stopped = true;
        onLost?.();
        return;
      }
      delay = Math.min(5000, delay * 2);
    }
    if (!stopped) {
      timer = window.setTimeout(poll, delay);
    }
  };

  source.onmessage = (e) => {
    try {
      const j = JSON.parse(e.data) as Job;
      onUpdate(j);
      if (done(j)) source.close();
    } catch {
      /* bozuk mesaj: yoksay */
    }
  };
  source.onerror = () => {
    source.close();
    void poll();
  };
  return () => {
    stopped = true;
    source.close();
    window.clearTimeout(timer);
  };
}

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toLocaleString(locale(), { minimumFractionDigits: 1, maximumFractionDigits: 1 })} MB`;
}

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}
