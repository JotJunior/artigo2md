<script lang="ts">
  import { messages } from "../lib/messages";
  import { statusDisplay } from "../lib/project-status";
  import { treeItemId } from "../lib/tree-nav";
  import type { SourceNode, TreeNode as Node } from "../lib/types";
  import ProjectTreeNode from "./ProjectTreeNode.svelte";

  interface Props {
    sourceId: number;
    /** Raiz de uma fonte (pasta ou arquivo adicionado). */
    source?: SourceNode;
    /** Pasta ou PDF dentro de uma fonte. */
    node?: Node;
    level: number;
    expanded: { has(key: string): boolean };
    selectedDocumentId: number | null;
    activeKey: string | null;
    canProcess: boolean;
    onActivate: (key: string) => void;
    onProcess: (documentId: number) => void;
    /** Quantos filhos entram por quadro de animação (FR-026). */
    batchSize?: number;
  }

  let {
    sourceId,
    source,
    node,
    level,
    expanded,
    selectedDocumentId,
    activeKey,
    canProcess,
    onActivate,
    onProcess,
    batchSize = 200,
  }: Props = $props();

  let key = $derived(source ? `s${sourceId}` : `n${sourceId}:${node?.relativePath ?? ""}`);
  let isDocument = $derived(node?.type === "document");
  let children = $derived(source ? source.children : (node?.children ?? []));
  let expandable = $derived(!isDocument);
  let isOpen = $derived(expandable && expanded.has(key));
  let status = $derived(isDocument ? statusDisplay(node?.status) : null);
  let kindLabel = $derived(
    source ? (source.kind === "folder" ? messages.kindFolder : source.kind === "file" ? messages.kindFile : messages.unknownKind) : "",
  );
  let modeLabel = $derived(
    source
      ? source.mode === "in_place"
        ? messages.modeInPlaceLabel
        : source.mode === "copied"
          ? messages.modeCopiedLabel
          : messages.unknownMode
      : "",
  );
  let name = $derived(source ? source.displayName : (node?.name ?? ""));
  let selected = $derived(isDocument && node?.documentId === selectedDocumentId);

  // Renderiza só os filhos das pastas expandidas, em lotes por quadro de animação (FR-026).
  // svelte-ignore state_referenced_locally
  let limit = $state(batchSize);
  $effect(() => {
    if (!isOpen || limit >= children.length) return;
    const schedule: (cb: () => void) => number =
      typeof requestAnimationFrame === "function" ? requestAnimationFrame : (cb) => window.setTimeout(cb, 16);
    const cancel: (id: number) => void = typeof cancelAnimationFrame === "function" ? cancelAnimationFrame : clearTimeout;
    const id = schedule(() => {
      limit += batchSize;
    });
    return () => cancel(id);
  });
</script>

<li
  role="treeitem"
  id={treeItemId(key, "ptree")}
  aria-level={level}
  aria-expanded={expandable ? isOpen : undefined}
  aria-selected={selected}
  data-key={key}
>
  <!-- svelte-ignore a11y_click_events_have_key_events -->
  <div
    class="tree-row"
    class:selected
    class:active={activeKey === key}
    style:padding-left={`${(level - 1) * 14 + 6}px`}
    onclick={() => onActivate(key)}
    role="presentation"
  >
    <span class="tree-glyph" aria-hidden="true">{#if expandable}{isOpen ? "▾" : "▸"}{:else}•{/if}</span>
    <span class="tree-name">{name}</span>
    {#if source}<span class="tree-note">{kindLabel} · {modeLabel}</span>{/if}
    {#if status}
      <span class="status-badge status-{status.tone}" data-status={node?.status}>
        <span aria-hidden="true">{status.mark}</span> {status.label}
      </span>
    {/if}
    {#if isDocument && node?.missingOnDisk}<span class="tree-note tree-denied">{messages.fileMissingOnDisk}</span>{/if}
    {#if isDocument && node?.status === "not_processed" && canProcess && node.documentId !== undefined}
      <button
        type="button"
        class="button button-small"
        onclick={(event) => {
          event.stopPropagation();
          onProcess(node.documentId!);
        }}
      >
        {messages.process}
      </button>
    {/if}
  </div>

  {#if isOpen}
    <ul role="group">
      {#each children.slice(0, limit) as child (child.relativePath)}
        <ProjectTreeNode
          {sourceId}
          node={child}
          level={level + 1}
          {expanded}
          {selectedDocumentId}
          {activeKey}
          {canProcess}
          {onActivate}
          {onProcess}
          {batchSize}
        />
      {/each}
    </ul>
  {/if}
</li>
