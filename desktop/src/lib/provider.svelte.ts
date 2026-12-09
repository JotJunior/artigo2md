// Provedor global do assistente (feature desktop-chat, tarefa 6.1; FR-017, FR-018, FR-040; decisão 1.1.4). O provedor é uma
// configuração do app, não da conversa: trocar vale a partir da próxima pergunta e uma geração em curso mantém o
// `provider` do seu `message_started`. O Ollama só é oferecido quando o diagnóstico indica que ele está instalado; nada é
// baixado nem executado por aqui.

import {
  assistantErrorMessage,
  assistantSettingsGet,
  ollamaDiagnose,
  toAssistantError,
  type AssistantSettings,
  type OllamaDiagnosis,
} from "./assistant";
import { assistantProviderSet, type Provider, type ProviderChoice } from "./chat";
import { messages } from "./messages";

/** Recorte dos comandos que o store usa (permite um cliente falso nos testes). */
export interface ProviderClient {
  assistantSettingsGet(): Promise<AssistantSettings>;
  ollamaDiagnose(): Promise<OllamaDiagnosis>;
  assistantProviderSet(provider: Provider): Promise<ProviderChoice>;
}

const defaultClient: ProviderClient = { assistantSettingsGet, ollamaDiagnose, assistantProviderSet };

/** Nome em português do provedor; um valor que o app não conhece aparece como veio, nunca como um dos dois. */
export function providerName(provider: string | null | undefined): string {
  if (provider === "anthropic") return messages.chatProviderAnthropic;
  if (provider === "ollama") return messages.chatProviderOllama;
  return provider ?? "";
}

export class ProviderStore {
  settings = $state<AssistantSettings | null>(null);
  diagnosis = $state<OllamaDiagnosis | null>(null);
  /** Modelo remoto: vem das configurações lidas ao montar a barra e é atualizado a cada troca de provedor. */
  remoteModel = $state<string | null>(null);
  loading = $state(false);
  busy = $state(false);
  error = $state<string | null>(null);

  private attempted = false;
  private inflight: Promise<void> | null = null;
  /** Conta as trocas de provedor concluídas: uma leitura iniciada antes de uma troca não pode sobrescrevê-la (FR-017). */
  private switches = 0;

  constructor(private readonly client: ProviderClient = defaultClient) {}

  /** Lê ao montar a barra (uma falha não entra em laço de releitura: nova leitura só em `reload`, por ação da pessoa ou do app). */
  ensureLoaded(): void {
    if (this.attempted) return;
    this.attempted = true;
    void this.load();
  }

  /** `true` quando o diagnóstico existe e não diz "não instalado" nem "sem modelo" (FR-018). */
  get ollamaOffered(): boolean {
    return this.diagnosis !== null && this.diagnosis.state !== "not_installed" && this.diagnosis.state !== "running_no_models";
  }

  /** Explicação do Ollama indisponível ou ainda não pronto; `null` quando está pronto. */
  get ollamaHint(): string | null {
    if (this.diagnosis === null) return messages.chatProviderOllamaNotChecked;
    if (this.diagnosis.state === "not_installed") return messages.chatProviderOllamaNotInstalled;
    if (this.diagnosis.state === "running_no_models") return messages.chatProviderOllamaNoModel;
    return this.diagnosis.state === "ready" ? null : messages.chatProviderOllamaNotReady;
  }

  /** Modelo em uso, quando conhecido: o local e o remoto vêm das configurações (FR-017). */
  get model(): string | null {
    if (this.settings === null) return null;
    return this.settings.provider === "ollama" ? this.settings.local_model : this.remoteModel;
  }

  /**
   * Relê configurações e diagnóstico do Ollama (FR-018): ao entrar na aba "Assistente" e no "Tentar atualizar" depois de
   * uma falha. Uma leitura em andamento é reaproveitada, então chamadas seguidas não empilham leituras nem fazem laço.
   */
  reload(): Promise<void> {
    this.attempted = true;
    return this.load();
  }

  load(): Promise<void> {
    if (this.inflight !== null) return this.inflight;
    this.inflight = this.read().finally(() => {
      this.inflight = null;
    });
    return this.inflight;
  }

  private async read(): Promise<void> {
    this.loading = true;
    this.error = null;
    const switchesAtStart = this.switches;
    const [settings, diagnosis] = await Promise.allSettled([this.client.assistantSettingsGet(), this.client.ollamaDiagnose()]);
    if (settings.status === "fulfilled") {
      // Houve troca concluída durante a leitura: as configurações lidas são anteriores a ela e ficam de fora; o diagnóstico vale.
      if (this.switches === switchesAtStart) {
        this.settings = settings.value;
        this.remoteModel = settings.value.remote_model;
      }
    } else this.error = assistantErrorMessage(toAssistantError(settings.reason));
    this.diagnosis = diagnosis.status === "fulfilled" ? diagnosis.value : null;
    this.loading = false;
  }

  /** Troca o provedor global; recusa o Ollama sem diagnóstico de instalado e ignora cliques durante outra troca. */
  async select(provider: Provider): Promise<boolean> {
    if (this.busy || this.settings === null || provider === this.settings.provider) return false;
    if (provider === "ollama" && !this.ollamaOffered) return false;
    this.busy = true;
    this.error = null;
    try {
      const choice = await this.client.assistantProviderSet(provider);
      this.settings = { ...this.settings, provider: choice.provider, local_model: choice.local_model };
      this.remoteModel = choice.remote_model;
      this.switches += 1;
      return true;
    } catch (raw) {
      this.error = assistantErrorMessage(toAssistantError(raw));
      return false;
    } finally {
      this.busy = false;
    }
  }
}

export const provider = new ProviderStore();
