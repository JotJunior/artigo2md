// Tarefa 5.4.5 (desktop-chat): visualizador de PDF. Limites de página e zoom, estados de erro em português, opções do
// pdf.js (sem rede, sem anotações), destruição ao trocar e fechar, e atalhos do painel. Nenhum PDF real nem rede: o
// `pdfjs-dist` e o IPC são simulados (a execução no WKWebView é verificação do operador, research Decision 1).

import { flushSync } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import PdfPanel from "../src/components/PdfPanel.svelte";
import PdfSwitchHost from "./PdfSwitchHost.svelte";
import { messages } from "../src/lib/messages";
import {
  PDF_DOCUMENT_OPTIONS,
  PDF_MAX_CANVAS_PIXELS,
  classifyPdfError,
  clampPage,
  clampZoom,
  effectiveScale,
  fitWidthZoom,
  loadPdf,
  type PdfDocumentHandle,
} from "../src/lib/pdf";
import { Harness } from "./ui-helpers";

const pdfjs = vi.hoisted(() => {
  const state = {
    getDocumentArgs: [] as unknown[],
    renderArgs: [] as unknown[],
    annotationCalls: 0,
    destroyed: 0,
    workerSrc: "",
    page: { width: 600, height: 800 },
  };
  const proxy = {
    getViewport: ({ scale }: { scale: number }) => ({ width: state.page.width * scale, height: state.page.height * scale }),
    getAnnotations: () => {
      state.annotationCalls += 1;
      return Promise.resolve([]);
    },
    render: (args: unknown) => {
      state.renderArgs.push(args);
      return { promise: Promise.resolve() };
    },
  };
  return { state, proxy };
});

vi.mock("pdfjs-dist/legacy/build/pdf.mjs", () => ({
  GlobalWorkerOptions: {
    set workerSrc(value: string) {
      pdfjs.state.workerSrc = value;
    },
  },
  getDocument: (args: unknown) => {
    pdfjs.state.getDocumentArgs.push(args);
    return {
      promise: Promise.resolve({ numPages: 5, getPage: () => Promise.resolve(pdfjs.proxy) }),
      destroy: () => {
        pdfjs.state.destroyed += 1;
        return Promise.resolve();
      },
    };
  },
}));
vi.mock("pdfjs-dist/legacy/build/pdf.worker.min.mjs?url", () => ({ default: "/assets/pdf.worker.min-abc.mjs" }));

const harness = new Harness();
beforeEach(() => harness.setup());
afterEach(() => harness.teardown());

async function settle(): Promise<void> {
  for (let i = 0; i < 6; i += 1) {
    await Promise.resolve();
    await new Promise((resolve) => setTimeout(resolve, 0));
    flushSync();
  }
}

describe("limites de página e zoom", () => {
  it("clampPage abre na última página e avisa quando a pedida está fora do intervalo", () => {
    expect(clampPage(3, 10)).toEqual({ page: 3, adjusted: false });
    expect(clampPage(11, 10)).toEqual({ page: 10, adjusted: true });
    expect(clampPage(0, 10)).toEqual({ page: 1, adjusted: true });
    expect(clampPage(null, 10)).toEqual({ page: 1, adjusted: false });
    expect(clampPage(Number.NaN, 10)).toEqual({ page: 1, adjusted: false });
  });

  it("clampZoom respeita 0,5 a 3,0 em passos de 0,25", () => {
    expect(clampZoom(0.1)).toBe(0.5);
    expect(clampZoom(9)).toBe(3);
    expect(clampZoom(1.1)).toBe(1);
    expect(clampZoom(1.2)).toBe(1.25);
    expect(clampZoom(Number.NaN)).toBe(1);
  });

  it("MediaBox gigante reduz o zoom efetivo até a área caber no teto, sem exceção", () => {
    expect(effectiveScale(2, 600, 800)).toEqual({ scale: 2, clamped: false });
    const huge = effectiveScale(3, 200_000, 200_000);
    expect(huge.clamped).toBe(true);
    expect(200_000 * huge.scale * (200_000 * huge.scale)).toBeLessThanOrEqual(PDF_MAX_CANVAS_PIXELS * 1.0001);
    expect(effectiveScale(1, 0, 0)).toEqual({ scale: 1, clamped: false });
  });

  it("ajustar à largura fica dentro dos limites", () => {
    expect(fitWidthZoom(900, 600)).toBe(1.5);
    expect(fitWidthZoom(9000, 600)).toBe(3);
    expect(fitWidthZoom(10, 600)).toBe(0.5);
    expect(fitWidthZoom(0, 600)).toBe(1);
  });

  it("classifica as falhas do pdf.js pelo nome da exceção", () => {
    expect(classifyPdfError({ name: "PasswordException" })).toBe("password");
    expect(classifyPdfError({ name: "InvalidPDFException" })).toBe("corrupt");
    expect(classifyPdfError(new Error("x"))).toBe("unknown");
    expect(classifyPdfError(null)).toBe("unknown");
  });
});

describe("carga do pdf.js: sem rede, sem anotações", () => {
  it("usa as opções do spike, o worker local e nunca pede rede nem anotações", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const xhrSpy = vi.spyOn(XMLHttpRequest.prototype, "open");
    const openSpy = vi.spyOn(window, "open");
    const handle = await loadPdf(new Uint8Array([0x25, 0x50, 0x44, 0x46]));
    expect(pdfjs.state.workerSrc).toBe("/assets/pdf.worker.min-abc.mjs");
    const options = pdfjs.state.getDocumentArgs[0] as Record<string, unknown>;
    expect(options).toMatchObject(PDF_DOCUMENT_OPTIONS);
    expect(options).not.toHaveProperty("isEvalSupported");
    for (const remote of ["url", "cMapUrl", "standardFontDataUrl", "wasmUrl", "httpHeaders", "withCredentials"]) {
      expect(options, remote).not.toHaveProperty(remote);
    }
    expect(options.enableXfa).toBe(false);
    expect(options.disableAutoFetch).toBe(true);
    expect(options.disableFontFace).toBe(true);
    const canvas = document.createElement("canvas");
    canvas.getContext = (() => ({})) as unknown as HTMLCanvasElement["getContext"];
    expect(await handle.render(2, 1.5, canvas)).toEqual({ scale: 1.5, clamped: false });
    expect(pdfjs.state.renderArgs[0]).toMatchObject({ annotationMode: 0 });
    expect(pdfjs.state.annotationCalls).toBe(0);
    await handle.destroy();
    expect(pdfjs.state.destroyed).toBe(1);
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(xhrSpy).not.toHaveBeenCalled();
    expect(openSpy).not.toHaveBeenCalled();
    vi.restoreAllMocks();
  });

  it("página enorme reduz o zoom ao desenhar e informa que reduziu", async () => {
    pdfjs.state.page = { width: 200_000, height: 200_000 };
    const handle = await loadPdf(new Uint8Array([1]));
    const canvas = document.createElement("canvas");
    canvas.getContext = (() => ({})) as unknown as HTMLCanvasElement["getContext"];
    const result = await handle.render(1, 3, canvas);
    expect(result.clamped).toBe(true);
    expect(result.scale).toBeLessThan(0.05);
    pdfjs.state.page = { width: 600, height: 800 };
  });
});

function fakeHandle(pages: number, log: string[]): PdfDocumentHandle {
  return {
    numPages: pages,
    pageSize: () => Promise.resolve({ width: 500, height: 700 }),
    render: (page, zoom) => {
      log.push(`render:${page}@${zoom}`);
      return Promise.resolve({ scale: zoom, clamped: false });
    },
    destroy: () => {
      log.push("destroy");
      return Promise.resolve();
    },
  };
}

function mountPanel(overrides: Record<string, unknown> = {}) {
  const log: string[] = [];
  const onClose = vi.fn();
  const read = vi.fn(() => Promise.resolve(new Uint8Array([0x25, 0x50, 0x44, 0x46]).buffer));
  const loader = vi.fn(() => Promise.resolve(fakeHandle(5, log)));
  harness.render(PdfPanel, { documentId: 7, documentName: "artigo.pdf", page: 2, onClose, loader, read, ...overrides });
  return { log, onClose, read, loader };
}

describe("painel", () => {
  it("abre na página da citação e mostra 'Página X de N'", async () => {
    const { log, read } = mountPanel();
    await settle();
    expect(read).toHaveBeenCalledWith(7);
    expect(harness.target.textContent).toContain("Página 2 de 5");
    expect(log).toContain("render:2@1");
  });

  it("o nome do documento nos rótulos passa pelo texto simples (sem controle nem bidi)", async () => {
    mountPanel({ documentName: "arti\u202Ego\u0007.pdf" });
    await settle();
    const section = harness.target.querySelector("section.pdf-panel");
    const canvas = harness.target.querySelector("canvas");
    expect(section?.getAttribute("aria-label")).toBe(`${messages.pdfPanelLabel}: artigo.pdf`);
    expect(canvas?.getAttribute("aria-label")).toContain("artigo.pdf, ");
    expect(canvas?.getAttribute("aria-label")).not.toMatch(/[\u202E\u0007]/);
  });

  it("página fora do intervalo abre na última e informa o intervalo real", async () => {
    mountPanel({ page: 99 });
    await settle();
    expect(harness.target.textContent).toContain("Página 5 de 5");
    expect(harness.target.textContent).toContain("o documento tem 5 páginas");
  });

  it("página desconhecida (null) abre na primeira, sem aviso de ajuste", async () => {
    mountPanel({ page: null });
    await settle();
    expect(harness.target.textContent).toContain("Página 1 de 5");
    expect(harness.target.querySelector(".pdf-panel-notice")).toBeNull();
  });

  it.each([
    ["arquivo ausente", () => Promise.reject({ code: "notFound" }), "read", messages.pdfMissing],
    ["grande demais", () => Promise.reject({ code: "tooLarge" }), "read", messages.pdfTooLarge],
    ["não é PDF", () => Promise.reject({ code: "unsupportedFormat" }), "read", messages.pdfNotPdf],
    ["não pôde ler", () => Promise.reject({ code: "io" }), "read", messages.pdfUnreadable],
    ["protegido por senha", () => Promise.reject({ name: "PasswordException" }), "load", messages.pdfPassword],
    ["corrompido", () => Promise.reject({ name: "InvalidPDFException" }), "load", messages.pdfCorrupt],
    ["falha qualquer", () => Promise.reject(new Error("x")), "load", messages.pdfFailed],
  ])("%s mostra a mensagem em português e deixa o painel utilizável", async (_name, rejection, where, expected) => {
    const onClose = vi.fn();
    const props =
      where === "read"
        ? { read: rejection as () => Promise<ArrayBuffer> }
        : { loader: rejection as () => Promise<PdfDocumentHandle> };
    mountPanel({ ...props, onClose });
    await settle();
    expect(harness.target.querySelector('[role="alert"]')?.textContent).toBe(expected);
    harness.button(messages.pdfClose)!.click();
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("atalhos: PageDown e ] avançam, PageUp e [ voltam, +/- mudam o zoom, Esc fecha", async () => {
    const { log, onClose } = mountPanel({ page: 2 });
    await settle();
    const panel = harness.target.querySelector<HTMLElement>(".pdf-panel")!;
    const press = (key: string, extra: KeyboardEventInit = {}) =>
      panel.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...extra }));
    press("PageDown");
    press("]");
    await settle();
    expect(harness.target.textContent).toContain("Página 4 de 5");
    press("[");
    press("PageUp");
    press("PageUp");
    await settle();
    expect(harness.target.textContent).toContain("Página 1 de 5");
    press("+");
    await settle();
    expect(harness.target.textContent).toContain("125%");
    press("-");
    press("-");
    await settle();
    expect(harness.target.textContent).toContain("75%");
    expect(log.some((entry) => entry.startsWith("render:1@0.75"))).toBe(true);
    press("PageDown", { metaKey: true });
    await settle();
    expect(harness.target.textContent).toContain("Página 1 de 5");
    press("Escape");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("trocar de documento destrói o anterior e abre o novo sem acumular painéis", async () => {
    const log: string[] = [];
    const loader = vi.fn(() => Promise.resolve(fakeHandle(3, log)));
    const read = vi.fn((_documentId: number) => Promise.resolve(new Uint8Array([1]).buffer));
    harness.render(PdfSwitchHost, { loader, read });
    await settle();
    harness.target.querySelector<HTMLButtonElement>("#switch")!.click();
    flushSync();
    await settle();
    expect(read.mock.calls.map((call) => call[0])).toEqual([7, 8]);
    expect(log.filter((entry) => entry === "destroy")).toHaveLength(1);
    expect(harness.target.querySelectorAll(".pdf-panel")).toHaveLength(1);
    expect(harness.target.textContent).toContain("Página 3 de 3");
    harness.teardown();
    await settle();
    expect(log.filter((entry) => entry === "destroy")).toHaveLength(2);
    harness.setup();
  });

  it("fechar devolve o foco ao controle que abriu o painel", async () => {
    const opener = document.createElement("button");
    document.body.append(opener);
    opener.focus();
    mountPanel();
    await settle();
    expect(document.activeElement).not.toBe(opener);
    harness.teardown();
    expect(document.activeElement).toBe(opener);
    opener.remove();
    harness.setup();
  });
});
