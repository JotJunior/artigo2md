# Teste de usabilidade do assistente — protocolo e registro (desktop-chat)

Modelo entregue pela feature `desktop-chat` (FR-049, SC-009). **Este arquivo não contém resultado.** A execução com 5 pessoas
reais e o preenchimento do registro são do operador (tarefas 9.2.1 a 9.2.3 de `tasks.md`); o agente não executa, não simula e
não estima nenhum valor. Não registre nome, e-mail nem outro dado pessoal: use só P1 a P5.

## Protocolo (copiado da seção "Protocolo do teste de usabilidade" de `spec.md`)

Responsável: o operador. Participantes: 5 pessoas reais, não técnicas, que nunca usaram o guia (fonte da definição de público: `docs/specs/llm-providers/spec.md`, SC-007; decisão do operador de 2026-12-03 em `docs/specs/llm-providers/closing.md`, CHK012). O teste usa o fluxo completo do chat, com o app instalado e o Ollama **não instalado** no computador do teste.

1. **Preparação**: Mac com o app e a stack no ar, sem Ollama, com um projeto de documentos de teste já indexado. O operador não explica nada além do enunciado: "Deixe o assistente pronto e faça uma pergunta sobre os documentos."
2. **Parte 1 (conta para SC-009)**: a pessoa parte de "Ollama não instalado" e deve chegar a "pronto" (diagnóstico `ready` e disponibilidade `ready` com o Ollama escolhido) usando **só o guia do app**, sem pedir ajuda a outra pessoa nem buscar em outra fonte. O operador observa em silêncio e só interfere para registrar, nunca para ajudar.
3. **Parte 2 (observada e registrada, não conta para SC-009)**: com o assistente pronto, a pessoa faz uma pergunta, abre um cartão de citação e confirma ou recusa uma proposta de ação.
4. **Registro por participante** (modelo entregue em `docs/specs/desktop-chat/usability-test.md`, preenchido pelo operador): identificador anônimo (P1 a P5), chegou a "pronto" sim/não, tempo em minutos, passo do guia em que travou (se travou), pediu ajuda sim/não, trechos do guia que confundiram (CHK078), dificuldades na parte 2 e observação livre. Nenhum nome, e-mail ou dado pessoal é registrado.
5. **Critério**: aprovado quando pelo menos 4 das 5 pessoas chegam a "pronto" na primeira tentativa, só com o guia. Se menos de 4, o resultado é registrado, os trechos do guia que travaram viram melhorias (nova feature ou tarefa) e o teste é repetido com 5 pessoas novas.

## Registro por participante

Preenchido pelo operador, uma linha por pessoa. Todas as células começam vazias.

| Participante | Chegou a "pronto" (sim/não) | Tempo (minutos) | Passo do guia em que travou | Pediu ajuda (sim/não) | Trechos do guia que confundiram | Dificuldades na parte 2 | Observação livre |
|---|---|---|---|---|---|---|---|
| P1 | | | | | | | |
| P2 | | | | | | | |
| P3 | | | | | | | |
| P4 | | | | | | | |
| P5 | | | | | | | |

## Cálculo do critério SC-009

Fórmula a ser aplicada pelo operador sobre a tabela acima, conforme os itens 2 e 5 do protocolo (só o guia, sem ajuda, na
primeira tentativa):

- `N` = número de participantes com **"Chegou a 'pronto'" = sim** e **"Pediu ajuda" = não**.
- **Aprovado** quando `N >= 4` (de 5 participantes). **Reprovado** quando `N < 4`.
- Se reprovado: registrar o resultado, transformar os trechos de "Trechos do guia que confundiram" e os passos de "Passo do guia
  em que travou" em melhorias (nova feature ou tarefa) e repetir o teste com 5 pessoas novas (item 5 do protocolo).
- A parte 2 (coluna "Dificuldades na parte 2") é registrada, mas não entra no cálculo.

Resultado (preenchido pelo operador, sem valor estimado):

- Data da execução:
- `N` =
- SC-009 (aprovado/reprovado):
- Observações:
