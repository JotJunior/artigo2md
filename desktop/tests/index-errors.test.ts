// Tarefa 6.3.4 (desktop-index): `describeIndexError` por código do contrato, o 422 da troca de amostra e `apiUnavailable`.

import { describe, expect, it } from "vitest";
import { describeIndexError, INDEX_API_CODES, isIndexProjectGone, isNoSample, isSampleChanged, shouldReloadAfter } from "../src/lib/index-errors";
import { indexMessages } from "../src/lib/index-messages";
import { apiUnavailableAt, messages } from "../src/lib/messages";
import type { AppError } from "../src/lib/types";

const apiError = (status: number, code: string, message = "Mensagem da API."): AppError => ({
  code: "apiError",
  detail: null,
  api: { status, code, message },
});

describe("describeIndexError (6.3)", () => {
  const TABLE: Array<[number, string]> = [
    [409, "project_archived"],
    [409, "index_sample_required"],
    [409, "invalid_transition"],
    [422, "validation_failed"],
    [503, "index_test_scope"],
    [503, "database_unavailable"],
  ];

  for (const [status, code] of TABLE) {
    it(`${status} ${code}: mostra a message da API como veio`, () => {
      expect(describeIndexError(apiError(status, code, `Texto de ${code}.`))).toBe(`Texto de ${code}.`);
    });
  }

  it("a tabela cobre todos os códigos do contrato (menos not_found e a fila, testados à parte)", () => {
    const covered = new Set([...TABLE.map(([, code]) => code), "not_found", "index_queue_unavailable"]);
    expect([...INDEX_API_CODES].sort()).toEqual([...covered].sort());
  });

  it("503 index_queue_unavailable acrescenta a orientação de iniciar a infraestrutura pelo painel", () => {
    const text = describeIndexError(apiError(503, "index_queue_unavailable", "A fila de indexação está indisponível."));
    expect(text).toContain("A fila de indexação está indisponível.");
    expect(text).toContain(indexMessages.startInfra);
    expect(text).toContain("painel");
  });

  it("404 de projeto usa `isProjectGone` e o texto de projeto inexistente", () => {
    const gone = apiError(404, "not_found", "Projeto não encontrado.");
    expect(isIndexProjectGone(gone)).toBe(true);
    expect(describeIndexError(gone)).toBe(messages.projectGone);
    expect(isIndexProjectGone(apiError(409, "invalid_transition"))).toBe(false);
  });

  it("404 sem amostra é reconhecido à parte (a interface decide)", () => {
    expect(isNoSample(apiError(404, "not_found"))).toBe(true);
    expect(isNoSample(apiError(409, "invalid_transition"))).toBe(false);
    expect(isNoSample({ code: "apiUnavailable", detail: null })).toBe(false);
  });

  it("422 validation_failed em full-load é 'a amostra mudou'; em qualquer outra chamada, não", () => {
    const changed = apiError(422, "validation_failed", "O campo sample_request_id não é a amostra corrente.");
    expect(isSampleChanged(changed, "full-load")).toBe(true);
    expect(isSampleChanged(changed, "generic")).toBe(false);
    expect(isSampleChanged(changed)).toBe(false);
    const text = describeIndexError(changed, { context: "full-load" });
    expect(text).toContain(indexMessages.sampleChanged);
    expect(text).toContain("O campo sample_request_id não é a amostra corrente.");
    expect(describeIndexError(changed)).toBe("O campo sample_request_id não é a amostra corrente.");
    // Outro status em full-load não é a troca de amostra.
    expect(isSampleChanged(apiError(409, "index_sample_required"), "full-load")).toBe(false);
    expect(isSampleChanged({ code: "apiUnavailable", detail: null }, "full-load")).toBe(false);
  });

  it("409 de estado manda recarregar o status; os demais não", () => {
    for (const code of ["invalid_transition", "index_sample_required", "project_archived"]) {
      expect(shouldReloadAfter(apiError(409, code)), code).toBe(true);
    }
    expect(shouldReloadAfter(apiError(503, "index_queue_unavailable"))).toBe(false);
    expect(shouldReloadAfter(apiError(422, "validation_failed"))).toBe(false);
    expect(shouldReloadAfter({ code: "apiUnavailable", detail: null })).toBe(false);
  });

  it("apiUnavailable cita a porta quando se sabe", () => {
    expect(describeIndexError({ code: "apiUnavailable", detail: null }, { port: 8778 })).toBe(apiUnavailableAt(8778));
    expect(describeIndexError({ code: "apiUnavailable", detail: null })).toBe(apiUnavailableAt());
  });

  it("código desconhecido, mensagem vazia e apiError sem corpo caem no texto genérico", () => {
    expect(describeIndexError(apiError(500, "internal_error", "Detalhe interno."))).toBe(messages.apiGenericError);
    expect(describeIndexError(apiError(409, "invalid_transition", "  "))).toBe(messages.apiGenericError);
    expect(describeIndexError({ code: "apiError", detail: null })).toBe(messages.apiGenericError);
  });

  it("operationInProgress não vira o texto de 'adicionar'", () => {
    expect(describeIndexError({ code: "operationInProgress", detail: null })).toBe(indexMessages.actionFailed);
  });

  it("códigos do núcleo sem API (invalidParams, io) têm texto em português", () => {
    for (const code of ["invalidParams", "io", "confirmationRequired"] as const) {
      expect(describeIndexError({ code, detail: null }).trim(), code).not.toBe("");
    }
  });
});
