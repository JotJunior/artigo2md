// Tarefa 5.2 (desktop-sharing): catálogo de mensagens em português (FR-035, SC-007, SC-009). Todo texto da feature está em
// português; `outcome`, `method` e `source` desconhecidos aparecem pelo valor original; a lista fechada de `outcome` é
// lida do `data-model.md` da `chat-gateway` (nenhum valor inventado, nenhum faltando).

import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  accessMethodLabel,
  accessMethodLabels,
  accessOutcomeLabel,
  accessOutcomeLabels,
  accessSourceLabel,
  accessSourceLabels,
  blockedReasonMessage,
  blockedReasonMessages,
  messages,
  tokenFileStatusMessages,
  tokenStateLabel,
  tokenStateLabels,
  tunnelReasonMessages,
  tunnelStateLabels,
} from "../src/lib/messages";
import {
  ACCESS_METHODS,
  ACCESS_OUTCOMES,
  ACCESS_SOURCES,
  BLOCKED_REASONS,
  TOKEN_FILE_STATUSES,
  TOKEN_STATES,
  TUNNEL_REASONS,
  TUNNEL_STATES,
} from "../src/lib/types";

const ENGLISH_TECHNICAL = /\b(the|failed|error|exception|stderr|stdout|exit code|undefined|null|timeout|refused|not found|invalid)\b/i;

const dataModel = readFileSync("../docs/specs/chat-gateway/data-model.md", "utf8");

/** Valores da coluna `outcome` da tabela "Lista fechada de `outcome`" do data-model da chat-gateway. */
function closedOutcomeList(): string[] {
  const start = dataModel.indexOf("**Lista fechada de `outcome`");
  const end = dataModel.indexOf("`GET /health`", start);
  const section = dataModel.slice(start, end);
  const values = [...section.matchAll(/^\| `([a-z_]+)` \| \d/gm)].map((m) => m[1] as string);
  return values;
}

describe("lista fechada de outcome (SC-009)", () => {
  it("o data-model da chat-gateway lista 22 valores e ACCESS_OUTCOMES é exatamente essa lista", () => {
    const fromDoc = closedOutcomeList();
    expect(fromDoc).toHaveLength(22);
    expect([...ACCESS_OUTCOMES].sort()).toEqual([...fromDoc].sort());
  });

  it("todo outcome da lista tem tradução própria em português, e a tabela não tem valor fora da lista", () => {
    expect(Object.keys(accessOutcomeLabels).sort()).toEqual([...ACCESS_OUTCOMES].sort());
    const seen = new Set<string>();
    for (const outcome of ACCESS_OUTCOMES) {
      const text = accessOutcomeLabels[outcome];
      expect(text.trim(), outcome).not.toBe("");
      expect(text, outcome).not.toMatch(ENGLISH_TECHNICAL);
      expect(text, `${outcome} não pode aparecer como o código`).not.toContain("_");
      seen.add(text);
    }
    expect(seen.size, "cada outcome tem texto distinto").toBe(ACCESS_OUTCOMES.length);
  });

  it("method e source da lista fechada têm texto; o conjunto de method vem do data-model", () => {
    const fromDoc = /CHECK \(method IN \(([^)]*)\)\)/.exec(dataModel)?.[1];
    expect(fromDoc).toBeDefined();
    const methods = [...(fromDoc ?? "").matchAll(/'([A-Z]+)'/g)].map((m) => m[1]);
    expect([...ACCESS_METHODS]).toEqual(methods);
    expect([...ACCESS_SOURCES]).toEqual(["api", "gateway"]);
    for (const method of ACCESS_METHODS) expect(accessMethodLabels[method], method).toBeTruthy();
    for (const source of ACCESS_SOURCES) expect(accessSourceLabels[source], source).toBeTruthy();
    expect(accessSourceLabel("api")).toBe("API");
    expect(accessSourceLabel("gateway")).toBe("gateway");
  });
});

describe("valores desconhecidos aparecem pelo original (SC-009)", () => {
  it("outcome, method e source fora do conjunto são mostrados como vieram, sem falhar", () => {
    expect(accessOutcomeLabel("novo_resultado_futuro")).toBe("novo_resultado_futuro");
    expect(accessMethodLabel("TRACE")).toBe("TRACE");
    expect(accessSourceLabel("edge")).toBe("edge");
    expect(accessOutcomeLabel("")).toBe("");
  });

  it("valores conhecidos usam a tradução", () => {
    expect(accessOutcomeLabel("accepted")).toBe(accessOutcomeLabels.accepted);
    expect(accessOutcomeLabel("token_revoked")).toBe(accessOutcomeLabels.token_revoked);
    expect(accessMethodLabel("GET")).toBe(accessMethodLabels.GET);
  });

  it("nomes herdados do protótipo de objeto não são tomados por valor conhecido", () => {
    expect(accessOutcomeLabel("constructor")).toBe("constructor");
    expect(accessOutcomeLabel("__proto__")).toBe("__proto__");
    expect(tokenStateLabel("toString")).toBe("toString");
    expect(blockedReasonMessage("hasOwnProperty")).toBe("hasOwnProperty");
    expect(accessSourceLabel("valueOf")).toBe("valueOf");
  });

  it("estado de token e motivo de bloqueio desconhecidos também aparecem pelo original", () => {
    expect(tokenStateLabel("suspended")).toBe("suspended");
    expect(blockedReasonMessage("novo_motivo")).toBe("novo_motivo");
  });
});

describe("estados do túnel, do token e motivos de bloqueio em português (FR-001, FR-023, FR-041)", () => {
  it("estados do túnel usam os quatro termos da spec", () => {
    expect(TUNNEL_STATES.map((state) => tunnelStateLabels[state])).toEqual(["desligado", "ligando", "ligado", "com problema"]);
  });

  it("todo motivo do túnel tem mensagem em português", () => {
    for (const reason of TUNNEL_REASONS) {
      expect(tunnelReasonMessages[reason], reason).toBeTruthy();
      expect(tunnelReasonMessages[reason], reason).not.toMatch(ENGLISH_TECHNICAL);
    }
  });

  it("estados de token: ativo, expirado, revogado", () => {
    expect(TOKEN_STATES.map((state) => tokenStateLabels[state])).toEqual(["ativo", "expirado", "revogado"]);
    expect(tokenStateLabel("active")).toBe("ativo");
  });

  it("motivo de bloqueio explica como reabilitar: outro token ou apagar conversas externas (FR-023)", () => {
    expect(Object.keys(blockedReasonMessages).sort()).toEqual([...BLOCKED_REASONS].sort());
    for (const reason of BLOCKED_REASONS) {
      const text = blockedReasonMessages[reason];
      expect(text, reason).not.toMatch(ENGLISH_TECHNICAL);
      expect(text, reason).toMatch(/emitir outro token/i);
      expect(text, reason).toMatch(/apagar conversas externas/i);
    }
    expect(blockedReasonMessages.cost_cap_reached).toMatch(/teto de custo/i);
    expect(blockedReasonMessages.unpriced_limit_reached).toMatch(/sem custo calculado/i);
  });

  it("cada motivo de recusa do arquivo do token tem mensagem própria em português (FR-009)", () => {
    const texts = new Set<string>();
    for (const status of TOKEN_FILE_STATUSES) {
      const text = tokenFileStatusMessages[status];
      expect(text, status).toBeTruthy();
      expect(text, status).not.toMatch(ENGLISH_TECHNICAL);
      texts.add(text);
    }
    expect(texts.size).toBe(TOKEN_FILE_STATUSES.length);
  });

  it("os quatro estados vazios têm o texto da spec e a ação sugerida (FR-041)", () => {
    expect(messages.sharingEmptyTokens).toBe("Nenhum token emitido ainda. Emita um token para liberar projetos do seu acervo a um acesso externo.");
    expect(messages.sharingEmptyTokensAction).toBe("Novo token");
    expect(messages.sharingEmptyRecords).toBe("Este token ainda não teve acessos registrados.");
    expect(messages.sharingEmptyExternalConversations).toBe("Nenhuma conversa externa.");
    expect(messages.sharingEmptyExternalAction).toBe("Mostrar todas");
    expect(messages.sharingEmptyNoActiveProject).toBe("Nenhum projeto ativo para liberar. Crie um projeto antes de emitir um token.");
    expect(messages.sharingEmptyNoActiveProjectAction).toBe("Abrir Projetos");
  });
});

describe("todo texto da feature está em português (FR-035)", () => {
  it("as chaves sharing* do catálogo não têm texto vazio nem inglês técnico", () => {
    const keys = Object.keys(messages).filter((key) => key.startsWith("sharing"));
    expect(keys.length).toBeGreaterThan(10);
    for (const key of keys) {
      const text = messages[key as keyof typeof messages];
      expect(text.trim(), key).not.toBe("");
      expect(text, key).not.toMatch(ENGLISH_TECHNICAL);
    }
  });
});
