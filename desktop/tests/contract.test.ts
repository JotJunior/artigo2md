// Teste de contrato (tarefa 4.1.4, cenário 9 do quickstart): confere a serialização real do Rust,
// gravada por `cargo test` em desktop/src-tauri/target/contract-samples.json, contra os tipos de
// `types.ts` e os enums do contrato. O arquivo é um artefato de build (ignorado pelo git): rode
// `cargo test` antes de `npm test`. Sem ele, os testes que dependem dele são pulados com aviso;
// o restante do arquivo (guardas de formato) roda sempre.

import { describe, expect, it } from "vitest";
import {
  APPEARANCES,
  ERROR_CODES,
  FONT_SIZES,
  type AddOutcome,
  type ApiStatus,
  type DataDirInfo,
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
const SETTINGS_KEYS = ["apiPort", "appearance", "schemaVersion", "sidebarCollapsed", "sidebarWidth", "viewerFontSize"];

function assertSettings(value: UserSettings): void {
  expect(Object.keys(value).sort()).toEqual(SETTINGS_KEYS);
  expect(value.schemaVersion).toBe(2);
  expect(Number.isInteger(value.apiPort)).toBe(true);
  expect(value.apiPort).toBeGreaterThanOrEqual(1);
  expect(value.apiPort).toBeLessThanOrEqual(65535);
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
      expect(Object.keys(value).sort()).toEqual(["dataDir", "folder", "settings", "warnings"]);
      assertSettings(value.settings);
      for (const w of value.warnings) expect(["settingsReset", "lastFolderUnavailable"]).toContain(w);
    }
    expect(samples.getStartupState.folder).toBeNull();
    expect(Object.keys(samples.getStartupStateWithFolder.folder)).toEqual(["displayName"]);
  });

  it("pasta de dados: DataDirInfo no startup e em pick_data_dir (desktop-projects, FR-021)", () => {
    expect(samples.getStartupState.dataDir).toBeNull();
    for (const [key, available] of [
      ["getStartupStateWithDataDir", true],
      ["getStartupStateDataDirGone", false],
    ] as const) {
      const info = samples[key].dataDir as DataDirInfo;
      expect(Object.keys(info).sort()).toEqual(["available", "path"]);
      expect(info.path).toMatch(/^\//);
      expect(info.available).toBe(available);
      assertSettings(samples[key].settings);
    }
    expect(Object.keys(samples.pickDataDir)).toEqual(["dataDir"]);
    expect(samples.pickDataDir.dataDir.available).toBe(true);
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
    assertSettings(samples.resetSettings.settings);
    expect(Object.keys(samples.resetSettings).sort()).toEqual(["dataDir", "settings"]);
    expect(samples.resetSettings.dataDir).toBeNull();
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
        "dataDirMissing",
        "dataDirUnavailable",
        "invalidName",
        "operationInProgress",
        "projectArchived",
        "selectionExpired",
        "folderUnavailable",
        "invalidSettings",
        "invalidDataDir",
        "invalidPort",
        "io",
        "noFolderOpen",
        "notFound",
        "notMarkdown",
        "notText",
        "outsideFolder",
        "permissionDenied",
        "tooLarge",
        "unsupportedFormat",
      ].sort(),
    );
  });
});
