// Teste de contrato (tarefa 4.1.4, cenário 9 do quickstart): confere a serialização real do Rust,
// gravada por `cargo test` em desktop/src-tauri/target/contract-samples.json, contra os tipos de
// `types.ts` e os enums do contrato. O arquivo é um artefato de build (ignorado pelo git): rode
// `cargo test` antes de `npm test`. Sem ele, os testes que dependem dele são pulados com aviso;
// o restante do arquivo (guardas de formato) roda sempre.

import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { CHAT_EVENT_KINDS, MAX_CONTENT_CHARS, MAX_TITLE_CHARS } from "../src/lib/chat";
import chatEventsRs from "../src-tauri/src/chat/events.rs?raw";
import chatTypesRs from "../src-tauri/src/chat/types.rs?raw";
import chatFixtures from "./fixtures/chat-contract.json";
import {
  APPEARANCES,
  ERROR_CODES,
  FONT_SIZES,
  type AddOutcome,
  type ApiStatus,
  type DragDropSignal,
  type EnqueueDocumentOutcome,
  type EnqueueProjectOutcome,
  type OperationProgress,
  type ProjectMarkdown,
  type ProjectSummary,
  type ProjectTree,
  type SelectionInfo,
  type StartupState,
  type TreeEntry,
  type UserSettings,
} from "../src/lib/types";

// `import.meta.glob` devolve `{}` se o arquivo não existir (cargo test ainda não rodou).
const found = import.meta.glob("../src-tauri/target/contract-samples.json", { eager: true, import: "default" });
const samples = (Object.values(found)[0] ?? {}) as Record<string, any>;
const available = Object.keys(found).length > 0;

const ENTRY_KEYS = ["access", "isMarkdown", "kind", "name", "relativePath", "symlinkTarget"];
const SETTINGS_KEYS = ["appearance", "schemaVersion", "sidebarCollapsed", "sidebarWidth", "viewerFontSize"];

function assertSettings(value: UserSettings): void {
  expect(Object.keys(value).sort()).toEqual(SETTINGS_KEYS);
  expect(value.schemaVersion).toBe(1);
  expect(APPEARANCES).toContain(value.appearance);
  expect(FONT_SIZES).toContain(value.viewerFontSize);
  expect(typeof value.sidebarCollapsed).toBe("boolean");
  expect(Number.isInteger(value.sidebarWidth)).toBe(true);
}

function assertEntry(entry: TreeEntry): void {
  expect(Object.keys(entry).sort()).toEqual(ENTRY_KEYS);
  expect(["directory", "file", "symlink"]).toContain(entry.kind);
  expect(["ok", "denied"]).toContain(entry.access);
  expect(typeof entry.isMarkdown).toBe("boolean");
  expect([null, "insideFile", "insideDirectory", "outside", "broken"]).toContain(entry.symlinkTarget);
  expect(entry.relativePath).not.toMatch(/^\//);
}

describe.skipIf(!available)("contrato Rust x types.ts (gerado por cargo test)", () => {
  it("get_startup_state", () => {
    for (const key of ["getStartupState", "getStartupStateWithFolder"]) {
      const value = samples[key] as StartupState;
      expect(Object.keys(value).sort()).toEqual(["folder", "settings", "warnings"]);
      assertSettings(value.settings);
      for (const w of value.warnings) expect(["settingsReset", "lastFolderUnavailable"]).toContain(w);
    }
    expect(samples.getStartupState.folder).toBeNull();
    expect(Object.keys(samples.getStartupStateWithFolder.folder)).toEqual(["displayName"]);
  });

  it("open_folder", () => {
    expect(Object.keys(samples.openFolder)).toEqual(["folder"]);
    expect(Object.keys(samples.openFolder.folder)).toEqual(["displayName"]);
  });

  it("list_dir", () => {
    expect(Object.keys(samples.listDir)).toEqual(["entries"]);
    expect(samples.listDir.entries.length).toBeGreaterThan(0);
    for (const entry of samples.listDir.entries) assertEntry(entry);
  });

  it("read_markdown", () => {
    expect(Object.keys(samples.readMarkdown).sort()).toEqual(["content", "isLarge", "relativePath", "sizeBytes"]);
    expect(typeof samples.readMarkdown.content).toBe("string");
    expect(typeof samples.readMarkdown.isLarge).toBe("boolean");
    expect(Number.isInteger(samples.readMarkdown.sizeBytes)).toBe(true);
  });

  it("resolve_link, save_settings e reset_settings", () => {
    expect(Object.keys(samples.resolveLink)).toEqual(["relativePath"]);
    assertSettings(samples.saveSettings);
    assertSettings(samples.resetSettings);
  });

  it("nenhuma resposta ao webview carrega lastFolder (plan.md, Fronteira de confiança)", () => {
    expect(JSON.stringify(samples)).not.toContain('"lastFolder"');
  });

  it("erros: code do catálogo e detail sempre null", () => {
    const errors = Object.entries(samples.errors) as Array<[string, { code: string; detail: unknown }]>;
    expect(errors.length).toBeGreaterThan(0);
    for (const [name, error] of errors) {
      expect(Object.keys(error).sort()).toEqual(["code", "detail"]);
      expect(error.code).toBe(name);
      expect(ERROR_CODES as readonly string[]).toContain(error.code);
      expect(error.detail).toBeNull();
    }
  });
});

const sorted = (value: object): string[] => Object.keys(value).sort();

describe.skipIf(!available)("contrato Rust x types.ts: desktop-projects (6.1.4)", () => {
  const models = samples.projectModels as Record<string, any>;

  it("ProjectSummary e ApiStatus", () => {
    const project = models.projectSummary as ProjectSummary;
    expect(sorted(project)).toEqual(["createdAt", "id", "name", "status", "updatedAt"]);
    expect(Number.isInteger(project.id)).toBe(true);
    const status = models.apiStatus as ApiStatus;
    expect(sorted(status)).toEqual(["port", "reachable"]);
  });

  it("ProjectTree: fontes, pastas e documentos com os campos opcionais só onde existem", () => {
    const tree = models.projectTree as ProjectTree;
    expect(sorted(tree)).toEqual(["notProcessedCount", "projectId", "sources"]);
    const source = tree.sources[0]!;
    expect(sorted(source)).toEqual(["canRefresh", "children", "displayName", "kind", "mode", "sourceId"]);
    const folder = source.children[0]!;
    expect(sorted(folder)).toEqual(["children", "name", "relativePath", "type"]);
    expect(folder.type).toBe("folder");
    const document = folder.children![0]!;
    expect(sorted(document)).toEqual(["documentId", "hasResult", "missingOnDisk", "name", "relativePath", "status", "type"]);
    expect(document.type).toBe("document");
    expect(document.relativePath).not.toMatch(/^\//);
  });

  it("SelectionInfo e sinais de arrastar e soltar (só tokens, nunca caminhos)", () => {
    const selection = models.selectionInfo as SelectionInfo;
    expect(sorted(selection)).toEqual(["ignored", "items", "selectionId"]);
    for (const item of selection.items) {
      expect(sorted(item)).toEqual(["displayName", "kind"]);
      expect(["folder", "pdf"]).toContain(item.kind);
      expect(item.displayName).not.toContain("/");
    }
    const enter = models.dragDropSignalEnter as DragDropSignal;
    const drop = models.dragDropSignalDrop as DragDropSignal;
    expect(sorted(enter)).toEqual(["selection", "type"]);
    expect(enter.selection).toBeNull();
    expect(drop.type).toBe("drop");
    expect(sorted(drop.selection!)).toEqual(["ignored", "items", "selectionId"]);
  });

  it("AddOutcome, OperationProgress e resultados de Processar", () => {
    const added = models.addOutcome as AddOutcome;
    expect(sorted(added)).toEqual(["cancelled", "ignored", "sources"]);
    expect(sorted(added.sources[0]!)).toEqual([
      "cancelled",
      "copiedUnregistered",
      "copyFailures",
      "created",
      "displayName",
      "error",
      "existing",
      "inaccessible",
      "noPdf",
      "nonUtf8Skipped",
      "registered",
      "rejected",
      "symlinksIgnored",
    ]);
    expect(sorted(added.sources[0]!.rejected[0]!)).toEqual(["message", "relativePath"]);
    const progress = models.operationProgress as OperationProgress;
    expect(sorted(progress)).toEqual(["done", "phase", "total"]);
    expect(["listing", "copying", "registering"]).toContain(progress.phase);
    const project = models.enqueueProjectOutcome as EnqueueProjectOutcome;
    expect(sorted(project)).toEqual(["enqueued", "failed", "skipped"]);
    expect(sorted(project.skipped[0]!)).toEqual(["documentId", "message"]);
    expect(sorted(project.failed[0]!)).toEqual(["documentId", "errorSummary"]);
    const doc = models.enqueueDocumentOutcome as EnqueueDocumentOutcome;
    expect(sorted(doc)).toEqual(["failedToQueue", "jobStatus"]);
    const markdown = models.projectMarkdown as ProjectMarkdown;
    expect(sorted(markdown)).toEqual(["content", "documentId", "isLarge", "sizeBytes"]);
  });

  it("projectErrors: códigos do catálogo; `api` só em apiError, com status, code e message", () => {
    const errors = Object.entries(samples.projectErrors) as Array<[string, any]>;
    expect(errors.length).toBeGreaterThan(0);
    for (const [name, error] of errors) {
      expect(error.code).toBe(name);
      expect(ERROR_CODES as readonly string[]).toContain(error.code);
      expect(error.detail).toBeNull();
      if (name === "apiError") {
        expect(sorted(error)).toEqual(["api", "code", "detail"]);
        expect(sorted(error.api)).toEqual(["code", "message", "status"]);
        expect(typeof error.api.status).toBe("number");
      } else {
        expect(sorted(error)).toEqual(["code", "detail"]);
      }
    }
  });
});

describe("contrato: guardas de formato (sem depender do cargo test)", () => {
  it("os códigos de erro do contrato estão todos em types.ts", () => {
    expect([...ERROR_CODES].sort()).toEqual(
      [
        "apiError",
        "apiUnavailable",
        "dataDirUnavailable",
        "invalidName",
        "projectArchived",
        "keychainUnavailable",
        "conversationBusy",
        "generationLimit",
        "validationFailed",
        "selectionExpired",
        "folderUnavailable",
        "invalidSettings",
        "io",
        "noFolderOpen",
        "notFound",
        "notMarkdown",
        "notText",
        "outsideFolder",
        "permissionDenied",
        "tooLarge",
        "unsupportedFormat",
        "operationInProgress",
        "anotherInstance",
        "dockerNotReady",
        "repoInvalid",
        "dataDirInvalid",
        "imagesMissing",
        "confirmationRequired",
        "insufficientDisk",
        "invalidParams",
        "dockerUnavailable",
        "portInUse",
        "serviceUnhealthy",
        "stopFailed",
        "scriptFailed",
        "modelsMissing",
        "stackNotRunning",
        "workerExited",
        "downloadFailed",
        "invalidStackSettings",
        "tunnelNotConfigured",
        "tunnelTokenFileInvalid",
        "gatewayUnhealthy",
        "tunnelStartFailed",
        "tunnelStopFailed",
        "tunnelRunning",
        "composeProfilesSet",
        "indexModelsMissing",
      ].sort(),
    );
  });

  // desktop-sharing 2.1.1 (contracts/tauri-commands.md, "Error Responses"): os seis códigos novos do túnel.
  it("os seis códigos de erro do túnel estão em ERROR_CODES", () => {
    for (const code of [
      "tunnelNotConfigured",
      "tunnelTokenFileInvalid",
      "gatewayUnhealthy",
      "tunnelStartFailed",
      "tunnelStopFailed",
      "tunnelRunning",
    ]) {
      expect(ERROR_CODES as readonly string[], code).toContain(code);
    }
  });
});

// Tarefa 3.1.4 (desktop-chat): as fixtures do contrato (`fixtures/chat-contract.json`, copiadas de `chat-http.md` e
// `assistant-http.md`, sem `ARTIGO2MD_STACK=1`) têm exatamente os campos das estruturas do núcleo Rust, e os limites
// espelhados na interface batem com as constantes do código da API.

/** Nomes de campo (como serializados) de `pub struct <name>` em um arquivo Rust. */
function rustFields(source: string, name: string): string[] {
  const start = source.indexOf(`pub struct ${name} {`);
  expect(start, `struct ${name}`).toBeGreaterThanOrEqual(0);
  const body = source.slice(start, source.indexOf("\n}", start));
  const fields: string[] = [];
  let renamed: string | null = null;
  for (const line of body.split("\n").slice(1)) {
    const rename = /#\[serde\([^\]]*rename = "(\w+)"/.exec(line);
    if (rename) renamed = rename[1];
    const field = /^\s*pub (\w+):/.exec(line);
    if (field) {
      fields.push(renamed ?? field[1]);
      renamed = null;
    }
  }
  return fields.sort();
}

// Caminhos relativos a `desktop/` (cwd do `npm test`), como em `markdown.test.ts`.
const conversationsPy = readFileSync("../src/artigo2md/api/routes/conversations.py", "utf8");
const modelsPy = readFileSync("../src/artigo2md/store/models.py", "utf8");

const keys = (value: object): string[] => Object.keys(value).sort();

describe("contrato do chat: fixtures x núcleo Rust (3.1.4)", () => {
  it("Conversation, ConversationCost, Message e as peças de annotations", () => {
    expect(keys(chatFixtures.conversation)).toEqual(rustFields(chatTypesRs, "Conversation"));
    expect(keys(chatFixtures.conversation.cost)).toEqual(rustFields(chatTypesRs, "ConversationCost"));
    for (const message of [chatFixtures.userMessage, chatFixtures.assistantMessage, chatFixtures.errorMessage]) {
      expect(keys(message)).toEqual(rustFields(chatTypesRs, "Message"));
    }
    const annotations = chatFixtures.assistantMessage.annotations;
    expect(keys(annotations)).toEqual(rustFields(chatTypesRs, "Annotations"));
    expect(keys(annotations.citations[0])).toEqual(rustFields(chatTypesRs, "Citation"));
    expect(keys(annotations.citations[0].passage!)).toEqual(rustFields(chatTypesRs, "Passage"));
    expect(keys(annotations.numbers[0])).toEqual(rustFields(chatTypesRs, "NumberMark"));
    expect(keys(chatFixtures.assistantMessage.notices[0])).toEqual(rustFields(chatTypesRs, "MessageNotice"));
    expect(keys(chatFixtures.errorMessage.error)).toEqual(rustFields(chatTypesRs, "ChatError"));
    expect(keys(chatFixtures.assistantMessage.cost)).toEqual(rustFields(chatTypesRs, "MessageCostSummary"));
    expect(keys(chatFixtures.assistantMessage.cost.calls[0])).toEqual(rustFields(chatTypesRs, "MessageCost"));
    expect(keys(chatFixtures.assistantMessage.cost.calls[0].breakdown[0])).toEqual(rustFields(chatTypesRs, "CostLine"));
    expect(keys(chatFixtures.cancelResult)).toEqual(rustFields(chatTypesRs, "CancelResult"));
  });

  it("ActionProposal", () => {
    expect(keys(chatFixtures.assistantMessage.proposals[0])).toEqual(rustFields(chatTypesRs, "ActionProposal"));
  });

  it("eventos do canal: os seis `kind` e os campos de cada um", () => {
    expect([...CHAT_EVENT_KINDS]).toEqual([
      "message_started",
      "text_delta",
      "tool_round",
      "proposal_created",
      "message_final",
      "transport_lost",
    ]);
    const events = chatFixtures.events;
    const without = (value: object): string[] => keys(value).filter((k) => k !== "kind");
    expect(without(events.message_started)).toEqual(rustFields(chatEventsRs, "MessageStarted"));
    expect(without(events.text_delta)).toEqual(rustFields(chatEventsRs, "TextDelta"));
    expect(without(events.tool_round)).toEqual(rustFields(chatEventsRs, "ToolRound"));
    expect(keys(events.tool_round.calls[0])).toEqual(rustFields(chatEventsRs, "ToolCall"));
    expect(without(events.proposal_created)).toEqual(rustFields(chatEventsRs, "ProposalCreated"));
    expect(without(events.transport_lost)).toEqual(rustFields(chatEventsRs, "TransportLost"));
    const kinds = [...chatEventsRs.matchAll(/^\s+(\w+)\((\w+)\),$/gm)].map((m) => m[1]);
    expect(kinds.length).toBe(CHAT_EVENT_KINDS.length);
  });

  it("os valores de `reason` de transport_lost e os desfechos de ferramenta do exemplo existem no código", () => {
    expect(chatEventsRs).toContain("ConnectionLost");
    expect(chatEventsRs).toContain("AppClosing");
    expect(modelsPy).toMatch(/CHAT_TOOL_OUTCOMES = \([^)]*"ok"/);
    expect(chatFixtures.events.tool_round.calls[0].outcome).toBe("ok");
  });

  it("limites espelhados na interface batem com o código da API", () => {
    expect(conversationsPy).toContain(`MAX_CONTENT_CHARS = ${MAX_CONTENT_CHARS}`);
    expect(modelsPy).toContain(`MAX_CHAT_TITLE_CHARS = ${MAX_TITLE_CHARS}`);
  });

  it("disponibilidade, aviso e provedor", () => {
    expect(keys(chatFixtures.notice)).toEqual(["accepted", "accepted_at", "leaves_machine", "stays_local", "version"]);
    expect(keys(chatFixtures.availability)).toEqual(["local", "message", "missing", "provider", "remote", "state"]);
    expect(keys(chatFixtures.providerChoice)).toEqual(["local_model", "provider", "remote_model"]);
  });
});

// Tarefa 8.2.3 (desktop-chat): exemplos REAIS recebidos pelo núcleo Rust da API em container, gravados por
// `tests/test_chat_desktop_roundtrip.py` (ARTIGO2MD_STACK=1, stack isolada) em `src-tauri/target/chat-roundtrip-samples.json`
// (arquivo próprio: o `contract-samples.json` é regravado por inteiro, com valores de teste, a cada `cargo test`). Sem o
// arquivo (o caso comum) os testes são pulados; com ele, o conjunto de chaves de cada objeto tem de ser igual ao das fixtures
// do contrato, nem a mais nem a menos.
const realFound = import.meta.glob("../src-tauri/target/chat-roundtrip-samples.json", { eager: true, import: "default" });
const real = (Object.values(realFound)[0] ?? {}) as Record<string, Record<string, unknown>>;
const sameKeys = (a: object, b: object): void => expect(Object.keys(a).sort()).toEqual(Object.keys(b).sort());

describe.skipIf(Object.keys(realFound).length === 0)("contrato do chat: exemplos reais da API em container (8.2.3)", () => {
  it("Conversation, mensagem do usuário e da assistente têm as mesmas chaves das fixtures", () => {
    sameKeys(real.conversation!, chatFixtures.conversation);
    sameKeys(real.userMessage!, chatFixtures.userMessage);
    sameKeys(real.assistantMessage!, chatFixtures.assistantMessage);
  });

  it("a mensagem da assistente recebida da API real está concluída e a conversa está em modo full", () => {
    expect(real.assistantMessage!.status).toBe("completed");
    expect(real.conversation!.mode).toBe("full");
  });

  it("a proposta confirmada traz o job e o conjunto de chaves de ActionProposal", () => {
    const proposal = real.proposal!;
    expect(proposal.status).toBe("confirmed");
    expect(proposal.job).not.toBeNull();
    expect(Object.keys(proposal).sort()).toEqual(
      ["conversation_id", "created_at", "decided_at", "document_id", "document_name", "engine", "failure", "id", "job", "kind", "message_id", "project_id", "reason", "status"],
    );
  });
});
