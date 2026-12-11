<script lang="ts">
  import type { IconName } from "../lib/icons";
  import { activeOperations, type InfraStore } from "../lib/infra.svelte";
  import {
    TONE_ICONS,
    dataDirTone,
    embedWorkerTone,
    firstRunTone,
    foldersTone,
    poolTone,
    repoTone,
    runtimeEntryTone,
    runtimeTone,
    serviceTone,
    servicesTone,
    stepTone,
    toneLabels,
    type Tone,
  } from "../lib/infra-tones";
  import {
    dataDirMessage,
    embedExitReasonMessages,
    embedWorkerMessages,
    embedWorkerStateLabels,
    formatTime,
    messages,
    operationKindLabels,
    operationStageMessages,
    poolStateLabels,
    repoMessage,
    runtimeMessage,
    runtimeNames,
    runtimeStateLabels,
    serviceAriaLabel,
    serviceNames,
    serviceStateLabels,
    stepNames,
    stepStateLabels,
    summaryText,
    workerExitReasonMessages,
  } from "../lib/messages";
  import { tabKeyTarget } from "../lib/tabs";
  import type { RuntimeKind, ServiceName, Summary } from "../lib/types";
  import EmbedWorkerSection from "./EmbedWorkerSection.svelte";
  import FirstRunList from "./FirstRunList.svelte";
  import Icon from "./Icon.svelte";

  interface Props {
    store: InfraStore;
    /** Abre o guia de instalação (num runtime e passo, se informados). */
    onOpenGuide: (target: { runtime: RuntimeKind; step: "start" } | null) => void;
    onOpenSettings: () => void;
  }

  let { store, onOpenGuide, onOpenSettings }: Props = $props();

  /** Blocos da infraestrutura, um por aba; "Visão geral" resume todos e leva a cada um. */
  type InfraTab = "overview" | "docker" | "services" | "workers" | "folders" | "firstRun" | "technical";
  let tab = $state<InfraTab>("overview");

  const SERVICE_ICONS: Record<ServiceName, IconName> = { postgres: "database", rabbitmq: "queue", api: "api" };
  const SUMMARY_TONES: Record<Summary, Tone> = { healthy: "ok", partial: "warn", stopped: "idle" };

  let snap = $derived(store.snapshot);
  let readOnly = $derived(snap?.readOnly ?? false);
  let working = $derived(store.pending !== null || activeOperations(snap).length > 0);
  let ready = $derived(snap?.runtime.overall === "ready");
  let repoOk = $derived(snap?.repo.status === "ok");
  let dataOk = $derived(snap?.dataDir.status === "ok");
  let poolState = $derived(snap?.pool.state ?? "stopped");

  // Cada ação só fica disponível quando muda alguma coisa: com os três serviços saudáveis não há o que iniciar;
  // com os três parados (nenhum container do projeto em execução) não há o que parar. Estado misto libera as duas.
  let stackUp = $derived((snap?.services.length ?? 0) > 0 && snap!.services.every((service) => service.state === "healthy"));
  let stackDown = $derived((snap?.services ?? []).every((service) => service.state === "stopped"));

  let canStartStack = $derived(!readOnly && !working && ready && repoOk && dataOk && !stackUp);
  let canStopStack = $derived(!readOnly && !working && ready && repoOk && !stackDown);
  let canStartWorkers = $derived(!readOnly && !working && repoOk && (poolState === "stopped" || poolState === "crashed"));
  let canStopWorkers = $derived(!readOnly && !working && (poolState === "running" || poolState === "starting"));

  let stoppedRuntime = $derived(snap?.runtime.runtimes.find((entry) => entry.state === "stopped") ?? null);
  let api = $derived(snap?.services.find((service) => service.service === "api") ?? null);
  let hasOperationInfo = $derived((snap?.operations.length ?? 0) > 0 || store.notice?.kind === "error");

  // O aviso fica no alto da tela e os botões de ação ficam embaixo: com a tela rolada, um erro ao
  // iniciar aparecia fora da vista ("nada acontece", sessão manual de 2026-11-28). Cada aviso novo
  // é trazido para a área visível.
  let bannerElement = $state<HTMLElement | null>(null);
  $effect(() => {
    if (store.notice !== null && bannerElement !== null) {
      bannerElement.scrollIntoView?.({ block: "nearest" });
    }
  });

  let summaryTone = $derived<Tone>(store.summary === null ? "idle" : SUMMARY_TONES[store.summary]);

  /** Abas com a marca de estado do bloco: um problema aparece sem abrir a aba. */
  let tabs = $derived.by((): { id: InfraTab; label: string; icon: IconName; tone: Tone | null }[] => {
    if (!snap) return [];
    return [
      { id: "overview", label: messages.tabOverview, icon: "grid", tone: null },
      { id: "docker", label: messages.sectionDocker, icon: "box", tone: runtimeTone(snap.runtime.overall) },
      { id: "services", label: messages.sectionServices, icon: "server", tone: servicesTone(snap) },
      { id: "workers", label: messages.tabWorkers, icon: "cpu", tone: poolTone(snap.pool.state) },
      { id: "folders", label: messages.tabFolders, icon: "folder", tone: foldersTone(snap) },
      { id: "firstRun", label: messages.firstRunTitle, icon: "download", tone: firstRunTone(snap.firstRun) },
      { id: "technical", label: messages.tabTechnical, icon: "terminal", tone: null },
    ];
  });

  interface OverviewRow {
    key: string;
    tab: InfraTab;
    icon: IconName;
    name: string;
    tone: Tone;
    state: string;
    detail: string;
    mono?: boolean;
  }

  /** Uma linha por componente, com o estado e o detalhe que o próprio bloco mostra na sua aba. */
  let overview = $derived.by((): OverviewRow[] => {
    if (!snap) return [];
    const docker = runtimeTone(snap.runtime.overall);
    const repo = repoTone(snap.repo.status);
    const data = dataDirTone(snap.dataDir.status);
    return [
      { key: "docker", tab: "docker", icon: "box", name: messages.sectionDocker, tone: docker, state: toneLabels[docker], detail: runtimeMessage(snap.runtime) },
      { key: "repo", tab: "folders", icon: "folder", name: messages.sectionRepo, tone: repo, state: toneLabels[repo], detail: repoMessage(snap.repo) },
      {
        key: "data",
        tab: "folders",
        icon: "folder",
        name: messages.sectionDataDir,
        tone: data,
        state: toneLabels[data],
        detail: dataOk ? snap.dataDir.path : dataDirMessage(snap.dataDir),
        mono: dataOk,
      },
      ...snap.services.map((service): OverviewRow => ({
        key: `service-${service.service}`,
        tab: "services",
        icon: SERVICE_ICONS[service.service],
        name: serviceNames[service.service],
        tone: serviceTone(service.state),
        state: serviceStateLabels[service.state],
        detail: service.address,
        mono: true,
      })),
      {
        key: "pool",
        tab: "workers",
        icon: "cpu",
        name: messages.sectionPool,
        tone: poolTone(snap.pool.state),
        state: poolStateLabels[snap.pool.state],
        detail: `${snap.pool.workers} workers · memória livre mínima ${snap.pool.minFreeMemoryMb} MB`,
      },
      {
        key: "embed-worker",
        tab: "workers",
        icon: "cpu",
        name: embedWorkerMessages.title,
        tone: embedWorkerTone(snap.embedWorker.state),
        state: embedWorkerStateLabels[snap.embedWorker.state],
        detail: snap.embedWorker.device ?? "",
      },
      ...snap.firstRun.map((step): OverviewRow => ({
        key: `step-${step.step}`,
        tab: "firstRun",
        icon: "download",
        name: stepNames[step.step],
        tone: stepTone(step.state),
        state: stepStateLabels[step.state],
        detail: "",
      })),
    ];
  });

  function selectTab(next: InfraTab): void {
    tab = next;
  }

  function handleTabKey(event: KeyboardEvent): void {
    const next = tabKeyTarget(tabs.map((item) => item.id), tab, event.key);
    if (next === null) return;
    event.preventDefault();
    tab = next;
    document.getElementById(`infra-tab-${next}`)?.focus();
  }

  // Um pedido que depende de download (imagens, modelos) destaca a etapa: a aba dela é aberta junto.
  $effect(() => {
    if (store.attention !== null) tab = "firstRun";
  });

  function toggleLog(): void {
    if (store.technicalLog === null) void store.loadTechnicalLog();
    else store.hideTechnicalLog();
  }
</script>

<section class="infra-view" aria-labelledby="infra-title">
  <header class="view-toolbar">
    <h1 id="infra-title" class="view-title">{messages.infraTitle}</h1>
    <p class="state-summary" role="status" data-tone={summaryTone}>
      <Icon name={TONE_ICONS[summaryTone]} /><span class="visually-hidden">{`${messages.navInfra}: `}</span>{summaryText(store.summary)}
    </p>
    <span class="toolbar-spacer"></span>
    {#if snap}
      <span class="toolbar-note">{messages.verifiedAt} {formatTime(snap.runtime.checkedAt)}</span>
      <button type="button" class="button" disabled={store.pending !== null} onclick={() => void store.recheck()}>
        <Icon name="refresh" />{messages.recheck}
      </button>
    {/if}
  </header>

  {#if store.readFailed}
    <p class="notice notice-warning" role="status">{messages.readError}</p>
  {/if}

  {#if store.notice}
    <div
      bind:this={bannerElement}
      class={`notice ${store.notice.kind === "error" ? "notice-error" : "notice-info"} banner infra-banner`}
      role={store.notice.kind === "error" ? "alert" : "status"}
    >
      <span>{store.notice.text}</span>
      <button type="button" class="button button-small" onclick={() => store.dismissNotice()}>
        {messages.dismissNotice}
      </button>
    </div>
  {/if}

  {#if snap}
    {#if readOnly}
      <p class="notice notice-warning" role="status">{messages.readOnlyNotice}</p>
    {/if}

    <!-- Ações sempre à vista, acima das abas: iniciar e parar não dependem da aba aberta. -->
    <div class="infra-toolbar" role="group" aria-label={messages.sectionActions}>
      <button
        type="button"
        class="button action-start-stack"
        disabled={!canStartStack}
        title={stackUp ? messages.stackIsRunning : undefined}
        onclick={() => void store.startStack()}
      >
        <Icon name="play" filled class="tone-ok" />{messages.startInfra}
      </button>
      <button
        type="button"
        class="button action-stop-stack"
        disabled={!canStopStack}
        title={stackDown ? messages.stackIsStopped : undefined}
        onclick={() => void store.stopStack()}
      >
        <Icon name="stop" filled class="tone-bad" />{messages.stopInfra}
      </button>
      <span class="toolbar-separator"></span>
      <button type="button" class="button action-start-workers" disabled={!canStartWorkers} onclick={() => void store.startWorkers()}>
        <Icon name="play" filled class="tone-ok" />{poolState === "crashed" ? messages.restartWorkers : messages.startWorkers}
      </button>
      <button type="button" class="button action-stop-workers" disabled={!canStopWorkers} onclick={() => void store.stopWorkers()}>
        <Icon name="stop" filled class="tone-bad" />{messages.stopWorkers}
      </button>
      {#each activeOperations(snap) as operation (operation.kind)}
        <p role="status" aria-busy="true" class="operation-stage">
          <strong>{operationKindLabels[operation.kind]}</strong> — {operationStageMessages[operation.stage]}
        </p>
      {/each}
      {#if store.pending !== null && activeOperations(snap).length === 0}
        <p role="status" aria-busy="true" class="operation-working">{messages.working}</p>
      {/if}
    </div>

    <div class="tabs infra-tabs" role="tablist" aria-label={messages.infraTabsLabel}>
      {#each tabs as item (item.id)}
        <button
          type="button"
          class="tab"
          role="tab"
          id={`infra-tab-${item.id}`}
          aria-selected={tab === item.id}
          aria-controls={`infra-panel-${item.id}`}
          tabindex={tab === item.id ? 0 : -1}
          onclick={() => selectTab(item.id)}
          onkeydown={handleTabKey}
        >
          <Icon name={item.icon} />{item.label}
          {#if item.tone}
            <span class="tab-mark" data-tone={item.tone} title={toneLabels[item.tone]}>
              <Icon name={TONE_ICONS[item.tone]} small /><span class="visually-hidden">{toneLabels[item.tone]}</span>
            </span>
          {/if}
        </button>
      {/each}
    </div>

    <div class="view-scroll">
      <div class="infra-panel" role="tabpanel" id="infra-panel-overview" aria-labelledby="infra-tab-overview" hidden={tab !== "overview"}>
        <p class="infra-muted">{messages.infraIntro}</p>
        {#if snap.pool.state === "crashed" && snap.pool.reason}
          <div class="notice overview-alert">
            <Icon name="statusFailed" class="tone-bad" />
            <div class="overview-alert-body">
              <strong>{messages.sectionPool}: {poolStateLabels[snap.pool.state]}</strong>
              <p>{workerExitReasonMessages[snap.pool.reason]}</p>
            </div>
            <button type="button" class="button" onclick={() => selectTab("workers")}>{messages.tabWorkers}</button>
          </div>
        {/if}
        {#if snap.embedWorker.state === "crashed" && snap.embedWorker.exitReason}
          <div class="notice overview-alert">
            <Icon name="statusFailed" class="tone-bad" />
            <div class="overview-alert-body">
              <strong>{embedWorkerMessages.title}: {embedWorkerStateLabels[snap.embedWorker.state]}</strong>
              <p>{embedExitReasonMessages[snap.embedWorker.exitReason]}</p>
            </div>
            <button type="button" class="button" onclick={() => selectTab("workers")}>{messages.tabWorkers}</button>
          </div>
        {/if}
        <div class="overview-table">
          <div class="overview-columns" aria-hidden="true">
            <span>{messages.columnComponent}</span><span>{messages.columnState}</span><span>{messages.columnDetail}</span><span></span>
          </div>
          {#each overview as row (row.key)}
            <div class="overview-row" data-overview={row.key}>
              <button type="button" class="overview-open" onclick={() => selectTab(row.tab)}>
                <Icon name={row.icon} /><span class="tree-name">{row.name}</span>
              </button>
              <span class="overview-state" data-tone={row.tone}><Icon name={TONE_ICONS[row.tone]} />{row.state}</span>
              <span class="overview-detail" class:path-text={row.mono} title={row.detail}>{row.detail}</span>
              <span aria-hidden="true"><Icon name="chevronRight" small class="tone-idle" /></span>
            </div>
          {/each}
        </div>
      </div>

      <div class="infra-panel" role="tabpanel" id="infra-panel-docker" aria-labelledby="infra-tab-docker" hidden={tab !== "docker"}>
        <section class="infra-section" aria-labelledby="sec-docker">
          <h2 id="sec-docker">{messages.sectionDocker}</h2>
          <p role="status" class="runtime-message">{runtimeMessage(snap.runtime)}</p>
          <!-- Com o `docker` recusado não há como saber o estado de cada runtime: a lista diria "parado". -->
          {#if snap.runtime.overall !== "dockerUntrusted"}
            <ul class="plain-list">
              {#each snap.runtime.runtimes as entry (entry.kind)}
                <li class="infra-row" aria-label={`${runtimeNames[entry.kind]}: ${runtimeStateLabels[entry.state]}`}>
                  <span class="infra-name"><Icon name="box" />{runtimeNames[entry.kind]}</span>
                  <span class="state-pill" data-state={entry.state === "running" ? "healthy" : entry.state === "stopped" ? "starting" : "stopped"}>
                    <Icon name={TONE_ICONS[runtimeEntryTone(entry.state)]} />{runtimeStateLabels[entry.state]}
                  </span>
                </li>
              {/each}
            </ul>
          {/if}
          {#if snap.runtime.overall === "noRuntime" || snap.runtime.overall === "composeMissing"}
            <div class="infra-actions">
              <button type="button" class="button" onclick={() => onOpenGuide(null)}>{messages.openGuide}</button>
            </div>
          {:else if snap.runtime.overall === "stopped" && stoppedRuntime}
            <div class="infra-actions">
              <button type="button" class="button" onclick={() => onOpenGuide({ runtime: stoppedRuntime.kind, step: "start" })}>
                {messages.showStartSteps}
              </button>
            </div>
          {/if}
        </section>
      </div>

      <div class="infra-panel" role="tabpanel" id="infra-panel-services" aria-labelledby="infra-tab-services" hidden={tab !== "services"}>
        <section class="infra-section" aria-labelledby="sec-services">
          <h2 id="sec-services">{messages.sectionServices}</h2>
          <ul class="plain-list">
            {#each snap.services as service (service.service)}
              <li class="infra-row service-row" data-service={service.service} aria-label={serviceAriaLabel(service.service, service.state)}>
                <span class="infra-name"><Icon name={SERVICE_ICONS[service.service]} />{serviceNames[service.service]}</span>
                <span class="state-pill" data-state={service.state} role="status"><Icon name={TONE_ICONS[serviceTone(service.state)]} />{serviceStateLabels[service.state]}</span>
                <span class="infra-muted">
                  {messages.addressLabel}: <code>{service.address}</code> · {messages.verifiedAt} {formatTime(service.checkedAt)}
                </span>
              </li>
            {/each}
          </ul>
          {#if snap.consumerConnected === false}
            <p class="notice notice-warning consumer-warning" role="status">
              <strong>{messages.consumerStopped}.</strong> {messages.consumerStoppedHint}
            </p>
          {/if}
        </section>
      </div>

      <div class="infra-panel" role="tabpanel" id="infra-panel-workers" aria-labelledby="infra-tab-workers" hidden={tab !== "workers"}>
        <div class="infra-columns">
          <section class="infra-section" aria-labelledby="sec-pool">
            <h2 id="sec-pool">{messages.sectionPool}</h2>
            <div class="infra-row">
              <span class="state-pill pool-state" data-state={snap.pool.state} role="status"><Icon name={TONE_ICONS[poolTone(snap.pool.state)]} />{poolStateLabels[snap.pool.state]}</span>
              <span class="infra-muted">{snap.pool.workers} workers · memória livre mínima {snap.pool.minFreeMemoryMb} MB</span>
            </div>
            {#if snap.pool.state === "stopping"}
              <p role="status" class="pool-closing">{messages.poolClosing}</p>
            {/if}
            {#if snap.pool.state === "crashed" && snap.pool.reason}
              <p class="notice notice-error pool-reason" role="status">{workerExitReasonMessages[snap.pool.reason]}</p>
            {/if}
            {#if snap.pool.memoryWarning}
              <p class="notice notice-warning" role="status">{messages.poolMemoryWarning}</p>
            {/if}
            {#if snap.pool.state === "orphanFound"}
              <div class="notice notice-warning orphan-offer" role="group" aria-label={messages.poolOrphanFound}>
                <p>{messages.poolOrphanFound}</p>
                <div class="infra-actions">
                  <button type="button" class="button" disabled={readOnly || working} onclick={() => void store.resolvePreviousPool("stop")}>
                    {messages.poolStop}
                  </button>
                  <button type="button" class="button" disabled={readOnly || working} onclick={() => void store.resolvePreviousPool("keep")}>
                    {messages.poolKeep}
                  </button>
                </div>
              </div>
            {/if}
            {#if snap.pool.adopted}
              <p class="infra-muted">{messages.poolAdopted}</p>
            {/if}
            <div class="infra-actions">
              <button type="button" class="button" onclick={onOpenSettings}><Icon name="sliders" />{messages.changeInSettings}</button>
            </div>
          </section>

          <!-- As mensagens dos workers ficam sempre à vista, como um console. -->
          <section class="infra-section" aria-labelledby="sec-worker-lines">
            <h2 id="sec-worker-lines">{messages.workerLinesTitle}</h2>
            {#if snap.pool.lines.length > 0}
              <pre class="technical-log worker-lines" aria-label={messages.workerLinesTitle}>{snap.pool.lines.join("\n")}</pre>
            {:else}
              <p class="infra-muted">{messages.noWorkerLines}</p>
            {/if}
          </section>
        </div>
        <EmbedWorkerSection
          {store}
          worker={snap.embedWorker}
          {readOnly}
          {repoOk}
          {working}
          modelsStep={snap.firstRun.find((step) => step.step === "indexModels")}
          onOpenFirstRun={() => selectTab("firstRun")}
        />
      </div>

      <div class="infra-panel" role="tabpanel" id="infra-panel-folders" aria-labelledby="infra-tab-folders" hidden={tab !== "folders"}>
        <div class="infra-columns">
          <section class="infra-section" aria-labelledby="sec-repo">
            <h2 id="sec-repo">{messages.sectionRepo}</h2>
            <p class="repo-message" role={repoOk ? undefined : "status"}>{repoMessage(snap.repo)}</p>
            <div class="infra-actions">
              <button type="button" class="button" onclick={onOpenSettings}>{messages.navSettings}</button>
            </div>
          </section>

          <section class="infra-section" aria-labelledby="sec-data">
            <h2 id="sec-data">{messages.sectionDataDir}</h2>
            <p class="path-text">{snap.dataDir.path}</p>
            <p class="data-dir-message" role={dataOk ? undefined : "status"}>{dataDirMessage(snap.dataDir)}</p>
          </section>
        </div>
      </div>

      <div class="infra-panel" role="tabpanel" id="infra-panel-firstRun" aria-labelledby="infra-tab-firstRun" hidden={tab !== "firstRun"}>
        <FirstRunList {store} steps={snap.firstRun} {readOnly} />
      </div>

      <div class="infra-panel" role="tabpanel" id="infra-panel-technical" aria-labelledby="infra-tab-technical" hidden={tab !== "technical"}>
        <section class="infra-section" aria-labelledby="sec-technical">
          <h2 id="sec-technical">{messages.technicalLabel}</h2>
          {#if hasOperationInfo}
            <div class="infra-actions">
              <button type="button" class="button button-small" aria-expanded={store.technicalLog !== null} onclick={toggleLog}>
                {store.technicalLog === null ? messages.showTechnical : messages.hideTechnical}
              </button>
            </div>
            {#if store.technicalLog !== null}
              {#if store.technicalLog.length > 0}
                <pre class="technical-log operation-log" aria-label={messages.technicalLabel}>{store.technicalLog.join("\n")}</pre>
              {:else}
                <p class="infra-muted">{messages.noTechnical}</p>
              {/if}
            {/if}
          {:else}
            <p class="infra-muted">{messages.technicalEmpty}</p>
          {/if}
        </section>
      </div>
    </div>
  {:else}
    <p role="status" aria-busy="true" class="notice">{messages.checking}</p>
  {/if}
</section>
