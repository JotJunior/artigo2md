<script lang="ts">
  // Saída do app com o túnel ligado ou sem confirmação do estado (feature desktop-sharing, tarefa 7.2; FR-013, FR-042; US2-8, US2-9). Sempre montado
  // pelo `App.svelte`: registra o canal da pergunta (`sharing_exit_watch`) ao montar. O núcleo (`sharing/exit.rs`) decide
  // quando perguntar e o que fazer; aqui só se mostra a pergunta (padrão "Desligar e sair") e se envia a escolha. Falha ao
  // desligar mostra o comando manual com "Tentar de novo" e "Sair assim mesmo". Fechar sem escolher (Esc, clique fora,
  // botão de fechar) vale "Cancelar" nos dois tipos de pergunta e nada é desligado nem encerrado. Sem o canal (falha ao
  // registrar), o núcleo usa o diálogo nativo.
  import { onMount } from "svelte";
  import { dialogFocus } from "../lib/dialog-focus";
  import { messages } from "../lib/messages";
  import * as sharingApi from "../lib/sharing";
  import type { ExitChoice, ExitPrompt } from "../lib/types";
  import Icon from "./Icon.svelte";

  interface Props {
    watch?: (onPrompt: (prompt: ExitPrompt) => void) => Promise<unknown> | unknown;
    decide?: (choice: ExitChoice) => Promise<unknown>;
  }

  let { watch = sharingApi.sharingExitWatch, decide = sharingApi.sharingExitDecide }: Props = $props();

  let prompt = $state<ExitPrompt | null>(null);
  /** Escolha enviada e à espera do núcleo (desligando ou enviando): as opções ficam travadas. */
  let working = $state(false);
  /** Desligamento em curso: só uma nova pergunta (falha) ou o encerramento do app tira daqui. */
  let stopping = $state(false);
  let failure = $state<string | null>(null);
  let copyFailed = $state(false);
  let primaryButton = $state<HTMLButtonElement | null>(null);
  /** Conta as perguntas recebidas: uma nova pergunta que chega antes da resposta do envio vale mais que ela. */
  let promptSerial = 0;

  onMount(() => {
    try {
      Promise.resolve(
        watch((next) => {
          promptSerial += 1;
          prompt = next;
          working = false;
          stopping = false;
          failure = null;
          copyFailed = false;
        }),
      ).catch(() => undefined);
    } catch {
      // Sem o canal, o núcleo pergunta pelo diálogo nativo.
    }
  });

  // Foco inicial no padrão de cada pergunta ("Desligar e sair" / "Tentar de novo").
  $effect(() => {
    if (prompt !== null && !working && primaryButton !== null) primaryButton.focus();
  });

  async function send(choice: ExitChoice): Promise<void> {
    if (working) return;
    working = true;
    failure = null;
    const serial = promptSerial;
    try {
      await decide(choice);
    } catch {
      if (serial !== promptSerial) return;
      working = false;
      failure = messages.exitDecideFailed;
      return;
    }
    if (serial !== promptSerial) return;
    if (choice === "stopAndExit" || choice === "retry") {
      stopping = true;
      return;
    }
    // Sair (com ou sem desligar) ou cancelar: o núcleo segue sozinho.
    prompt = null;
    working = false;
  }

  /** Fechar sem escolher vale "Cancelar"; com o desligamento em curso não há o que cancelar. */
  function requestClose(): void {
    if (working || stopping) return;
    void send("cancel");
  }

  function backdropClick(event: MouseEvent): void {
    if (event.target === event.currentTarget) requestClose();
  }

  async function copy(value: string): Promise<void> {
    copyFailed = false;
    try {
      await navigator.clipboard.writeText(value);
    } catch {
      copyFailed = true;
    }
  }
</script>

{#if prompt !== null}
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
  <div class="dialog-backdrop" onclick={backdropClick}>
    <div
      class="dialog exit-dialog"
      role="dialog"
      aria-modal="true"
      aria-labelledby="exit-title"
      aria-busy={working || stopping}
      use:dialogFocus={{ onClose: requestClose }}
    >
      <div class="dialog-heading">
        <h2 id="exit-title">{prompt.kind === "ask" ? messages.exitAskTitle : prompt.kind === "askUnconfirmed" ? messages.exitUnconfirmedTitle : messages.exitFailedTitle}</h2>
        <button
          type="button"
          class="icon-button icon-button-small dialog-close"
          aria-label={messages.close}
          title={messages.close}
          disabled={working || stopping}
          onclick={requestClose}
        >
          <Icon name="close" small />
        </button>
      </div>

      {#if prompt.kind === "ask" || prompt.kind === "askUnconfirmed"}
        <p>{prompt.kind === "ask" ? messages.exitAskText : messages.exitUnconfirmedText}</p>
        <p class="field-hint">{messages.exitKeepsOnNote}</p>
      {:else}
        {#if prompt.manualCommand !== null}
          <p>{messages.exitFailedText}</p>
          <code class="manual-command">{prompt.manualCommand}</code>
          <div>
            <button type="button" class="button button-small" onclick={() => void copy(prompt?.manualCommand ?? "")}>{messages.sharingCopy}</button>
            {#if copyFailed}<span class="field-error">{messages.tokenRevealCopyFailed}</span>{/if}
          </div>
        {:else}
          <p>{messages.exitFailedNoCommand}</p>
        {/if}
      {/if}

      {#if stopping}
        <p role="status">{messages.exitStopping}</p>
      {/if}
      {#if failure}
        <p class="notice notice-error" role="alert">{failure}</p>
      {/if}

      <div class="dialog-actions">
        {#if prompt.kind === "ask" || prompt.kind === "askUnconfirmed"}
          <button type="button" class="button" disabled={working || stopping} onclick={() => void send("cancel")}>{messages.cancel}</button>
          <button type="button" class="button" disabled={working || stopping} onclick={() => void send("exitWithoutStopping")}>{messages.exitWithoutStopping}</button>
          <button type="button" class="button button-primary" bind:this={primaryButton} disabled={working || stopping} onclick={() => void send("stopAndExit")}>{messages.exitStopAndExit}</button>
        {:else}
          <button type="button" class="button" disabled={working || stopping} onclick={() => void send("exitAnyway")}>{messages.exitAnyway}</button>
          <button type="button" class="button button-primary" bind:this={primaryButton} disabled={working || stopping} onclick={() => void send("retry")}>{messages.exitRetry}</button>
        {/if}
      </div>
    </div>
  </div>
{/if}
