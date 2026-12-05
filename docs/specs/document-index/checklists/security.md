# Security Checklist: Índice local do acervo, por projeto (document-index)

**Purpose**: Validar a qualidade dos requisitos de segurança da feature (spec, plan, data-model e contratos): autenticação e autorização, confirmação de remoção, entrada e saída, conteúdo não confiável, mensageria, cadeia de suprimentos e isolamento de teste. Não testa implementação.
**Created**: 2026-12-04
**Feature**: [spec.md](../spec.md) · [plan.md](../plan.md) · [contracts/http-index.md](../contracts/http-index.md) · [contracts/queue-index.md](../contracts/queue-index.md)

Siglas das referências: `HTTP` = contracts/http-index.md; `QUEUE` = contracts/queue-index.md; `DM` = data-model.md; `Plan` = plan.md.

## Autenticação e autorização

- [x] CHK001 - A ausência de autenticação em `/v1` para as rotas novas está declarada como decisão existente, em vez de ficar implícita? [Completude, HTTP preâmbulo ("sem autenticação em /v1 fora das rotas do assistente") e HTTP §DELETE "Limite honesto da trava"] {auto}
- [x] CHK002 - **Confirmar (dec-033, US5)**: o operador aceita que a trava contra remoção em massa proteja só contra acidente (clique errado, pasta vazia, pedido sem intenção), e não contra um cliente local que repita o pedido com os cabeçalhos devolvidos no próprio 409, já que `/v1` não tem autenticação? Alternativa a decidir pelo operador: aceitar como está, ou abrir feature de autenticação das operações destrutivas. [Risco, Spec US5 "um script que apaga demais"; HTTP §DELETE "Limite honesto da trava"; Assumption] {humano} — decisao do operador, dec-036, 2026-12-04: aceito.
- [x] CHK003 - **Confirmar (risco residual)**: o operador aceita que API, worker de conversão e `embed-worker` usem o mesmo usuário e a mesma senha do RabbitMQ (`RABBITMQ_DEFAULT_USER`/`RABBITMQ_DEFAULT_PASS`), de modo que qualquer um deles pode publicar em qualquer exchange (inclusive forjar eventos `index.*`), com usuários por componente fora do escopo desta feature? [Risco, Plan §Riscos (linha "Um só usuário do RabbitMQ"); Assumption] {humano} — decisao do operador, dec-036, 2026-12-04: aceito.
- [x] CHK004 - O requisito de isolamento entre projetos cobre a consulta, o filtro por documentos e o identificador usado no índice? [Cobertura, Spec §FR-001; HTTP §POST search ("`document_ids` opcional (até 100, todos do projeto)")] {auto}
- [x] CHK005 - Os controles de origem que já protegem `/v1` (Host e Origin) e a lista de cabeçalhos CORS dos cabeçalhos novos de confirmação estão especificados, sem credenciais em CORS? [Completude, HTTP preâmbulo (`HostGuard`/`OriginGuard`) e HTTP §DELETE ("CORS: ... `allow_credentials=False` mantido")] {auto}

## Confirmação de remoção (trava)

- [x] CHK006 - Estão definidos entropia, armazenamento e exposição do token de confirmação (32 bytes de `secrets`, só o SHA-256 no banco, devolvido uma única vez na recusa)? [Clareza, HTTP §Regras transversais; DM §IndexRemovalConfirmation (`token_sha256`)] {auto}
- [x] CHK007 - O uso único e a atomicidade do consumo do token estão especificados de forma verificável, inclusive para dois pedidos simultâneos com o mesmo token? [Mensurabilidade, Spec §FR-029; HTTP §DELETE ("Consumo atômico ... Dois pedidos simultâneos ... só um consome"); DM §IndexRemovalConfirmation] {auto}
- [x] CHK008 - O token está ligado a projeto, operação, contagem e validade (10 min), e a emissão de um novo invalida o anterior? [Completude, DM §IndexRemovalConfirmation (`UNIQUE (project_id, operation) WHERE used_at IS NULL`); Plan/research Decision 8 ("Validade da confirmação")] {auto}
- [x] CHK009 - Toda causa de remoção listada em FR-031 tem operação correspondente na trava, e a que ainda não tem rota está registrada como limitação, sem lacuna silenciosa? [Cobertura, Spec §FR-031; DM `operation` (`delete_index`, `rebuild_index`, `delete_project`, `delete_documents`); Plan §Riscos ("Lista que encolhe")] {auto}
- [x] CHK010 - O requisito proíbe expressamente o token (cabeçalho `X-Index-Removal-Token`) em log de acesso, log da API e histórico? O FR-040 cita "credencial" em log, mas a regra transversal do contrato só proíbe o token em mensagens de erro. [Ambiguity, Spec §FR-040; HTTP §Regras transversais] {auto} — resolvido (tarefa 2.1): FR-040 cita o token nominalmente e HTTP §Regras transversais proíbe o valor em log de acesso, log da API, histórico e erro; Quickstart Scenario 14.
- [x] CHK011 - Os requisitos de auditoria da remoção são consistentes para a exclusão de projeto inteiro? O FR-028 exige registro no histórico com contagem, instante e origem, mas `history_events` e `index_removals` caem em cascata com o projeto e o plan admite que a remoção fica só no log da API. [Conflict, Spec §FR-028 × Plan §Riscos ("Auditoria da exclusão de projeto inteiro"); DM §IndexRemoval ("Cai junto com o projeto")] {auto} — resolvido: decisão do operador em 2026-12-04 (block-008, dec-040/dec-044), opção a: tabela `project_deletion_audit` sem FK, fora da cascata (spec FR-028, DM §ProjectDeletionAudit, Plan §Riscos).

## Entrada e saída de dados

- [x] CHK012 - O tratamento do texto da consulta como dado (nunca montado por concatenação em comando de banco) está especificado, com valor-limite de tamanho? [Clareza, Spec §FR-018, US2 cenário 8; HTTP §POST search ("1 a 1000 caracteres ... parâmetro posicional")] {auto}
- [x] CHK013 - As entradas HTTP novas rejeitam campos desconhecidos e o erro de validação cita o campo, nunca o valor? [Completude, Plan §Convenções de Borda ("Pydantic com `extra=\"forbid\"`"); HTTP §POST sample ("citando o campo, nunca o valor")] {auto}
- [x] CHK014 - Todas as entradas em lista têm limite máximo definido? `sample` e `search` têm (100 identificadores), mas `POST /index/retry` aceita `{"document_ids": [int]}` sem teto. [Gap, HTTP §POST retry × §POST sample ("Até 100 identificadores")] {auto} — resolvido (tarefa 2.2): teto de 100 e 422 `validation_failed` em HTTP §POST retry e research.md Decision 8 (`[PROPOSTA]`); Quickstart Scenario 15.
- [x] CHK015 - Mensagens de erro ao cliente e em log excluem senha, credencial, erro bruto do driver, caminho interno e texto de trecho, e o texto livre vindo do worker nunca chega ao cliente? [Completude, Spec §FR-040; QUEUE §Evento `batch_failed` e §Limites e validação do RPC (a API traduz o `code` para mensagem fixa em português)] {auto}

## Conteúdo não confiável (injeção indireta)

- [x] CHK016 - O contrato declara que o `text` devolvido pela busca é conteúdo não confiável do documento (instruções plantadas), define o dever do consumidor futuro e proíbe derivar autoridade de ferramenta dele? [Completude, HTTP §POST search (bullet "`text` é conteúdo não confiável"; OWASP LLM01/LLM08)] {auto}
- [x] CHK017 - Existe requisito de manuseio seguro do `text` (Markdown/HTML do PDF convertido) para consumidores de interface, além do dever do assistente? O contrato trata só do consumidor LLM; a exibição na futura tela de busca/chat não é mencionada. [Gap, HTTP §POST search; Spec §Escopo ("não cria ... tela")] {auto} — resolvido (tarefa 2.3): HTTP §POST search (bullet "`text` também é não confiável para telas") e Spec FR-041; Quickstart Scenario 16.
- [x] CHK018 - **Confirmar**: o operador aceita adiar a mitigação de ranking contra documento recheado de palavras-chave (PDF com termos repetidos de propósito dominando a parte textual e a fusão) para a calibração da amostra (SC-001), sem requisito de mitigação nesta feature? [Risco, Plan §Riscos ("Documento recheado de palavras-chave domina a busca"); Assumption] {humano} — decisao do operador, dec-036, 2026-12-04: aceito.
## Mensageria e RPC

- [x] CHK019 - Os dois lados do broker validam envelope, versão, limites de tamanho, profundidade e domínio dos valores, com códigos estáveis e sem eco do texto no log? [Completude, QUEUE §Envelope comum e §Limites e validação do RPC ("O worker revalida ...")] {auto}
- [x] CHK020 - A defesa contra evento replay ou de outra execução está especificada (`run_nonce` de pelo menos 128 bits, checagem de estado da run, descarte de duplicata, recusa por conteúdo marca a run `failed`)? [Cobertura, QUEUE §Mensagem `index_batch` (`run_nonce`), §Evento `batch_embedded` ("A API recusa o evento se ...") e §Política do consumidor] {auto}
- [x] CHK021 - Cada resposta de RPC é validada pela API (correlação, tipo, modelo, tamanho do vetor, finitude, conjunto de ids) e resposta inválida degrada a parte em vez de gerar erro 500? [Completude, QUEUE §Limites e validação do RPC ("A API valida cada resposta")] {auto}
- [x] CHK022 - O worker está impedido, por requisito, de abrir conexão com o banco e de ler o acervo, recebendo só texto? [Completude, Spec §FR-006; QUEUE §Mensagem `index_batch` ("O worker não abre conexão com o banco nem lê arquivos do acervo"); Plan §Constraints] {auto}
- [x] CHK023 - Os limites de recurso que contêm abuso estão quantificados? O `statement_timeout` das duas consultas SQL, o limite do semáforo de buscas simultâneas e o prazo de `batch_timeout` aparecem como "valor pendente"; sem eles, a proteção contra consulta cara ou lotes que nunca chegam não é verificável. [Ambiguity, HTTP §POST search (bullet `statement_timeout`/semáforo); QUEUE §Política do consumidor ("prazo ... pendente"); Plan §Fluxos principais 2] {auto} — resolvido (tarefa 2.4, valores `[PROPOSTA]` em research.md Decision 8; finais dependem da tarefa 12.2): `statement_timeout` 1000 ms, semáforo 2 e `batch_timeout` 600 s, configuráveis (HTTP §Configuração); Quickstart Scenario 17.
- [x] CHK024 - O isolamento de teste cobre o broker (vhost separado ou prefixo próprio) além do banco, para mensagem de teste nunca chegar ao worker nem ao consumidor reais? [Cobertura, QUEUE §Topologia nova ("Isolamento de teste no broker"); DM §IndexScope] {auto}

## Cadeia de suprimentos, modelos e rede

- [x] CHK025 - O carregamento de modelos sem código remoto está especificado (`trust_remote_code=False`, recusa de iniciar com mensagem em português, teste com modelo falso que exige código remoto)? [Cobertura, Plan §Technical Context (Primary Dependencies)] {auto}
- [x] CHK026 - A integridade dos pesos está especificada (revisão fixada por commit, sha256 por arquivo conferido no início do worker, só `*.safetensors`)? Os hashes concretos são marcados como pendentes da implementação, sem valor inventado. [Completude, HTTP §Configuração ("Integridade dos pesos"; variáveis `*_REVISION`); Plan §Constitution Check I] {auto}
- [x] CHK027 - O download de modelos está restrito (só com `--download-models`, endpoint diferente do padrão recusado, telemetria do hub desligada, modo offline no uso normal)? [Cobertura, Spec §FR-038; Plan §Constitution Check I] {auto}
- [x] CHK028 - O requisito de rede é mensurável: serviços só em `127.0.0.1`, sem telemetria, zero conexões externas nos testes com guarda de rede? [Mensurabilidade, Spec §FR-038, §FR-034, SC-005] {auto}
- [x] CHK029 - A exigência de licença permissiva para dependências e modelos, com rejeição de GPL/AGPL, está rastreada até a decisão registrada? [Completude, Spec §FR-039; Plan §Constitution Check II; research.md Decision 4] {auto}
- [x] CHK030 - **Confirmar**: o operador aceita enquadrar o pgvector (texto permissivo estilo PostgreSQL, mas `spdx_id: "NOASSERTION"` na API do GitHub) como "outra licença sem cláusula de copyleft" pelo Princípio II, com o serviço entregue sendo o Postgres com a extensão? [Risco, Plan §Constitution Check II e §Riscos ("Licença do pgvector sem SPDX"); Spec §FR-037] {humano} — decisao do operador, dec-036, 2026-12-04: aceito.
## Isolamento de teste e dados

- [x] CHK031 - As quatro proteções do índice de teste estão especificadas de forma independente (recusa de iniciar apontando para o real, limpeza só em índice marcado, API normal recusa o de teste, marca e nome do banco checados separadamente)? [Completude, Spec §FR-033, US6 cenários 1-4; DM §IndexScope ("As duas checagens são independentes")] {auto}
- [x] CHK032 - A decisão de não criptografar dados nem manter backup está explícita, com o índice declarado derivado e reconstruível, e o ciclo de vida define a remoção dos trechos na exclusão de documento? [Completude, Spec §Decisões de infraestrutura e §FR-035] {auto}
- [x] CHK033 - O worker recebe as credenciais do broker pelo mesmo mecanismo do worker de conversão (variáveis de ambiente do `jobqueue/settings.py`), sem credencial nova em arquivo ou argumento? [Consistência, Plan §Project Structure (`embedding/settings.py` "padrão de jobqueue/settings.py") e §Riscos (`jobqueue/settings.py:18-19`)] {auto}

## Notes

- Items `{auto}` resolvidos pelo agente (`[x]` com citação, ou `[ ]` com marcador `[Gap]`/`[Ambiguity]`/`[Conflict]`).
- Items `{humano}` (CHK002, CHK003, CHK018, CHK030) resolvidos pelo operador em 2026-12-04 (dec-036): `[x]`, aceitos como estao; CHK002 e CHK003 foram pedidos explicitamente pelo operador.
- Destinos: `[Conflict]`/`[Ambiguity]` (CHK010, CHK011, CHK023) vão para `/clarify`; `[Gap]` (CHK014, CHK017) viram tarefas de requisito em `/create-tasks`.
