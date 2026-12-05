import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, formatSize, type FileMeta } from "../api";
import { _setLangForTest } from "../i18n";
import DropZone from "./DropZone";
import FileBadge, { badgeThumbUrl, fileType, fileTypeTone, isBrowserImage } from "./FileBadge";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function makeFile(overrides: Partial<FileMeta> & Pick<FileMeta, "id" | "name" | "kind">): FileMeta {
  return {
    created: 1,
    updated: 1,
    source: "upload",
    versions: [],
    version: 1,
    size: 2048,
    page_count: null,
    pinned: false,
    encrypted: false,
    job_id: null,
    tag: null,
    ...overrides,
  };
}

let root: Root;
let host: HTMLDivElement;

beforeEach(() => {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  _setLangForTest("tr");
});

describe("FileBadge yardımcıları ve api.thumbUrl", () => {
  it("uzantıyı Türkçe İ sorunu olmadan ASCII büyük harfe çevirir", () => {
    expect(fileType("arsiv.zip", "zip")).toBe("ZIP");
    expect(fileType("anim.gif", "image")).toBe("GIF");
    expect(fileType("tarama.tiff", "image")).toBe("TIFF");
    expect(fileType("tarama.tif", "image")).toBe("TIF");
    expect(fileType("belge.pdf", "pdf")).toBe("PDF");
    expect(fileType("uzantisiz", "image")).toBe("IMAG");
  });

  it("tarayıcı resimlerini HEIC/HEIF ve TIF/TIFF dışında doğru ayırır", () => {
    for (const name of ["a.png", "a.JPG", "a.jpeg", "a.webp", "a.gif", "a.bmp", "a.svg"]) {
      expect(isBrowserImage(name), name).toBe(true);
    }
    for (const name of ["a.heic", "a.HEIF", "a.tif", "a.tiff", "a.pdf", "a.docx"]) {
      expect(isBrowserImage(name), name).toBe(false);
    }
  });

  it("thumbUrl ve badgeThumbUrl doğru adres üretir", () => {
    expect(api.thumbUrl("f1")).toBe("/api/files/f1/thumb/0?w=120");
    expect(api.thumbUrl("f1", 2, 240)).toBe("/api/files/f1/thumb/2?w=240");

    expect(api.thumbUrl("f1", 0, 120, true)).toBe("/api/files/f1/thumb/0?w=120&peek=1");

    // Resimde de aslı değil sunucunun küçülttüğü kopya; rozet dosyayı kullanımda saymaz (peek).
    expect(badgeThumbUrl(makeFile({ id: "i1", name: "foto.jpg", kind: "image" }))).toBe(
      "/api/files/i1/thumb/0?w=120&peek=1",
    );
    expect(badgeThumbUrl(makeFile({ id: "s1", name: "cizim.svg", kind: "image" }))).toBeNull();
    expect(badgeThumbUrl(makeFile({ id: "i2", name: "telefon.heic", kind: "image" }))).toBeNull();
    expect(badgeThumbUrl(makeFile({ id: "i3", name: "tarama.tiff", kind: "image" }))).toBeNull();
    expect(badgeThumbUrl(makeFile({ id: "p1", name: "rapor.pdf", kind: "pdf", encrypted: false }))).toBe(
      "/api/files/p1/thumb/0?w=120&peek=1",
    );
    expect(badgeThumbUrl(makeFile({ id: "p2", name: "gizli.pdf", kind: "pdf", encrypted: true }))).toBeNull();
    expect(badgeThumbUrl(makeFile({ id: "d1", name: "not.docx", kind: "office" }))).toBeNull();
  });

  it("fileTypeTone tür renklerini korur ve formatSize TR ondalık virgülü kullanır", () => {
    expect(fileTypeTone("rapor.pdf", "pdf")).toBe("ft-pdf");
    expect(fileTypeTone("foto.webp", "image")).toBe("ft-img");
    expect(formatSize(512)).toBe("512 B");
    expect(formatSize(2048)).toBe("2 KB");
    expect(formatSize(1.5 * 1024 * 1024)).toBe("1,5 MB");
    _setLangForTest("en");
    expect(formatSize(1.5 * 1024 * 1024)).toBe("1.5 MB");
  });
});

describe("FileBadge bileşeni", () => {
  it("desteklenen resimde lazy img gösterir, hata olunca kıvrık rozete sessizce düşer", () => {
    const file = makeFile({ id: "img1", name: "manzara.png", kind: "image" });
    act(() => root.render(<FileBadge file={file} />));

    const img = host.querySelector("img");
    expect(img).not.toBeNull();
    expect(img!.getAttribute("src")).toBe("/api/files/img1/thumb/0?w=120&peek=1");
    expect(img!.getAttribute("loading")).toBe("lazy");
    expect(img!.getAttribute("alt")).toBe("");

    act(() => {
      img!.dispatchEvent(new Event("error"));
    });

    expect(host.querySelector("img")).toBeNull();
    const badge = host.querySelector(".ftype");
    expect(badge?.className).toContain("ft-img");
    expect(badge?.className).not.toContain("ftype-thumb");
    expect(badge?.textContent).toBe("PNG");
  });

  it("şifresiz PDF'te sunucu küçük resmini gösterir, hata olunca PDF rozetine düşer", () => {
    const file = makeFile({ id: "pdf1", name: "tez.pdf", kind: "pdf", encrypted: false });
    act(() => root.render(<FileBadge file={file} />));

    const img = host.querySelector("img");
    expect(img?.getAttribute("src")).toBe("/api/files/pdf1/thumb/0?w=120&peek=1");
    expect(img?.getAttribute("loading")).toBe("lazy");

    act(() => {
      img!.dispatchEvent(new Event("error"));
    });

    expect(host.querySelector("img")).toBeNull();
    expect(host.querySelector(".ftype")?.textContent).toBe("PDF");
    expect(host.querySelector(".ftype")?.className).toContain("ft-pdf");
  });

  it("şifreli PDF, HEIC, TIFF ve ZIP dosyalarında doğrudan rozet gösterir", () => {
    const cases: [FileMeta, string][] = [
      [makeFile({ id: "p2", name: "kilitli.pdf", kind: "pdf", encrypted: true }), "PDF"],
      [makeFile({ id: "h1", name: "iphone.heic", kind: "image" }), "HEIC"],
      [makeFile({ id: "t1", name: "tarama.tiff", kind: "image" }), "TIFF"],
      [makeFile({ id: "z1", name: "paket.zip", kind: "zip" }), "ZIP"],
    ];

    for (const [file, expected] of cases) {
      act(() => root.render(<FileBadge file={file} />));
      expect(host.querySelector("img"), file.name).toBeNull();
      expect(host.querySelector(".ftype")?.textContent, file.name).toBe(expected);
    }
  });
});

describe("DropZone klavye kilidi", () => {
  it("disabled iken Enter veya Boşluk dosya seçiciyi açmaz", () => {
    act(() => root.render(<DropZone onFiles={vi.fn()} disabled />));
    const zone = host.querySelector<HTMLDivElement>(".dropzone")!;
    const input = host.querySelector<HTMLInputElement>("input[type=file]")!;
    const clickSpy = vi.spyOn(input, "click");

    act(() => {
      zone.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
      zone.dispatchEvent(new KeyboardEvent("keydown", { key: " ", bubbles: true }));
    });
    expect(clickSpy).not.toHaveBeenCalled();

    act(() => root.render(<DropZone onFiles={vi.fn()} disabled={false} />));
    act(() => {
      zone.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    });
    expect(clickSpy).toHaveBeenCalledTimes(1);
  });
});
