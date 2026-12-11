import { describe, expect, it } from "vitest";
import {
  appearanceLabels,
  errorMessage,
  fontSizeLabels,
  imageStatusMessage,
  chatToolRoundText,
  messages,
  warningMessage,
  type ErrorContext,
} from "../src/lib/messages";
import { ERROR_CODES, type ImageStatus } from "../src/lib/types";

describe("catálogo de mensagens (SC-006)", () => {
  it("nenhuma chave tem texto vazio", () => {
    for (const [key, text] of Object.entries(messages)) {
      expect(text.trim(), `chave ${key}`).not.toBe("");
    }
  });

  it("mantém os textos literais da spec", () => {
    expect(messages.lastFolderUnavailable).toBe("A última pasta aberta não está mais disponível");
    expect(messages.permissionDenied).toBe("Sem permissão para ler esta pasta");
    expect(messages.unsupportedFile).toBe("Este tipo de arquivo não pode ser visualizado");
    expect(messages.imageNotFound).toBe("Imagem não encontrada");
    expect(messages.imageRemoteBlocked).toBe("Imagem remota bloqueada");
    expect(messages.imageOutsideFolder).toBe("Imagem fora da pasta aberta");
    expect(messages.imageUnsupportedFormat).toBe("Formato de imagem não suportado");
    expect(messages.fileNotFound).toBe("Arquivo não encontrado");
    expect(messages.linkOutsideFolder).toBe("Link fora da pasta aberta");
    expect(messages.largeFile).toBe("Arquivo grande: a renderização pode demorar");
    expect(messages.notText).toBe("Não foi possível ler este arquivo como texto");
    expect(messages.settingsReset).toBe(
      "Não foi possível ler as configurações salvas; os padrões foram restaurados",
    );
    expect(messages.openFolder).toBe("Abrir pasta…");
    expect(messages.restoreDefaults).toBe("Restaurar padrões");
    expect(messages.reload).toBe("Recarregar");
  });

  it("todo código de erro tem texto em qualquer contexto", () => {
    const contexts: ErrorContext[] = ["folder", "document", "image", "link", "settings"];
    for (const code of ERROR_CODES) {
      for (const context of contexts) {
        expect(errorMessage(code, context).trim(), `${code}/${context}`).not.toBe("");
      }
    }
  });

  it("indexModelsMissing tem texto genérico em português (desktop-index 2.2.3)", () => {
    expect(errorMessage("indexModelsMissing")).toBe(messages.infraError_indexModelsMissing);
    expect(errorMessage("indexModelsMissing")).toContain("modelos de indexação");
  });

  it("escolhe o texto pelo contexto (imagem x documento x link)", () => {
    expect(errorMessage("notFound", "image")).toBe(messages.imageNotFound);
    expect(errorMessage("notFound", "document")).toBe(messages.fileNotFound);
    expect(errorMessage("outsideFolder", "image")).toBe(messages.imageOutsideFolder);
    expect(errorMessage("outsideFolder", "link")).toBe(messages.linkOutsideFolder);
    expect(errorMessage("tooLarge", "image")).toBe(messages.imageTooLarge);
    expect(errorMessage("tooLarge", "document")).toBe(messages.fileTooLarge);
    expect(errorMessage("notMarkdown")).toBe(messages.unsupportedFile);
    expect(errorMessage("notText")).toBe(messages.notText);
    expect(errorMessage("invalidSettings", "settings")).toBe(messages.invalidSettings);
  });

  it("todo status de imagem, exceto loaded, tem aviso", () => {
    const statuses: ImageStatus[] = [
      "loading",
      "remoteBlocked",
      "notFound",
      "outsideFolder",
      "unsupportedFormat",
      "tooLarge",
      "readError",
    ];
    for (const status of statuses) {
      expect(imageStatusMessage(status).trim(), status).not.toBe("");
    }
    expect(imageStatusMessage("loaded")).toBe("");
  });

  it("avisos de inicialização e rótulos de configuração têm texto", () => {
    expect(warningMessage("settingsReset")).toBe(messages.settingsReset);
    expect(warningMessage("lastFolderUnavailable")).toBe(messages.lastFolderUnavailable);
    expect(Object.values(appearanceLabels).every((v) => v.length > 0)).toBe(true);
    expect(Object.values(fontSizeLabels).every((v) => v.length > 0)).toBe(true);
  });
});

describe("catálogo do chat (3.1.3)", () => {
  it("cada estado de mensagem do FR-015 tem texto próprio e distinto", () => {
    const states = [
      messages.chatMessageGenerating,
      messages.chatMessageCompleted,
      messages.chatMessageInterrupted,
      messages.chatMessageError,
      messages.chatMessageIncomplete,
    ];
    expect(new Set(states).size).toBe(states.length);
  });

  it("as três recusas locais do chat têm texto em português", () => {
    expect(errorMessage("conversationBusy")).toMatch(/gerando/);
    expect(errorMessage("generationLimit")).toMatch(/ao mesmo tempo/);
    expect(errorMessage("validationFailed")).toMatch(/4000/);
  });

  it("limites de pergunta (FR-009) têm explicação em português", () => {
    expect(messages.chatQuestionEmpty).not.toBe("");
    expect(messages.chatQuestionTooLong).toContain("4000");
    expect(messages.chatQuestionControlChars).not.toBe("");
  });

  it("a indicação de ferramenta cita só a rodada (FR-011)", () => {
    expect(chatToolRoundText(2)).toBe("Consultando o acervo, rodada 2");
  });

  it("estados vazios e conversa inexistente seguem as decisões 13 e 15", () => {
    expect(messages.chatNoConversations).toBe("Nenhuma conversa ainda. Crie uma para perguntar sobre os seus documentos.");
    expect(messages.chatNoActiveProject).toBe(
      "Nenhum projeto ativo. Crie um projeto e adicione documentos para conversar com o acervo.",
    );
    expect(messages.chatConversationGone).toBe("Esta conversa não existe mais.");
  });

  it("nenhum texto do chat afirma confirmação de fato (FR-024)", () => {
    for (const [key, text] of Object.entries(messages)) {
      if (!key.startsWith("chat")) continue;
      expect(text, key).not.toMatch(/confirmad|verificad|\bfato\b/i);
    }
  });
});
