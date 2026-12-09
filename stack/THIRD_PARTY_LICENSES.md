# Licenças de terceiros da infraestrutura local

Registro exigido pela FR-011 da feature `container-stack`: cada serviço, runtime, ferramenta de build e
dependência Python embarcada na stack, com a licença **como escrita na fonte oficial**, o enquadramento no
Princípio II da constitution e a fonte consultada. Nada aqui foi presumido: item sem fonte lida não entra
no registro (vira pendência para o operador).

Enquadramento (Princípio II): `permissiva` · `copyleft fraco sem modificação` · `documentado (SO base, dec-013)`
(licença do sistema operacional base, só informada, sem entrar no enquadramento) · `rejeitado` (GPL/AGPL
obrigatório, exige decisão do operador). Hoje nenhum item está `rejeitado`.

Os READMEs das três imagens oficiais avisam que elas "likely also contain other software which may be under
other licenses" e que verificar a conformidade é responsabilidade de quem usa a imagem; isso é registrado
aqui como informação.

## Serviços, runtimes e ferramentas de build

| Componente | Imagem | Licença (como na fonte) | Princípio II | Fonte oficial | Consultado em |
|---|---|---|---|---|---|
| PostgreSQL (servidor) | `pgvector/pgvector:0.8.7-pg18-trixie@sha256:ab49524d18df7200b74ac9a475e1db6297fc1eb57da4c214c63d10ecc4b754fa` | PostgreSQL License: "a liberal Open Source license, similar to the BSD or MIT licenses" | permissiva | https://www.postgresql.org/about/licence/ | 2026-11-24 |
| pgvector 0.8.7 (extensão do Postgres, feature `document-index`) | `pgvector/pgvector:0.8.7-pg18-trixie@sha256:ab49524d18df7200b74ac9a475e1db6297fc1eb57da4c214c63d10ecc4b754fa` | arquivo `LICENSE` com "Portions Copyright (c) 1996-2026, PostgreSQL Global Development Group" e "Permission to use, copy, modify, and distribute this software and its documentation for any purpose, without fee, and without a written agreement"; a API do GitHub devolve `NOASSERTION` (sem SPDX); enquadramento "outra licença sem cláusula de copyleft" aceito pelo operador (dec-036) | permissiva | https://github.com/pgvector/pgvector/blob/master/LICENSE | 2026-12-04 |
| RabbitMQ (servidor e plugins tier 1, inclui o painel de gestão) | `rabbitmq:4.4-management` | MPL 2.0 ("source code is licensed under the MPL 2.0"); alguns arquivos OCF Apache-2.0 | copyleft fraco sem modificação | https://raw.githubusercontent.com/rabbitmq/rabbitmq-server/main/LICENSE | 2026-11-24 |
| Erlang/OTP (runtime da imagem do RabbitMQ) | `rabbitmq:4.4-management` | Apache License 2.0 | permissiva | https://raw.githubusercontent.com/erlang/otp/master/LICENSE.txt | 2026-11-24 |
| OpenSSL 3.5.9 (imagem do RabbitMQ) | `rabbitmq:4.4-management` | "For the 3.0 release, and later ... the Apache License v2 applies" | permissiva | https://openssl-library.org/source/license/ | 2026-11-24 |
| Python 3.13 (runtime da API) | `python:3.13-slim-trixie` | Python Software Foundation License Version 2 | permissiva | https://docs.python.org/3/license.html | 2026-11-24 |
| artigo2md (código da API base) | `artigo2md-api:local` | MIT | permissiva | `pyproject.toml` (campo `license`) | 2026-11-24 |
| uv 0.13.9 (só ferramenta de build) | `ghcr.io/astral-sh/uv:0.13.9` | dupla MIT / Apache-2.0 ("licensed under either of") | permissiva | https://raw.githubusercontent.com/astral-sh/uv/main/README.md | 2026-11-24 |
| cloudflared 2026.12.0 (túnel opcional do gateway, perfil `tunnel`, feature `chat-gateway`; usado sem modificação) | `cloudflare/cloudflared:2026.12.0@sha256:cfe98613e211b393c5dd7dfd7adc4d302a16d87d7601b5f193edf343cc1e0254` | Apache License 2.0: arquivo `LICENSE` com "Apache License / Version 2.0, January 2004", sem termos adicionais; página do repositório: "Apache-2.0 license" (research.md, Decision 1) | permissiva | https://github.com/cloudflare/cloudflared/blob/master/LICENSE | 2026-12-08 |

Nota sobre o `cloudflared` (feature `chat-gateway`, tarefa 7.3): a licença vem da leitura registrada em
`docs/specs/chat-gateway/research.md` (Decision 1, fonte oficial lida em 2026-12-08). A tag `2026.12.0` e o digest do índice
multi-arquitetura (`sha256:cfe98613...0254`; amd64 `sha256:a6be94f4f1c8099e26560097c16155037e23764ac60c1bfb1274a1bf3a01a096`,
arm64 `sha256:9279d09c5f587cdbab2ae8caceb5ea6a9b887e003973d8af2056177e51ff5640`) foram conferidos em 2026-12-09 pela coordenadora no
Docker Hub (`hub.docker.com/v2/repositories/cloudflare/cloudflared/tags`) e no cabeçalho `docker-content-digest` de
`registry-1.docker.io/v2/cloudflare/cloudflared/manifests/2026.12.0`, que batem; a release 2026.12.0 do GitHub
`cloudflare/cloudflared` foi publicada em 2026-12-03 e não é pré-release (resposta ao block-004, dec-064 da execução
feature-00c `chat-gateway`). O sistema operacional base e eventuais outros componentes dentro da imagem do `cloudflared` não foram inspecionados (pendência informativa, sem afirmação sobre eles).

## Sistema operacional base das imagens (apenas documentado, dec-013)

| Componente | Imagem | Licença (como na fonte) | Princípio II | Fonte oficial | Consultado em |
|---|---|---|---|---|---|
| Debian trixie (SO base) | `pgvector/pgvector:0.8.7-pg18-trixie@sha256:ab49524d18df7200b74ac9a475e1db6297fc1eb57da4c214c63d10ecc4b754fa` e `python:3.13-slim-trixie` | "the Debian system and all its components will be free"; seção main só com software livre | documentado (SO base, dec-013) | https://www.debian.org/social_contract e https://www.debian.org/legal/licenses/ | 2026-11-24 |
| Ubuntu 26.04 (SO base) | `rabbitmq:4.4-management` | "an aggregate work of many works, each covered by their own licence(s)" | documentado (SO base, dec-013) | https://canonical.com/legal/intellectual-property-policy | 2026-11-24 |

## Dependências Python da imagem da API (grupo `api`, Python 3.13)

Lista derivada do `uv.lock` (`uv export --frozen --only-group api`), nas versões resolvidas para Python 3.13
(as variantes para Python anterior a 3.11 do lock não entram na imagem). Licença lida do campo
`license_expression` (ou `license`) da página oficial do pacote no PyPI; a do `pydantic` vem da página
https://pypi.org/project/pydantic/2.14.4/ (campo "License expression"), porque o JSON dele excede o limite de leitura.

| Componente | Imagem | Licença (como na fonte) | Princípio II | Fonte oficial | Consultado em |
|---|---|---|---|---|---|
| fastapi 0.165.0 | `artigo2md-api:local` | MIT | permissiva | https://pypi.org/pypi/fastapi/0.165.0/json | 2026-11-24 |
| uvicorn 0.54.0 | `artigo2md-api:local` | BSD-3-Clause | permissiva | https://pypi.org/pypi/uvicorn/0.54.0/json | 2026-11-24 |
| starlette 1.10.0 | `artigo2md-api:local` | BSD-3-Clause | permissiva | https://pypi.org/pypi/starlette/1.10.0/json | 2026-11-24 |
| pydantic 2.14.4 | `artigo2md-api:local` | MIT | permissiva | https://pypi.org/project/pydantic/2.14.4/ | 2026-11-24 |
| pydantic-core 2.50.5 | `artigo2md-api:local` | MIT | permissiva | https://pypi.org/pypi/pydantic-core/2.50.5/json | 2026-11-24 |
| annotated-types 0.8.0 | `artigo2md-api:local` | MIT | permissiva | https://pypi.org/pypi/annotated-types/0.8.0/json | 2026-11-24 |
| annotated-doc 0.0.7 | `artigo2md-api:local` | MIT | permissiva | https://pypi.org/pypi/annotated-doc/0.0.7/json | 2026-11-24 |
| anyio 4.16.0 | `artigo2md-api:local` | MIT | permissiva | https://pypi.org/pypi/anyio/4.16.0/json | 2026-11-24 |
| idna 3.20 | `artigo2md-api:local` | BSD-3-Clause | permissiva | https://pypi.org/pypi/idna/3.20/json | 2026-11-24 |
| click 8.5.1 | `artigo2md-api:local` | BSD-3-Clause | permissiva | https://pypi.org/pypi/click/8.5.1/json | 2026-11-24 |
| h11 0.16.0 | `artigo2md-api:local` | MIT | permissiva | https://pypi.org/pypi/h11/0.16.0/json | 2026-11-24 |
| typing-extensions 4.16.0 | `artigo2md-api:local` | PSF-2.0 | permissiva | https://pypi.org/pypi/typing-extensions/4.16.0/json | 2026-11-24 |
| typing-inspection 0.4.5 | `artigo2md-api:local` | MIT | permissiva | https://pypi.org/pypi/typing-inspection/0.4.5/json | 2026-11-24 |
| opentelemetry-api 1.45.2 | `artigo2md-api:local` | Apache-2.0 | permissiva | https://pypi.org/pypi/opentelemetry-api/1.45.2/json | 2026-11-24 |

## Driver do Postgres (feature `job-store`, FR-018)

Entra no grupo `api` (imagem) e no extra `dev` (testes no host); não traz Docling nem pymupdf4llm. Licença
confirmada no campo `license_expression` da página oficial no PyPI e no METADATA do wheel (decisão do operador
no block-005, dec-024 da execução feature-00c `job-store`).

| Componente | Imagem | Licença (como na fonte) | Princípio II | Fonte oficial | Consultado em |
|---|---|---|---|---|---|
| asyncpg 0.32.0 | `artigo2md-api:local` | Apache-2.0 | permissiva | https://pypi.org/pypi/asyncpg/0.32.0/json | 2026-11-25 |
| async-timeout (dependência do asyncpg só em Python < 3.11; fora da imagem 3.13 e do CI 3.12) | — | Apache 2 (classifier "License :: OSI Approved :: Apache Software License") | permissiva | https://pypi.org/pypi/async-timeout/json (versão 5.0.1 lida) | 2026-11-25 |

## Cliente AMQP na imagem da API (feature `project-api`, task 3.2)

O `pika` 1.5.0 entra também no grupo `api` (imagem `artigo2md-api:local`) para a API publicar jobs e consumir
eventos da fila (feature `project-api`, research Decision 3). É a mesma versão e a mesma licença já verificadas
para o worker (seção seguinte; `docs/specs/conversion-queue/research.md`, L15/L16: BSD-3-Clause, lida pelo operador
no campo `license` da página oficial do PyPI e no LICENSE do repositório oficial, consulta dele em 2026-11-24).
Nenhuma outra versão do `uv.lock` mudou (decisão 1.3.2 do operador). Nenhuma dependência de runtime nova: o pika
1.5.0 não declara dependências obrigatórias.

| Componente | Imagem | Licença (como na fonte) | Princípio II | Fonte oficial | Consultado em |
|---|---|---|---|---|---|
| pika 1.5.0 | `artigo2md-api:local` | BSD-3-Clause | permissiva | https://pypi.org/pypi/pika/json | 2026-11-24 |

## Cliente HTTP da camada de LLM na imagem da API (feature `llm-providers`, task 2.1)

O `httpx` 0.28.1 entra no grupo `api` (imagem `artigo2md-api:local`) para a camada `artigo2md.llm` falar com a API da
Anthropic e com o Ollama (feature `llm-providers`, research Decision 1). A licença de cada componente foi lida em
2026-12-02 no `METADATA` do pacote instalado, nas versões do `uv.lock` (research S19); `anyio`, `idna` e `h11` já
constavam acima. `certifi` é MPL-2.0 (copyleft fraco, transitiva, usada sem modificação), no mesmo enquadramento de
copyleft fraco transitivo da constitution, princípio II.

| Componente | Imagem | Licença (como na fonte) | Princípio II | Fonte oficial | Consultado em |
|---|---|---|---|---|---|
| httpx 0.28.1 | `artigo2md-api:local` | BSD-3-Clause | permissiva | `METADATA` do pacote instalado (research S19) | 2026-12-02 |
| httpcore 1.0.9 | `artigo2md-api:local` | BSD-3-Clause | permissiva | `METADATA` do pacote instalado (research S19) | 2026-12-02 |
| certifi 2026.10.23 | `artigo2md-api:local` | MPL-2.0 | copyleft fraco sem modificação | `METADATA` do pacote instalado (research S19) | 2026-12-02 |

## Dependências Python do worker nativo (extra `queue`)

Dependências do extra opcional `queue` do `pyproject.toml` (feature `conversion-queue`, FR-020): só são
instaladas por quem usa `artigo2md worker` (`uv sync --extra queue`) e nunca são importadas por `convert`,
`doctor` ou `serve`. O `pika` é fixado em `1.5.0` para casar com a licença verificada; qualquer upgrade exige
nova verificação e novo registro. A licença do `pika` 1.5.0 (BSD-3-Clause) foi lida pelo operador no campo
`license` da página oficial do PyPI e no arquivo LICENSE do repositório oficial `https://github.com/pika/pika`
(resposta ao bloqueio humano `block-001`, consulta dele em 2026-11-24); o agente não conseguiu consultar a rede
(guard de comandos) e conferiu apenas, localmente, que os metadados do pacote instalado do `uv.lock` declaram
`License: BSD-3-Clause`, `Requires-Python: >=3.7` e nenhuma dependência de runtime (só extras opcionais
`gevent`/`tornado`/`twisted`, não instalados). A do `psutil` 7.2.2 foi lida nos metadados do pacote resolvido
pelo `uv.lock`.

| Componente | Imagem | Licença (como na fonte) | Princípio II | Fonte oficial | Consultado em |
|---|---|---|---|---|---|
| pika 1.5.0 | worker nativo (extra `queue`) | BSD-3-Clause | permissiva | https://pypi.org/pypi/pika/json | 2026-11-24 |
| psutil 7.2.2 | worker nativo (extra `queue`) | BSD-3-Clause | permissiva | `psutil-7.2.2.dist-info/METADATA` do pacote resolvido pelo `uv.lock` | 2026-11-25 |

## Dependências Python do worker de embeddings (extra `embeddings`)

Dependências novas do extra opcional `embeddings` do `pyproject.toml` (feature `document-index`, FR-039): só são
instaladas por quem usa `artigo2md embed-worker` (`uv sync --extra embeddings`) e nunca entram em `dependencies`
nem no grupo `api` (a imagem da API segue sem torch). Licença lida do campo `license_expression` do JSON oficial do
PyPI de cada versão resolvida pelo `uv.lock` (Python >= 3.11: scikit-learn 1.9.1; Python 3.10: scikit-learn 1.7.2,
lida em 2026-12-04, `requires_python >=3.10`, dependências de execução `numpy`, `scipy`, `joblib`, `threadpoolctl`).
`torch`, `transformers`, `huggingface-hub`, `numpy`, `scipy`, `tokenizers`, `tqdm` e `typing-extensions` já estavam no
`uv.lock` (não são novos). Os pesos dos modelos têm licença Apache-2.0 nos cartões lidos (research.md, Decision 3).

| Componente | Imagem | Licença (como na fonte) | Princípio II | Fonte oficial | Consultado em |
|---|---|---|---|---|---|
| sentence-transformers 6.3.0 | worker de embeddings (extra `embeddings`) | Apache-2.0 | permissiva | https://pypi.org/pypi/sentence-transformers/6.3.0/json | 2026-12-04 |
| scikit-learn 1.9.1 | worker de embeddings (extra `embeddings`) | BSD-3-Clause | permissiva | https://pypi.org/pypi/scikit-learn/json | 2026-12-04 |
| scikit-learn 1.7.2 (Python 3.10) | worker de embeddings (extra `embeddings`) | BSD-3-Clause | permissiva | https://pypi.org/pypi/scikit-learn/1.7.2/json | 2026-12-04 |
| joblib 1.6.0 | worker de embeddings (extra `embeddings`) | BSD-3-Clause | permissiva | https://pypi.org/pypi/joblib/json | 2026-12-04 |
| threadpoolctl 3.8.0 | worker de embeddings (extra `embeddings`) | BSD-3-Clause | permissiva | https://pypi.org/pypi/threadpoolctl/json | 2026-12-04 |
| narwhals 2.30.0 | worker de embeddings (extra `embeddings`) | MIT | permissiva | https://pypi.org/pypi/narwhals/json | 2026-12-04 |
| cloudpickle 3.1.3 | worker de embeddings (extra `embeddings`) | BSD-3-Clause | permissiva | https://pypi.org/pypi/cloudpickle/json | 2026-12-04 |
