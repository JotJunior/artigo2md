// Foco e teclado de diálogos (FR-041): foco inicial no primeiro controle, Tab preso no diálogo,
// Esc fecha e o foco volta ao controle que abriu o diálogo. Ação Svelte (`use:dialogFocus`).

const FOCUSABLE = 'button:not([disabled]), input:not([disabled]), [href], select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export interface DialogFocusOptions {
  onClose: () => void;
}

export function dialogFocus(node: HTMLElement, options: DialogFocusOptions) {
  let current = options;
  const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  const items = (): HTMLElement[] => Array.from(node.querySelectorAll<HTMLElement>(FOCUSABLE));
  items()[0]?.focus();

  function onKeydown(event: KeyboardEvent): void {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      current.onClose();
      return;
    }
    if (event.key !== "Tab") return;
    const list = items();
    if (list.length === 0) {
      event.preventDefault();
      return;
    }
    const first = list[0]!;
    const last = list[list.length - 1]!;
    const active = document.activeElement;
    if (event.shiftKey && (active === first || !node.contains(active))) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && (active === last || !node.contains(active))) {
      event.preventDefault();
      first.focus();
    }
  }
  node.addEventListener("keydown", onKeydown);
  return {
    update(next: DialogFocusOptions) {
      current = next;
    },
    destroy() {
      node.removeEventListener("keydown", onKeydown);
      opener?.focus();
    },
  };
}
