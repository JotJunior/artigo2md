// Utilitários dos testes de componente das FASES 6 a 8 (mesmo padrão de components.test.ts).

import { flushSync, mount, unmount } from "svelte";
import { renderMarkdown } from "../src/lib/markdown";

export const tick = async (n = 6): Promise<void> => {
  for (let i = 0; i < n; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
    flushSync();
  }
};

/** Espera até a condição valer (ou falha por tempo), girando o laço de eventos. */
export async function until(condition: () => boolean, timeoutMs = 3000): Promise<void> {
  const start = Date.now();
  while (!condition()) {
    if (Date.now() - start > timeoutMs) throw new Error("until: tempo esgotado");
    await new Promise((resolve) => setTimeout(resolve, 5));
    flushSync();
  }
}

/** Worker simulado: renderiza no mesmo thread e responde de forma assíncrona. */
export class FakeWorker {
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onerror: ((event: unknown) => void) | null = null;
  postMessage(message: { source: string }): void {
    queueMicrotask(() => this.onmessage?.({ data: { ok: true, html: renderMarkdown(message.source) } }));
  }
  terminate(): void {
    this.onmessage = null;
  }
}

export class Harness {
  target!: HTMLElement;
  private mounted: Array<Record<string, unknown>> = [];

  setup(): void {
    this.target = document.createElement("div");
    document.body.append(this.target);
  }

  render(component: any, props: Record<string, unknown>): HTMLElement {
    const instance = mount(component, { target: this.target, props });
    this.mounted.push(instance as Record<string, unknown>);
    flushSync();
    return this.target;
  }

  teardown(): void {
    for (const instance of this.mounted) void unmount(instance);
    this.mounted = [];
    this.target.remove();
  }

  button(text: string): HTMLButtonElement | undefined {
    return Array.from(this.target.querySelectorAll<HTMLButtonElement>("button")).find((b) => b.textContent!.trim() === text);
  }

  buttonStarting(text: string): HTMLButtonElement | undefined {
    return Array.from(this.target.querySelectorAll<HTMLButtonElement>("button")).find((b) => b.textContent!.trim().startsWith(text));
  }

  submit(form: Element): void {
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  }

  type(input: HTMLInputElement, value: string): void {
    input.value = value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }
}
