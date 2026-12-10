<script lang="ts">
  // Formulário de emissão de token (feature desktop-sharing, tarefa 6.1; FR-018, FR-019, FR-023, FR-041d; US1-1, US1-3,
  // US1-8). Rótulo, projetos ativos, validade e teto são obrigatórios; validade e teto NÃO têm valor sugerido (a escolha é
  // do dono) e nenhum limite superior é fixado aqui (FR-019): a recusa da API o define e o formulário só cita o campo.
  // A resposta da emissão (que traz o valor do token) vai direto a `onIssued` e não fica neste componente (FR-020).
  import { messages } from "../lib/messages";
  import { plainText, TEXT_LIMITS } from "../lib/plain-text";
  import { issueRefusal } from "../lib/token-errors";
  import {
    checkCostCap,
    checkExpiry,
    checkLabel,
    timeZoneNote,
    uniqueProjectIds,
    type IssueField,
  } from "../lib/token-input";
  import { PROJECT_STATUS_ACTIVE, type IssuedToken, type IssueTokenInput, type ProjectSummary } from "../lib/types";

  interface Props {
    /** Projetos para escolher (`null` enquanto carregam); só os ativos entram, sem repetição. */
    projects: ProjectSummary[] | null;
    /** A leitura dos projetos falhou. */
    projectsError?: boolean;
    onRetryProjects?: () => void;
    /** Emite o token (chamada à API); rejeita com `AppError`. */
    issue: (input: IssueTokenInput) => Promise<IssuedToken>;
    /** Recebe a resposta com o valor do token; o formulário não a guarda. */
    onIssued: (issued: IssuedToken) => void;
    onCancel: () => void;
    onOpenProjects: () => void;
    /** Relógio (só para testes). */
    now?: () => Date;
  }

  let { projects, projectsError = false, onRetryProjects, issue, onIssued, onCancel, onOpenProjects, now = () => new Date() }: Props = $props();

  let label = $state("");
  let expires = $state("");
  let cap = $state("");
  let selected = $state<number[]>([]);
  let errors = $state<Partial<Record<IssueField, string>>>({});
  let notice = $state<string | null>(null);
  let busy = $state(false);

  let activeProjects = $derived.by(() => {
    const seen = new Set<number>();
    const list: ProjectSummary[] = [];
    for (const project of projects ?? []) {
      if (project.status !== PROJECT_STATUS_ACTIVE || seen.has(project.id)) continue;
      seen.add(project.id);
      list.push(project);
    }
    return list;
  });
  let noProject = $derived(projects !== null && !projectsError && activeProjects.length === 0);
  let canSubmit = $derived(!busy && projects !== null && !projectsError && activeProjects.length > 0);
  let zone = $derived(timeZoneNote(now()));
  let messageList = $derived([...Object.values(errors), ...(notice === null ? [] : [notice])]);

  const LABEL_PROBLEMS = {
    empty: messages.tokenErrLabelEmpty,
    length: messages.tokenErrLabelLength,
    control: messages.tokenErrLabelControl,
  } as const;
  const EXPIRY_PROBLEMS = {
    empty: messages.tokenErrExpiresEmpty,
    invalid: messages.tokenErrExpiresInvalid,
    past: messages.tokenErrExpiresPast,
  } as const;
  const COST_PROBLEMS = {
    empty: messages.tokenErrCostEmpty,
    format: messages.tokenErrCostFormat,
    thousands: messages.tokenErrCostThousands,
    zero: messages.tokenErrCostZero,
  } as const;

  function clear(field: IssueField): void {
    if (errors[field] === undefined && notice === null) return;
    const { [field]: _removed, ...rest } = errors;
    errors = rest;
    notice = null;
  }

  function toggle(id: number, checked: boolean): void {
    selected = checked ? uniqueProjectIds([...selected, id]) : selected.filter((item) => item !== id);
    clear("projectIds");
  }

  /** Confere o que dá para conferir antes de enviar; devolve a entrada pronta ou `null` com os erros mostrados. */
  function build(): IssueTokenInput | null {
    const found: Partial<Record<IssueField, string>> = {};
    const labelCheck = checkLabel(label);
    if (!labelCheck.ok) found.label = LABEL_PROBLEMS[labelCheck.problem];
    const ids = uniqueProjectIds(selected.filter((id) => activeProjects.some((project) => project.id === id)));
    if (ids.length === 0) found.projectIds = messages.tokenErrProjects;
    const expiry = checkExpiry(expires, now());
    if (!expiry.ok) found.expiresAt = EXPIRY_PROBLEMS[expiry.problem];
    const costCheck = checkCostCap(cap);
    if (!costCheck.ok) found.costCapUsd = COST_PROBLEMS[costCheck.problem];
    errors = found;
    notice = null;
    if (!labelCheck.ok || ids.length === 0 || !expiry.ok || !costCheck.ok) return null;
    return { label: labelCheck.value, projectIds: ids, expiresAt: expiry.value, costCapUsd: costCheck.value };
  }

  async function submit(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    if (!canSubmit) return;
    const input = build();
    if (input === null) return;
    busy = true;
    try {
      const issued = await issue(input);
      onIssued(issued);
    } catch (raw) {
      const refusal = issueRefusal(raw as Parameters<typeof issueRefusal>[0]);
      if (refusal.field === null) {
        notice = refusal.text;
        errors = {};
      } else {
        errors = { [refusal.field]: refusal.text };
        notice = null;
      }
    } finally {
      busy = false;
    }
  }

  const describedBy = (field: IssueField, hintId: string): string => (errors[field] === undefined ? hintId : `token-${field}-error ${hintId}`);
</script>

<form class="token-form" onsubmit={submit} aria-labelledby="token-form-title" aria-busy={busy}>
  <h2 id="token-form-title" class="token-form-title">{messages.tokenFormTitle}</h2>
  <p class="field-hint">{messages.tokenFormIntro}</p>

  {#if messageList.length > 0}
    <div class="notice notice-error token-form-errors" role="alert">
      <p>{messages.tokenFormErrorsTitle}</p>
      <ul>
        {#each messageList as message (message)}
          <li>{message}</li>
        {/each}
      </ul>
    </div>
  {/if}

  <div class="field">
    <label for="token-label">{messages.tokenLabelLabel}</label>
    <input
      id="token-label"
      class="text-input"
      type="text"
      autocomplete="off"
      required
      bind:value={label}
      oninput={() => clear("label")}
      disabled={busy}
      aria-invalid={errors.label === undefined ? undefined : "true"}
      aria-describedby={describedBy("label", "token-label-hint")}
    />
    {#if errors.label}<p id="token-label-error" class="field-error">{errors.label}</p>{/if}
    <p id="token-label-hint" class="field-hint">{messages.tokenLabelHint}</p>
  </div>

  <fieldset class="token-projects" aria-describedby={describedBy("projectIds", "token-projects-hint")}>
    <legend>{messages.tokenProjectsLegend}</legend>
    {#if projects === null && !projectsError}
      <p class="field-hint" role="status">{messages.tokenProjectsLoading}</p>
    {:else if projectsError}
      <p class="field-hint" role="alert">{messages.tokenProjectsLoadFailed}</p>
      {#if onRetryProjects}
        <button type="button" class="button button-small" onclick={onRetryProjects}>{messages.tokenProjectsRetry}</button>
      {/if}
    {:else if noProject}
      <p class="field-hint">{messages.sharingEmptyNoActiveProject}</p>
      <button type="button" class="button button-small" onclick={onOpenProjects}>{messages.sharingEmptyNoActiveProjectAction}</button>
    {:else}
      <ul class="token-project-list">
        {#each activeProjects as project (project.id)}
          <li>
            <label>
              <input
                type="checkbox"
                name="token-project"
                value={project.id}
                checked={selected.includes(project.id)}
                disabled={busy}
                onchange={(event) => toggle(project.id, event.currentTarget.checked)}
              />
              <span>{plainText(project.name, TEXT_LIMITS.label)}</span>
            </label>
          </li>
        {/each}
      </ul>
    {/if}
    {#if errors.projectIds}<p id="token-projectIds-error" class="field-error">{errors.projectIds}</p>{/if}
    <p id="token-projects-hint" class="field-hint">{messages.tokenProjectsHint}</p>
  </fieldset>

  <div class="field">
    <label for="token-expires">{messages.tokenExpiresLabel}</label>
    <input
      id="token-expires"
      class="text-input"
      type="datetime-local"
      required
      bind:value={expires}
      oninput={() => clear("expiresAt")}
      disabled={busy}
      aria-invalid={errors.expiresAt === undefined ? undefined : "true"}
      aria-describedby={describedBy("expiresAt", "token-expires-hint")}
    />
    {#if errors.expiresAt}<p id="token-expiresAt-error" class="field-error">{errors.expiresAt}</p>{/if}
    <p id="token-expires-hint" class="field-hint">{messages.tokenExpiresZone}: {zone}. {messages.tokenExpiresHint}</p>
  </div>

  <div class="field">
    <label for="token-cost-cap">{messages.tokenCostCapLabel}</label>
    <input
      id="token-cost-cap"
      class="text-input"
      type="text"
      inputmode="decimal"
      autocomplete="off"
      required
      bind:value={cap}
      oninput={() => clear("costCapUsd")}
      disabled={busy}
      aria-invalid={errors.costCapUsd === undefined ? undefined : "true"}
      aria-describedby={describedBy("costCapUsd", "token-cost-cap-hint")}
    />
    {#if errors.costCapUsd}<p id="token-costCapUsd-error" class="field-error">{errors.costCapUsd}</p>{/if}
    <p id="token-cost-cap-hint" class="field-hint">{messages.tokenCostCapHint}</p>
  </div>

  <div class="dialog-actions token-form-actions">
    <button type="button" class="button" onclick={onCancel}>{messages.cancel}</button>
    <button type="submit" class="button button-primary" disabled={!canSubmit}>{busy ? messages.tokenIssuing : messages.tokenIssue}</button>
  </div>
</form>
