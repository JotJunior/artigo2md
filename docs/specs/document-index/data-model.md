# Data Model: document-index

**Feature**: `document-index` · **Plan**: [plan.md](./plan.md) · **Research**: [research.md](./research.md)

> Todo o modelo abaixo é **`[PROPOSTA — a validar na implementação]`**: tabelas, colunas, valores de enum e índices
> ainda não existem. As referências a tabelas existentes (`projects`, `documents`, `jobs`, `job_results`,
> `job_page_maps`, `history_events`) vêm das migrações `0001` a `0003` (`src/artigo2md/store/migrations/`), citadas
> com arquivo e linha. Toda sintaxe em inglês; comentários e mensagens em português.

Tudo entra numa migração nova `0005_document_index.sql`, sem alterar `0001`–`0004` (FR-042). A migração começa por
`CREATE EXTENSION IF NOT EXISTS vector;` dentro da transação do migrador (`store/migrator.py`: cada migração numa
transação); se a imagem não tiver a extensão, a migração falha inteira e nada fica aplicado (FR-037).

Identificadores seguem o padrão existente: `bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY`
(`0001_initial.sql:12,32,52,74`) e chaves compostas `(id, project_id)` para garantir que filho e pai são do mesmo
projeto (`0001_initial.sql:59-64,84-85`). Instantes em `timestamptz`.

## Entity: IndexScope (`index_scope`)

Marca única do banco: índice real ou de teste (FR-033).

| Campo | Tipo | Obrigatório | Descrição |
|-------|------|-------------|-----------|
| `singleton` | boolean PK, `DEFAULT true`, `CHECK (singleton)` | sim | Garante uma linha só |
| `scope` | text `CHECK (scope IN ('real','test'))` | sim | A migração grava `'real'`; só o preparo do banco de teste troca para `'test'` |
| `marked_at` | timestamptz | sim | Instante da marca |

Regras: a API em uso normal recusa servir índice e busca quando `scope = 'test'`; a limpeza de teste recusa agir
quando `scope <> 'test'` ou quando o nome do banco não começa por `artigo2md_test_` (prefixo existente em
`tests/conftest.py:103-140`). As duas checagens são independentes (nome **e** marca). O preparo do banco de teste
confere o prefixo `artigo2md_test_` do nome do banco **antes** de gravar `scope = 'test'`; nome fora do prefixo →
recusa, nada é marcado. O isolamento vale também para o broker: o escopo de teste usa vhost separado ou prefixo
próprio nos nomes de filas e exchanges (contracts/queue-index.md §Topologia nova; regra que implementa FR-033).

## Entity: EmbeddingModel (`embedding_models`)

Registro dos modelos que geraram vetores (FR-008).

| Campo | Tipo | Obrigatório | Descrição |
|-------|------|-------------|-----------|
| `id` | bigint identity PK | sim | |
| `name` | text | sim | Ex.: `Alibaba-NLP/gte-multilingual-base` (research.md Decision 3) |
| `revision` | text | sim | Commit fixado (research.md Decision 7) |
| `dimension` | integer `CHECK (dimension > 0)` | sim | 768 para o modelo escolhido |
| `created_at` | timestamptz | sim | |

Unicidade: `(name, revision)`. O **modelo vigente** vem da configuração da API (variável de ambiente nova,
contrato em [contracts/http-index.md](./contracts/http-index.md) §Configuração); a API o registra aqui na primeira
vez que o vê. A coluna de vetor tem dimensão fixa 768 (exigência do índice HNSW); um modelo com outra dimensão exige
migração nova (limitação registrada no plan).

## Entity: ProjectIndexSettings (`project_index_settings`)

| Campo | Tipo | Obrigatório | Descrição |
|-------|------|-------------|-----------|
| `project_id` | bigint PK, FK `projects(id) ON DELETE CASCADE` | sim | |
| `auto_index` | boolean `DEFAULT true` | sim | FR-036: desligável por projeto; só tem efeito depois da carga completa confirmada |
| `sample_request_id` | bigint NULL, FK `index_requests` | não | Amostra corrente do projeto. Uma amostra nova, pedida depois de a corrente concluir, a substitui sem descartar o que já está indexado (regras de repetição abaixo; decisão do operador em 2026-12-04, block-009) |
| `full_load_confirmed_at` | timestamptz NULL | não | NULL = carga completa não confirmada (FR-026) |
| `updated_at` | timestamptz | sim | |

## Entity: IndexRequest (`index_requests`)

Um pedido de indexar: amostra, carga completa, documento avulso, nova tentativa ou automático (FR-022, FR-024–FR-026).

| Campo | Tipo | Obrigatório | Descrição |
|-------|------|-------------|-----------|
| `id` | bigint identity PK | sim | |
| `project_id` | bigint FK `projects(id) ON DELETE CASCADE` | sim | |
| `kind` | text `CHECK (kind IN ('sample','full_load','document','retry','auto','rebuild'))` | sim | `rebuild` acrescentado em 2026-12-04 para tornar a reindexação em massa reconhecível como pedido em curso (block-009) |
| `document_count` | integer `>= 0` | sim | Total previsto (progresso = runs concluídas / total) |
| `created_at` | timestamptz | sim | |
| `finished_at` | timestamptz NULL | não | Quando todas as runs do pedido chegaram a estado final |

Medições da amostra (FR-025) são calculadas a partir das runs do pedido (tempo = soma de `finished_at - started_at`;
espaço = soma de `pg_column_size` dos trechos das runs; falhas = runs `failed`), nunca guardadas como contador.

### Regras de repetição de pedidos (decisão do operador em 2026-12-04, block-009, opção d — regra mista)

Pedido "em curso" = `index_requests.finished_at IS NULL`. As regras abaixo valem por rota; as transições de estado de
`index_runs` (seção seguinte) não mudam.

| Pedido repetido | Regra | Resultado |
|-----------------|-------|-----------|
| `sample` com amostra em curso | Recusado | 409 `invalid_transition`; a amostra em curso segue |
| `sample` depois de amostra concluída (antes ou depois da carga completa) | Substitui a corrente | Cria `index_requests(kind='sample')` novo e aponta `project_index_settings.sample_request_id` para ele; documentos já `indexed` continuam indexados (nenhuma run, trecho ou ponteiro é apagado) |
| `full-load` com `full_load_confirmed_at` preenchido | Idempotente | 202 com o `request_id` do pedido `full_load` existente; nenhuma run nova |
| `retry` com pedido `retry` equivalente em curso | Idempotente | 202 com o `request_id` do pedido existente; nenhuma run nova nem tentativa a mais |
| `rebuild` com pedido `rebuild` em curso | Idempotente | 202 com o `request_id` do pedido existente, **antes** de conferir a trava: não pede confirmação nova nem consome token |

Confirmado pelo operador em 2026-12-05 (dec-058): a amostra nova pedida depois da carga completa também é aceita e substitui a corrente, sem descartar o indexado, igual ao caso antes da carga completa (a resposta de 2026-12-04 não distinguia os dois casos; a regra já valia para os dois e uma amostra de documentos já indexados é no-op pela idempotência, FR-009).

`[PROPOSTA]` (detalhe de implementação, não perguntado ao operador): "pedido de `retry` equivalente" é o que tem
exatamente o mesmo conjunto de documentos; documentos de um `retry` diferente que já têm run ativa devolvem a run
existente (FR-010) e os demais abrem run nova num pedido novo. O pedido de `rebuild` precisa de um valor de `kind`
próprio para ser reconhecido como em curso: `kind` ganha `'rebuild'` na CHECK (acréscimo ao domínio proposto acima).

## Entity: IndexRun (`index_runs`)

Uma execução de indexação de um documento para um resultado vigente (FR-009, FR-010, FR-021, FR-022).

| Campo | Tipo | Obrigatório | Descrição |
|-------|------|-------------|-----------|
| `id` | bigint identity PK | sim | |
| `project_id` | bigint | sim | FK composta `(document_id, project_id)` → `documents(id, project_id) ON DELETE CASCADE` |
| `document_id` | bigint | sim | |
| `request_id` | bigint FK `index_requests(id) ON DELETE CASCADE` | sim | |
| `job_id` | bigint | sim | Resultado indexado: FK composta `(job_id, document_id)` → `jobs(id, document_id)` (`0001_initial.sql:100`) |
| `embedding_model_id` | bigint FK `embedding_models(id)` | sim | |
| `run_nonce` | text | sim | Valor aleatório da run (pelo menos 128 bits, `secrets`), enviado em `index_batch` e conferido em cada evento; evento com nonce diferente é descartado (contracts/queue-index.md) |
| `status` | text `CHECK (status IN ('pending','running','succeeded','failed','cancelled'))` | sim | |
| `batch_count` | integer `>= 0` | sim | Lotes publicados (0 para documento sem conteúdo pesquisável) |
| `chunk_count` | integer `>= 0` | sim | Trechos previstos |
| `attempts` | integer `>= 0` | sim | Maior número de tentativa recebido do worker |
| `error_code` | text NULL | não | Código estável (`contracts/queue-index.md` §Códigos) |
| `error_message` | text NULL | não | Motivo em português, sem texto bruto de driver nem conteúdo (FR-022, FR-040) |
| `requested_at` / `started_at` / `finished_at` | timestamptz | `requested_at` sim | |

Índices: `UNIQUE (document_id) WHERE status IN ('pending','running')` — uma execução ativa por documento (FR-010),
mesmo padrão de `jobs_one_active_per_document` (`0001_initial.sql:107`). `(project_id, status)` para o status.

### State Transitions

```
pending → running → succeeded
pending → running → failed
pending|running → cancelled      (projeto arquivado, documento excluído, nova run pedida sob a trava)
pending → failed                 (acrescentado na implementação, dec-051: run que nunca chegou a um worker — publicação
                                  não confirmada ou `batch_timeout` sem evento —, como `pending → failed` do job em 0002)
```

Implementado na migração `0005` (tarefa 4.3, dec-051): o gatilho `index_runs_guard_transition` aplica o diagrama
acima, recusa alterar os dados de origem e qualquer `UPDATE` de run em estado final, e recusa `succeeded` enquanto
existir trecho da run com `embedding IS NULL`. CHECKs acrescentados ao modelo: coerência estado × instantes
(`pending` sem `started_at`/`finished_at`, `running` com `started_at`, final com `finished_at`) e `failed` sempre
com `error_code`. As chaves estrangeiras de `chunks` e `index_documents` são compostas e amarram trecho, run, projeto,
documento e modelo (`chunks_run_fkey` → `index_runs (id, project_id, document_id, embedding_model_id)`;
`index_documents_active_run_fkey` → `index_runs (id, document_id)`), o que dispensa a FK redundante
`chunks (document_id, project_id)` → `documents` (a cascata do documento chega aos trechos pela run).

`succeeded` só é gravado na transação em que nenhum trecho da run fica com `embedding IS NULL`, a mesma que troca o
ponteiro `index_documents.active_run_id` (FR-009, FR-021). Estado final é imutável (gatilho como
`jobs_guard_transition`, `0002_project_api.sql:35-45`).

Eventos só alteram run `pending` ou `running`; os demais são descartados. Lote recusado pela API (modelo, `ordinal`,
tamanho ou float inválido) → `failed` com `error_code = batch_refused`; lotes que não chegam até um prazo (valor
`ARTIGO2MD_INDEX_BATCH_TIMEOUT`, proposta de 600 s sem receber evento da run, configurável — contracts/queue-index.md,
research.md Decision 8) → `failed` com `error_code = batch_timeout`. Com a run em estado
final, o índice único de run ativa libera a nova tentativa (FR-023). Política de ack dos eventos: a de
`api/consumer.py:1-13` (recusado = `ack` e descarte; só banco indisponível repete).

## Entity: Chunk (`chunks`)

Trecho indexado (FR-003, FR-004, FR-008).

| Campo | Tipo | Obrigatório | Descrição |
|-------|------|-------------|-----------|
| `id` | bigint identity PK | sim | |
| `run_id` | bigint FK `index_runs(id) ON DELETE CASCADE` | sim | |
| `project_id` / `document_id` | bigint | sim | FK composta `(document_id, project_id)` → `documents ON DELETE CASCADE` (FR-001, FR-035) |
| `ordinal` | integer `>= 0` | sim | Posição do trecho na run; `UNIQUE (run_id, ordinal)` (idempotência, FR-009) |
| `page_kind` | text `CHECK (page_kind IN ('page','range','unknown'))` | sim | |
| `page_start` / `page_end` | integer NULL | condicional | `page`: start = end; `range`: start < end; `unknown`: ambos NULL (CHECK). Copiados da entrada do mapa, nunca interpolados (FR-004) |
| `char_start` / `char_end` | integer | sim | Offsets em code points no Markdown gravado, mesma unidade do mapa (`docs/specs/page-provenance/spec.md`); `CHECK (char_start < char_end)` |
| `text` | text | sim | Texto original do trecho |
| `search_text` | text | sim | Texto normalizado (research.md Decision 6) |
| `search_vector` | tsvector `GENERATED ALWAYS AS (to_tsvector('simple', search_text)) STORED` | sim | A confirmar na implementação (Decision 6); índice GIN |
| `embedding` | `vector(768)` NULL | não | NULL até o lote chegar; a run só vira `succeeded` com todos preenchidos |
| `embedding_model_id` | bigint FK `embedding_models(id)` | sim | |

Índices: GIN em `search_vector`; HNSW em `embedding vector_cosine_ops` (operador `<=>`, research.md Decision 1);
`(project_id, document_id)`. Filtro por projeto + modelo junto do HNSW: o `WHERE project_id = $ AND
embedding_model_id = $` é sempre aplicado (isolamento, FR-001) e, como o README do pgvector 0.8.7 diz que o filtro é
aplicado depois da varredura do índice, a consulta vetorial roda numa transação com `SET LOCAL hnsw.iterative_scan =
relaxed_order` e reordena os candidatos por distância (confirmado em banco real, research.md Decision 1 §tarefa 4.2;
custo medido na tarefa 12.5 com 3 projetos populados, sem alteração: research.md Decision 8, dec-085). Sem índice parcial nem particionamento.

## Entity: IndexDocument (`index_documents`)

Estado do documento no índice, com o ponteiro que torna a troca atômica (FR-009, FR-021, FR-031, FR-035).

| Campo | Tipo | Obrigatório | Descrição |
|-------|------|-------------|-----------|
| `document_id` | bigint PK | sim | FK composta `(document_id, project_id)` → `documents ON DELETE CASCADE` |
| `project_id` | bigint | sim | |
| `active_run_id` | bigint NULL FK `index_runs(id)` | não | Run cujos trechos a busca usa; NULL = nada indexado |
| `absent_at` | timestamptz NULL | não | Documento sumiu da lista da fonte (FR-031); nada é apagado automaticamente |
| `updated_at` | timestamptz | sim | |

A busca só lê trechos `WHERE chunks.run_id = index_documents.active_run_id` (FR-015): os trechos de uma run em
andamento nunca aparecem. A troca é um `UPDATE` do ponteiro e o `DELETE` dos trechos da run anterior na mesma
transação.

## Categoria do documento no status (derivada, não gravada)

Calculada numa consulta sobre o estado gravado (FR-020, FR-021), cada documento em exatamente uma categoria, nesta
precedência:

| Categoria (`state`) | Condição |
|---------------------|----------|
| `absent` | `index_documents.absent_at IS NOT NULL` |
| `not_eligible` | Sem resultado vigente, ou resultado vigente sem mapa (`job_results.page_map_status` NULL ou `'unavailable'`, `0003_page_maps.sql:13-36`); motivo em `reason` (`no_result`, `no_page_map`, `page_map_unavailable`) |
| `in_progress` | Existe run `pending` ou `running` |
| `failed` | Última run terminou `failed` e `active_run_id IS NULL` (nada indexado; leitura de "run ativa" = ponteiro, decisão da tarefa 4.4) |
| `outdated` | Há `active_run_id`, mas o `job_id` da run difere do resultado vigente ou o modelo difere do vigente (FR-008, FR-035) |
| `indexed` | `active_run_id` com o resultado vigente e o modelo vigente |
| `pending` | Apto sem nenhum dos estados acima |

Resultado vigente = job `succeeded` mais recente do documento com resultado (`store/repository.py:532-581`).

Implementado na tarefa 4.4 (`StoreSession.list_index_documents` e `get_index_status`, mesma precedência, uma consulta
só; contagens somadas das categorias já calculadas): "run ativa" da linha `failed` lê-se como o ponteiro
`active_run_id` (decisão operacional da tarefa 4.4, a tabela admitia as duas leituras). Com ponteiro ativo, uma
reindexação que falhou deixa o documento `outdated` ou `indexed` conforme o estado gravado, e o erro da última run
segue disponível em `last_error_code`/`last_error_message` de qualquer categoria (FR-022). `fail_index_run` e
`cancel_index_run` apagam os trechos parciais da própria run, sem tocar o ponteiro. Documento `absent` continua na
busca (nada é apagado, FR-031): decisão do operador em 2026-12-05 (dec-058), os trechos seguem aparecendo e o
resultado indica que o documento está ausente, mesmo critério dos trechos `outdated` (FR-035). A camada de dados
NÃO filtra por `absent_at`; o indicador no resultado da busca (`[PROPOSTA — a validar na implementação]`:
`document_absent`, derivado de `index_documents.absent_at IS NOT NULL`) é entregue na busca (FASE 9) e a
marcação de `absent` na tarefa 10.6.
`eligible = indexed + failed + pending + in_progress + outdated`; `total = eligible + not_eligible + absent`.
"Markdown legível" (FR-002) só é verificável ao ler o arquivo: falha de leitura vira run `failed` com
`error_code = markdown_unreadable`. Documento indexado com zero trechos aparece `indexed` com
`searchable_chunks = 0` ("sem conteúdo pesquisável").

## Entity: IndexRemovalConfirmation (`index_removal_confirmations`)

Confirmação de uso único da trava (FR-028, FR-029).

| Campo | Tipo | Obrigatório | Descrição |
|-------|------|-------------|-----------|
| `id` | bigint identity PK | sim | |
| `project_id` | bigint FK `projects ON DELETE CASCADE` | sim | |
| `operation` | text `CHECK (operation IN ('delete_index','rebuild_index','delete_project','delete_documents'))` | sim | |
| `token_sha256` | bytea UNIQUE | sim | Só o hash do token; o token só aparece uma vez na resposta de recusa |
| `documents_count` / `chunks_count` | integer `>= 0` | sim | Contagem apresentada na recusa |
| `created_at` / `expires_at` | timestamptz | sim | Validade proposta 10 min (research.md Decision 8) |
| `used_at` | timestamptz NULL | não | Preenchido na confirmação; reuso é recusado |

Consumo atômico, na mesma transação da remoção: `UPDATE index_removal_confirmations SET used_at = now() WHERE
token_sha256 = $1 AND used_at IS NULL AND expires_at > now() AND project_id = $2 AND operation = $3 RETURNING
documents_count, chunks_count`; sem linha devolvida ou contagem diferente da atual → recusa e desfaz a transação.
Como implementado (tarefa 10.1): as contagens apresentadas e atuais entram no próprio `WHERE` do `UPDATE` (equivalente), e
antes dele o serviço lê a confirmação viva da (projeto, operação) e confere o token com o hash guardado em tempo
constante; uma tentativa que falha emite outra confirmação (invalidando a anterior).

Um token vivo por (projeto, operação): `UNIQUE (project_id, operation) WHERE used_at IS NULL`; a emissão de um token
novo apaga, na mesma transação, o anterior ainda não usado da mesma (projeto, operação) e as linhas vencidas
(`expires_at <= now()`).

## Entity: IndexRemoval (`index_removals`)

Remoções efetivadas, para a soma na janela (FR-032) e a auditoria (FR-028).

| Campo | Tipo | Obrigatório | Descrição |
|-------|------|-------------|-----------|
| `id` | bigint identity PK | sim | |
| `project_id` | bigint FK `projects ON DELETE CASCADE` | sim | Cai junto com o projeto (ver Relationships) |
| `operation` | text (mesmo domínio da confirmação, mais `'document_reprocess'`) | sim | `document_reprocess` não entra na soma (FR-032) |
| `documents_count` / `chunks_count` | integer | sim | |
| `origin` | text `CHECK (origin IN ('api','auto'))` | sim | Origem do pedido (FR-028) |
| `removed_at` | timestamptz | sim | |

**Base da soma da janela (decisão do operador em 2026-12-05, block-012, opção B, dec-058)**: o percentual (20%) e o
piso (5) incidem sobre `indexados agora + documentos removidos na janela de 24 h` (soma de `documents_count` das
linhas desta tabela com `removed_at` dentro da janela, sem `document_reprocess`), isto é, o total que o projeto tinha
antes das remoções da janela; a remoção acumulada é `removidos na janela + removidos agora`. Vários pedidos pequenos
valem o mesmo que um pedido único do mesmo tamanho. Esta é a base VIGENTE; `window_base="window_start"` em
`indexing/guard.py` a implementa, e `"current"` (base = indexados agora) fica só como alternativa testada, sem uso
pelo serviço.

## Entity: ProjectDeletionAudit (`project_deletion_audit`)

Auditoria da exclusão confirmada de um projeto com índice, **fora da cascata** (FR-028). Decisão do operador em
2026-12-04 (block-008, opção a): tabela de auditoria sem chave estrangeira para `projects`, com o identificador do
projeto, as contagens, o instante e a origem, sem nome, caminho nem conteúdo. Os nomes das colunas e o gatilho abaixo
são propostas de implementação, não parte da resposta do operador (`[PROPOSTA — a validar na implementação]`).

| Campo | Tipo | Obrigatório | Descrição |
|-------|------|-------------|-----------|
| `id` | bigint identity PK | sim | |
| `project_id` | bigint | sim | **Sem** `REFERENCES projects`: o valor sobrevive à exclusão do projeto. É só um número; o projeto já não existe |
| `documents_count` / `chunks_count` | integer `>= 0` | sim | Contagem confirmada na recusa e conferida no consumo do token (FR-029) |
| `origin` | text `CHECK (origin IN ('api','auto'))` | sim | Origem do pedido (FR-028), mesmo domínio de `index_removals.origin` |
| `removed_at` | timestamptz | sim | Instante da exclusão |

Regras: gravada na MESMA transação que exclui o projeto, junto do consumo do token, de modo que não existe exclusão
confirmada sem linha de auditoria nem linha sem exclusão; só acréscimo (gatilho que recusa `UPDATE` e `DELETE`, no
estilo de `history_events_append_only`, `0001_initial.sql:288-298`); nunca recebe nome do projeto, caminho de arquivo,
nome de documento, texto de trecho nem o token (FR-040). Só a exclusão de projeto **com índice** (a que passa pela
trava, FR-031) grava a linha; as demais remoções confirmadas continuam em `index_removals` e em `history_events`.
Custo aceito: a linha retém, depois da exclusão, o identificador numérico do projeto e as contagens.

## Alteração em `history_events`

A migração `0005` troca a CHECK `history_events_event_type_check` (último conjunto em `0002_project_api.sql:24-29`)
pelo mesmo conjunto mais: `index_requested`, `index_started`, `index_succeeded`, `index_failed`,
`index_full_load_confirmed`, `index_removal_refused`, `index_removed`. `history_events` é só-acréscimo
(`0001_initial.sql`), então recusa e remoção ficam registradas sem apagar nada (FR-030).

### Relationships

- `projects 1—1 project_index_settings`; `projects 1—N index_requests 1—N index_runs`.
- `documents 1—0..1 index_documents`; `documents 1—N index_runs 1—N chunks`.
- `index_documents.active_run_id → index_runs` (0..1).
- `embedding_models 1—N index_runs`, `1—N chunks`.
- Exclusão de projeto ou documento apaga em cascata runs, trechos e estado (`ON DELETE CASCADE`), mas a rota que
  exclui passa antes pela trava (FR-031). `index_removals`, `index_removal_confirmations` e o `history_events` do
  projeto também caem em cascata com ele (`history_events.project_id ... ON DELETE CASCADE`, `0001_initial.sql:181`).
  Por isso a auditoria da exclusão de um projeto inteiro vive em `project_deletion_audit`, **sem FK** para `projects`
  e fora da cascata (decisão do operador em 2026-12-04, block-008; FR-028): a linha é gravada na transação da
  exclusão e sobrevive a ela. O log da API deixa de ser o único registro.
