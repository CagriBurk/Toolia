import { act } from "react";
import { createRoot } from "react-dom/client";
import type { PDFDocumentProxy } from "pdfjs-dist/legacy/build/pdf.mjs";
import { describe, expect, it, vi } from "vitest";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock("react-konva", () => ({
  Arrow: () => null,
  Circle: () => null,
  Ellipse: () => null,
  Group: () => null,
  Image: () => null,
  Layer: () => null,
  Line: () => null,
  Rect: () => null,
  Stage: () => null,
  Text: () => null,
  Transformer: () => null,
}));

const { default: PageCanvas } = await import("./PageCanvas");

describe("PageCanvas", () => {
  it("doc.getPage forgetPdf/unmount sonrası reddederse yakalanmamış rejection fırlatmaz", async () => {
    let rejectPage!: (err: Error) => void;
    const doc = {
      getPage: vi.fn(
        () =>
          new Promise((_, reject) => {
            rejectPage = reject;
          }),
      ),
    } as unknown as PDFDocumentProxy;

    const unhandled: unknown[] = [];
    const onUnhandled = (e: PromiseRejectionEvent) => unhandled.push(e.reason);
    window.addEventListener("unhandledrejection", onUnhandled);

    const container = document.createElement("div");
    const root = createRoot(container);
    act(() =>
      root.render(
        <PageCanvas
          doc={doc}
          pageIndex={0}
          scale={1}
          objects={[]}
          selectedId={null}
          tool="select"
          onSelect={vi.fn()}
          onChange={vi.fn()}
          onCreate={vi.fn()}
          onEditText={vi.fn()}
        />,
      ),
    );

    act(() => root.unmount());
    rejectPage(new Error("Document destroyed"));
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    window.removeEventListener("unhandledrejection", onUnhandled);
    expect(unhandled).toHaveLength(0);
  });
});
