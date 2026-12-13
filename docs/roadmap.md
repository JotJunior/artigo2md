# Roadmap: artigo2md

**Gerado por**: /agente-00c (modo roadmap)
**Atualizado em**: 2026-12-02

Ciclo 2 (features 10 a 16, briefing 2.1, constitution 2.0.0): assistente do acervo e acesso externo ao chat, inspirados nas evoluções do projeto Biblioteca (fonte: `docs/files/artigo2md-descritivo.pdf`). Conversão, embeddings, índice e busca continuam locais; o LLM é o Claude Haiku com a chave do usuário (Ollama local opcional) e o acesso externo passa só pelo gateway do chat, por Cloudflare Tunnel e token (Princípio I, exceções A e B). Ordem: 10 e 11 em paralelo; depois 12; depois 13; depois 14 e 15 em paralelo; por fim 16.

Roadmap da versão desktop macOS (briefing 2.0, constitution 1.1.0). Arquitetura híbrida: Postgres, RabbitMQ e a API rodam em Docker Compose, só em loopback; os workers de conversão rodam nativos no macOS (MPS e ocrmac), consomem a fila e não acessam o banco; o app desktop é feito em Tauri 2. Features sem dependência entre si rodam em paralelo, via `/roadmap-wave`.

## Ordem sugerida

| # | Feature | Depende de | Descricao (resumo) |
|---|---------|------------|--------------------|
| 1 | `container-stack` | - | Criar a infraestrutura local da versão desktop em Docker Compose: Postgres, RabbitMQ (com painel de gestão) e uma imagem base da API Python que por ora só responde a um endpoint de saúde. A stack usa volumes nomeados, `.env.example`, healthchecks, scripts de subir e derrubar, portas publicadas só em 127.0.0.1 e nenhuma telemetria (Princípio I). O `artigo2md doctor` passa a informar se a infraestrutura está acessível, e a CLI `convert` continua funcionando sem ela. Confirmar em fonte oficial a licença de cada imagem e serviço (Princípio II: permissiva, ou copyleft fraco usado sem modificação). |
| 2 | `desktop-shell` | - | Criar o esqueleto do app desktop macOS em Tauri 2, no diretório `desktop/`. O app tem uma janela principal com sidebar, uma tela de configurações persistidas, uma árvore somente leitura da pasta local escolhida pelo usuário e um visualizador de Markdown que renderiza tabelas GFM, fórmulas LaTeX e imagens com caminho relativo. A entrega inclui um build `.app` sem assinatura. Regras: interface toda em português (Princípio III); dependências npm e cargo só com licença MIT, Apache ou BSD (Princípio II); testes com `cargo test` e npm (Princípio IV); nenhuma conexão com backend nesta feature. |
| 3 | `job-store` | `container-stack` | Modelar a persistência da versão desktop no Postgres do compose. O schema e as migrações versionadas cobrem projetos, fontes (pastas ou arquivos indicados no lugar ou copiados para o projeto), documentos, jobs de conversão, tentativas por motor, resultados e eventos de histórico; os resultados guardam o caminho do MD, o motor, as métricas de qualidade de `router.Quality` e os avisos. A feature inclui uma camada de repositório async, com driver de licença permissiva (Princípio II), e testes de integração contra o Postgres do compose, habilitados por variável de ambiente. Os workers não acessam o banco: só a project-api usa esta camada. |
| 4 | `conversion-queue` | `container-stack` | Implementar o processamento paralelo pelo RabbitMQ do compose: topologia com exchange e fila de jobs, retry com atraso e fila de mensagens mortas, mais um contrato de mensagens JSON versionado para jobs, progresso e resultado. O comando `artigo2md worker` roda nativo no macOS, para usar MPS e ocrmac, com prefetch 1, pool configurável de N processos e proteção de RAM. Ele reusa `pdfscan.analyze`, `router.convert` e o padrão de processo auxiliar de `worker.py`, lê o PDF direto do disco do host, grava o MD no diretório de dados do app e publica eventos sem acessar o banco. Medir o uso de RAM antes de fixar o número padrão de workers. |
| 5 | `desktop-stack-control` | `container-stack`, `desktop-shell` | Fazer o app desktop cuidar da infraestrutura. O app detecta o runtime Docker (Docker Desktop, OrbStack ou colima) e, quando ele falta, guia passo a passo a instalação para usuários não técnicos. Também sobe e derruba o compose da container-stack, inicia e para o pool de workers nativos como processos auxiliares, e mostra um painel de saúde dos serviços e o progresso do download dos modelos na primeira execução. Mensagens em português e nenhum serviço remoto (Princípio I). |
| 6 | `project-api` | `job-store`, `conversion-queue` | Implementar a API FastAPI da versão desktop, em container. Ela oferece CRUD de projetos, registro de fontes (indicadas no lugar ou copiadas para o projeto), enfileiramento dos documentos no RabbitMQ, progresso ao vivo por SSE, reprocessamento com outro motor e entrega do MD e dos assets; além disso, consome os eventos dos workers e grava o histórico e os resultados via job-store. A API não enxerga o disco do host: a lista dos arquivos das pastas indicadas vem do app desktop, e só o diretório de dados do app é montado no container. Ela nunca importa o docling e escuta só em 127.0.0.1. |
| 7 | `desktop-projects` | `desktop-shell`, `project-api` | Integrar ao app desktop, via project-api, a gestão de projetos: criar, renomear e arquivar projetos; adicionar pastas e arquivos por diálogo nativo ou arrastar e soltar, escolhendo entre indicar no lugar e copiar para o projeto. Nas pastas indicadas, quem lista os PDFs é o próprio app. O app mostra a árvore visual dos arquivos com o status de cada um e abre o resultado no visualizador de Markdown. Usar só os contratos que a project-api de fato expõe. |
| 8 | `desktop-processing` | `desktop-shell`, `project-api` | Criar no app desktop a área de processamento integrada à project-api. Ela tem um monitor da fila com os jobs em paralelo e o progresso ao vivo por SSE, o histórico por documento (tentativas, motor usado, nota de qualidade e avisos), as ações de tentar de novo, cancelar e reprocessar com outro motor, e a exportação dos MDs de um projeto em zip. Usar só os contratos que a project-api de fato expõe. |
| 9 | `desktop-release` | `desktop-stack-control`, `desktop-projects`, `desktop-processing` | Fechar a versão desktop. O teste ponta a ponta cobre o fluxo completo: subir a stack pelo app, criar um projeto, adicionar uma pasta de PDFs, processar em paralelo, conferir o histórico no Postgres e abrir o MD no visualizador. Gerar um `.dmg` não assinado, com instruções para abrir pelo Gatekeeper, atualizar o README e o CLAUDE.md e incluir os testes do desktop no CI. Por fim, decidir com o operador o destino do comando `serve` legado. |
| 10 | `page-provenance` | - | A conversão registra a página de origem de cada trecho do Markdown (marcadores no MD e mapa de páginas junto do resultado), em todos os motores, com fallback por página quando o motor não informa. Página desconhecida fica marcada como desconhecida, nunca inventada (Princípio V). |
| 11 | `llm-providers` | - | Camada única de LLM do assistente: Claude Haiku pela API da Anthropic com a chave do usuário e aviso aceito, e Ollama local opcional. Streaming, uso de ferramentas e custo real por mensagem (Princípio I, exceção A). |
| 12 | `document-index` | `page-provenance` | Índice local por projeto: trechos página a página, embeddings locais por fila própria e busca híbrida no Postgres com pgvector, com reordenação. Status honesto (aptos × indexados), indexação de amostra, trava contra remoção em massa e índice de teste isolado. |
| 13 | `chat-engine` | `llm-providers`, `document-index` | Assistente na project-api: conversas persistidas, streaming por SSE, ciclo de ferramentas, custo por conversa, citações conferidas no servidor e ações só como propostas confirmadas pelo usuário. |
| 14 | `desktop-chat` | `chat-engine` | Aba "Assistente" no app: conversas, escopo, modelo, custo, cartões de citação que abrem o PDF na página e confirmação das ações propostas; configuração da chave com o aviso do Princípio I. |
| 15 | `chat-gateway` | `chat-engine` | Serviço separado em loopback que expõe só o chat para acesso externo: token emitido pelo app, escopo de projetos, validade, teto de custo, limite de requisições, registro de acesso e cloudflared como perfil opcional do compose (Princípio I, exceção B). |
| 16 | `desktop-sharing` | `chat-gateway`, `desktop-stack-control` | No app: ligar e desligar o túnel com aviso, criar e revogar tokens, ver acessos e custo por token, e cortar todo acesso externo na hora. |
| 17 | `desktop-index` | `document-index`, `desktop-stack-control`, `desktop-projects` | No app: worker de embeddings no painel de infraestrutura (iniciar, parar, preparar modelos) e, no projeto, status honesto do índice e botão de indexar (amostra, carga completa, tentar de novo), para o assistente ter o que citar. |
| 18 | `desktop-chat-markdown` | `desktop-chat` | No assistente: renderizar o Markdown das respostas (negrito, listas, títulos, tabelas) com saneamento, mantendo imagens e links como texto e as marcas de citação e de número não conferido no lugar certo; revê a decisão de texto simples (FR-041). |
| 19 | `desktop-settings-tabs` | `desktop-stack-control`, `desktop-chat`, `desktop-sharing` | Reorganizar a tela de Configurações em abas, no mesmo padrão do painel de infraestrutura (barra de abas com ícone, navegação por teclado), sem mudar o comportamento de cada configuração. |

## Features

### 1. container-stack

- **short-name**: `container-stack`
- **ordem**: 1
- **depende-de**: -

**Descricao**: Criar a infraestrutura local da versão desktop em Docker Compose: Postgres, RabbitMQ (com painel de gestão) e uma imagem base da API Python que por ora só responde a um endpoint de saúde. A stack usa volumes nomeados, `.env.example`, healthchecks, scripts de subir e derrubar, portas publicadas só em 127.0.0.1 e nenhuma telemetria (Princípio I). O `artigo2md doctor` passa a informar se a infraestrutura está acessível, e a CLI `convert` continua funcionando sem ela. Confirmar em fonte oficial a licença de cada imagem e serviço (Princípio II: permissiva, ou copyleft fraco usado sem modificação).

**Justificativa**: Fila e banco são a base de todo o processamento paralelo e do histórico; job-store, conversion-queue e desktop-stack-control dependem de a infraestrutura existir e ser reproduzível na máquina do usuário.

### 2. desktop-shell

- **short-name**: `desktop-shell`
- **ordem**: 2
- **depende-de**: -

**Descricao**: Criar o esqueleto do app desktop macOS em Tauri 2, no diretório `desktop/`. O app tem uma janela principal com sidebar, uma tela de configurações persistidas, uma árvore somente leitura da pasta local escolhida pelo usuário e um visualizador de Markdown que renderiza tabelas GFM, fórmulas LaTeX e imagens com caminho relativo. A entrega inclui um build `.app` sem assinatura. Regras: interface toda em português (Princípio III); dependências npm e cargo só com licença MIT, Apache ou BSD (Princípio II); testes com `cargo test` e npm (Princípio IV); nenhuma conexão com backend nesta feature.

**Justificativa**: O gerenciador de pastas e o visualizador dos MDs são o coração da experiência desktop e podem ser construídos sem backend, em paralelo à infraestrutura.

### 3. job-store

- **short-name**: `job-store`
- **ordem**: 3
- **depende-de**: `container-stack`

**Descricao**: Modelar a persistência da versão desktop no Postgres do compose. O schema e as migrações versionadas cobrem projetos, fontes (pastas ou arquivos indicados no lugar ou copiados para o projeto), documentos, jobs de conversão, tentativas por motor, resultados e eventos de histórico; os resultados guardam o caminho do MD, o motor, as métricas de qualidade de `router.Quality` e os avisos. A feature inclui uma camada de repositório async, com driver de licença permissiva (Princípio II), e testes de integração contra o Postgres do compose, habilitados por variável de ambiente. Os workers não acessam o banco: só a project-api usa esta camada.

**Justificativa**: O operador quer salvar os históricos e os resultados de cada conversão; o modelo de dados precisa existir antes da API que o expõe.

### 4. conversion-queue

- **short-name**: `conversion-queue`
- **ordem**: 4
- **depende-de**: `container-stack`

**Descricao**: Implementar o processamento paralelo pelo RabbitMQ do compose: topologia com exchange e fila de jobs, retry com atraso e fila de mensagens mortas, mais um contrato de mensagens JSON versionado para jobs, progresso e resultado. O comando `artigo2md worker` roda nativo no macOS, para usar MPS e ocrmac, com prefetch 1, pool configurável de N processos e proteção de RAM. Ele reusa `pdfscan.analyze`, `router.convert` e o padrão de processo auxiliar de `worker.py`, lê o PDF direto do disco do host, grava o MD no diretório de dados do app e publica eventos sem acessar o banco. Medir o uso de RAM antes de fixar o número padrão de workers.

**Justificativa**: A fila é o que permite processar pastas inteiras em paralelo; manter o worker sem acesso ao banco desacopla esta feature da job-store e permite as duas em paralelo.

### 5. desktop-stack-control

- **short-name**: `desktop-stack-control`
- **ordem**: 5
- **depende-de**: `container-stack`, `desktop-shell`

**Descricao**: Fazer o app desktop cuidar da infraestrutura. O app detecta o runtime Docker (Docker Desktop, OrbStack ou colima) e, quando ele falta, guia passo a passo a instalação para usuários não técnicos. Também sobe e derruba o compose da container-stack, inicia e para o pool de workers nativos como processos auxiliares, e mostra um painel de saúde dos serviços e o progresso do download dos modelos na primeira execução. Mensagens em português e nenhum serviço remoto (Princípio I).

**Justificativa**: Os usuários de hoje incluem não técnicos; o app precisa esconder a infraestrutura e cuidar do ciclo de vida da stack e dos workers.

### 6. project-api

- **short-name**: `project-api`
- **ordem**: 6
- **depende-de**: `job-store`, `conversion-queue`

**Descricao**: Implementar a API FastAPI da versão desktop, em container. Ela oferece CRUD de projetos, registro de fontes (indicadas no lugar ou copiadas para o projeto), enfileiramento dos documentos no RabbitMQ, progresso ao vivo por SSE, reprocessamento com outro motor e entrega do MD e dos assets; além disso, consome os eventos dos workers e grava o histórico e os resultados via job-store. A API não enxerga o disco do host: a lista dos arquivos das pastas indicadas vem do app desktop, e só o diretório de dados do app é montado no container. Ela nunca importa o docling e escuta só em 127.0.0.1.

**Justificativa**: É o contrato único entre o app desktop, a fila e o banco; as telas de projetos e de processamento dependem dela.

### 7. desktop-projects

- **short-name**: `desktop-projects`
- **ordem**: 7
- **depende-de**: `desktop-shell`, `project-api`

**Descricao**: Integrar ao app desktop, via project-api, a gestão de projetos: criar, renomear e arquivar projetos; adicionar pastas e arquivos por diálogo nativo ou arrastar e soltar, escolhendo entre indicar no lugar e copiar para o projeto. Nas pastas indicadas, quem lista os PDFs é o próprio app. O app mostra a árvore visual dos arquivos com o status de cada um e abre o resultado no visualizador de Markdown. Usar só os contratos que a project-api de fato expõe.

**Justificativa**: Atende o pedido de criar projetos e neles indicar ou enviar pastas e arquivos, com representação visual dos arquivos.

### 8. desktop-processing

- **short-name**: `desktop-processing`
- **ordem**: 8
- **depende-de**: `desktop-shell`, `project-api`

**Descricao**: Criar no app desktop a área de processamento integrada à project-api. Ela tem um monitor da fila com os jobs em paralelo e o progresso ao vivo por SSE, o histórico por documento (tentativas, motor usado, nota de qualidade e avisos), as ações de tentar de novo, cancelar e reprocessar com outro motor, e a exportação dos MDs de um projeto em zip. Usar só os contratos que a project-api de fato expõe.

**Justificativa**: Dá visibilidade ao processamento paralelo e ao histórico salvo no Postgres, que são o ganho central da versão desktop.

### 9. desktop-release

- **short-name**: `desktop-release`
- **ordem**: 9
- **depende-de**: `desktop-stack-control`, `desktop-projects`, `desktop-processing`

**Descricao**: Fechar a versão desktop. O teste ponta a ponta cobre o fluxo completo: subir a stack pelo app, criar um projeto, adicionar uma pasta de PDFs, processar em paralelo, conferir o histórico no Postgres e abrir o MD no visualizador. Gerar um `.dmg` não assinado, com instruções para abrir pelo Gatekeeper, atualizar o README e o CLAUDE.md e incluir os testes do desktop no CI. Por fim, decidir com o operador o destino do comando `serve` legado.

**Justificativa**: Valida a integração de todas as features e entrega o app aos usuários.


### 10. page-provenance

- **short-name**: `page-provenance`
- **ordem**: 10
- **depende-de**: -

**Descricao**: A conversão passa a registrar a página de origem de cada trecho do Markdown: marcadores de página no MD e um mapa de páginas guardado junto do resultado. O worker produz o mapa e a project-api o grava pela job-store. O plan confere o que cada motor (Docling, MarkItDown, pymupdf4llm e MinerU) informa sobre páginas e define o fallback quando o motor não informa, por exemplo o texto por página do pypdfium2. Documentos já convertidos ganham o mapa ao serem reprocessados. Uma página desconhecida fica marcada como desconhecida e nunca é inventada (Princípio V).

**Justificativa**: Citar documento e página é a base do assistente. Hoje o resultado só guarda o caminho do Markdown e as métricas de qualidade (fonte: `src/artigo2md/store/migrations/0001_initial.sql`, tabela `job_results`).

### 11. llm-providers

- **short-name**: `llm-providers`
- **ordem**: 11
- **depende-de**: -
- **status**: implementada na branch `llm-providers`, com os gates verdes em 2026-12-02 (`uv run pytest`, `cargo test --locked`, `npm test`); migração do assistente renumerada para `0004_assistant.sql` depois da `page-provenance`; pendentes a conferência manual com provedores reais e os itens `{humano}` de `docs/specs/llm-providers/closing.md`.

**Descricao**: Criar a camada única de LLM usada pelo assistente. O padrão é o Claude Haiku pela API da Anthropic, com a chave do próprio usuário e um aviso aceito antes do primeiro uso; o Ollama local é opcional, e o app detecta se ele existe e guia a instalação quando o usuário quiser o modo local. A camada cobre respostas em streaming, uso de ferramentas e custo real por mensagem, calculado a partir do uso devolvido pela API e de preços com fonte oficial registrada no plan (Princípio V). A chave nunca fica em texto claro no repositório nem no banco. Licenças do SDK e do Ollama são confirmadas no plan (Princípio II).

**Justificativa**: O operador escolheu o Claude Haiku como LLM das conversas, com Ollama opcional (Princípio I, exceção A). Isolar o provedor permite trocar o modelo sem mexer no assistente.

### 12. document-index

- **short-name**: `document-index`
- **ordem**: 12
- **depende-de**: `page-provenance`

**Descricao**: Criar o índice local do acervo, por projeto. O Markdown e o mapa de páginas são cortados em trechos página a página, e os embeddings são gerados localmente, por uma fila própria no RabbitMQ, sem depender do Ollama, que é opcional. O modelo de embeddings e a forma de execução (por exemplo, no worker nativo com MPS) são decididos no plan. A busca é híbrida (por sentido com pgvector e por palavra exata com a busca textual do Postgres), com reordenação dos melhores resultados. A feature inclui status honesto na API (aptos, indexados e falhos), indexação de uma amostra antes da carga completa, trava contra remoção em massa e índice de teste isolado do índice real. A imagem do Postgres e a licença do pgvector são confirmadas no plan (Princípio II).

**Justificativa**: Sem índice o assistente não tem de onde citar. As salvaguardas vêm de lições registradas no projeto Biblioteca: índice apagado por resíduos de teste e assistente no ar com zero documentos indexados (fonte: `docs/files/artigo2md-descritivo.pdf`).

### 13. chat-engine

- **short-name**: `chat-engine`
- **ordem**: 13
- **depende-de**: `llm-providers`, `document-index`

**Descricao**: Implementar o assistente na project-api. As conversas e mensagens ficam no Postgres, com escopo por projeto ou todos os projetos, e as respostas chegam em streaming por SSE. O modelo usa ferramentas para buscar trechos, consultar as estatísticas do acervo e ler o trecho vizinho, e o custo é registrado por conversa. As citações são conferidas no servidor: toda citação aponta para um trecho que foi de fato recuperado na conversa, e números sobre o acervo só vêm da ferramenta de estatísticas (Princípio V). Ações sugeridas pelo modelo, como converter ou reprocessar um documento, viram propostas e só executam com confirmação do usuário. As rotas novas são documentadas em contrato, como as atuais. Obrigações herdadas de `llm-providers` (plan SEC-06): validar os argumentos de cada chamada de ferramenta contra o `input_schema` antes de executá-la, tratar os trechos recuperados como conteúdo não confiável (injeção indireta de instruções) e limitar o número de rodadas de ferramenta por resposta.

**Justificativa**: É o núcleo compartilhado entre o chat do app e o acesso externo; a conferência de citações responde ao risco de dado inventado registrado no briefing.

### 14. desktop-chat

- **short-name**: `desktop-chat`
- **ordem**: 14
- **depende-de**: `chat-engine`

**Descricao**: Criar a aba "Assistente" na faixa de ícones do app. Ela tem a lista de conversas, a escolha de escopo, a escolha entre Claude Haiku e Ollama (quando instalado), o custo da conversa, o texto aparecendo ao vivo, cartões de citação que abrem o PDF na página citada e botões para confirmar as ações propostas. O app ganha um visualizador de PDF, com licença confirmada no plan (Princípio II), e a configuração da chave da Anthropic com o aviso do Princípio I. O README é atualizado sobre o que sai da máquina. Usar só os contratos que a chat-engine de fato expõe. A spec inclui o protocolo do teste de usabilidade herdado da `llm-providers` (SC-007, CHK012 e CHK078): o operador testa com 5 pessoas reais se 4 chegam a "pronto" só com o guia, e o texto final do aviso é aprovado aqui (CHK028). Obrigações herdadas da `chat-engine` (decisões do dono do produto `dec-063` a `dec-066`, fonte: `docs/specs/chat-engine/contracts/chat-http.md`, "Obrigações do consumidor"): (a) oferecer ao usuário apagar conversas; (b) mostrar o custo acumulado da conversa, sem somar custo não calculado como valor; (c) mostrar o evento `tool_round` como indicação de progresso enquanto a resposta está em ferramentas, com critério de aceite; (d) critérios de aceite na spec para "mostrar o trecho citado ao lado" e para "não apresentar `verified` como fato confirmado".

**Justificativa**: Atende o pedido do operador de ter o chat dentro do aplicativo.

### 15. chat-gateway

- **short-name**: `chat-gateway`
- **ordem**: 15
- **depende-de**: `chat-engine`

**Descricao**: Criar um serviço separado da project-api, em loopback, que expõe só a conversa com o acervo: criar conversa, enviar pergunta e receber a resposta em streaming com citações (documento, página e trecho, nunca o arquivo). A autenticação é só por token emitido pelo app, guardado como hash no Postgres, com escopo de projetos, validade, revogação e teto de custo. O gateway tem limite de requisições e registra cada acesso; não oferece ações de escrita nem propostas executáveis. O cloudflared entra como perfil opcional do compose, desligado por padrão, com licença confirmada no plan (Princípio II). Obrigações herdadas da `chat-engine` (decisões do dono do produto `dec-062` e `dec-064`, fonte: `docs/specs/chat-engine/contracts/chat-http.md`, "Obrigações do consumidor"): (a) usar credencial própria, restrita a conversas `read_only` e distinta do token do app do desktop (com o token do app ela poderia confirmar propostas de conversas `full`); (b) impor o teto de custo por token, pois a `chat-engine` não impõe teto de custo nem de gerações simultâneas entre conversas.

**Justificativa**: Atende o pedido do operador de uma API para acessar o chat de fora, para compartilhamento futuro por Cloudflare Tunnel, sem expor a project-api (Princípio I, exceção B).

### 16. desktop-sharing

- **short-name**: `desktop-sharing`
- **ordem**: 16
- **depende-de**: `chat-gateway`, `desktop-stack-control`

**Descricao**: Levar o controle do acesso externo para o app. O usuário liga e desliga o túnel depois de ver o aviso de que o operador do túnel enxerga o conteúdo trafegado, cria, lista e revoga tokens (o token aparece uma única vez), vê o registro de acessos e o custo por token, e tem um botão que corta todo acesso externo na hora.

**Justificativa**: Usuários não técnicos precisam controlar o compartilhamento sem terminal, como já fazem com a infraestrutura.

**Avisos obrigatórios na tela de compartilhamento** (decisões do operador na feature `chat-gateway`, tarefa 1.9, dec-047 e dec-048): (a) o operador do túnel (Cloudflare) enxerga o conteúdo trafegado e a confidencialidade em trânsito depende da borda Cloudflare; o trecho entre `cloudflared` e o gateway usa HTTP na rede interna do compose; (b) o registro de acessos guarda o IP de quem acessa (dado pessoal de terceiros); (c) apagar conversas externas devolve orçamento ao token (reduz custo e contagem de respostas sem custo calculado); (d) o arquivo do token do túnel fica fora do repositório e é montado só para leitura (`TUNNEL_TOKEN_FILE`).

### 17. desktop-index

- **short-name**: `desktop-index`
- **ordem**: 17
- **depende-de**: `document-index`, `desktop-stack-control`, `desktop-projects`

**Descricao**: Levar o índice do acervo para o app. No painel de infraestrutura, o worker de embeddings (`artigo2md embed-worker`) aparece ao lado dos workers de conversão, com status e ações de iniciar e parar, e com um passo explícito para preparar os modelos de embeddings e de reordenação (o download único por `--download-models`, único acesso à rede desse worker). No projeto, o app mostra o status honesto do índice (aptos, indexados e falhos) e oferece o botão de indexar, seguindo o fluxo que a API já expõe: indexação de amostra, confirmação da carga completa, tentar de novo os que falharam e a opção de desligar a indexação automática dos documentos novos. Usar só os contratos que a API de fato expõe (`docs/specs/document-index/contracts/`).

**Justificativa**: Hoje o índice e a busca existem só na API: nenhuma feature levou o worker de embeddings ao painel do app (`desktop-stack-control` é anterior a ele e `document-index` excluiu a tela do app do escopo, `docs/specs/document-index/spec.md`, linha 9), nem a stack nem o app o iniciam, e o app não tem como indexar um projeto. Sem índice, o assistente (`desktop-chat`) não tem trechos para citar, a mesma lição do projeto Biblioteca registrada no item 12 (assistente no ar com zero documentos indexados).

### 18. desktop-chat-markdown

- **short-name**: `desktop-chat-markdown`
- **ordem**: 18
- **depende-de**: `desktop-chat`

**Descricao**: Renderizar como Markdown o texto das respostas do assistente no app (negrito, itálico, listas, títulos, tabelas, blocos de código), inclusive durante a resposta ao vivo, no lugar do texto simples de hoje. O conteúdo vem do modelo e de trechos de documentos, portanto não é confiável: a renderização é saneada, sem HTML; imagens nunca são carregadas e links aparecem só como texto, sem navegação, como já exige a decisão de segurança da feature `desktop-chat`. As marcas de citação e de "número não conferido", hoje posicionadas por code points sobre o texto simples, continuam no trecho certo depois da renderização. Reutilizar o renderizador de Markdown que o app já tem para documentos, se servir; a escolha é do plan.

**Justificativa**: As respostas chegam com marcação Markdown (por exemplo, `**negrito**` e listas) e hoje aparecem com os caracteres crus, porque a clarify da `desktop-chat` decidiu por texto simples (`docs/specs/desktop-chat/spec.md`, Q3 e FR-041; motivo em `research.md`, Decision 7: o Markdown reabriria imagens e links remotos). O operador pediu a renderização em 2026-12-12; esta feature revê o FR-041 sem abrir mão do saneamento.

### 19. desktop-settings-tabs

- **short-name**: `desktop-settings-tabs`
- **ordem**: 19
- **depende-de**: `desktop-stack-control`, `desktop-chat`, `desktop-sharing`

**Descricao**: Reorganizar a tela de Configurações do app em abas, no mesmo padrão do painel de infraestrutura (`desktop/src/components/InfraPanel.svelte`: barra de abas com ícone e navegação por teclado). Hoje a tela empilha numa página só a aparência, o tamanho do texto, a restauração dos padrões, as configurações da stack (`StackSettings`), a política de saída do acesso externo (`ExitPolicySetting`), a chave da Anthropic (`AssistantKeySettings`) e as configurações do assistente (`AssistantSettings`) (fonte: `desktop/src/components/SettingsView.svelte`). O agrupamento das abas é decidido na spec. O comportamento de cada configuração não muda; só a organização da tela.

**Justificativa**: A tela de Configurações cresceu a cada feature (stack, compartilhamento, assistente) e virou uma página longa. O operador pediu em 2026-12-12 o mesmo padrão de abas da Infraestrutura.

## Pendências estruturais (sem feature atribuída)

- **Autenticar toda a API ou segregar a rede/porta das rotas internas do gateway** (origem: feature `chat-gateway`, tarefa 1.9.4, security CHK018, dec-045): hoje só `/v1/conversations` e `/v1/assistant` exigem o token do app; as demais rotas da API (projetos, documentos, jobs, índice, busca, exportação) confiam no loopback e ficam ao alcance de um gateway comprometido na mesma rede do compose. O operador aceitou o risco residual para a feature `chat-gateway` e pediu o registro da mitigação estrutural aqui. Ainda sem ordem nem dependências definidas; fonte do risco: `docs/specs/chat-gateway/research.md`, Decision 2, "Limite do isolamento".
- **Limite global de gerações simultâneas e de tokens ativos** (origem: security CHK025, dec-046): aceito como ausente; reavaliar se o uso externo crescer.
