<script lang="ts">
  import logoUrl from "../assets/logo.png";
  import type { IconName } from "../lib/icons";
  import { messages, summaryText } from "../lib/messages";
  import type { Summary, View } from "../lib/types";
  import Icon from "./Icon.svelte";

  interface Props {
    view: View;
    /** O painel lateral (árvore) está recolhido. */
    collapsed: boolean;
    onSelect: (view: View) => void;
    onToggle: () => void;
    /** A tela atual tem painel lateral para recolher (Arquivos e Projetos). */
    canToggle?: boolean;
    /** Indicador resumido da infraestrutura (FR-025); `null` até a primeira leitura. */
    summary?: Summary | null;
  }

  let { view, collapsed, onSelect, onToggle, canToggle = true, summary = null }: Props = $props();

  // Faixa de ícones: as áreas de trabalho em cima; infraestrutura e configurações embaixo.
  const WORK: { view: View; icon: IconName; label: string }[] = [
    { view: "projects", icon: "folder", label: messages.navProjects },
    { view: "files", icon: "files", label: messages.navFiles },
    { view: "assistant", icon: "chat", label: messages.navAssistant },
  ];
</script>

<aside class="sidebar" aria-label={messages.sidebarLabel}>
  <!-- Na faixa de ícones a logo é a única marca do app: o nome vai no texto alternativo. -->
  <div class="sidebar-brand">
    <img class="sidebar-logo" src={logoUrl} alt={messages.appName} width="28" height="28" />
  </div>

  <nav class="sidebar-nav" aria-label={messages.stripeLabel}>
    {#each WORK as item (item.view)}
      <button
        type="button"
        class="nav-item"
        class:active={view === item.view}
        aria-current={view === item.view ? "page" : undefined}
        title={item.label}
        onclick={() => onSelect(item.view)}
      >
        <Icon name={item.icon} />
        <span class="visually-hidden">{item.label}</span>
      </button>
    {/each}

    {#if canToggle}
      <button
        type="button"
        class="sidebar-toggle"
        aria-label={collapsed ? messages.expandSidebar : messages.collapseSidebar}
        aria-expanded={!collapsed}
        title={collapsed ? messages.expandSidebar : messages.collapseSidebar}
        onclick={onToggle}
      >
        <Icon name="panelLeft" />
      </button>
    {/if}

    <span class="sidebar-spacer"></span>

    <!-- O indicador fica visível e operável em qualquer tela (FR-025): forma + texto, nunca só cor. -->
    <button
      type="button"
      class="nav-item nav-infra"
      class:active={view === "infra"}
      aria-current={view === "infra" ? "page" : undefined}
      aria-label={`${messages.navInfra}: ${summaryText(summary)}`}
      title={`${messages.navInfra}: ${summaryText(summary)}`}
      onclick={() => onSelect("infra")}
    >
      <Icon name="server" />
      <span class="visually-hidden">{messages.navInfra}</span>
      <span class="infra-badge" data-summary={summary ?? "checking"}>
        <span class="visually-hidden infra-badge-text">{summaryText(summary)}</span>
      </span>
    </button>
    <button
      type="button"
      class="nav-item"
      class:active={view === "sharing"}
      aria-current={view === "sharing" ? "page" : undefined}
      title={messages.navSharing}
      onclick={() => onSelect("sharing")}
    >
      <Icon name="share" />
      <span class="visually-hidden">{messages.navSharing}</span>
    </button>
    <button
      type="button"
      class="nav-item"
      class:active={view === "settings"}
      aria-current={view === "settings" ? "page" : undefined}
      title={messages.navSettings}
      onclick={() => onSelect("settings")}
    >
      <Icon name="sliders" />
      <span class="visually-hidden">{messages.navSettings}</span>
    </button>
  </nav>
</aside>
