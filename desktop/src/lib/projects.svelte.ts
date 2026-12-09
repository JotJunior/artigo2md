// Estado do projeto aberto (FR-021, FR-022): projeto atual, contador de geração (resposta de outro
// projeto ou de geração antiga é descartada), operação em andamento, "Mostrar arquivados" e pastas
// expandidas, tudo SÓ em memória na sessão (nada é gravado em disco; ux CHK018 segue em aberto).

import { SvelteSet } from "svelte/reactivity";
import * as api from "./api";
import { messages } from "./messages";
import type { DragDropSignal, ProjectSummary, SelectionInfo } from "./types";
import { PROJECT_STATUS_ACTIVE } from "./types";

/** Marca de uma consulta: só vale enquanto o projeto e a geração continuarem os mesmos. */
export interface Ticket {
  projectId: number | null;
  generation: number;
}

export interface DragDropApi {
  discardSelection(selectionId: string): Promise<void>;
}

export type DropHandler = (selection: SelectionInfo) => void;

export class ProjectsStore {
  openProject = $state<ProjectSummary | null>(null);
  /** Há uma operação de adicionar ou processar em andamento (trava as ações, FR-014). */
  pending = $state(false);
  showArchived = $state(false);
  /** Destaque de "soltar aqui" durante o arraste (FR-018). */
  dragActive = $state(false);
  /** Explicação de por que soltar não registrou nada (FR-019). */
  dropNotice = $state<string | null>(null);
  /** Painel "Processamento" aberto embaixo do documento (elevado do `ProjectDetail` para o assistente poder abri-lo, 7.2.2). */
  panelOpen = $state(false);
  /** Documento que o assistente pediu para abrir no processamento; o `ProjectDetail` o consome quando a árvore chega. */
  focusDocumentId = $state<number | null>(null);
  readonly expanded = new SvelteSet<string>();
  private generation = 0;
  private dropHandler: DropHandler | null = null;

  constructor(private readonly client: DragDropApi = api) {}

  get isWritable(): boolean {
    return this.openProject?.status === PROJECT_STATUS_ACTIVE;
  }

  open(project: ProjectSummary): void {
    this.openProject = project;
    this.generation += 1;
    this.expanded.clear();
    this.pending = false;
    this.panelOpen = false;
    this.focusDocumentId = null;
  }

  close(): void {
    this.openProject = null;
    this.generation += 1;
    this.expanded.clear();
    this.pending = false;
    this.panelOpen = false;
    this.focusDocumentId = null;
  }

  /** Pede para abrir o documento e o painel de processamento assim que o projeto aberto carregar a árvore. */
  requestProcessing(documentId: number): void {
    this.focusDocumentId = documentId;
    this.panelOpen = true;
  }

  /** Atualiza os dados do projeto aberto (renomear, arquivar) sem trocar de projeto. */
  update(project: ProjectSummary): void {
    if (this.openProject?.id === project.id) this.openProject = project;
  }

  /** Nova consulta do projeto aberto: invalida as anteriores (FR-022). */
  newTicket(): Ticket {
    this.generation += 1;
    return { projectId: this.openProject?.id ?? null, generation: this.generation };
  }

  isCurrent(ticket: Ticket): boolean {
    return ticket.projectId !== null && ticket.projectId === this.openProject?.id && ticket.generation === this.generation;
  }

  toggleExpanded(key: string): void {
    if (this.expanded.has(key)) this.expanded.delete(key);
    else this.expanded.add(key);
  }

  /** Quem aceita soltar itens agora (a tela de um projeto ativo); `null` quando não há. */
  setDropHandler(handler: DropHandler | null): void {
    this.dropHandler = handler;
  }

  /** Sinal do canal de arrastar e soltar (FR-018, FR-019). Só chegam tokens, nunca caminhos. */
  handleSignal(signal: DragDropSignal): void {
    if (signal.type === "enter") {
      this.dragActive = this.dropHandler !== null;
      return;
    }
    this.dragActive = false;
    if (signal.type !== "drop" || signal.selection === null) return;
    if (this.dropHandler !== null && !this.pending) {
      this.dropNotice = null;
      this.dropHandler(signal.selection);
      return;
    }
    // Sem projeto ativo aberto (ou operação em curso): descarta a seleção e explica o motivo.
    this.dropNotice = this.pending ? messages.dropBusy : messages.dropUnavailable;
    void this.client.discardSelection(signal.selection.selectionId).catch(() => undefined);
  }
}

export const projectsState = new ProjectsStore();
