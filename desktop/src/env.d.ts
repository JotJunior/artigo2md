declare module "*.svelte" {
  import type { Component } from "svelte";
  const component: Component<any>;
  export default component;
}

/** Imagem importada: o Vite devolve a URL do arquivo (nunca `data:`, ver `assetsInlineLimit` em vite.config.ts). */
declare module "*.png" {
  const url: string;
  export default url;
}

/** `true` quando o Vite serve sem empacotar (`vite`/`tauri dev`); `false` no build (vite.config.ts). */
declare const __RENDER_WORKER_AS_MODULE__: boolean;
