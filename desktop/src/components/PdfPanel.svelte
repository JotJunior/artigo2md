<script lang="ts">
  // Painel do PDF ao lado da conversa (US7; FR-033 a FR-035; decisões 1.5.1, 1.5.2 e 1.5.6; spike 5.2). Sem camada de texto,
  // de anotações nem de formulários; o documento é destruído ao trocar ou fechar. Atalhos só com o foco dentro do painel
  // e sem `Cmd`: PageDown ou ] próxima; PageUp ou [ anterior; + ou = aumenta; - diminui; 0 ajusta à largura; Esc fecha.
  import { onMount, untrack } from "svelte";
  import { documentPdfRead } from "../lib/chat";
  import { messages } from "../lib/messages";
  import { plainText, TEXT_LIMITS } from "../lib/plain-text";
  import {
    PDF_MAX_ZOOM,
    PDF_MIN_ZOOM,
    PDF_ZOOM_STEP,
    classifyPdfError,
    clampPage,
    clampZoom,
    fitWidthZoom,
    loadPdf,
    type PdfDocumentHandle,
    type PdfLoader,
  } from "../lib/pdf";
  import Icon from "./Icon.svelte";

  interface Props {
    documentId: number;
    documentName: string;
    /** Página pedida pela citação (`null` quando a página é desconhecida ou é um intervalo). */
    page: number | null;
    onClose: () => void;
    /** Injetáveis só nos testes. */
    loader?: PdfLoader;
    read?: (documentId: number) => Promise<ArrayBuffer>;
  }

  let { documentId, documentName, page, onClose, loader = loadPdf, read = documentPdfRead }: Props = $props();
  // `documentName` vem da API: nunca cru em rótulo (decisão 1.4.2); passa pelo helper único de texto.
  const safeName = $derived(plainText(documentName, TEXT_LIMITS.label));

  type Status = { kind: "loading" } | { kind: "ready" } | { kind: "error"; detail: string };

  let status = $state<Status>({ kind: "loading" });
  let current = $state(1);
  let total = $state(0);
  let zoom = $state(1);
  let notice = $state<string | null>(null);
  let canvas = $state<HTMLCanvasElement | null>(null);
  let body = $state<HTMLElement | null>(null);
  let root = $state<HTMLElement | null>(null);
  let handle: PdfDocumentHandle | null = null;
  let opener: HTMLElement | null = null;
  let generation = 0;

  function errorDetail(error: unknown): string {
    const code = typeof error === "object" && error !== null ? (error as { code?: unknown }).code : null;
    if (code === "notFound") return messages.pdfMissing;
    if (code === "tooLarge") return messages.pdfTooLarge;
    if (code === "unsupportedFormat") return messages.pdfNotPdf;
    const failure = classifyPdfError(error);
    if (failure === "password") return messages.pdfPassword;
    if (failure === "corrupt") return messages.pdfCorrupt;
    return code === "io" ? messages.pdfUnreadable : messages.pdfFailed;
  }

  async function release(): Promise<void> {
    const old = handle;
    handle = null;
    if (old) await old.destroy().catch(() => undefined);
  }

  async function open(id: number, requested: number | null): Promise<void> {
    const mine = ++generation;
    status = { kind: "loading" };
    notice = null;
    await release();
    try {
      const bytes = new Uint8Array(await read(id));
      const doc = await loader(bytes);
      if (mine !== generation) {
        await doc.destroy().catch(() => undefined);
        return;
      }
      handle = doc;
      total = doc.numPages;
      const picked = clampPage(requested, doc.numPages);
      current = picked.page;
      notice = picked.adjusted ? messages.pdfPageAdjusted.replace("{total}", String(doc.numPages)) : null;
      status = { kind: "ready" };
    } catch (error) {
      if (mine === generation) status = { kind: "error", detail: errorDetail(error) };
    }
  }

  async function draw(): Promise<void> {
    const doc = handle;
    const target = canvas;
    if (!doc || !target || status.kind !== "ready") return;
    const mine = generation;
    try {
      const { clamped } = await doc.render(current, zoom, target);
      if (mine === generation) notice = clamped ? messages.pdfZoomClamped : untrack(() => notice === messages.pdfZoomClamped ? null : notice);
    } catch (error) {
      if (mine === generation) status = { kind: "error", detail: errorDetail(error) };
    }
  }

  // Abre (ou troca) o documento quando o cartão muda; a leitura não acumula arquivos nem painéis.
  $effect(() => {
    const id = documentId;
    const requested = page;
    untrack(() => void open(id, requested));
  });

  $effect(() => {
    void current;
    void zoom;
    void canvas;
    void status;
    untrack(() => void draw());
  });

  onMount(() => {
    opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    root?.focus();
    return () => {
      generation += 1;
      void release();
      // Decisão 1.5.2: ao fechar, o foco volta ao controle (cartão) que abriu o painel, se ainda existir.
      if (opener?.isConnected) opener.focus();
    };
  });

  function go(delta: number): void {
    const next = clampPage(current + delta, total).page;
    if (next !== current) current = next;
  }
  function zoomBy(delta: number): void {
    zoom = clampZoom(zoom + delta);
  }
  async function fit(): Promise<void> {
    const doc = handle;
    if (!doc || !body) return;
    const size = await doc.pageSize(current);
    zoom = fitWidthZoom(body.clientWidth, size.width);
  }

  function onKeydown(event: KeyboardEvent): void {
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    switch (event.key) {
      case "Escape":
        event.preventDefault();
        event.stopPropagation();
        onClose();
        return;
      case "PageDown":
      case "]":
        event.preventDefault();
        go(1);
        return;
      case "PageUp":
      case "[":
        event.preventDefault();
        go(-1);
        return;
      case "+":
      case "=":
        event.preventDefault();
        zoomBy(PDF_ZOOM_STEP);
        return;
      case "-":
        event.preventDefault();
        zoomBy(-PDF_ZOOM_STEP);
        return;
      case "0":
        event.preventDefault();
        void fit();
        return;
    }
  }
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<section
  class="pdf-panel"
  bind:this={root}
  tabindex="-1"
  aria-label={`${messages.pdfPanelLabel}: ${safeName}`}
  onkeydown={onKeydown}
>
  <header class="pdf-panel-bar">
    <button type="button" class="button button-small" onclick={() => go(-1)} disabled={status.kind !== "ready" || current <= 1} aria-label={messages.pdfPrevious}>
      <Icon name="chevronLeft" small />
    </button>
    <span class="pdf-panel-page" aria-live="polite">
      {#if status.kind === "ready"}
        {messages.pdfPageOf.replace("{page}", String(current)).replace("{total}", String(total))}
      {/if}
    </span>
    <button type="button" class="button button-small" onclick={() => go(1)} disabled={status.kind !== "ready" || current >= total} aria-label={messages.pdfNext}>
      <Icon name="chevronRight" small />
    </button>
    <button type="button" class="button button-small" onclick={() => zoomBy(-PDF_ZOOM_STEP)} disabled={status.kind !== "ready" || zoom <= PDF_MIN_ZOOM} aria-label={messages.pdfZoomOut}>−</button>
    <span class="pdf-panel-zoom">{Math.round(zoom * 100)}%</span>
    <button type="button" class="button button-small" onclick={() => zoomBy(PDF_ZOOM_STEP)} disabled={status.kind !== "ready" || zoom >= PDF_MAX_ZOOM} aria-label={messages.pdfZoomIn}>+</button>
    <button type="button" class="button button-small" onclick={() => void fit()} disabled={status.kind !== "ready"}>{messages.pdfFitWidth}</button>
    <button type="button" class="button button-small pdf-panel-close" onclick={onClose}>{messages.pdfClose}</button>
  </header>
  {#if notice}
    <p class="pdf-panel-notice" role="status">{notice}</p>
  {/if}
  <div class="pdf-panel-body" bind:this={body}>
    {#if status.kind === "loading"}
      <p class="pdf-panel-state">{messages.pdfLoading}</p>
    {:else if status.kind === "error"}
      <p class="pdf-panel-state" role="alert">{status.detail}</p>
    {:else}
      <canvas bind:this={canvas} aria-label={`${safeName}, ${messages.pdfPageOf.replace("{page}", String(current)).replace("{total}", String(total))}`}></canvas>
    {/if}
  </div>
</section>

<style>
  .pdf-panel { display: flex; flex-direction: column; min-width: 0; min-height: 0; height: 100%; }
  .pdf-panel-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 0.4rem; padding: 0.4rem; }
  .pdf-panel-close { margin-left: auto; }
  .pdf-panel-body { flex: 1; overflow: auto; padding: 0.5rem; }
  .pdf-panel-notice, .pdf-panel-state { margin: 0.5rem; }
  canvas { max-width: none; }
</style>
