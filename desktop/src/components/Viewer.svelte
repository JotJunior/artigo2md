<script lang="ts">
  import { untrack } from "svelte";
  import { readImage, readMarkdown, readProjectMarkdown, resolveLink } from "../lib/api";
  import { describeError } from "../lib/api-errors";
  import { statusDisplay } from "../lib/project-status";
  import { ImageLoader } from "../lib/images";
  import { decodeReference } from "../lib/refs";
  import { errorMessage, messages } from "../lib/messages";
  import { RenderCancelledError, RenderFailedError, RenderSession } from "../lib/render";
  import { sanitizeHtmlChecked, toFragment } from "../lib/sanitize";
  import type { AppError, MarkdownDocument, ViewerSource } from "../lib/types";
  import Icon from "./Icon.svelte";

  interface Props {
    /** Caminho relativo do `.md` selecionado, ou `null`. */
    path: string | null;
    /** Pede ao pai para abrir outro arquivo (link `.md` interno). */
    onNavigate: (relativePath: string) => void;
    /** Fonte explícita; quando dada, vale mais que `path` (modo `projectResult` da tela de projetos). */
    source?: ViewerSource | null;
    /** Só no modo `projectResult`: oferece "Processar" a um documento `not_processed` sem resultado. */
    canProcess?: boolean;
    onProcess?: (documentId: number) => void;
  }

  let { path, onNavigate, source = null, canProcess = false, onProcess }: Props = $props();

  type Phase = "none" | "loading" | "error" | "ready" | "noResult";

  // Modo `projectResult` (FR-027): primitivos derivados, para não recarregar quando só o objeto muda.
  let projectDocumentId = $derived(source?.kind === "projectResult" ? source.documentId : null);
  let projectHasResult = $derived(source?.kind === "projectResult" ? source.hasResult : false);
  let projectName = $derived(source?.kind === "projectResult" ? source.name : "");
  let projectStatus = $derived(source?.kind === "projectResult" ? source.status : "");
  let projectMode = $derived(projectDocumentId !== null);
  let folderPath = $derived(source?.kind === "folder" ? source.path : source === null ? path : null);

  let phase = $state<Phase>("none");
  let errorText = $state("");
  let largeFile = $state(false);
  let rendering = $state(false);
  let renderFallback = $state(false);
  /** Detalhe técnico da falha de renderização (tarefa 9.1.2); nunca contém caminho do disco. */
  let renderDetail = $state("");
  let linkNotice = $state("");
  let reloadTick = $state(0);
  let host = $state<HTMLElement | null>(null);

  const session = new RenderSession();
  let loader: ImageLoader | null = null;
  let generation = 0;

  function resetBody(): void {
    loader?.dispose();
    loader = null;
    host?.replaceChildren();
  }

  async function load(target: string | null, projectId: number | null, hasResult: boolean): Promise<void> {
    const mine = (generation += 1);
    session.cancel();
    resetBody();
    linkNotice = "";
    largeFile = false;
    renderFallback = false;
    renderDetail = "";
    rendering = false;
    if (projectId === null && target === null) {
      phase = "none";
      return;
    }
    if (projectId !== null && !hasResult) {
      phase = "noResult"; // sem resultado: nada é pedido à API (FR-028)
      return;
    }
    phase = "loading";
    let doc: MarkdownDocument;
    try {
      if (projectId !== null) {
        const result = await readProjectMarkdown(projectId);
        doc = { relativePath: "", content: result.content, sizeBytes: result.sizeBytes, isLarge: result.isLarge };
      } else {
        doc = await readMarkdown(target!);
      }
    } catch (error) {
      if (mine !== generation) return;
      errorText =
        projectId !== null
          ? describeError(error as AppError, { context: "markdown" })
          : errorMessage((error as AppError).code ?? "io", "document");
      phase = "error";
      return;
    }
    if (mine !== generation) return;
    // O aviso de arquivo grande aparece antes do resultado da renderização (FR-034).
    largeFile = doc.isLarge;
    rendering = true;
    phase = "ready";

    let html: string | null = null;
    let detail = "";
    try {
      const result = sanitizeHtmlChecked(await session.render(doc.content));
      if (result.ok) html = result.html;
      else detail = `sanitize: ${result.detail}`;
    } catch (error) {
      if (error instanceof RenderCancelledError || mine !== generation) return;
      detail = error instanceof RenderFailedError ? error.detail : `render: ${String(error)}`;
    }
    if (mine !== generation) return;
    rendering = false;
    if (host === null) return;
    if (html === null) {
      // Falha fechada: texto puro, nunca HTML sem sanitização.
      renderFallback = true;
      renderDetail = detail;
      console.error(`artigo2md: ${messages.renderError} (${detail})`);
      const pre = document.createElement("pre");
      pre.className = "viewer-plain";
      pre.textContent = doc.content;
      host.replaceChildren(pre);
      return;
    }
    host.replaceChildren(toFragment(html));
    loader = new ImageLoader({ documentPath: doc.relativePath, readImage, localUnavailable: projectId !== null });
    loader.attach(host);
  }

  $effect(() => {
    const target = folderPath;
    const projectId = projectDocumentId;
    const hasResult = projectHasResult;
    void reloadTick;
    untrack(() => void load(target, projectId, hasResult));
  });

  $effect(() => {
    return () => {
      generation += 1;
      session.cancel();
      loader?.dispose();
    };
  });

  async function openLink(element: Element): Promise<void> {
    const href = element.getAttribute("data-md-link");
    if (projectMode || href === null || folderPath === null) return; // links inativos em resultados de projeto
    const path = folderPath;
    linkNotice = "";
    try {
      onNavigate(await resolveLink(path, decodeReference(href)));
    } catch (error) {
      linkNotice = errorMessage((error as AppError).code ?? "io", "link");
    }
  }

  function handleClick(event: MouseEvent): void {
    const element = (event.target as Element | null)?.closest("[data-md-link]");
    if (element) {
      event.preventDefault();
      void openLink(element);
    }
  }

  function handleKey(event: KeyboardEvent): void {
    if (event.key !== "Enter" && event.key !== " ") return;
    const element = (event.target as Element | null)?.closest("[data-md-link]");
    if (element) {
      event.preventDefault();
      void openLink(element);
    }
  }
</script>

<section class="viewer" aria-label={messages.viewerLabel}>
  {#if phase === "none"}
    <p class="viewer-empty">{messages.noFileSelected}</p>
  {/if}

  {#if phase !== "none"}
    <header class="viewer-toolbar">
      <span class="viewer-path">{projectMode ? projectName : folderPath}</span>
      <button type="button" class="button" onclick={() => (reloadTick += 1)}><Icon name="refresh" />{messages.reload}</button>
    </header>
  {/if}

  {#if phase === "noResult"}
    <div class="viewer-status" role="status">
      <p>{messages.noResultYet}</p>
      <p>{messages.currentStatus}: {statusDisplay(projectStatus).label}</p>
      {#if projectStatus === "not_processed" && canProcess && onProcess && projectDocumentId !== null}
        <button type="button" class="button button-primary" onclick={() => onProcess(projectDocumentId!)}><Icon name="play" filled />{messages.process}</button>
      {/if}
    </div>
  {/if}

  {#if phase === "loading"}
    <p class="viewer-status" role="status">{projectMode ? messages.openingResult : messages.loadingDocument}</p>
  {:else if phase === "error"}
    <p class="notice notice-error" role="alert">{errorText}</p>
  {/if}

  {#if phase === "ready"}
    {#if largeFile}
      <p class="notice notice-warning" role="status">{messages.largeFile}</p>
    {/if}
    {#if rendering}
      <p class="viewer-status" role="status">{messages.loadingDocument}</p>
    {/if}
    {#if renderFallback}
      <p class="notice notice-warning" role="status">
        {messages.renderError}
        {#if renderDetail}<br /><small class="notice-detail">{messages.technicalDetail}: {renderDetail}</small>{/if}
      </p>
    {/if}
    {#if linkNotice}
      <p class="notice notice-error" role="alert">{linkNotice}</p>
    {/if}
  {/if}

  <!-- Corpo renderizado: preenchido por `load()` com HTML já sanitizado. -->
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions, a11y_no_noninteractive_element_interactions -->
  <article
    class="markdown-body"
    class:hidden={phase !== "ready"}
    bind:this={host}
    onclick={handleClick}
    onkeydown={handleKey}
  ></article>
</section>
