<script lang="ts">
  import { onDestroy, onMount } from "svelte";
  import { getMacosVersion, getStackSettings, getStartupState, watchDragDrop } from "./lib/api";
  import { infra } from "./lib/infra.svelte";
  import { errorMessage, messages, warningMessage } from "./lib/messages";
  import { projectsState } from "./lib/projects.svelte";
  import { settings } from "./lib/settings.svelte";
  import { sharing } from "./lib/sharing.svelte";
  import type { AppError, GuideProgress, OpenFolderInfo, RuntimeKind, View, Warning } from "./lib/types";
  import AssistantView from "./components/AssistantView.svelte";
  import FilesView from "./components/FilesView.svelte";
  import InfraAnnouncer from "./components/InfraAnnouncer.svelte";
  import InfraPanel from "./components/InfraPanel.svelte";
  import InstallGuide from "./components/InstallGuide.svelte";
  import ProjectsView from "./components/ProjectsView.svelte";
  import SettingsView from "./components/SettingsView.svelte";
  import CutAccessDialog from "./components/CutAccessDialog.svelte";
  import ExitTunnelDialog from "./components/ExitTunnelDialog.svelte";
  import SharingView from "./components/SharingView.svelte";
  import Sidebar from "./components/Sidebar.svelte";
  import StatusBar from "./components/StatusBar.svelte";

  interface GuideState {
    saved: GuideProgress | null;
    macosVersion: string | null;
    target: { runtime: RuntimeKind; step: "start" } | null;
  }

  let ready = $state(false);
  let view = $state<View>("files");
  /** Confirmação de cortar todo acesso externo aberta (indicador da barra de status ou cabeçalho da área, FR-014). */
  let cutOpen = $state(false);

  /** Depois do corte: o retrato da infraestrutura e a lista de tokens (revogados) são relidos. */
  function afterCut(): void {
    void infra.recheck();
    if (sharing.loaded) void sharing.loadTokens();
  }
  let initialFolder = $state<OpenFolderInfo | null>(null);
  let folderNotice = $state<string | null>(null);
  let banner = $state<string | null>(null);
  let guide = $state<GuideState | null>(null);

  /** Abre o guia: passo salvo (FR-006) e versão do macOS lidos do núcleo; falha de leitura não bloqueia. */
  async function openGuide(target: GuideState["target"]): Promise<void> {
    let saved: GuideProgress | null = null;
    let macosVersion: string | null = null;
    try {
      saved = (await getStackSettings()).settings.guide;
    } catch {
      /* sem o passo salvo, o guia começa na comparação */
    }
    try {
      macosVersion = (await getMacosVersion()) ?? null;
    } catch {
      /* sem a versão, nenhum runtime é marcado como indisponível */
    }
    guide = { saved, macosVersion, target };
    view = "infra";
  }

  function leaveGuide(): void {
    guide = null;
    view = "infra";
  }

  // Guia deixado no meio na sessão anterior: reabre no passo em que parou (US4-5).
  async function restoreGuide(): Promise<void> {
    try {
      const saved = (await getStackSettings()).settings.guide;
      if (saved !== null && saved !== undefined) await openGuide(null);
    } catch {
      /* configurações da infraestrutura ilegíveis: o app abre normalmente em "Arquivos" */
    }
  }

  onMount(async () => {
    try {
      const startup = await getStartupState();
      settings.init(startup.settings);
      initialFolder = startup.folder;
      const warnings: Warning[] = startup.warnings;
      if (warnings.includes("lastFolderUnavailable")) folderNotice = warningMessage("lastFolderUnavailable");
      // FR-023: configurações ilegíveis ou inválidas → padrões e aviso em português.
      if (warnings.includes("settingsReset")) banner = warningMessage("settingsReset");
    } catch (error) {
      settings.init(settings.current);
      banner = errorMessage((error as AppError).code ?? "io", "document");
    }
    ready = true;
    // Canal de arrastar e soltar (FR-018, FR-019); uma falha aqui não impede o resto do app.
    try {
      await watchDragDrop((signal) => projectsState.handleSignal(signal));
    } catch {
      // Sem o canal, só o arrastar e soltar fica indisponível; os diálogos continuam funcionando.
    }
    infra.start();
    void restoreGuide();
  });

  onDestroy(() => infra.stop());

  /** Onde o usuário está, mostrado na barra de status. */
  let context = $derived.by(() => {
    switch (view) {
      case "files":
        return messages.navFiles;
      case "projects":
        return projectsState.openProject
          ? `${messages.navProjects} › ${projectsState.openProject.name}`
          : `${messages.navProjects} · ${messages.statusNoProject}`;
      case "assistant":
        return messages.navAssistant;
      case "infra":
        return messages.navInfra;
      case "sharing":
        return messages.navSharing;
      case "settings":
        return messages.navSettings;
    }
  });
</script>

<!-- Sempre montado, também antes de o app ficar pronto: um pedido de saída com o túnel ligado nunca fica sem o canal (FR-013). -->
<ExitTunnelDialog />
{#if ready}
  <div class="app">
    <div class="app-body">
      <Sidebar
        {view}
        collapsed={settings.current.sidebarCollapsed}
        canToggle={view === "files" || view === "projects"}
        summary={infra.summary}
        onSelect={(next) => (view = next)}
        onToggle={() => void settings.update({ sidebarCollapsed: !settings.current.sidebarCollapsed })}
      />
      <main class="content">
        {#if banner}
          <div class="notice notice-warning banner" role="status">
            <span>{banner}</span>
            <button type="button" class="button button-small" onclick={() => (banner = null)}>
              {messages.dismiss}
            </button>
          </div>
        {/if}
        {#if projectsState.dropNotice}
          <div class="notice notice-warning banner" role="status">
            <span>{projectsState.dropNotice}</span>
            <button type="button" class="button button-small" onclick={() => (projectsState.dropNotice = null)}>
              {messages.dismiss}
            </button>
          </div>
        {/if}
        <div class="view" hidden={view !== "files"}>
          <FilesView {initialFolder} initialNotice={folderNotice} />
        </div>
        <!-- Sempre montada: a conversa selecionada, o rascunho e a rolagem sobrevivem à troca de aba (FR-002). -->
        <div class="view" hidden={view !== "assistant"}>
          <AssistantView active={view === "assistant"} onOpenProjects={() => (view = "projects")} onOpenSettings={() => (view = "settings")} onOpenInfra={() => (view = "infra")} />
        </div>
        {#if view === "projects"}
          <div class="view">
            <ProjectsView onOpenSettings={() => (view = "settings")} />
          </div>
        {/if}
        {#if view === "infra"}
          <div class="view">
            {#if guide}
              <div class="view-scroll">
                <InstallGuide
                  store={infra}
                  saved={guide.saved}
                  target={guide.target}
                  macosVersion={guide.macosVersion}
                  onDone={leaveGuide}
                />
              </div>
            {:else}
              <InfraPanel store={infra} onOpenGuide={(target) => void openGuide(target)} onOpenSettings={() => (view = "settings")} />
            {/if}
          </div>
        {/if}
        {#if view === "sharing"}
          <div class="view">
            <SharingView store={sharing} snapshot={infra.snapshot} onOpenInfra={() => (view = "infra")} onOpenAssistantSettings={() => (view = "settings")} onOpenProjects={() => (view = "projects")} onCut={() => (cutOpen = true)} onRefresh={() => void infra.recheck()} />
          </div>
        {/if}
        {#if view === "settings"}
          <div class="view">
            <SettingsView store={settings} />
          </div>
        {/if}
      </main>
    </div>
    <StatusBar {context} snapshot={infra.snapshot} onOpenInfra={() => (view = "infra")} onCut={() => (cutOpen = true)} />
    <InfraAnnouncer snapshot={infra.snapshot} />
  </div>
  {#if cutOpen}
    <CutAccessDialog snapshot={infra.snapshot} onClose={() => (cutOpen = false)} onResult={afterCut} />
  {/if}
  {#if infra.closing}
    <div class="closing-overlay" role="status" aria-live="polite">{messages.poolClosing}</div>
  {/if}
{/if}
