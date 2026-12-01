<script lang="ts">
  import { messages } from "../lib/messages";
  import { navItemsFromElements, treeItemId, treeKeyAction } from "../lib/tree-nav";
  import type { ProjectTree, TreeNode as Node } from "../lib/types";
  import ProjectTreeNode from "./ProjectTreeNode.svelte";

  interface Props {
    /** `null` enquanto a primeira consulta não terminou. */
    tree: ProjectTree | null;
    loading: boolean;
    error: string | null;
    selectedDocumentId: number | null;
    canProcess: boolean;
    expanded: { has(key: string): boolean };
    onToggle: (key: string) => void;
    onSelect: (node: Node, sourceId: number) => void;
    onProcess: (documentId: number) => void | Promise<void>;
    /** "Atualizar pasta" de uma fonte; ausente quando o projeto não aceita mudanças. */
    onRefresh?: (sourceId: number) => void;
    refreshDisabled?: boolean;
    batchSize?: number;
  }

  let { tree, loading, error, selectedDocumentId, canProcess, expanded, onToggle, onSelect, onProcess, onRefresh, refreshDisabled, batchSize }: Props =
    $props();

  let activeKey = $state<string | null>(null);
  let treeElement = $state<HTMLElement | null>(null);

  type Target = { kind: "toggle" } | { kind: "document"; node: Node; sourceId: number };

  /** Índice chave → ação, montado só quando a árvore muda (a navegação por teclado consulta aqui). */
  let index = $derived.by(() => {
    const map = new Map<string, Target>();
    const walk = (nodes: Node[], sourceId: number): void => {
      for (const node of nodes) {
        const key = `n${sourceId}:${node.relativePath}`;
        if (node.type === "document") map.set(key, { kind: "document", node, sourceId });
        else {
          map.set(key, { kind: "toggle" });
          walk(node.children ?? [], sourceId);
        }
      }
    };
    for (const source of tree?.sources ?? []) {
      map.set(`s${source.sourceId}`, { kind: "toggle" });
      walk(source.children, source.sourceId);
    }
    return map;
  });

  function activate(key: string): void {
    activeKey = key;
    const target = index.get(key);
    if (!target) return;
    if (target.kind === "toggle") onToggle(key);
    else onSelect(target.node, target.sourceId);
  }

  function visibleItems(): HTMLElement[] {
    return treeElement ? Array.from(treeElement.querySelectorAll<HTMLElement>('[role="treeitem"]')) : [];
  }

  function handleKey(event: KeyboardEvent): void {
    if (event.target !== treeElement) return; // Enter e Espaço nos botões "Processar" seguem o botão
    const elements = visibleItems();
    const items = navItemsFromElements(elements);
    const current = elements.findIndex((el) => el.dataset.key === activeKey);
    const action = treeKeyAction(event.key, items, current);
    if (action.type === "none") return;
    event.preventDefault();
    const keyAt = (i: number): string => elements[i]!.dataset.key!;
    switch (action.type) {
      case "focus":
        activeKey = keyAt(action.index);
        elements[action.index]!.scrollIntoView?.({ block: "nearest" });
        break;
      case "expand":
        if (!expanded.has(keyAt(action.index))) onToggle(keyAt(action.index));
        break;
      case "collapse":
        if (expanded.has(keyAt(action.index))) onToggle(keyAt(action.index));
        break;
      case "activate":
        activate(keyAt(action.index));
        break;
    }
  }

  function focusFirstOnEnter(): void {
    if (activeKey === null) activeKey = visibleItems()[0]?.dataset.key ?? null;
  }

  /** Depois de "Processar" o botão some (o status muda): o foco volta à árvore, nunca se perde. */
  async function process(documentId: number): Promise<void> {
    await onProcess(documentId);
    if (treeElement && !treeElement.contains(document.activeElement)) treeElement.focus();
  }
</script>

<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
<ul
  class="file-tree"
  role="tree"
  tabindex="0"
  bind:this={treeElement}
  aria-label={messages.projectTreeLabel}
  aria-busy={loading ? "true" : undefined}
  aria-activedescendant={activeKey ? treeItemId(activeKey, "ptree") : undefined}
  onkeydown={handleKey}
  onfocus={focusFirstOnEnter}
>
  {#if error}
    <li role="none" class="tree-status tree-error">{error}</li>
  {/if}
  {#if tree === null}
    {#if loading}<li role="none" class="tree-status">{messages.loadingProjectFiles}</li>{/if}
  {:else}
    {#if loading}<li role="none" class="tree-status">{messages.loadingProjectFiles}</li>{/if}
    {#each tree.sources as source (source.sourceId)}
      <ProjectTreeNode
        sourceId={source.sourceId}
        {source}
        level={1}
        {expanded}
        {selectedDocumentId}
        {activeKey}
        {canProcess}
        onActivate={activate}
        onProcess={process}
        {onRefresh}
        {refreshDisabled}
        {batchSize}
      />
    {/each}
  {/if}
</ul>
