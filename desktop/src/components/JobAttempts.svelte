<script lang="ts">
  import { formatReceived, formatScore, formatSeconds, processingMessages as t } from "../lib/processing-messages";
  import type { AttemptView } from "../lib/processing-types";

  interface Props {
    attempts: AttemptView[];
  }

  let { attempts }: Props = $props();

  /** Ordem de `position` (a API já envia assim; a ordenação local não depende disso). */
  let ordered = $derived([...attempts].sort((a, b) => a.position - b.position));
</script>

{#if ordered.length === 0}
  <p class="field-hint">{t.noAttemptsYet}</p>
{:else}
  <ol class="attempt-list" aria-label={t.attemptsTitle}>
    {#each ordered as attempt (attempt.position)}
      <li class="attempt">
        <p>
          <strong>{t.attemptLabel} {attempt.position}</strong> · {t.engineUsedLabel}: {attempt.engine} · {t.durationLabel}:
          <span title={String(attempt.seconds)}>{formatSeconds(attempt.seconds)}</span>
        </p>
        {#if attempt.quality}
          <p>
            {t.scoreLabel}: <span class="attempt-score" title={String(attempt.quality.score)}>{formatScore(attempt.quality.score)}</span>
            · <span class="attempt-accepted" data-accepted={attempt.quality.accepted}>
              <span aria-hidden="true">{attempt.quality.accepted ? "✓" : "✗"}</span>
              {attempt.quality.accepted ? t.accepted : t.notAccepted}
            </span>
          </p>
          <p class="field-hint">
            {t.tablesLabel}: {formatReceived(attempt.quality.tablesFound)}/{formatReceived(attempt.quality.tablesExpected)} ·
            {t.charsPerPageLabel}: {formatReceived(attempt.quality.charsPerPage)}
          </p>
          {#if attempt.quality.issues.length > 0}
            <ul class="monitor-warnings" aria-label={t.warningsLabel}>
              {#each attempt.quality.issues as issue, index (index)}
                <li><span aria-hidden="true">⚠</span> {issue}</li>
              {/each}
            </ul>
          {/if}
        {:else}
          <p class="field-hint">{t.noQuality}</p>
        {/if}
        {#if attempt.error}<p class="attempt-error">{t.errorLabel}: {attempt.error}</p>{/if}
      </li>
    {/each}
  </ol>
{/if}
