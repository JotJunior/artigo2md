// Visualizador de PDF (feature desktop-chat, tarefa 5.4; research Decision 1 e "Resultado do spike T-pdf").
// A carga do `pdfjs-dist` é tardia (só ao abrir um PDF) e usa a API de documento, sem camada de texto, de anotações nem de
// formulários: link embutido não existe na tela e não há JavaScript de PDF. Nenhuma opção aponta para rede: sem
// `cMapUrl`/`standardFontDataUrl`/`wasmUrl` o pdf.js não faz `fetch`. As opções vêm do spike (nomes conferidos na API real).

export const PDF_MIN_ZOOM = 0.5;
export const PDF_MAX_ZOOM = 3;
export const PDF_ZOOM_STEP = 0.25;
/** Área máxima de canvas por página (research Decision 18): o zoom efetivo cai até caber. */
export const PDF_MAX_CANVAS_PIXELS = 16_777_216;

/** Opções de `getDocument` adotadas no spike 5.2 (`isEvalSupported` não existe nesta versão e não é usada). */
export const PDF_DOCUMENT_OPTIONS = {
  disableFontFace: true,
  enableXfa: false,
  disableAutoFetch: true,
  disableWorkerRendering: true,
  maxImageSize: 16_777_216,
  verbosity: 0,
} as const;

export function clampZoom(zoom: number): number {
  if (!Number.isFinite(zoom)) return 1;
  const stepped = Math.round(zoom / PDF_ZOOM_STEP) * PDF_ZOOM_STEP;
  return Math.min(PDF_MAX_ZOOM, Math.max(PDF_MIN_ZOOM, stepped));
}

/** Página pedida dentro de `1..total`; `adjusted` quando precisou mudar (fora do intervalo abre na última). */
export function clampPage(requested: number | null, total: number): { page: number; adjusted: boolean } {
  const last = Math.max(1, Math.floor(total));
  if (requested === null || !Number.isFinite(requested)) return { page: 1, adjusted: false };
  const page = Math.floor(requested);
  if (page < 1) return { page: 1, adjusted: true };
  if (page > last) return { page: last, adjusted: true };
  return { page, adjusted: false };
}

/** Zoom efetivo: o pedido, reduzido até a área do canvas (página em escala 1 vezes o zoom ao quadrado) caber no teto. */
export function effectiveScale(zoom: number, width: number, height: number): { scale: number; clamped: boolean } {
  const area = width * height;
  if (!(area > 0)) return { scale: zoom, clamped: false };
  const fit = Math.sqrt(PDF_MAX_CANVAS_PIXELS / area);
  return fit < zoom ? { scale: fit, clamped: true } : { scale: zoom, clamped: false };
}

/** Zoom que enche a largura do painel, dentro dos limites. */
export function fitWidthZoom(containerWidth: number, pageWidth: number): number {
  if (!(containerWidth > 0) || !(pageWidth > 0)) return 1;
  return clampZoom(containerWidth / pageWidth);
}

export type PdfFailure = "password" | "corrupt" | "unknown";

/** Classifica a falha do pdf.js pelo `name` da exceção (`PasswordException`, `InvalidPDFException`...). */
export function classifyPdfError(error: unknown): PdfFailure {
  const name = typeof error === "object" && error !== null ? (error as { name?: unknown }).name : null;
  if (name === "PasswordException") return "password";
  if (name === "InvalidPDFException" || name === "FormatError") return "corrupt";
  return "unknown";
}

export interface PdfDocumentHandle {
  numPages: number;
  /** Tamanho da página em escala 1. */
  pageSize(page: number): Promise<{ width: number; height: number }>;
  /** Desenha a página no canvas e devolve a escala de fato usada. */
  render(page: number, zoom: number, canvas: HTMLCanvasElement): Promise<{ scale: number; clamped: boolean }>;
  destroy(): Promise<void>;
}

export type PdfLoader = (bytes: Uint8Array) => Promise<PdfDocumentHandle>;

/** Carrega o PDF com o `pdfjs-dist` (build `legacy/`; worker local empacotado pelo Vite, sem CDN). */
export const loadPdf: PdfLoader = async (bytes) => {
  const pdfjs = await import("pdfjs-dist/legacy/build/pdf.mjs");
  const workerUrl = (await import("pdfjs-dist/legacy/build/pdf.worker.min.mjs?url")).default;
  pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;
  const task = pdfjs.getDocument({ data: bytes, ...PDF_DOCUMENT_OPTIONS });
  let doc;
  try {
    doc = await task.promise;
  } catch (error) {
    await task.destroy().catch(() => undefined);
    throw error;
  }
  return {
    numPages: doc.numPages,
    async pageSize(page) {
      const view = (await doc.getPage(page)).getViewport({ scale: 1 });
      return { width: view.width, height: view.height };
    },
    async render(page, zoom, canvas) {
      const proxy = await doc.getPage(page);
      const base = proxy.getViewport({ scale: 1 });
      const { scale, clamped } = effectiveScale(zoom, base.width, base.height);
      const viewport = proxy.getViewport({ scale });
      const context = canvas.getContext("2d");
      if (context === null) throw new Error("canvas sem contexto 2d");
      canvas.width = Math.max(1, Math.floor(viewport.width));
      canvas.height = Math.max(1, Math.floor(viewport.height));
      // `annotationMode: 0` (desligado): nenhuma anotação é desenhada nem ativada.
      await proxy.render({ canvasContext: context, canvas, viewport, annotationMode: 0 }).promise;
      return { scale, clamped };
    },
    destroy: () => task.destroy(),
  };
};
