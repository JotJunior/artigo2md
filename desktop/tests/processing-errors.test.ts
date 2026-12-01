// Tarefa 4.1.4 (FR-004, SC-007): erros da área de processamento em português; códigos próprios, delegação ao
// mapeamento herdado e código desconhecido na mensagem genérica.

import { describe, expect, it } from "vitest";
import { describeError } from "../src/lib/api-errors";
import { describeProcessingError } from "../src/lib/processing-errors";
import { processingMessages } from "../src/lib/processing-messages";
import type { AppError } from "../src/lib/types";

const apiError = (status: number, code: string, message = "Mensagem da API."): AppError => ({
  code: "apiError",
  detail: null,
  api: { status, code, message },
});

const GENERIC = "Não foi possível concluir a operação nos serviços locais.";

describe("describeProcessingError (FR-004, Decision 14)", () => {
  it("503 too_many_streams mostra a mensagem recebida e orienta a tentar de novo", () => {
    const text = describeProcessingError(apiError(503, "too_many_streams", "Há conexões demais abertas."));
    expect(text).toContain("Há conexões demais abertas.");
    expect(text).toContain("Tentar de novo");
    expect(text).toContain("Atualizar");
  });

  it("exportação com a pasta de dados indisponível: mensagem recebida e orientação de conferir Configurações", () => {
    const text = describeProcessingError(apiError(503, "data_dir_unavailable", "Pasta de dados indisponível."), {
      context: "export",
    });
    expect(text).toBe("Pasta de dados indisponível. Confira a pasta de dados na configuração da infraestrutura, em Configurações.");
    // Fora da exportação o texto segue o mapeamento herdado.
    expect(describeProcessingError(apiError(503, "data_dir_unavailable", "Pasta de dados indisponível."))).toBe(
      "Pasta de dados indisponível.",
    );
  });

  it("409 export_in_progress mostra a mensagem recebida e orienta a tentar depois", () => {
    const text = describeProcessingError(apiError(409, "export_in_progress", "Outra exportação está em curso."), {
      context: "export",
    });
    expect(text).toContain("Outra exportação está em curso.");
    expect(text).toContain(processingMessages.exportInProgressHint);
  });

  it("operationInProgress é a exportação em andamento, não a operação de adicionar", () => {
    const text = describeProcessingError({ code: "operationInProgress", detail: null }, { context: "export" });
    expect(text).toBe(processingMessages.exportInProgress);
    expect(text).not.toBe(describeError({ code: "operationInProgress", detail: null }));
  });

  it("invalidParams numa ação sobre documento avisa que o status mudou; fora dela segue o herdado", () => {
    const error: AppError = { code: "invalidParams", detail: null };
    expect(describeProcessingError(error, { context: "document-action" })).toBe(processingMessages.documentStatusChanged);
    expect(describeProcessingError(error)).toBe(describeError(error));
  });

  it("códigos próprios com message vazia ou sem corpo caem na mensagem genérica", () => {
    expect(describeProcessingError(apiError(503, "too_many_streams", "  "))).toBe(GENERIC);
    expect(describeProcessingError(apiError(409, "export_in_progress", ""))).toBe(GENERIC);
    expect(describeProcessingError({ code: "apiError", detail: null })).toBe(GENERIC);
  });

  it("código desconhecido cai na mensagem genérica, sem repetir o texto recebido", () => {
    const text = describeProcessingError(apiError(418, "codigo_novo", "texto qualquer"));
    expect(text).toBe(GENERIC);
    expect(text).not.toContain("texto qualquer");
  });

  it("delega o resto ao mapeamento herdado, inclusive o contexto e a porta", () => {
    expect(describeProcessingError(apiError(409, "invalid_transition", "Job já terminou."))).toBe(
      describeError(apiError(409, "invalid_transition", "Job já terminou.")),
    );
    expect(describeProcessingError(apiError(404, "not_found"), { context: "project" })).toContain("O projeto não existe mais");
    expect(describeProcessingError(apiError(404, "no_result", "Sem resultado."), { context: "markdown" })).toContain(
      "Ainda não há resultado",
    );
    expect(describeProcessingError(apiError(503, "broker_unavailable", "Fila fora do ar."), { context: "enqueue-document" })).toContain(
      "pode ser enfileirado de novo",
    );
    const down = describeProcessingError({ code: "apiUnavailable", detail: null }, { port: 8778 });
    expect(down).toContain("127.0.0.1:8778");
  });

  it.each([
    [413, "payload_too_large"],
    [503, "data_dir_unavailable"],
    [503, "data_dir_permission_denied"],
    [404, "no_result"],
  ])("exportação: %i %s mostra a mensagem recebida", (status, code) => {
    expect(describeProcessingError(apiError(status, code, "Texto da API."), { context: "export" })).toContain("Texto da API.");
  });
});
