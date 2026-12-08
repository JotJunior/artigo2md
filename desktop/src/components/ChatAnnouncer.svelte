<script lang="ts">
  // Região única `aria-live="polite"` da aba (decisão 1.5.5): anuncia início e fim da resposta, cada rodada de
  // ferramenta, erro e avisos do servidor (uma vez por mensagem). Nunca a cada `text_delta` e nunca repete o texto da
  // resposta. Só observa a conversa selecionada; o indicador da barra de status cobre as demais.
  import type { ConversationView } from "../lib/chat.svelte";
  import { chatErrorMessage } from "../lib/chat";
  import { chatToolRoundText, messages } from "../lib/messages";
  import { plainText, TEXT_LIMITS } from "../lib/plain-text";

  interface Props {
    view: ConversationView | null;
  }

  let { view }: Props = $props();

  let text = $state("");
  let observed: number | null = null;
  let lastPhase = "idle";
  let lastRound: number | null = null;
  const announcedNotices = new Set<number>();

  // Mudança de estado de proposta (decisão 1.5.5): anuncia o texto de cada decisão uma vez; trocar de conversa não anuncia.
  let proposalView: number | null = null;
  let lastProposalSerial = 0;
  $effect(() => {
    if (view === null) {
      proposalView = null;
      return;
    }
    const announcement = view.proposalAnnouncement;
    if (proposalView !== view.id) {
      proposalView = view.id;
      lastProposalSerial = announcement?.serial ?? 0;
      return;
    }
    if (announcement !== null && announcement.serial !== lastProposalSerial) {
      lastProposalSerial = announcement.serial;
      text = announcement.phrase;
    }
  });

  const running = (value: string): boolean => value === "sending" || value === "streaming" || value === "finishing";

  $effect(() => {
    if (view === null) {
      observed = null;
      return;
    }
    const phase = view.phase;
    const round = view.live?.tool_round ?? null;
    const last = view.messages.at(-1);
    const error = view.lastError;

    // Outra conversa: só toma como referência o estado de agora, sem anunciar o que já aconteceu.
    if (observed !== view.id) {
      observed = view.id;
      lastPhase = phase;
      lastRound = round;
      return;
    }

    let next: string | null = null;
    let finished = false;
    if (phase === "streaming" && lastPhase !== "streaming" && lastPhase !== "finishing") {
      next = messages.chatAnnouncementStarted;
    } else if (round !== null && round !== lastRound) {
      next = chatToolRoundText(round);
    } else if (phase === "error" && lastPhase !== "error") {
      next = error === null ? messages.chatAnnouncementFailed : `${messages.chatAnnouncementFailed} ${plainText(chatErrorMessage(error), TEXT_LIMITS.label)}`;
    } else if (phase === "idle" && running(lastPhase)) {
      finished = true;
      if (last !== undefined && last.role === "assistant" && last.status === "interrupted") next = messages.chatAnnouncementStopped;
      else if (last !== undefined && last.role === "assistant" && (last.status === "error" || last.status === "incomplete")) {
        next = `${messages.chatAnnouncementFailed} ${plainText(last.error?.message, TEXT_LIMITS.label)}`.trim();
      } else next = messages.chatAnnouncementFinished;
    }

    // Avisos do servidor: uma vez por mensagem (FR-016), junto do anúncio de fim da resposta.
    if (finished && last !== undefined && last.role === "assistant" && !announcedNotices.has(last.id)) {
      const notices = last.notices ?? [];
      if (notices.length > 0) {
        announcedNotices.add(last.id);
        next = `${next ?? ""} ${notices.map((n) => plainText(n.message, TEXT_LIMITS.label)).join(" ")}`.trim();
      }
    }
    if (next !== null) text = next;
    lastPhase = phase;
    lastRound = round;
  });
</script>

<div class="visually-hidden" role="status" aria-live="polite" aria-atomic="true" data-testid="chat-announcer">{text}</div>
