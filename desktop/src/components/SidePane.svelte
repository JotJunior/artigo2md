<script lang="ts">
  import type { Snippet } from "svelte";
  import { messages } from "../lib/messages";
  import { sidebarKeyWidth } from "../lib/tree-nav";
  import { SIDEBAR_WIDTH_MAX, SIDEBAR_WIDTH_MIN } from "../lib/types";

  interface Props {
    /** Nome acessível do painel ("Arquivos", "Projeto"). */
    label: string;
    /** Recolhido: o painel some, mas continua montado (a árvore não perde o estado). */
    collapsed: boolean;
    width: number;
    onResize: (width: number) => void;
    children: Snippet;
  }

  let { label, collapsed, width, onResize, children }: Props = $props();

  let draft = $state<number | null>(null);
  let shownWidth = $derived(draft ?? width);

  function clamp(value: number): number {
    return Math.min(SIDEBAR_WIDTH_MAX, Math.max(SIDEBAR_WIDTH_MIN, Math.round(value)));
  }

  function startDrag(event: PointerEvent): void {
    const handle = event.currentTarget as HTMLElement;
    const aside = handle.parentElement!;
    const left = aside.getBoundingClientRect().left;
    handle.setPointerCapture(event.pointerId);
    const move = (e: PointerEvent): void => {
      draft = clamp(e.clientX - left);
    };
    const end = (): void => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", end);
      handle.removeEventListener("pointercancel", end);
      if (draft !== null) onResize(draft);
      draft = null;
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", end);
    handle.addEventListener("pointercancel", end);
  }

  function handleKey(event: KeyboardEvent): void {
    const next = sidebarKeyWidth(event.key, width, SIDEBAR_WIDTH_MIN, SIDEBAR_WIDTH_MAX);
    if (next !== null) {
      event.preventDefault();
      onResize(next);
    }
  }
</script>

<aside class="side-pane" aria-label={label} hidden={collapsed} style:width={`${shownWidth}px`}>
  {@render children()}

  <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
  <div
    class="sidebar-resizer"
    role="separator"
    aria-orientation="vertical"
    aria-label={messages.resizeSidebar}
    aria-valuemin={SIDEBAR_WIDTH_MIN}
    aria-valuemax={SIDEBAR_WIDTH_MAX}
    aria-valuenow={shownWidth}
    tabindex="0"
    onpointerdown={startDrag}
    onkeydown={handleKey}
  ></div>
</aside>
