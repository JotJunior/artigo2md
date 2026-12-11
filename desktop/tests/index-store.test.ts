// Tarefa 6.4.5 (desktop-index): store da seção "Índice" com `api` simulado e relógio falso. Progresso refletido em até 5 s,
// resposta atrasada descartada, "sem resposta" preserva o valor antigo e a fase sai só de campos da API.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  deriveIndexPhase,
  INDEX_POLL_MS,
  INDEX_READ_TIMEOUT_MS,
  IndexStore,
  type IndexApi,
} from "../src/lib/index.svelte";
import { indexMessages } from "../src/lib/index-messages";
import type { AppError, IndexStatus, SampleResult } from "../src/lib/types";

function status(over: Partial<IndexStatus> = {}, counts: Partial<IndexStatus["counts"]> = {}): IndexStatus {
  return {
    projectId: 1,
    embeddingModel: { name: "modelo", revision: "rev", dimension: 768 },
    counts: { total: 10, eligible: 8, indexed: 0, failed: 0, pending: 8, inProgress: 0, outdated: 0, notEligible: 2, absent: 0, ...counts },
    searchableChunks: 0,
    autoIndex: true,
    fullLoadConfirmedAt: null,
    currentRequest: null,
    ...over,
  };
}

function sampleResult(over: Partial<SampleResult> = {}): SampleResult {
  return {
    requestId: 5,
    finished: true,
    documents: 5,
    indexed: 5,
    failed: 0,
    failureRate: 0,
    measured: { seconds: 10, bytes: 1000, chunks: 50 },
    fullLoadEstimate: { label: "estimativa derivada do medido", documents: 3, seconds: 6, bytes: 600 },
    ...over,
  };
}

const apiError = (httpStatus: number, code: string, message = "Mensagem da API."): AppError => ({
  code: "apiError",
  detail: null,
  api: { status: httpStatus, code, message },
});
const noSample = apiError(404, "not_found", "Nenhuma amostra pedida.");

interface Script {
  status: Array<IndexStatus | AppError>;
  sample: Array<SampleResult | AppError>;
}

/** Cliente que devolve as respostas na ordem do roteiro; a última se repete. */
function scripted(script: Script) {
  let s = 0;
  let m = 0;
  const calls = { status: 0, sample: 0 };
  const client: IndexApi = {
    async getIndexStatus() {
      calls.status += 1;
      const next = script.status[Math.min(s++, script.status.length - 1)]!;
      if ("code" in next) throw next;
      return next;
    },
    async getIndexSample() {
      calls.sample += 1;
      const next = script.sample[Math.min(m++, script.sample.length - 1)]!;
      if ("code" in next) throw next;
      return next;
    },
  };
  return { client, calls };
}

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("fase derivada só de campos da API (6.4.2)", () => {
  const running = (kind: string) => status({ currentRequest: { id: 1, kind, done: 1, total: 5 } });
  const done = sampleResult();
  const cases: Array<[string, Parameters<typeof deriveIndexPhase>[0], string]> = [
    ["arquivado vence tudo", { archived: true, status: status(), sample: done }, "archived"],
    ["sem status lido", { archived: false, status: null, sample: null }, "noEligible"],
    ["sem aptos", { archived: false, status: status({}, { eligible: 0, total: 3, notEligible: 3, pending: 0 }), sample: "none" }, "noEligible"],
    ["amostra em curso", { archived: false, status: running("sample"), sample: "none" }, "sampleRunning"],
    ["carga completa em curso", { archived: false, status: running("full_load"), sample: done }, "fullLoadRunning"],
    ["sem amostra", { archived: false, status: status(), sample: "none" }, "sampleReady"],
    ["amostra ainda não lida", { archived: false, status: status(), sample: null }, "sampleReady"],
    ["amostra não concluída sem pedido", { archived: false, status: status(), sample: sampleResult({ finished: false }) }, "sampleReady"],
    ["amostra concluída, carga não confirmada", { archived: false, status: status(), sample: done }, "fullLoadReady"],
    ["carga confirmada sem pedido", { archived: false, status: status({ fullLoadConfirmedAt: "2026-12-11T00:00:00Z" }), sample: done }, "complete"],
    ["nova tentativa em curso não muda a fase da carga", { archived: false, status: running("retry"), sample: done }, "fullLoadReady"],
    ["nova tentativa depois da carga confirmada", { archived: false, status: status({ fullLoadConfirmedAt: "2026-12-11T00:00:00Z", currentRequest: { id: 2, kind: "retry", done: 0, total: 1 } }), sample: done }, "complete"],
    ["tipo de pedido desconhecido", { archived: false, status: running("tipo_novo"), sample: "none" }, "sampleReady"],
  ];
  for (const [name, input, phase] of cases) {
    it(name, () => expect(deriveIndexPhase(input)).toBe(phase));
  }

  it("não recalcula contagens: usa só `eligible`, mesmo com números inconsistentes", () => {
    expect(deriveIndexPhase({ archived: false, status: status({}, { eligible: 1, indexed: 99, total: 0 }), sample: "none" })).toBe("sampleReady");
  });
});

describe("IndexStore: leitura (6.4.4)", () => {
  it("lê o status e, no mesmo ciclo, a amostra; 404 da amostra vira 'none'", async () => {
    const { client, calls } = scripted({ status: [status()], sample: [noSample] });
    const store = new IndexStore({ client, now: () => new Date("2026-12-11T10:00:00Z") });
    await store.open(1, false);
    expect(store.status?.counts.eligible).toBe(8);
    expect(store.sample).toBe("none");
    expect(store.lastOkAt?.toISOString()).toBe("2026-12-11T10:00:00.000Z");
    expect(store.noResponse).toBe(false);
    expect(store.phase).toBe("sampleReady");
    expect(calls).toEqual({ status: 1, sample: 1 });
  });

  it("falha de status: não lê a amostra, marca 'sem resposta' e mantém o último valor", async () => {
    const { client, calls } = scripted({ status: [status(), { code: "apiUnavailable", detail: null }], sample: [sampleResult()] });
    const store = new IndexStore({ client });
    await store.open(1, false);
    const before = store.status;
    await store.refresh();
    expect(store.noResponse).toBe(true);
    expect(store.status).toBe(before);
    expect(store.error).toContain("serviços locais");
    expect(calls.sample).toBe(1);
  });

  it("a retomada limpa 'sem resposta' e o erro", async () => {
    const { client } = scripted({ status: [status(), { code: "apiUnavailable", detail: null }, status({ searchableChunks: 7 })], sample: [sampleResult()] });
    const store = new IndexStore({ client });
    await store.open(1, false);
    await store.refresh();
    expect(store.noResponse).toBe(true);
    await store.refresh();
    expect(store.noResponse).toBe(false);
    expect(store.error).toBeNull();
    expect(store.status?.searchableChunks).toBe(7);
  });

  it("erro 503 da API (banco indisponível) mostra a mensagem e não apresenta o valor antigo como atual", async () => {
    const { client } = scripted({ status: [status(), apiError(503, "database_unavailable", "O banco de dados não está disponível.")], sample: [noSample] });
    const store = new IndexStore({ client });
    await store.open(1, false);
    await store.refresh();
    expect(store.noResponse).toBe(true);
    expect(store.error).toBe("O banco de dados não está disponível.");
  });

  it("prazo de 5 s estourado conta como 'sem resposta'", async () => {
    const client: IndexApi = {
      getIndexStatus: () => new Promise(() => {}),
      getIndexSample: () => new Promise(() => {}),
    };
    const store = new IndexStore({ client });
    const opening = store.open(1, false);
    await vi.advanceTimersByTimeAsync(INDEX_READ_TIMEOUT_MS + 1);
    await opening;
    expect(store.noResponse).toBe(true);
    expect(store.status).toBeNull();
  });

  it("status 200 com falha na amostra também é 'sem resposta' e não promove o status como atual", async () => {
    const { client } = scripted({ status: [status()], sample: [{ code: "apiUnavailable", detail: null }] });
    const store = new IndexStore({ client });
    await store.open(1, false);
    expect(store.noResponse).toBe(true);
    expect(store.status).toBeNull();
  });

  it("404 de projeto chama `onGone` e não deixa erro de rede na tela", async () => {
    const { client } = scripted({ status: [apiError(404, "not_found", "Projeto não encontrado.")], sample: [noSample] });
    const onGone = vi.fn();
    const store = new IndexStore({ client, onGone });
    await store.open(1, false);
    expect(onGone).toHaveBeenCalledTimes(1);
    expect(store.noResponse).toBe(false);
  });

  it("projeto arquivado: fase 'archived' com o status ainda legível", async () => {
    const { client } = scripted({ status: [status()], sample: [noSample] });
    const store = new IndexStore({ client });
    await store.open(1, true);
    expect(store.phase).toBe("archived");
    expect(store.status?.counts.total).toBe(10);
  });
});

describe("IndexStore: consulta periódica (6.4.3)", () => {
  const request = (done: number) => status({ currentRequest: { id: 3, kind: "sample", done, total: 5 } });

  it("com pedido em curso e a aba visível consulta a cada 2 s e reflete o progresso em até 5 s", async () => {
    const { client, calls } = scripted({ status: [request(0), request(2), request(5)], sample: [noSample] });
    const store = new IndexStore({ client });
    await store.setVisible(true);
    await store.open(1, false);
    expect(store.status?.currentRequest?.done).toBe(0);
    await vi.advanceTimersByTimeAsync(INDEX_POLL_MS);
    expect(store.status?.currentRequest?.done).toBe(2);
    await vi.advanceTimersByTimeAsync(INDEX_POLL_MS);
    expect(store.status?.currentRequest?.done).toBe(5);
    expect(INDEX_POLL_MS * 2).toBeLessThanOrEqual(5000);
    expect(calls.status).toBe(3);
  });

  it("a consulta para quando o pedido termina", async () => {
    const { client, calls } = scripted({ status: [request(1), status({ fullLoadConfirmedAt: null })], sample: [noSample] });
    const store = new IndexStore({ client });
    await store.setVisible(true);
    await store.open(1, false);
    await vi.advanceTimersByTimeAsync(INDEX_POLL_MS);
    expect(store.requestRunning).toBe(false);
    const total = calls.status;
    await vi.advanceTimersByTimeAsync(INDEX_POLL_MS * 5);
    expect(calls.status).toBe(total);
  });

  it("sem a aba visível não há consulta periódica; ao voltar a ficar visível lê na hora", async () => {
    const { client, calls } = scripted({ status: [request(1)], sample: [noSample] });
    const store = new IndexStore({ client });
    await store.open(1, false);
    await vi.advanceTimersByTimeAsync(INDEX_POLL_MS * 3);
    expect(calls.status).toBe(1);
    await store.setVisible(true);
    expect(calls.status).toBe(2);
    await vi.advanceTimersByTimeAsync(INDEX_POLL_MS);
    expect(calls.status).toBe(3);
    await store.setVisible(false);
    await vi.advanceTimersByTimeAsync(INDEX_POLL_MS * 3);
    expect(calls.status).toBe(3);
  });

  it("sem pedido em curso não há laço: lê ao abrir e depois de cada ação", async () => {
    const { client, calls } = scripted({ status: [status()], sample: [noSample] });
    const store = new IndexStore({ client });
    await store.setVisible(true);
    await store.open(1, false);
    await vi.advanceTimersByTimeAsync(INDEX_POLL_MS * 5);
    expect(calls.status).toBe(1);
    const result = await store.perform(async () => "ok");
    expect(result).toEqual({ ok: true, value: "ok" });
    expect(calls.status).toBe(2);
  });

  it("falha de consulta com pedido em curso mantém o laço e tenta de novo no ciclo seguinte", async () => {
    const { client, calls } = scripted({
      status: [request(1), { code: "apiUnavailable", detail: null }, request(4)],
      sample: [noSample],
    });
    const store = new IndexStore({ client });
    await store.setVisible(true);
    await store.open(1, false);
    await vi.advanceTimersByTimeAsync(INDEX_POLL_MS);
    expect(store.noResponse).toBe(true);
    expect(store.status?.currentRequest?.done).toBe(1);
    await vi.advanceTimersByTimeAsync(INDEX_POLL_MS);
    expect(store.noResponse).toBe(false);
    expect(store.status?.currentRequest?.done).toBe(4);
    expect(calls.status).toBe(3);
  });

  it("resposta atrasada é descartada pela guarda de geração", async () => {
    const resolvers: Array<(value: IndexStatus) => void> = [];
    const client: IndexApi = {
      getIndexStatus: () => new Promise<IndexStatus>((resolve) => resolvers.push(resolve)),
      getIndexSample: async () => {
        throw noSample;
      },
    };
    const store = new IndexStore({ client });
    const first = store.open(1, false);
    await vi.advanceTimersByTimeAsync(0);
    const second = store.refresh();
    await vi.advanceTimersByTimeAsync(0);
    expect(resolvers).toHaveLength(2);
    resolvers[1]!(status({ searchableChunks: 2 }));
    await second;
    resolvers[0]!(status({ searchableChunks: 99 }));
    await first;
    expect(store.status?.searchableChunks).toBe(2);
  });

  it("trocar de projeto (close) descarta a resposta em voo do anterior", async () => {
    let resolveFirst: (value: IndexStatus) => void = () => {};
    const client: IndexApi = {
      getIndexStatus: () => new Promise<IndexStatus>((resolve) => (resolveFirst = resolve)),
      getIndexSample: async () => sampleResult(),
    };
    const store = new IndexStore({ client });
    const opening = store.open(1, false);
    await vi.advanceTimersByTimeAsync(0);
    store.close();
    resolveFirst(status({ searchableChunks: 5 }));
    await opening;
    expect(store.status).toBeNull();
    expect(store.projectId).toBeNull();
  });
});

describe("IndexStore.perform (ações)", () => {
  it("uma ação de cada vez: com outra em andamento devolve operationInProgress sem executar", async () => {
    const { client } = scripted({ status: [status()], sample: [noSample] });
    const store = new IndexStore({ client });
    await store.open(1, false);
    let release: () => void = () => {};
    const first = store.perform(() => new Promise<void>((resolve) => (release = resolve)));
    const action = vi.fn(async () => 1);
    expect(store.busy).toBe(true);
    const second = await store.perform(action);
    expect(second.ok).toBe(false);
    expect(action).not.toHaveBeenCalled();
    release();
    await first;
    expect(store.busy).toBe(false);
  });

  it("409 de estado mostra o motivo da API e recarrega o status", async () => {
    const { client, calls } = scripted({ status: [status(), status({ searchableChunks: 3 })], sample: [noSample] });
    const store = new IndexStore({ client });
    await store.open(1, false);
    const result = await store.perform(async () => {
      throw apiError(409, "invalid_transition", "Já existe uma amostra em andamento.");
    });
    expect(result.ok).toBe(false);
    expect(store.error).toBe("Já existe uma amostra em andamento.");
    expect(store.status?.searchableChunks).toBe(3);
    expect(calls.status).toBe(2);
  });

  it("422 em full-load é a troca de amostra: explica, recarrega a amostra e mostra a message da API", async () => {
    const { client, calls } = scripted({ status: [status()], sample: [sampleResult({ requestId: 5 }), sampleResult({ requestId: 8 })] });
    const store = new IndexStore({ client });
    await store.open(1, false);
    const result = await store.perform(async () => {
      throw apiError(422, "validation_failed", "O campo sample_request_id não é a amostra corrente.");
    }, "full-load");
    expect(result.ok).toBe(false);
    expect((store.sample as SampleResult).requestId).toBe(8);
    expect(store.error).toContain(indexMessages.sampleChanged);
    expect(store.error).toContain("O campo sample_request_id não é a amostra corrente.");
    expect(calls.sample).toBe(2);
  });

  it("422 fora de full-load não recarrega nada", async () => {
    const { client, calls } = scripted({ status: [status()], sample: [noSample] });
    const store = new IndexStore({ client });
    await store.open(1, false);
    await store.perform(async () => {
      throw apiError(422, "validation_failed", "O campo document_ids aceita no máximo 100 identificadores.");
    });
    expect(store.error).toBe("O campo document_ids aceita no máximo 100 identificadores.");
    expect(calls.status).toBe(1);
  });

  it("404 de projeto numa ação chama `onGone`", async () => {
    const { client } = scripted({ status: [status()], sample: [noSample] });
    const onGone = vi.fn();
    const store = new IndexStore({ client, onGone });
    await store.open(1, false);
    await store.perform(async () => {
      throw apiError(404, "not_found", "Projeto não encontrado.");
    });
    expect(onGone).toHaveBeenCalledTimes(1);
  });

  it("`applyStatus` substitui o status exibido pelo devolvido pela ação (FR-030)", async () => {
    const { client } = scripted({ status: [status()], sample: [noSample] });
    const store = new IndexStore({ client });
    await store.open(1, false);
    store.applyStatus(status({ autoIndex: false }));
    expect(store.status?.autoIndex).toBe(false);
    expect(store.noResponse).toBe(false);
  });
});
