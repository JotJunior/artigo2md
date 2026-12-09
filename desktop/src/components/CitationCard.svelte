<script lang="ts">
  // Cartão de uma referência da resposta (FR-023 a FR-028; decisões 1.2.3 e 1.5.4). `verified` quer dizer só que a `ref`
  // aponta para um trecho recuperado nesta conversa: o cartão mostra o trecho junto para a pessoa conferir e nunca o
  // apresenta como "fato confirmado". `unverified` (sem trecho) ganha forma, texto e borda próprios. Todo texto do
  // documento passa por `PlainText`. "Abrir PDF" só aparece para referência encontrada e com o arquivo no disco
  // (`document_pdf_probe.available`); o painel abre ao lado da conversa, sem nova aba nem janela (FR-024, FR-033, FR-034).
  import { documentPdfProbe, type Citation, type PdfProbe } from "../lib/chat";
  import { citationCardId, passagePageLabel, passageWarnings } from "../lib/chat-format";
  import { messages } from "../lib/messages";
  import { TEXT_LIMITS } from "../lib/plain-text";
  import Icon from "./Icon.svelte";
  import PlainText from "./PlainText.svelte";

  interface Props {
    citation: Citation;
    /** `id` da mensagem: compõe o `id` do cartão, alvo do foco da marca inline. */
    messageId: number;
    /** `false` quando nenhuma marca inline aponta para este cartão (posição inválida ou sobreposta). */
    placed: boolean;
    /** Devolve o foco à marca inline que levou até aqui (decisão 1.5.4); ausente quando não há marca. */
    onBack?: () => void;
    /** Abre o PDF do trecho no painel ao lado. Sem ele o cartão não oferece "Abrir PDF" (nem consulta o arquivo). */
    onOpenPdf?: (passage: NonNullable<Citation["passage"]>) => void;
    /** Injetável só nos testes. */
    probe?: (documentId: number) => Promise<PdfProbe>;
  }

  let { citation, messageId, placed, onBack, onOpenPdf, probe = documentPdfProbe }: Props = $props();

  // Só `verified` com trecho é "encontrada"; qualquer outra combinação é tratada como não encontrada (sem mostrar trecho).
  let passage = $derived(citation.status === "verified" ? (citation.passage ?? null) : null);
  let found = $derived(passage !== null);
  let heading = $derived(found ? messages.chatCitationVerifiedLabel : messages.chatCitationUnverifiedLabel);
  let note = $derived(found ? messages.chatCitationVerifiedNote : messages.chatCitationUnverifiedNote);
  let warnings = $derived(passage !== null ? passageWarnings(passage) : []);

  // Consulta (sem ler o arquivo) se o PDF existe no disco; qualquer falha da consulta é "indisponível", sem erro na tela.
  let pdfAvailable = $state(false);
  $effect(() => {
    const id = passage?.document_id ?? null;
    pdfAvailable = false;
    if (id === null || onOpenPdf === undefined) return;
    let live = true;
    probe(id).then(
      (result) => {
        if (live) pdfAvailable = result.available === true;
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  });
</script>

<section
  class="citation-card"
  id={citationCardId(messageId, citation.ref)}
  tabindex="-1"
  data-status={found ? "verified" : "unverified"}
  data-ref={citation.ref}
  aria-label={`Referência ${citation.ref}: ${heading}`}
>
  <header class="citation-card-head">
    <Icon name={found ? "linkSolid" : "linkBroken"} small />
    <strong>Referência {citation.ref}</strong>
    <span class="citation-card-kind">{heading}</span>
    {#if !placed}
      <span class="citation-card-unplaced">({messages.chatCitationNotPlaced})</span>
    {/if}
  </header>
  <p class="citation-card-note">{note}</p>
  {#if !placed}
    <p class="citation-card-note">{messages.chatCitationNotPlacedNote}</p>
  {/if}
  {#if passage !== null}
    <dl class="citation-card-meta">
      <dt>{messages.chatCitationDocument}</dt>
      <dd><PlainText value={passage.document_name} limit={TEXT_LIMITS.label} /></dd>
      <dt>{messages.chatCitationProject}</dt>
      <dd><PlainText value={passage.project_name} limit={TEXT_LIMITS.label} /></dd>
      <dt>{messages.chatCitationPage}</dt>
      <dd>{passagePageLabel(passage)}</dd>
    </dl>
    {#each warnings as detail (detail)}
      <p class="citation-card-warning">
        <Icon name="warning" small />
        <span>{detail}</span>
      </p>
    {/each}
    <blockquote class="citation-card-passage" aria-label={messages.chatCitationPassage}>
      <PlainText value={passage.text} limit={TEXT_LIMITS.passage} />
    </blockquote>
  {/if}
  {#if passage !== null && pdfAvailable && onOpenPdf}
    <button type="button" class="button button-small" onclick={() => onOpenPdf?.(passage)}>{messages.chatCitationOpenPdf}</button>
  {/if}
  {#if onBack}
    <button type="button" class="button button-small" onclick={onBack}>{messages.chatCitationBack}</button>
  {/if}
</section>
