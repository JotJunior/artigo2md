<script lang="ts">
  // Aba "Tokens" da área "Compartilhamento" (feature desktop-sharing, tarefas 6.1 a 6.3): emissão de token, janela do
  // valor (uma única vez) e lista. A gestão só abre com a API saudável; sem ela mostra o motivo em português (FR-037).
  // O valor do token emitido fica SÓ no estado local deste painel enquanto a janela está aberta e é descartado ao fechá-la
  // (FR-020): nunca vai ao store, a armazenamento, a configurações nem a log.
  import { untrack } from "svelte";
  import * as api from "../lib/api";
  import { messages } from "../lib/messages";
  import type { SharingStore } from "../lib/sharing.svelte";
  import { apiHealthy } from "../lib/sharing-status";
  import type { InfraSnapshot, IssuedToken, IssueTokenInput, ProjectSummary } from "../lib/types";
  import TokenIssueForm from "./TokenIssueForm.svelte";
  import TokenList from "./TokenList.svelte";
  import TokenRevealDialog from "./TokenRevealDialog.svelte";

  interface Props {
    store: SharingStore;
    snapshot: InfraSnapshot | null;
    /** Leva a "Projetos" (atalho do estado vazio da emissão, FR-041d). */
    onOpenProjects: () => void;
    /** Leva ao painel de infraestrutura (atalho do motivo). */
    onOpenInfra: () => void;
    /** A aba está à vista: ao voltar a ela a lista é relida (o estado de um token só muda na leitura seguinte). */
    active?: boolean;
    /** Leva ao registro de acessos do token. */
    onShowRecords?: (tokenId: number) => void;
    /** Só para testes: leitura dos projetos (`true` inclui os arquivados). */
    loadProjects?: (includeArchived: boolean) => Promise<ProjectSummary[]>;
    /** Só para testes: relógio. */
    now?: () => Date;
  }

  let { store, snapshot, onOpenProjects, onOpenInfra, active = true, onShowRecords = () => {}, loadProjects = (includeArchived) => api.listProjects(includeArchived), now }: Props = $props();

  let apiReady = $derived(apiHealthy(snapshot));

  let formOpen = $state(false);
  let projects = $state.raw<ProjectSummary[] | null>(null);
  let projectsError = $state(false);
  /** Valor do token recém-emitido; `null` com a janela fechada. Nenhum outro lugar o guarda. */
  let revealed = $state<string | null>(null);

  // Primeira leitura da lista assim que a API está no ar.
  $effect(() => {
    if (!apiReady) return;
    untrack(() => {
      if (!store.loaded && !store.loading) {
        void store.loadTokens();
        void readProjectNames();
      }
    });
  });

  // Nomes de todos os projetos (inclusive arquivados) para a lista; falha deixa `null` e a lista diz "indisponível".
  let projectNames = $state.raw<ReadonlyMap<number, string> | null>(null);

  async function readProjectNames(): Promise<void> {
    try {
      const all = await loadProjects(true);
      projectNames = new Map(all.map((project) => [project.id, project.name]));
    } catch {
      projectNames = null;
    }
  }

  // Ao voltar para a aba com a lista já lida, relê (estado e expiração vêm da API); a primeira leitura é a do efeito acima.
  let wasActive = false;
  $effect(() => {
    const now = active;
    untrack(() => {
      if (now && !wasActive && apiReady && store.loaded) {
        void store.loadTokens();
        void readProjectNames();
      }
      wasActive = now;
    });
  });

  async function readProjects(): Promise<void> {
    projects = null;
    projectsError = false;
    try {
      projects = await loadProjects(false);
    } catch {
      projectsError = true;
    }
  }

  function openForm(): void {
    formOpen = true;
    void readProjects();
  }

  const issue = (input: IssueTokenInput): Promise<IssuedToken> => store.issueToken(input);

  function handleIssued(issued: IssuedToken): void {
    revealed = issued.token;
    formOpen = false;
  }
</script>

<section class="tokens-panel" aria-labelledby="tokens-title">
  <div class="tokens-toolbar">
    <h2 id="tokens-title" class="sharing-panel-title">{messages.sharingTabTokens}</h2>
    <button type="button" class="button button-primary" disabled={!apiReady || formOpen} onclick={openForm}>{messages.tokenNew}</button>
  </div>

  {#if !apiReady}
    <p class="notice notice-warning" role="status">
      {messages.tokensNeedApi}
      <button type="button" class="button button-small" onclick={onOpenInfra}>{messages.sharingOpenInfra}</button>
    </p>
  {/if}

  {#if formOpen}
    <TokenIssueForm
      {projects}
      {projectsError}
      onRetryProjects={() => void readProjects()}
      {issue}
      onIssued={handleIssued}
      onCancel={() => (formOpen = false)}
      {onOpenProjects}
      {now}
    />
  {/if}

  {#if apiReady}
    <TokenList {store} {projectNames} onNew={openForm} {onShowRecords} />
  {/if}
</section>

{#if revealed !== null}
  <TokenRevealDialog value={revealed} onClose={() => (revealed = null)} />
{/if}
