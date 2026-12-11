# artigo2md — instruções para o Claude Code

Conversor local de PDF → Markdown com escolha automática de motor (Docling, MarkItDown e,
opcionalmente, MinerU). O produto principal é o **app desktop** (macOS, Apple Silicon) sobre uma infraestrutura
local em containers; a CLI e a interface web (`serve`, legado) continuam disponíveis. Mapa do repositório:

- `desktop/` — app desktop (Tauri 2: núcleo Rust em `desktop/src-tauri/`, interface Svelte 5 + TypeScript em
  `desktop/src/`). `desktop/README.md` tem comandos, build do `.app`/`.dmg` e Gatekeeper.
  Índice do acervo no app (feature `desktop-index`; nenhum arquivo sob `src/artigo2md/` muda por ela): no núcleo Rust,
  `stack/managed_process.rs` (peças genéricas de processo gerenciado: registro atômico, sinais ao grupo, órfão; usadas pelo
  pool de conversão e pelo worker de embeddings), `stack/embed_worker.rs` (gerente do `artigo2md embed-worker`: estados,
  linhas, parada do grupo; a senha do broker só no ambiente do processo), `stack/index_models.rs` (etapa "Modelos de
  indexação", `embed-worker --download-models`, o único caminho do desktop com acesso à rede), `index_commands.rs` e
  `api_client/index.rs` (as oito rotas do índice de `document-index`, só em `127.0.0.1`; o registro do app recebe só código
  e status); na interface, a aba Índice do `ProcessingPanel` (`IndexPanel.svelte`, `IndexActions.svelte`,
  `IndexFullLoadDialog.svelte`, `IndexDocumentList.svelte`, `IndexAutoSetting.svelte`, estado em `lib/index.svelte.ts`) e a
  linha do worker de embeddings no painel de infraestrutura. O caminho de documento só vai à tela, nunca a registro; o
  worker de embeddings roda offline (`HF_HUB_OFFLINE=1`). `desktop/src-tauri/tests/index_local_only.rs` varre o código da
  feature em busca de destino de rede fora de `127.0.0.1` e de credencial no download dos modelos.
- `stack/` — infraestrutura local em containers (`compose.yaml`, `up.sh`, `down.sh`): Postgres, RabbitMQ e a API
  do app, com portas só em `127.0.0.1`.
- `docs/` — `briefing.md`, `constitution.md` (versão 2.0.0) e `specs/<feature>/` (spec, plano, tarefas).

Código Python em `src/artigo2md/`:

- `pdfscan.py` — inspeção do PDF com pypdfium2 (páginas escaneadas, tabelas, fórmulas).
- `engines.py` — adaptadores e ficha (`ENGINE_INFO`) dos motores; pymupdf4llm é import opcional,
  o MinerU é chamado como processo externo (`mineru`, só 3.x).
- `router.py` — plano de motores, avaliação de qualidade e fallback.
- `pagemap.py` — marcadores de página no Markdown (`<!-- artigo2md:page=N -->`) e mapa de páginas do resultado
  (página de origem de cada trecho; offsets em code points; reserva por texto do pypdfium2 quando o motor não informa;
  página desconhecida nunca é inventada). Produzido pelo worker, gravado pela API (`page_maps` no store).
- `cli.py` — `artigo2md convert | serve | doctor | worker`.
- `web.py` + `static/index.html` — interface web (FastAPI, uma conversão por vez).
- `worker.py` — processo auxiliar de conversão que se encerra após `--idle-timeout` s ocioso
  (devolve a RAM dos modelos). Nunca importe docling/pymupdf4llm no processo principal.
- `api/` — API HTTP local do app desktop (`project-api`: projetos, fontes, documentos, jobs, eventos ao vivo,
  resultado e exportação), servida pela imagem da `stack/`.
- `store/` — persistência em Postgres (`artigo2md.store`: migrações em `store/migrations/`, repositório e modelos).
- `jobqueue/` — worker da fila de conversão (`artigo2md worker`, extra `queue`: pika + psutil), que consome
  jobs do RabbitMQ da `stack/` em `127.0.0.1`. Só é importado pelo ramo `worker` de `cli.py` (nunca por
  `convert`, `serve` nem `doctor`); o processo principal do worker não importa docling/pymupdf4llm — a
  conversão roda em processos filhos `spawn`. Módulos: `settings.py` (opções, credenciais, códigos de saída;
  `DEFAULT_WORKERS`/`DEFAULT_MIN_FREE_MEMORY_MB` vêm da medição em
  `docs/specs/conversion-queue/ram-measurement.md`: não os altere sem refazer a medição com
  `tools/measure_worker_ram.py`), `contract.py` (mensagens, `schema_version` 1), `topology.py`, `amqp.py`,
  `slot.py`, `memory.py` (proteção de RAM), `output.py` (destino confinado e gravação atômica) e `service.py`.
  Os testes usam um canal AMQP falso (`tests/fake_amqp.py`); o broker real só com `ARTIGO2MD_STACK=1`.
- `llm/` — camada única de LLM do assistente (`artigo2md.llm`, feature `llm-providers`): provedores Anthropic
  (Claude Haiku, destino fixo `api.anthropic.com`) e Ollama local (`host.docker.internal`, porta 11434 ou a configurada em `ARTIGO2MD_OLLAMA_PORT`; só a porta é configurável), cofre da chave
  só em memória, aviso aceito, disponibilidade, streaming, ferramentas e custo real (`pricing.json` com fonte).
  **Só é importado pela API** (`api/`): `convert`, `serve`, `doctor` e `worker` nunca a importam, nem o `httpx`
  (teste `tests/test_llm_isolation.py`). A chave nunca vai a arquivo, banco, log nem argumento. Os testes usam
  servidores falsos (`tests/fake_llm.py`) e o guarda de rede `tests/network_guard.py`; contra provedores reais só
  por conferência manual do operador.
- `api/chat/` — motor do assistente do acervo na API (`artigo2md.api.chat`, feature `chat-engine`): conversas persistidas
  (`chat_*` no Postgres), ciclo de geração com ferramentas (`search_passages`, `get_collection_stats`,
  `get_neighbor_passage` e `propose_action`, esta só em conversa `full`), conferência de citações e números no servidor
  (`verify.py`), custo por resposta (`cost.py`) e propostas de ação que só executam depois da confirmação do usuário
  (`proposals.py`). Rotas em `api/routes/conversations.py`; contratos em `docs/specs/chat-engine/contracts/`. **Só a API o
  importa**: `convert`, `serve`, `doctor` e `worker` nunca o importam, nem torch, sentence-transformers, transformers,
  docling ou pymupdf4llm; `artigo2md.llm` entra só por importação tardia (`Services.chat`) (teste
  `tests/test_chat_isolation.py`). Os testes usam `tests/fake_llm.py` (nada de provedor real) e o `World` de
  `tests/test_chat_read_tools.py`; o roundtrip contra a API em container é opt-in com `ARTIGO2MD_STACK=1`
  (`tests/test_chat_stack_integration.py`, só em projeto Compose isolado).
- `embedding/` — worker de embeddings e reordenação do índice do acervo (`artigo2md embed-worker`, extra `embeddings`:
  sentence-transformers, transformers, pika, psutil; feature `document-index`). Só é importado pelo ramo `embed-worker`
  de `cli.py`; a API nunca importa torch, sentence-transformers, transformers, huggingface_hub nem
  `embedding.model_process`/`embedding.download` (testes `tests/test_embedding_isolation.py` e `tests/test_api_isolation.py`).
  Módulos: `contract.py` (mensagens e RPC; só stdlib, importável pela API), `topology.py` (filas do índice; `--test-scope`
  usa a topologia isolada `artigo2md.test.<token>.*`), `settings.py`, `model_registry.py`, `model_process.py` (modelos num
  processo filho), `download.py` (`--download-models`, o único caminho que acessa a rede) e `service.py`. Modelos só do
  cache local (`HF_HUB_OFFLINE=1`).
- `indexing/` — lógica pura da indexação (só stdlib, sem banco nem rede): `chunker.py`, `normalize.py`, `vectors.py`,
  `fusion.py` e `guard.py` (trava contra remoção em massa). Usada pela API; nenhum caminho de conversão a importa.
- `gateway/` — gateway externo do chat (`artigo2md.gateway`, feature `chat-gateway`): serviço de borda FINO (FastAPI) que só fala HTTP com
  a API com a credencial interna `ARTIGO2MD_GATEWAY_ENGINE_KEY` e expõe 5 rotas de leitura (`docs/specs/chat-gateway/contracts/gateway-external-http.md`).
  **Não importa** `artigo2md.store`, `artigo2md.llm`, asyncpg, torch, sentence-transformers, transformers, docling, pymupdf4llm nem
  `artigo2md.api`, e não conhece o token do app nem a chave do LLM (dec-017; teste `tests/test_gateway_isolation.py`); `convert`, `serve`,
  `doctor`, `worker` e a API nunca o importam. Roda só na imagem da API (serviço `gateway` do compose, sem porta publicada, somente leitura);
  o `cloudflared` é perfil opcional `tunnel` (desligado por padrão, token por arquivo somente leitura, imagem por digest). Os testes usam
  `FakeStore` e `FakeProvider` (`tests/gateway_chain.py`) e o guarda de rede; o roundtrip real é opt-in (`ARTIGO2MD_STACK=1` e
  `ARTIGO2MD_DB_TESTS=1`, `tests/test_gateway_stack_integration.py`, só em projeto Compose isolado e nunca com o perfil `tunnel`).
- `api/gateway/` — plano de controle do gateway dentro da API (feature `chat-gateway`): tokens (só o hash é guardado), escopo de projetos,
  custo e limites, registros de acesso sem conteúdo (`tokens.py`, `limits.py`, `usage.py`, `records.py`, `service.py`), servido pelas rotas
  `api/routes/gateway_admin.py` (gestão, token do app) e `api/routes/gateway_engine.py` (canal interno do gateway, credencial interna).
  Toda conversa do gateway nasce `read_only`, sem ferramenta de proposta. Contratos: `docs/specs/chat-gateway/contracts/`.
- `api/` também serve o índice e a busca (`api/routes/index.py`, `api/routes/search.py`, `index_service.py`,
  `search_service.py`, `rpc.py`, `removal_guard.py`); contratos em `docs/specs/document-index/contracts/`.

## Quando o usuário pedir para instalar

1. Confirme que `uv` existe (`uv --version`). Se não, instale:
   `curl -LsSf https://astral.sh/uv/install.sh | sh` (peça confirmação antes).
2. `uv sync --extra dev --extra queue --extra pymupdf` na raiz do projeto. Demora: baixa PyTorch e
   dependências do Docling. (Sem `--extra pymupdf` se o usuário não quiser o motor opcional AGPL; sem
   `--extra queue`, os testes do worker da fila que precisam de pika/psutil são pulados. O extra `embeddings`
   (`--extra embeddings`, pesado: PyTorch) só é preciso para `artigo2md embed-worker` e para os testes de modelos
   reais.)
3. `uv run artigo2md doctor` — Docling e MarkItDown têm de aparecer `ok`; pymupdf4llm também,
   se instalado.
4. `uv run pytest` — todos devem passar.
5. Teste real (baixa ~1–2 GB de modelos na primeira vez): `ARTIGO2MD_SLOW=1 uv run pytest -k docling`.
6. Para o app desktop, siga o `desktop/README.md` (em `desktop/`: `npm ci`; testes com `cargo test --locked` em
   `desktop/src-tauri` e depois `npm test`; app com `npm run tauri dev`; `.dmg` com `npm run build:dmg`). O app pede
   o repositório clonado em **Configurações > Pasta do repositório**, `uv` e Docker com `docker compose`. Ele está
   descrito na seção "App desktop" do `README.md`.
7. A interface web (`uv run artigo2md serve --open`, porta padrão 8777; se ocupada, `--port`) é legado: só a
   mostre se o usuário a pedir.

Não instale o MinerU a menos que o usuário peça; é opcional e pesado. Se pedir, use exatamente
`uv tool install "mineru[core]>=3.4,<4" --with six` — a 4.x não serve e sem o `six` a 3.4.5
quebra (README, seção "Motor opcional MinerU").

## Regras do projeto

- Nada pode enviar documentos para serviços externos: conversão, OCR, embeddings, índice e busca são 100% locais
  (constitution, princípio I). Serviços locais (containers e workers) escutam só em loopback (`127.0.0.1`), sem
  telemetria. Só há duas exceções, ambas no princípio I: o LLM do assistente (Claude Haiku com a chave do usuário,
  recebendo só pergunta, histórico e trechos recuperados; Ollama local opcional) e o acesso externo ao gateway do
  chat por Cloudflare Tunnel, desligado por padrão e com token.
- Dependências obrigatórias de código (pip, npm, cargo) só com licença permissiva (MIT, Apache, BSD, ISC, Zlib,
  0BSD, Unicode-3.0 ou outra sem copyleft). Nada AGPL/GPL obrigatório — por isso a inspeção usa pypdfium2 e não
  PyMuPDF. Detalhes e exceções (copyleft fraco transitivo) na constitution, princípio II.
- Mensagens ao usuário em português.
- Rode `uv run pytest` antes de qualquer commit. Se o commit toca o app desktop, rode também, em
  `desktop/src-tauri`, `cargo test --locked` (com `~/.cargo/bin` no `PATH`) e depois, em `desktop/`, `npm test`
  (constitution, princípio IV). Testes que exigem Docker são opt-in com `ARTIGO2MD_STACK=1` e só falam com um
  projeto Compose isolado `artigo2md-it-<hex>` (`tests/stack_isolation.py`; nunca `stack/up.sh`/`down.sh` do
  repositório, a imagem `artigo2md-api:local` nem as portas 5432, 5672, 8778 e 15672 da stack do usuário); os de banco
  usam `ARTIGO2MD_DB_TESTS=1` com a stack isolada no ar (`ARTIGO2MD_STACK_ENV` aponta para o arquivo de ambiente
  dela) e os de modelos reais usam `ARTIGO2MD_SLOW=1`.
