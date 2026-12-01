<script lang="ts">
  import { ICONS, type IconName } from "../lib/icons";

  interface Props {
    name: IconName;
    /** Ícone preenchido (play, stop) em vez de só traço. */
    filled?: boolean;
    /** 12 px em vez de 16 px (setas da árvore, fechar aba). */
    small?: boolean;
    class?: string;
  }

  let { name, filled = false, small = false, class: extra = "" }: Props = $props();
</script>

<!-- Decorativo: o nome acessível vem sempre do texto ou do `aria-label` do controle que o contém. -->
<svg class={`icon ${extra}`} class:icon-filled={filled} class:icon-small={small} viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d={ICONS[name]} /></svg>
