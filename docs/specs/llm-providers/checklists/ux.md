# UX Checklist: Camada única de LLM do assistente (llm-providers)

**Purpose**: Validar os requisitos da tela mínima de diagnóstico e guia do Ollama nas Configurações, e das mensagens ao usuário.
**Created**: 2026-12-02
**Feature**: [spec.md](../spec.md)

## Conteúdo e estados

- [x] CHK068 - O estado de cada uma das cinco situações do Ollama tem texto e próximo passo definidos? [Completude, Spec US6-1..4/7/8; FR-019, FR-021] {auto}
- [x] CHK069 - O guia funciona sem internet e mostra endereços como texto copiável, sem abrir navegador? [Clareza, Spec FR-021 e US6-6; Contracts desktop-assistant "Tela mínima"] {auto}
- [x] CHK070 - O app nunca inicia, baixa ou instala o Ollama sozinho? [Completude, Spec FR-019] {auto}
- [x] CHK071 - Toda mensagem ao usuário é exigida em português, para público não técnico? [Consistência, Spec FR-009, FR-021, FR-023; Constitution III] {auto}
- [x] CHK072 - A lista de modelos exibe suporte a ferramentas e a streaming, inclusive o valor "desconhecido"? [Cobertura, Spec FR-020; Contracts assistant-http `local-provider` (`tools`: supported/unsupported/unknown)] {auto}
- [x] CHK073 - A fronteira entre a tela mínima desta feature e a aba "Assistente" da `desktop-chat` está explícita? [Consistência, Spec FR-021 e Clarifications dec-011] {auto}

## Interação e acessibilidade

- [x] CHK074 - Há requisitos de acessibilidade (navegação por teclado, leitor de tela, contraste) para a seção "Assistente local" e para os campos de texto copiável? [Gap, Spec FR-021; Contracts desktop-assistant "Tela mínima" sem requisito de acessibilidade] {auto} [fechado pela tarefa 1.7]
- [x] CHK075 - Há requisito para os estados de carregamento e de falha do diagnóstico (diagnóstico em andamento até 5 s, erro de consulta à stack)? [Gap, Spec SC-006; Contracts desktop-assistant "ollama_diagnose"] {auto} [fechado pela tarefa 1.7]
- [x] CHK076 - A tela define como o usuário reexecuta o diagnóstico depois de seguir um passo do guia (ação de atualizar, ou atualização automática)? [Gap, Spec US6; Contracts desktop-assistant "Tela mínima"] {auto} [fechado pela tarefa 1.7]
- [x] CHK077 - A escolha do modelo local (FR-020) tem onde ser feita nesta feature, dado que a tela mínima só mostra diagnóstico e guia? [Ambiguity, Spec FR-020 "permitir escolher o modelo local" vs FR-021 e Contracts desktop-assistant "Tela mínima"] {auto} [fechado pela tarefa 1.7]
- [x] CHK078 - A profundidade do guia (um passo por tela, linguagem, quantidade de comandos) satisfaz o público "pessoas não técnicas"? [Ambiguity, Spec FR-021, SC-007] {humano} **Decidido pelo operador em 2026-12-03:** avaliado no mesmo teste de usabilidade do CHK012, na `desktop-chat`, com o operador como responsável.

## Notes

- Items `{auto}` ja vem resolvidos pelo agente (`[x]` com citacao, ou marcador `[Gap]`)
- Items `{humano}` ficam `[ ]` aguardando decisao do dono do produto
- CHK074 a CHK076 viram tarefas de requisito no `create-tasks` (definir estados, atualização e acessibilidade da tela); CHK077 vai para esclarecimento (a escolha do modelo local fica na API via `PUT /v1/assistant/settings` e a tela de escolha na `desktop-chat`, ou entra aqui)
