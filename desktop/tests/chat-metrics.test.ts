// Tarefa 3.3.5 (desktop-chat): SC-001 (do `text_delta` no store até o texto no DOM) e SC-002 (indicação de consulta em
// 100% das respostas com `tool_round`). O store usa o relógio real (quadro de animação) e a sonda `LiveProbe` mostra
// o que ele expõe; a mesma medição é repetida com o MessageView real na tarefa 3.6.

import { flushSync } from "svelte";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { ChatEvent, ChatSendEnd, Message } from "../src/lib/chat";
import { ChatStore, type ChatClient } from "../src/lib/chat.svelte";
import { chatToolRoundText } from "../src/lib/messages";
import fixtures from "./fixtures/chat-contract.json";
import LiveProbe from "./fixtures/LiveProbe.svelte";
import { Harness, until } from "./ui-helpers";

/** Meta SC-001: primeiro texto no DOM em até 1 s após o app recebê-lo (research Decision 10). */
const SC001_LIMIT_MS = 1000;

function liveClient() {
  let emit: (event: ChatEvent) => void = () => undefined;
  let finish: (end: ChatSendEnd) => void = () => undefined;
  const client: ChatClient = {
    conversationMessages: async () => ({ messages: [] }),
    conversationGet: async () => fixtures.conversation as never,
    chatSend: (_id, _content, onEvent) => {
      emit = onEvent;
      return new Promise<ChatSendEnd>((resolve) => (finish = resolve));
    },
    chatStop: async () => ({ cancelled: false, message_id: null }),
  };
  return { client, emit: (event: ChatEvent) => emit(event), finish: (end: ChatSendEnd) => finish(end) };
}

const started = (messageId: number): ChatEvent => ({
  kind: "message_started",
  conversation_id: 1,
  user_message_id: messageId - 1,
  message_id: messageId,
  provider: "anthropic",
  model: "claude-haiku",
});

describe("SC-001: do text_delta no store até o DOM", () => {
  const harness = new Harness();
  beforeEach(() => harness.setup());
  afterEach(() => harness.teardown());

  it("o texto recebido aparece no DOM em muito menos de 1 s, em todos os deltas medidos", async () => {
    const fake = liveClient();
    const store = new ChatStore(fake.client);
    const view = store.view(1);
    const root = harness.render(LiveProbe, { view });
    void store.send(1, "P");
    fake.emit(started(10));
    flushSync();
    const delays: number[] = [];
    let expected = "";
    for (let i = 0; i < 10; i += 1) {
      const piece = `trecho ${i} `;
      expected += piece;
      const t0 = performance.now();
      fake.emit({ kind: "text_delta", message_id: 10, text: piece });
      await until(() => root.querySelector(".live-text")?.textContent === expected);
      delays.push(performance.now() - t0);
    }
    expect(Math.max(...delays)).toBeLessThan(SC001_LIMIT_MS);
    // A ordem recebida é a ordem exibida.
    expect(root.querySelector(".live-text")!.textContent).toBe(expected);
  });

  it("vários deltas no mesmo quadro chegam juntos e na ordem", async () => {
    const fake = liveClient();
    const store = new ChatStore(fake.client);
    const view = store.view(1);
    const root = harness.render(LiveProbe, { view });
    void store.send(1, "P");
    fake.emit(started(10));
    for (const piece of ["a", "b", "c", "d"]) fake.emit({ kind: "text_delta", message_id: 10, text: piece });
    await until(() => root.querySelector(".live-text")?.textContent === "abcd");
  });
});

describe("SC-002: indicação de consulta ao acervo em 100% das respostas com tool_round", () => {
  const harness = new Harness();
  beforeEach(() => harness.setup());
  afterEach(() => harness.teardown());

  it("cada resposta com tool_round mostra a rodada e a indicação some em message_final", async () => {
    const fake = liveClient();
    const store = new ChatStore(fake.client);
    const view = store.view(1);
    const root = harness.render(LiveProbe, { view });
    let shown = 0;
    const answers = 20;
    for (let n = 0; n < answers; n += 1) {
      const messageId = 10 + n * 2;
      const sending = store.send(1, `P${n}`);
      fake.emit(started(messageId));
      const round = (n % 3) + 1;
      fake.emit({ kind: "tool_round", message_id: messageId, round, calls: [{ name: "search_passages", outcome: "ok" }] });
      flushSync();
      if (root.querySelector(".tool-round")?.textContent === chatToolRoundText(round)) shown += 1;
      fake.emit({ kind: "message_final", message: { ...(fixtures.assistantMessage as unknown as Message), id: messageId } });
      flushSync();
      expect(root.querySelector(".tool-round")).toBeNull();
      fake.finish({ final_received: true });
      await sending;
    }
    expect(shown).toBe(answers);
  });

  it("a indicação cita só a rodada: nenhum nome de ferramenta nem resultado", async () => {
    const fake = liveClient();
    const store = new ChatStore(fake.client);
    const view = store.view(1);
    const root = harness.render(LiveProbe, { view });
    void store.send(1, "P");
    fake.emit(started(10));
    fake.emit({ kind: "tool_round", message_id: 10, round: 2, calls: [{ name: "search_passages", outcome: "ok" }] });
    flushSync();
    const text = root.querySelector(".tool-round")!.textContent!;
    expect(text).toBe("Consultando o acervo, rodada 2");
    expect(text).not.toMatch(/search_passages|ok/);
  });
});
