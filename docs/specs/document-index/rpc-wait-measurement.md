# Espera de uma consulta atrás de lotes de indexação (tarefa 12.2.3)

Gerado por `tools/measure_index_internals.py report-rpc` a partir de `rpc-wait-measurement.raw.json`; cada número vem do bruto. Tempo = do envio do pedido RPC até a resposta, com sondagem de 2 ms, em milissegundos.

Carga: 30 pedidos por tipo e cenário; cenário `behind_batches` = 10 lotes de 32 trechos de 2000 caracteres publicados logo antes de cada pedido; `rerank` com 50 passagens.

| Cenário | Tipo | n | sem resposta | mín (ms) | mediana (ms) | p95 (ms) | máx (ms) | fila de lotes no envio (mín–máx) |
|---|---|---:|---:|---:|---:|---:|---:|---|
| idle | embed_query | 30 | 0 | 7.4 | 8.2 | 9.7 | 9.8 | 0–0 |
| idle | rerank | 30 | 0 | 140.7 | 142.6 | 146.6 | 150.0 | 0–0 |
| behind_batches | embed_query | 30 | 0 | 8.2 | 57.1 | 98.6 | 99.2 | 8–10 |
| behind_batches | rerank | 30 | 0 | 147.0 | 187.8 | 235.1 | 240.6 | 8–10 |
