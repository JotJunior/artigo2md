# Medição de RAM do worker de embeddings (FR-043)

Gerado por `tools/measure_embed_worker_ram.py report` a partir da saída bruta da execução (`embed-worker-ram-measurement.raw.json`); cada número abaixo vem dessa saída, sem valor digitado à mão ou estimado. Unidades: MB = 1 MiB (1048576 bytes).

## Máquina

- Modelo (`sysctl -n hw.model`): `Mac17,14`
- Memória total (`sysctl -n hw.memsize`): 68719476736 bytes (64 GiB); `psutil.virtual_memory().total` = 65536 MB
- Sistema (`sw_vers`): ProductName:		macOS | ProductVersion:		27.2.1 | BuildVersion:		26B131
- Python 3.12.16, psutil 7.2.2, macOS-27.2.1-arm64-arm-64bit

## O que foi medido

- Comando do worker: `artigo2md embed-worker --test-scope ram080860fd --min-free-memory 0` (broker isolado em 127.0.0.1:55442; filas `artigo2md.test.<token>.*`); HF_HUB_OFFLINE=1.
- Carga: 40 lotes `index_batch` de 32 trechos de 2000 caracteres por rodada (texto sintético determinístico) e um pedido RPC a cada 1.0 s, alternando `embed_query` e `rerank` (50 passagens).
- Junto do Docling: `artigo2md convert -e docling <3 PDFs do lote>` sobre os PDFs abaixo.

| Nome | Páginas | Perfil | Bytes | SHA-256 |
|------|--------:|--------|------:|---------|
| `texto-nativo.pdf` | 12 | texto nativo | 10584 | `82d539d220ed5c855e2e48fcb7db23ec013abfdca6f4a9069b63f9c300a8f04e` |
| `escaneado.pdf` | 6 | escaneado (só imagem) | 462168 | `4a806ce9cdd0d27ec1860c05f1315a637ef6c857d32b069753d682addf14fcb7` |
| `tabelas.pdf` | 6 | com tabelas | 10725 | `e3186c164d3554a4af78982ea05cc98571350044d42a7135eedf94fb052898bb` |

PDFs sintéticos gerados por `tools/measure_worker_ram.py make-batch`; nenhum PDF de usuário.

Métrica de memória: `footprint_mb` (USS indisponível sem privilégio de administrador no macOS: `psutil` devolve `AccessDenied`; usada a pegada física do `footprint`).

## Repetições

| Repetição | PID do filho | Pronto após (s) | Ocioso: filho (MB) | Pico do filho (MB) | Pico do principal (MB) | Pico do Docling, soma (MB) | Menor `available` (MB) | Lotes ok/falha | RPC ok/sem resposta | Saída do worker |
|----|----|-------:|-------:|-------:|-------:|-------:|-------:|-----:|-----:|-----:|
| run1 | 95559 | 4.2 | 1898 | 3083 | 27 | 3925 | 27103 | 200/0 | 21/0 | 0 |
| run2 | 1465 | 4.2 | 1898 | 3078 | 27 | 3858 | 27171 | 200/0 | 21/0 | 0 |
| run3 | 3251 | 4.2 | 1898 | 3080 | 27 | 3898 | 27019 | 200/0 | 21/0 | 0 |

## Por fase (pico do filho do worker, MB)

| Repetição | startup | idle | load | with_docling | after |
|----|-------:|-------:|-------:|-------:|-------:|
| run1 | 2169 | 2011 | 3081 | 3083 | 3083 |
| run2 | 2010 | 2010 | 3076 | 3078 | 3078 |
| run3 | 2153 | 2010 | 3078 | 3080 | 3080 |

## Memória disponível junto do Docling

| Repetição | Conversão: código de saída | Duração (s) | Arquivos `.md` | Menor `available` na fase (MB) |
|----|-------:|-------:|-------:|-------:|
| run1 | 0 | 18.3 | 3 | 27103 |
| run2 | 0 | 17.8 | 3 | 27171 |
| run3 | 0 | 17.9 | 3 | 27019 |

## Tempos observados no worker (de apoio às tarefas 12.2.3 e 12.2.4)

- Segundos de inferência de um lote de 32 trechos (campo `seconds` do `batch_embedded`): n=600; mín 0.08; mediana 0.09; p95 0.10; máx 0.21.
- Pedidos RPC (`embed_query` e `rerank`) durante a carga: 63 respondidos e 0 sem resposta. O tempo de cada RPC NÃO é reportado aqui: este cliente só consulta o broker a cada 0,5 s (a mesma cadência da amostragem de memória), então o tempo visto no bruto tem granularidade de 0,5 s. A espera de uma consulta atrás de lotes é medida com sondagem apertada pela tarefa 12.2.3 (`rpc-wait-measurement.md`).

## Derivação do padrão de `--min-free-memory` do `embed-worker`

Regra (`research.md`, Decision 8; a mesma da conversão, com as constantes extraídas só dos números acima; `tools/measure_embed_worker_ram.py derive` reproduz esta seção a partir da saída bruta):

- Métrica de memória: `footprint_mb`. Pico do filho (maior valor em todas as repetições e fases, inclusive junto do Docling) = **3083 MB**; picos por repetição: 3083, 3078, 3080 MB.
- `margem` = dispersão entre repetições (maior pico ÷ menor pico = 1.002), arredondada para cima em passos de 0.05 = **1.05**.
- `min_free_memory` = ⌈3083 × 1.05⌉ = **3238 MB**.
- Contexto: memória total 65536 MB; maior consumo somado do Docling na mesma amostra = 3925 MB; menor `available` observada junto do Docling = 27019 MB.

Limites da medição (nada além disto foi medido): carga sintética (texto sem sentido, trechos de tamanho máximo), uma máquina, filho em MPS conforme o dispositivo informado pelo worker; o portão de memória só é consultado quando o filho precisa ser (re)carregado (`EmbedService._acquire_memory`), então o valor é a memória livre necessária para carregar os dois modelos de novo. `DEFAULT_WORKERS` e `DEFAULT_MIN_FREE_MEMORY_MB` do `jobqueue` não são afetados.

```json
{
  "metric": "footprint_mb",
  "runs": 3,
  "run_peaks_mb": [
    3083.3456497192383,
    3078.079978942871,
    3079.9862060546875
  ],
  "peak_mb": 3083.3456497192383,
  "lowest_peak_mb": 3078.079978942871,
  "margin": 1.05,
  "min_free_memory_mb": 3238
}
```

