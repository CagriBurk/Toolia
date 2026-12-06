import { describe, expect, it } from "vitest";
import {
  buildSandboxedSrcDoc,
  extractAssetUrls,
  inlineCssFonts,
  replaceAssetUrls,
  type PreviewBundle,
} from "./mdpreview";

describe("mdpreview sandbox yardımcıları (G-06)", () => {
  it("HTML içindeki benzersiz /api/md/asset/ yollarını çıkarır ve data URL ile değiştirir", () => {
    const html =
      '<img src="/api/md/asset/aaaa1111" alt="a">' +
      '<img src="http://127.0.0.1:8790/api/md/asset/bbbb2222" alt="b">' +
      '<img src="/api/md/asset/aaaa1111" alt="a2">' +
      '<img src="https://example.invalid/x.png" alt="ext">';
    expect(extractAssetUrls(html)).toEqual(["/api/md/asset/aaaa1111", "/api/md/asset/bbbb2222"]);

    const map = new Map([
      ["/api/md/asset/aaaa1111", "data:image/png;base64,AAA="],
      ["/api/md/asset/bbbb2222", "data:image/jpeg;base64,BBB="],
    ]);
    const out = replaceAssetUrls(html, map);
    expect(out).toContain('src="data:image/png;base64,AAA="');
    expect(out).toContain('src="data:image/jpeg;base64,BBB="');
    expect(out).not.toContain("/api/md/asset/");
    expect(out).toContain('src="https://example.invalid/x.png"');
  });

  it("KaTeX CSS içindeki woff2 fontları gömer ve woff/ttf yedeklerini kaldırır", () => {
    const css =
      '@font-face{src:url(fonts/KaTeX_Main-Regular.woff2) format("woff2"),' +
      'url(fonts/KaTeX_Main-Regular.woff) format("woff"),' +
      'url(fonts/KaTeX_Main-Regular.ttf) format("truetype")}';
    const fonts = new Map([["fonts/KaTeX_Main-Regular.woff2", "data:font/woff2;base64,WOFF2"]]);
    const out = inlineCssFonts(css, fonts);
    expect(out).toContain('url(data:font/woff2;base64,WOFF2) format("woff2")');
    expect(out).not.toContain(".woff)");
    expect(out).not.toContain(".ttf)");
  });

  it("buildSandboxedSrcDoc dış katex/mermaid etiketlerini gömülü tek betikte birleştirir", () => {
    const html =
      '<!doctype html><html><head>' +
      '<link rel="stylesheet" href="http://127.0.0.1:8790/api/md/katex/katex.min.css">' +
      '<script nonce="n1" src="http://127.0.0.1:8790/api/md/katex/katex.min.js"></script>\n' +
      '<script nonce="n1" src="http://127.0.0.1:8790/api/md/katex/contrib/mhchem.min.js"></script>\n' +
      '<script nonce="n1" src="http://127.0.0.1:8790/api/md/mermaid/mermaid-offline.js"></script>\n' +
      '</head><body><main><p>Merhaba</p></main><script nonce="n1">INIT()</script></body></html>';
    const bundle: PreviewBundle = {
      katexCss: ".katex{color:red}",
      katexJs: "KATEX()\r\n",
      mhchemJs: "MHCHEM()",
      mermaidJs: "MERMAID()",
    };
    const out = buildSandboxedSrcDoc(html, bundle);
    expect(out).toContain("<style>.katex{color:red}</style>");
    expect(out).not.toContain("katex.min.css");
    expect(out).not.toContain("katex.min.js");
    expect(out).not.toContain("mhchem.min.js");
    expect(out).not.toContain("mermaid-offline.js");
    expect(out).toContain('<script nonce="n1">KATEX()\n\n;\nMHCHEM()\n;\nMERMAID()\n;\nINIT()</script>');
  });
});
