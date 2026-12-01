// Peças da interface nova que não dependem de componente: ícones, tons da infraestrutura, marca do
// projeto e textos de contagem. O estado nunca pode depender só da cor (FR-042 c, FR-006): cada um
// precisa de um ícone de forma própria e de um texto.

import { describe, expect, it } from "vitest";

import { AVATAR_HUES, projectHue, projectInitials } from "../src/lib/avatar";
import { ICONS, type IconName } from "../src/lib/icons";
import {
  TONE_ICONS,
  firstRunTone,
  foldersTone,
  poolTone,
  runtimeTone,
  serviceTone,
  servicesTone,
  stepTone,
  toneLabels,
  worstTone,
  type Tone,
} from "../src/lib/infra-tones";
import { notProcessedText } from "../src/lib/messages";
import { DOCUMENT_STATUSES, statusDisplay } from "../src/lib/project-status";
import type { FirstRunStep, InfraSnapshot } from "../src/lib/types";
import fixture from "./fixtures/infra-snapshot.json";

const snapshot = fixture as unknown as InfraSnapshot;

describe("ícones", () => {
  it("todo ícone é um caminho SVG não vazio, sem recurso externo", () => {
    for (const [name, path] of Object.entries(ICONS)) {
      expect(path, name).toMatch(/^M[0-9 .,\-a-zA-Z]+$/);
      expect(path, name).not.toMatch(/url|http|data:/i);
    }
  });

  it("cada status de documento tem ícone próprio, inclusive o desconhecido", () => {
    const icons = [...DOCUMENT_STATUSES.map((status) => statusDisplay(status).icon), statusDisplay("novo_valor").icon];
    for (const icon of icons) expect(ICONS[icon]).toBeDefined();
    expect(new Set(icons.map((icon) => ICONS[icon])).size).toBe(icons.length);
  });
});

describe("tons da infraestrutura", () => {
  const tones: Tone[] = ["ok", "warn", "bad", "idle", "pending"];

  it("cada tom tem ícone de forma própria e texto em português", () => {
    expect(new Set(tones.map((tone) => ICONS[TONE_ICONS[tone] as IconName])).size).toBe(tones.length);
    expect(tones.map((tone) => toneLabels[tone])).toEqual(["sem problemas", "atenção", "com problema", "parado", "pendente"]);
  });

  it("serviços, workers, Docker e etapas viram o tom esperado", () => {
    expect([serviceTone("healthy"), serviceTone("starting"), serviceTone("unhealthy"), serviceTone("stopped")]).toEqual(["ok", "warn", "bad", "idle"]);
    expect([poolTone("running"), poolTone("stopping"), poolTone("crashed"), poolTone("orphanFound"), poolTone("stopped")]).toEqual([
      "ok",
      "warn",
      "bad",
      "bad",
      "idle",
    ]);
    expect([runtimeTone("ready"), runtimeTone("stopped"), runtimeTone("noRuntime"), runtimeTone("dockerUntrusted")]).toEqual(["ok", "warn", "bad", "bad"]);
    expect([stepTone("done"), stepTone("downloading"), stepTone("failed"), stepTone("pending")]).toEqual(["ok", "warn", "bad", "pending"]);
  });

  it("num bloco com vários itens vale o tom mais grave", () => {
    expect(worstTone([])).toBe("ok");
    expect(worstTone(["ok", "idle"])).toBe("idle");
    expect(worstTone(["idle", "pending", "ok"])).toBe("pending");
    expect(worstTone(["ok", "warn", "idle"])).toBe("warn");
    expect(worstTone(["warn", "bad", "ok"])).toBe("bad");
  });

  it("o retrato de exemplo: serviços com problema, pasta do repositório com problema e download falho", () => {
    expect(servicesTone(snapshot)).toBe("bad"); // RabbitMQ com problema
    expect(foldersTone(snapshot)).toBe("bad"); // repositório `modelsUnsupported`
    expect(firstRunTone(snapshot.firstRun)).toBe("bad"); // imagens com falha
  });

  it("consumidor de eventos desconectado pede atenção mesmo com os serviços saudáveis", () => {
    const healthy: InfraSnapshot = {
      ...snapshot,
      services: snapshot.services.map((service) => ({ ...service, state: "healthy" as const })),
      consumerConnected: false,
    };
    expect(servicesTone(healthy)).toBe("warn");
    expect(servicesTone({ ...healthy, consumerConnected: true })).toBe("ok");
  });

  it("etapas todas concluídas: sem problemas; nenhuma etapa: sem problemas", () => {
    const done = snapshot.firstRun.map((step): FirstRunStep => ({ ...step, state: "done", failure: null }));
    expect(firstRunTone(done)).toBe("ok");
    expect(firstRunTone([])).toBe("ok");
  });
});

describe("marca do projeto", () => {
  it("iniciais das duas primeiras palavras, ou as duas primeiras letras de um nome só", () => {
    expect(projectInitials("Tese de mestrado")).toBe("TD");
    expect(projectInitials("  artigos  ")).toBe("AR");
    expect(projectInitials("É")).toBe("É");
    expect(projectInitials("órgãos públicos")).toBe("ÓP");
    expect(projectInitials("   ")).toBe("?");
  });

  it("a cor depende só do nome e fica dentro das cores disponíveis", () => {
    for (const name of ["Tese de mestrado", "A", "Relatórios técnicos", ""]) {
      const hue = projectHue(name);
      expect(hue).toBe(projectHue(name));
      expect(hue).toBeGreaterThanOrEqual(0);
      expect(hue).toBeLessThan(AVATAR_HUES);
    }
  });
});

describe("contagem de não processados", () => {
  it("singular e plural", () => {
    expect(notProcessedText(0)).toBe("0 documentos não processados");
    expect(notProcessedText(1)).toBe("1 documento não processado");
    expect(notProcessedText(7)).toBe("7 documentos não processados");
  });
});
