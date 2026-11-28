// Tarefa 4.2.3 (FR-002, SC-008): cada wrapper de processamento em `api.ts` chama um comando registrado em
// `generate_handler!` (lib.rs) com exatamente os argumentos camelCase do contrato (parâmetros do comando em
// `processing_commands.rs`), e a lista de motores do webview é a mesma do núcleo Rust.

import { beforeEach, describe, expect, it, vi } from "vitest";

const calls: { command: string; args: Record<string, unknown> | undefined }[] = [];

vi.mock("@tauri-apps/api/core", () => ({
  invoke: vi.fn(async (command: string, args?: Record<string, unknown>) => {
    calls.push({ command, args });
    return null;
  }),
  Channel: class {
    onmessage: ((value: unknown) => void) | null = null;
  },
}));

import * as api from "../src/lib/api";
import { REQUESTED_ENGINES } from "../src/lib/processing-types";
import libRs from "../src-tauri/src/lib.rs?raw";
import commandsRs from "../src-tauri/src/processing_commands.rs?raw";
import enginesRs from "../src-tauri/src/api_client/processing.rs?raw";

// Os fontes do Rust entram como texto pelo Vite (`?raw`), sem tipos de Node nem dependência do cwd.

const camel = (name: string): string => name.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase());

/** Comandos `processing_commands::<nome>` listados em `generate_handler!`. */
function registered(): string[] {
  const start = libRs.indexOf("generate_handler![");
  const end = start + libRs.slice(start).indexOf("])");
  return [...libRs.slice(start, end).matchAll(/processing_commands::(\w+)/g)].map((m) => m[1]);
}

/** Parâmetros (camelCase) de um comando `#[tauri::command]`, sem os injetados (`State`, `AppHandle`). */
function commandParams(name: string): string[] {
  const match = new RegExp(`pub async fn ${name}\\(([^)]*)\\)`).exec(commandsRs);
  expect(match, `comando ${name} em processing_commands.rs`).not.toBeNull();
  return [...match![1].matchAll(/^\s*(\w+):\s*([^,]+),?$/gm)]
    .filter((m) => !/^(State|AppHandle)\b/.test(m[2].trim()))
    .map((m) => camel(m[1]));
}

const cases: [string, string, () => Promise<unknown>, Record<string, unknown>][] = [
  ["getProcessingSnapshot", "get_processing_snapshot", () => api.getProcessingSnapshot(7), { projectId: 7 }],
  ["getJobs", "get_jobs", () => api.getJobs([1, 2]), { jobIds: [1, 2] }],
  ["cancelJob", "cancel_job", () => api.cancelJob(3), { jobId: 3 }],
  ["getJobDetails", "get_job_details", () => api.getJobDetails(3), { jobId: 3 }],
  ["getDocumentResult", "get_document_result", () => api.getDocumentResult(9), { documentId: 9 }],
  ["getDocumentHistory", "get_document_history", () => api.getDocumentHistory(9, 100), { documentId: 9, offset: 100 }],
  ["retryDocument", "retry_document", () => api.retryDocument(7, 9), { projectId: 7, documentId: 9 }],
  [
    "reprocessDocument",
    "reprocess_document",
    () => api.reprocessDocument(7, 9, "docling"),
    { projectId: 7, documentId: 9, engine: "docling" },
  ],
  ["getConsumerStatus", "get_consumer_status", () => api.getConsumerStatus(), {}],
  ["closeProjectEvents", "close_project_events", () => api.closeProjectEvents(), {}],
  ["exportProjectMarkdown", "export_project_markdown", () => api.exportProjectMarkdown(7), { projectId: 7 }],
];

beforeEach(() => {
  calls.length = 0;
});

describe("wrappers de processamento x comandos registrados (FR-002, SC-008)", () => {
  it.each(cases)("%s chama %s com os argumentos do contrato", async (_wrapper, command, run, expected) => {
    await run();
    expect(calls).toHaveLength(1);
    expect(calls[0].command).toBe(command);
    expect(registered()).toContain(command);
    // Mesmos nomes de argumento que o comando Rust declara (conversão camelCase do Tauri).
    expect(Object.keys(calls[0].args ?? {}).sort()).toEqual(commandParams(command).sort());
    expect(calls[0].args ?? {}).toEqual(expected);
  });

  it("openProjectEvents cria o Channel e o entrega em `onEvent`", async () => {
    const received: unknown[] = [];
    await api.openProjectEvents(7, (batch) => received.push(batch));
    expect(calls).toHaveLength(1);
    expect(calls[0].command).toBe("open_project_events");
    expect(registered()).toContain("open_project_events");
    expect(Object.keys(calls[0].args ?? {}).sort()).toEqual(commandParams("open_project_events").sort());
    const args = calls[0].args as { projectId: number; onEvent: { onmessage: (v: unknown) => void } };
    expect(args.projectId).toBe(7);
    args.onEvent.onmessage({ projectId: 7, generation: 1, events: [] });
    expect(received).toEqual([{ projectId: 7, generation: 1, events: [] }]);
  });

  it("os 12 comandos registrados têm wrapper (nenhum a mais, nenhum a menos)", () => {
    const wrapped = [...cases.map((c) => c[1]), "open_project_events"].sort();
    expect(registered().sort()).toEqual(wrapped);
  });

  it("a lista de motores do webview é a do núcleo Rust (os cinco valores da API)", () => {
    const match = /pub const REQUESTED_ENGINES: \[&str; \d+\] = \[([^\]]*)\]/.exec(enginesRs);
    expect(match).not.toBeNull();
    const fromRust = [...match![1].matchAll(/"([^"]+)"/g)].map((m) => m[1]);
    expect([...REQUESTED_ENGINES]).toEqual(fromRust);
    expect(REQUESTED_ENGINES).toHaveLength(5);
  });
});
