// Tarefa 6.2.5 (SC-005): erros da API e do núcleo em português; `message` só como texto.

import { describe, expect, it } from "vitest";
import { toAppError } from "../src/lib/api";
import { describeError, isProjectGone } from "../src/lib/api-errors";
import { errorMessage, messages } from "../src/lib/messages";
import type { AppError } from "../src/lib/types";

const apiError = (status: number, code: string, message = "Mensagem da API."): AppError => ({
  code: "apiError",
  detail: null,
  api: { status, code, message },
});

describe("describeError (SC-005)", () => {
  it.each([
    [400, "invalid_request"],
    [403, "origin_not_allowed"],
    [404, "not_found"],
    [409, "project_name_taken"],
    [409, "active_job_exists"],
    [413, "payload_too_large"],
    [422, "validation_failed"],
    [503, "database_unavailable"],
    [503, "data_dir_unavailable"],
    [500, "internal_error"],
  ])("%i %s mostra a mensagem recebida", (status, code) => {
    expect(describeError(apiError(status, code, "Texto da API."))).toContain("Texto da API.");
  });

  it("falha de conexão cita a porta e orienta (apiUnavailable)", () => {
    const text = describeError({ code: "apiUnavailable", detail: null }, { port: 8778 });
    expect(text).toContain("127.0.0.1:8778");
    expect(text).toContain("Configurações");
  });

  it("código desconhecido, corpo ausente ou message vazia caem na mensagem genérica", () => {
    const generic = "Não foi possível concluir a operação nos serviços locais.";
    expect(describeError(apiError(418, "codigo_novo", "texto qualquer"))).toBe(generic);
    expect(describeError({ code: "apiError", detail: null })).toBe(generic);
    expect(describeError(apiError(500, "internal_error", "  "))).toBe(generic);
  });

  it("acréscimos de contexto: projeto removido, Markdown, cópia e enfileirar documento", () => {
    expect(describeError(apiError(404, "not_found"), { context: "project" })).toContain("O projeto não existe mais");
    expect(describeError(apiError(404, "no_result"), { context: "markdown" })).toContain("Ainda não há resultado");
    expect(describeError(apiError(403, "path_not_allowed"), { context: "markdown" })).toContain("Arquivo não encontrado");
    // FR-028: 503 ao ler o Markdown = mensagem da API + orientação de conferir a pasta de dados.
    expect(describeError(apiError(503, "data_dir_unavailable", "Pasta de dados indisponível."), { context: "markdown" })).toBe(
      "Pasta de dados indisponível. Confira a pasta de dados na configuração da infraestrutura, em Configurações.",
    );
    expect(describeError(apiError(503, "data_dir_unavailable", "Pasta de dados indisponível."))).toBe("Pasta de dados indisponível.");
    expect(describeError(apiError(422, "validation_failed"), { context: "register-copy" })).toContain("ficaram na pasta de dados sem registro");
    // O 403 no registro de uma cópia recebe a mesma orientação do 422; fora desse contexto, só a mensagem da API.
    expect(describeError(apiError(403, "path_not_allowed"), { context: "register-copy" })).toBe(
      "As cópias ficaram na pasta de dados sem registro; confira a pasta em Configurações. Mensagem da API.",
    );
    expect(describeError(apiError(403, "path_not_allowed"))).toBe("Mensagem da API.");
    expect(describeError(apiError(503, "broker_unavailable"), { context: "enqueue-document" })).toContain("pode ser enfileirado de novo");
    expect(describeError(apiError(403, "origin_not_allowed"))).toContain("O aplicativo não foi aceito pela API.");
  });

  it("a message vai como texto: marcação HTML não é interpretada nem alterada", () => {
    const text = describeError(apiError(409, "project_name_taken", "<img src=x onerror=alert(1)>"));
    expect(text).toBe("<img src=x onerror=alert(1)>");
  });

  it("códigos do núcleo usam o catálogo local", () => {
    expect(describeError({ code: "dataDirUnavailable", detail: null })).toContain("pasta de dados");
    expect(describeError({ code: "operationInProgress", detail: null })).toContain("em andamento");
    expect(describeError({ code: "selectionExpired", detail: null })).toContain("expirou");
  });

  it("pasta de uma fonte que sumiu do disco: texto da fonte, não o da tela Arquivos", () => {
    const gone: AppError = { code: "folderUnavailable", detail: null };
    expect(describeError(gone, { context: "source" })).toBe("Esta pasta não está mais disponível no disco.");
    // Fora do contexto de fonte nada muda, nem na tela "Arquivos".
    expect(describeError(gone)).toBe(messages.lastFolderUnavailable);
    expect(errorMessage("folderUnavailable", "folder")).toBe("A pasta não está disponível");
    expect(errorMessage("folderUnavailable")).toBe("A última pasta aberta não está mais disponível");
    // O contexto de fonte só muda `folderUnavailable`.
    expect(describeError({ code: "permissionDenied", detail: null }, { context: "source" })).toBe(
      describeError({ code: "permissionDenied", detail: null }),
    );
    expect(describeError(apiError(404, "not_found", "Texto da API."), { context: "source" })).toBe("Texto da API.");
  });

  it("isProjectGone só para 404 not_found", () => {
    expect(isProjectGone(apiError(404, "not_found"))).toBe(true);
    expect(isProjectGone(apiError(404, "no_result"))).toBe(false);
    expect(isProjectGone({ code: "apiUnavailable", detail: null })).toBe(false);
  });
});

describe("toAppError mantém `api` só em apiError e só no formato esperado", () => {
  it("preserva status, code e message", () => {
    const raw = { code: "apiError", detail: null, api: { status: 409, code: "x", message: "m" } };
    expect(toAppError(raw)).toEqual(raw);
  });
  it("descarta `api` malformado e em outros códigos", () => {
    expect(toAppError({ code: "apiError", api: { status: "409" } })).toEqual({ code: "apiError", detail: null });
    expect(toAppError({ code: "io", api: { status: 1, code: "a", message: "b" } })).toEqual({ code: "io", detail: null });
    expect(toAppError({ code: "inexistente" })).toEqual({ code: "io", detail: null });
  });
});
