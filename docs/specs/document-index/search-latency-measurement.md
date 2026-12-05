# Latência da busca (SC-003, tarefa 12.2)

Gerado por `tools/measure_index_search.py report-latency` a partir dos brutos `search-latency-*.raw.json`; cada número vem do bruto, sem valor digitado à mão. Tempo = do envio do `POST /v1/projects/{id}/search` até o fim da resposta, medido pelo cliente em 127.0.0.1, em segundos; parâmetros padrão da API (`limit` 10, reordenação dos 20 primeiros).

Projeto de referência 2: 61 documentos indexados, 722 trechos pesquisáveis (como contados por `GET /index`). 44 consultas de referência; 5 passagens sequenciais depois de 1 de aquecimento (registrada, fora das estatísticas).

| Cenário | Pedidos | 200 | Outros (código: n) | mín | mediana | p95 | máx | ≤ 2 s |
|---|---:|---:|---|---:|---:|---:|---:|---:|
| sequential | 220 | 220 | — | 0.126 | 0.165 | 0.188 | 0.197 | 100.0% |
| clients-2 | 176 | 176 | — | 0.138 | 0.215 | 0.245 | 0.331 | 100.0% |
| clients-3 | 264 | 264 | — | 0.188 | 0.317 | 0.354 | 0.399 | 100.0% |
| clients-4 | 352 | 352 | — | 0.151 | 0.417 | 0.454 | 0.544 | 100.0% |

Aquecimento (1 passagem): n=44, máx 0.263 s.

## Veredito frente a SC-003 (cenário sequencial, 1 cliente)

- Fração das buscas em até 2 s: **100.0%** (meta: 95%); p95 = **0.188 s**.
- Meta ATINGIDA neste projeto de referência.

## Estado das partes da busca nas respostas 200

| keyword | semantic | rerank | com aviso | respostas |
|---|---|---|---|---:|
| ok | ok | ok | não | 1012 |

Limite da medição: projeto sintético (ver `reference-project.md`), uma máquina, um cliente local; os cenários com 2, 3 e 4 clientes simultâneos mostram o efeito do semáforo e da espera por vaga, não uso real.

---

# Latência da busca (SC-003, tarefa 12.2)

Gerado por `tools/measure_index_search.py report-latency` a partir dos brutos `search-latency-*.raw.json`; cada número vem do bruto, sem valor digitado à mão. Tempo = do envio do `POST /v1/projects/{id}/search` até o fim da resposta, medido pelo cliente em 127.0.0.1, em segundos; parâmetros padrão da API (`limit` 10, reordenação dos 20 primeiros).

Projeto de referência 4: 401 documentos indexados, 4802 trechos pesquisáveis (como contados por `GET /index`). 44 consultas de referência; 3 passagens sequenciais depois de 1 de aquecimento (registrada, fora das estatísticas).

| Cenário | Pedidos | 200 | Outros (código: n) | mín | mediana | p95 | máx | ≤ 2 s |
|---|---:|---:|---|---:|---:|---:|---:|---:|
| sequential | 132 | 132 | — | 0.137 | 0.176 | 0.199 | 0.213 | 100.0% |
| clients-2 | 176 | 176 | — | 0.174 | 0.211 | 0.236 | 0.284 | 100.0% |

Aquecimento (1 passagem): n=44, máx 0.205 s.

## Veredito frente a SC-003 (cenário sequencial, 1 cliente)

- Fração das buscas em até 2 s: **100.0%** (meta: 95%); p95 = **0.199 s**.
- Meta ATINGIDA neste projeto de referência.

## Estado das partes da busca nas respostas 200

| keyword | semantic | rerank | com aviso | respostas |
|---|---|---|---|---:|
| ok | ok | ok | não | 308 |

Limite da medição: projeto sintético (ver `reference-project.md`), uma máquina, um cliente local; os cenários com 2, 3 e 4 clientes simultâneos mostram o efeito do semáforo e da espera por vaga, não uso real.
