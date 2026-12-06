import { afterEach, describe, expect, it, vi } from "vitest";
import { draftKey, drafts, formatDraftTime } from "./drafts";

describe("drafts", () => {
  afterEach(() => {
    window.sessionStorage.clear();
    window.localStorage.clear();
    vi.restoreAllMocks();
  });

  it("oturum deposuna (sessionStorage) kaydeder, okur, siler; localStorage'a yazmaz", () => {
    const d = { text: "# Çalışma\n\nığdır ŞÖÇ", at: 1700000000000, name: "not.md" };
    expect(drafts.set("abc", d)).toBe(true);
    expect(window.sessionStorage.getItem("pa-md-taslak:abc")).not.toBeNull();
    expect(window.localStorage.getItem("pa-md-taslak:abc")).toBeNull();
    expect(drafts.get("abc")).toEqual(d);
    drafts.remove("abc");
    expect(drafts.get("abc")).toBeNull();
  });

  it("eski localStorage taslağını sessionStorage'a taşır ve localStorage'dan temizler (D-01)", () => {
    const old = { text: "eski taslak", at: 1700000000000, name: "eski.md" };
    window.localStorage.setItem("pa-md-taslak:mig", JSON.stringify(old));
    expect(drafts.get("mig")).toEqual(old);
    expect(window.localStorage.getItem("pa-md-taslak:mig")).toBeNull();
    expect(window.sessionStorage.getItem("pa-md-taslak:mig")).not.toBeNull();
  });

  it("remove hem sessionStorage hem eski localStorage kaydını temizler", () => {
    window.localStorage.setItem("pa-md-taslak:rem", JSON.stringify({ text: "x", at: 0, name: "a.md" }));
    window.sessionStorage.setItem("pa-md-taslak:rem", JSON.stringify({ text: "y", at: 0, name: "a.md" }));
    drafts.remove("rem");
    expect(window.localStorage.getItem("pa-md-taslak:rem")).toBeNull();
    expect(window.sessionStorage.getItem("pa-md-taslak:rem")).toBeNull();
  });

  it("dosyasız not 'yeni' anahtarını kullanır", () => {
    expect(draftKey(null)).toBe("yeni");
    expect(draftKey(undefined)).toBe("yeni");
    expect(draftKey("f1")).toBe("f1");
  });

  it("bozuk kayıt yok sayılır", () => {
    window.sessionStorage.setItem("pa-md-taslak:x", "{bozuk");
    expect(drafts.get("x")).toBeNull();
    window.sessionStorage.setItem("pa-md-taslak:y", JSON.stringify({ text: 5 }));
    expect(drafts.get("y")).toBeNull();
  });

  it("depo kapalı ya da doluysa uygulama çökmez", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("dolu", "QuotaExceededError");
    });
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("kapalı", "SecurityError");
    });
    vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => {
      throw new DOMException("kapalı", "SecurityError");
    });
    expect(drafts.set("a", { text: "x", at: 0, name: "a.md" })).toBe(false);
    expect(drafts.get("a")).toBeNull();
    expect(() => drafts.remove("a")).not.toThrow();
  });

  it("tarih Türkçe biçimlenir", () => {
    expect(formatDraftTime(new Date(2026, 10, 7, 14, 5).getTime())).toMatch(/Kas/);
  });
});
