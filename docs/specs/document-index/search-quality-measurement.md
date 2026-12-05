# Qualidade da busca (SC-001, SC-002; tarefa 12.4)

Gerado por `tools/measure_index_search.py report-quality` a partir de `search-quality-measurement.raw.json`; cada número vem do bruto. A página certa de cada consulta é conhecida por construção (`tools/measure_index_corpus.py`); posição = do primeiro resultado que cobre a página certa do documento certo.

Projeto 2: 61 documentos, 722 trechos. 44 consultas (20 por paráfrase, 24 por termo exato).

## Consultas com a página certa entre os N primeiros

| Método | Grupo | top-1 | top-3 | top-5 | top-10 |
|---|---|---:|---:|---:|---:|
| híbrida com reordenação (padrão da API, limit 10) | todas | 93.2% | 97.7% | 97.7% | 97.7% |
| híbrida com reordenação (padrão da API, limit 10) | paráfrase (sentido) | 95.0% | 95.0% | 95.0% | 95.0% |
| híbrida com reordenação (padrão da API, limit 10) | termo exato | 91.7% | 100.0% | 100.0% | 100.0% |
| híbrida com reordenação (N=20, limit 50) | todas | 93.2% | 97.7% | 97.7% | 97.7% |
| híbrida com reordenação (N=20, limit 50) | paráfrase (sentido) | 95.0% | 95.0% | 95.0% | 95.0% |
| híbrida com reordenação (N=20, limit 50) | termo exato | 91.7% | 100.0% | 100.0% | 100.0% |
| híbrida sem reordenação (fusão, N=0) | todas | 88.6% | 97.7% | 97.7% | 97.7% |
| híbrida sem reordenação (fusão, N=0) | paráfrase (sentido) | 90.0% | 95.0% | 95.0% | 95.0% |
| híbrida sem reordenação (fusão, N=0) | termo exato | 87.5% | 100.0% | 100.0% | 100.0% |
| só por sentido (ranking reconstruído das pontuações) | todas | 65.9% | 70.5% | 72.7% | 72.7% |
| só por sentido (ranking reconstruído das pontuações) | paráfrase (sentido) | 90.0% | 95.0% | 95.0% | 95.0% |
| só por sentido (ranking reconstruído das pontuações) | termo exato | 45.8% | 50.0% | 54.2% | 54.2% |
| só por palavra exata (ranking reconstruído das pontuações) | todas | 50.0% | 54.5% | 54.5% | 54.5% |
| só por palavra exata (ranking reconstruído das pontuações) | paráfrase (sentido) | 0.0% | 0.0% | 0.0% | 0.0% |
| só por palavra exata (ranking reconstruído das pontuações) | termo exato | 91.7% | 100.0% | 100.0% | 100.0% |

## Veredito

- SC-001 (≥ 80% com a página certa entre os 5 primeiros): híbrida com reordenação **97.7%** — ATINGIDA.
- SC-001 (híbrida ≥ cada parte isolada, top-5): híbrida 97.7% × só sentido 72.7% × só palavra exata 54.5% — ATINGIDA.
- SC-002 (100% dos termos exatos entre os resultados devolvidos, limit 10): **24 de 24** (100.0%) — ATINGIDA.

Consultas fora do top-5 na busca padrão: q016 (paraphrase, en; padrão None; sentido 27; palavra None).

## Grade de k (fusão RRF recalculada sobre as duas partes reconstruídas, limit 50)

| k | top-1 | top-5 | top-10 |
|---:|---:|---:|---:|
| 10 | 86.4% | 97.7% | 97.7% |
| 20 | 86.4% | 97.7% | 97.7% |
| 40 | 86.4% | 97.7% | 97.7% |
| 60 | 86.4% | 97.7% | 97.7% |
| 100 | 86.4% | 97.7% | 97.7% |

Conferência da recomputação: com k = 60 (o da API) ela coincide com a posição da fusão real (N = 0) em 43 de 44 consultas (a causa de uma eventual diferença não foi investigada).

## Grade de N (reordenação dos N primeiros da fusão, limit 50)

| N | top-1 | top-5 | top-10 |
|---:|---:|---:|---:|
| 0 | 88.6% | 97.7% | 97.7% |
| 5 | 93.2% | 97.7% | 97.7% |
| 10 | 93.2% | 97.7% | 97.7% |
| 20 | 93.2% | 97.7% | 97.7% |
| 50 | 95.5% | 100.0% | 100.0% |

## Caso observacional: documento recheado de palavras-chave (tarefa 12.4.5, sem requisito de mitigação)

Documento extra com uma página que repete o termo exato de uma consulta-agulha muitas vezes; a página legítima tem o termo uma vez. Só observação (decisão do operador, dec-036/CHK018).

| Termo | Repetições na página recheada | Posição da página legítima | Posição da página recheada | 1º documento |
|---|---:|---:|---:|---|
| `MRZ-104` (acronym) | 60 | 2 | 1 | doc-recheado.pdf |
| `Marlene Brandalise` (name) | 60 | 2 | 1 | doc-recheado.pdf |

Limite da medição: acervo SINTÉTICO (páginas de enchimento sem sentido e 44 agulhas inventadas, `tools/measure_index_corpus.py`); distratores muito mais fáceis que os de um acervo real, então as taxas medem o funcionamento do fluxo e a ordem relativa dos métodos, não a qualidade sobre documentos reais do usuário.
