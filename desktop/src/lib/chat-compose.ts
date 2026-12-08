// Validação local da pergunta (FR-009; decisão 1.3.2): 1 a 4000 caracteres depois de remover os espaços das pontas, sem
// NUL, sem substituto isolado e sem caractere de controle além de tabulação, quebra de linha e `\r`. Espelha
// `parse_content` de `src/artigo2md/api/routes/conversations.py` sem ser mais estrita; o servidor é a autoridade (422).

import { MAX_CONTENT_CHARS } from "./chat";
import { codePointLength } from "./chat-format";
import { messages } from "./messages";

export type QuestionCheck = { ok: true; content: string } | { ok: false; reason: "empty" | "tooLong" | "controlChars"; detail: string };

// Cc: controles C0 e C1 (inclui NUL); Cs: substituto isolado. Tabulação, `\n` e `\r` são aceitos.
const FORBIDDEN = /[\p{Cc}\p{Cs}]/u;
const ALLOWED_CONTROLS = /[\t\n\r]/g;

export function checkQuestion(raw: string): QuestionCheck {
  const content = raw.trim();
  if (content === "") return { ok: false, reason: "empty", detail: messages.chatQuestionEmpty };
  if (codePointLength(content) > MAX_CONTENT_CHARS) return { ok: false, reason: "tooLong", detail: messages.chatQuestionTooLong };
  if (FORBIDDEN.test(content.replace(ALLOWED_CONTROLS, ""))) {
    return { ok: false, reason: "controlChars", detail: messages.chatQuestionControlChars };
  }
  return { ok: true, content };
}
