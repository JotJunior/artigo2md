// Tarefa 6.1.2 (desktop-index): as funções do índice em `api.ts` chamam o comando certo com o payload camelCase do
// contrato (contracts/tauri-commands.md), recusam o óbvio antes do IPC e não aceitam resposta sem as chaves esperadas.

import { beforeEach, describe, expect, it, vi } from "vitest";

const { invokeMock } = vi.hoisted(() => ({ invokeMock: vi.fn() }));
vi.mock("@tauri-apps/api/core", () => ({ invoke: invokeMock, Channel: class {} }));

import * as api from "../src/lib/api";
import libRs from "../src-tauri/src/lib.rs?raw";

const status = {
  projectId: 7,
  embeddingModel: { name: "m", revision: "r", dimension: 768 },
  counts: { total: 0, eligible: 0, indexed: 0, failed: 0, pending: 0, inProgress: 0, outdated: 0, notEligible: 0, absent: 0 },
  searchableChunks: 0,
  autoIndex: true,
  fullLoadConfirmedAt: null,
  currentRequest: null,
};

beforeEach(() => {
  invokeMock.mockReset();
});

describe("api.ts: índice do projeto", () => {
  it("get_index_status e set_index_auto levam projectId (e autoIndex) em camelCase", async () => {
    invokeMock.mockResolvedValue(status);
    expect(await api.getIndexStatus(7)).toEqual(status);
    expect(invokeMock).toHaveBeenLastCalledWith("get_index_status", { projectId: 7 });
    await api.setIndexAuto(7, false);
    expect(invokeMock).toHaveBeenLastCalledWith("set_index_auto", { projectId: 7, autoIndex: false });
  });

  it("list_index_documents só envia os filtros dados", async () => {
    invokeMock.mockResolvedValue({ documents: [], total: 0, limit: 100, offset: 0 });
    await api.listIndexDocuments(7);
    expect(invokeMock).toHaveBeenLastCalledWith("list_index_documents", { projectId: 7 });
    await api.listIndexDocuments(7, { state: "failed", limit: 500, offset: 100 });
    expect(invokeMock).toHaveBeenLastCalledWith("list_index_documents", { projectId: 7, state: "failed", limit: 500, offset: 100 });
  });

  it("confirm_index_full_load leva sampleRequestId e confirmed", async () => {
    invokeMock.mockResolvedValue({ requestId: 3, kind: "full_load", documentCount: 2 });
    await api.confirmIndexFullLoad(7, 9, true);
    expect(invokeMock).toHaveBeenLastCalledWith("confirm_index_full_load", { projectId: 7, sampleRequestId: 9, confirmed: true });
  });

  it("retry_index_documents sem lista = todos os falhos; com lista, documentIds", async () => {
    invokeMock.mockResolvedValue({ requestId: 1, documentCount: 2 });
    await api.retryIndexDocuments(7);
    expect(invokeMock).toHaveBeenLastCalledWith("retry_index_documents", { projectId: 7 });
    await api.retryIndexDocuments(7, [1, 2]);
    expect(invokeMock).toHaveBeenLastCalledWith("retry_index_documents", { projectId: 7, documentIds: [1, 2] });
  });

  it("recusa antes do IPC: id inválido, estado fora da lista, limite, offset e ids demais", async () => {
    const bad: Array<() => Promise<unknown>> = [
      () => api.getIndexStatus(0),
      () => api.getIndexStatus(1.5),
      () => api.listIndexDocuments(7, { state: "done" }),
      () => api.listIndexDocuments(7, { limit: 0 }),
      () => api.listIndexDocuments(7, { limit: 501 }),
      () => api.listIndexDocuments(7, { offset: -1 }),
      () => api.confirmIndexFullLoad(7, 0, true),
      () => api.retryIndexDocuments(7, []),
      () => api.retryIndexDocuments(7, Array.from({ length: 101 }, (_, i) => i + 1)),
      () => api.retryIndexDocuments(7, [1, 0]),
    ];
    for (const call of bad) await expect(call()).rejects.toEqual({ code: "invalidParams", detail: null });
    expect(invokeMock).not.toHaveBeenCalled();
  });

  it("resposta sem as chaves esperadas vira `io`", async () => {
    invokeMock.mockResolvedValue({ projectId: 7 });
    await expect(api.getIndexStatus(7)).rejects.toEqual({ code: "io", detail: null });
    invokeMock.mockResolvedValue(null);
    await expect(api.getIndexSample(7)).rejects.toEqual({ code: "io", detail: null });
  });

  it("erro do núcleo (404 da amostra) chega como AppError com o corpo da API", async () => {
    const failure = { code: "apiError", detail: null, api: { status: 404, code: "not_found", message: "x" } };
    invokeMock.mockImplementation(() => Promise.reject(failure));
    const caught = await api.getIndexSample(7).then(
      () => null,
      (e: unknown) => e,
    );
    expect(caught).toEqual(failure);
  });

  it("comandos do worker de embeddings e dos modelos", async () => {
    invokeMock.mockResolvedValue({ alreadyInState: false });
    await api.startEmbedWorker();
    expect(invokeMock).toHaveBeenLastCalledWith("start_embed_worker", undefined);
    await api.stopEmbedWorker();
    expect(invokeMock).toHaveBeenLastCalledWith("stop_embed_worker", undefined);
    invokeMock.mockResolvedValue({});
    await api.resolvePreviousEmbedWorker("keep");
    expect(invokeMock).toHaveBeenLastCalledWith("resolve_previous_embed_worker", { action: "keep" });
    await api.prepareIndexModels(true);
    expect(invokeMock).toHaveBeenLastCalledWith("prepare_index_models", { confirmed: true });
  });

  it("todo comando chamado existe registrado no núcleo (lib.rs)", () => {
    for (const command of [
      "get_index_status", "list_index_documents", "get_index_sample_proposal", "request_index_sample", "get_index_sample",
      "confirm_index_full_load", "retry_index_documents", "set_index_auto", "start_embed_worker", "stop_embed_worker",
      "resolve_previous_embed_worker", "prepare_index_models",
    ]) {
      expect(libRs).toContain(`::${command},`);
    }
  });
});
