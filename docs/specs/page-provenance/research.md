# Research: page-provenance

**Feature**: `page-provenance` | **Date**: 2026-12-02 | **Spec**: [spec.md](./spec.md)

> Fontes desta pesquisa: o código instalado dos motores, nas versões travadas no `uv.lock` desta branch
> (docling 2.151.1, docling-core 2.108.0, markitdown 0.1.9, pdfminer-six 20260107, pymupdf4llm 2.1,
> pymupdf-layout 2.1, pypdfium2 5.15.2), o código do repositório e uma sonda executada nesta etapa. Os caminhos de
> pacotes abaixo são relativos ao diretório `site-packages` do ambiente virtual. Nada aqui foi tirado de memória.
>
> **Sonda (execução real, 2026-12-02)**: script descartável (fora do repositório) que gera com fpdf2 um PDF de
> teste e roda cada motor sobre ele, offline (`HF_HUB_OFFLINE=1`). O PDF tem cabeçalho repetido em todas as
> páginas, texto único nas páginas 1 a 3, página 4 só com o cabeçalho e um parágrafo longo que começa na página 5
> e transborda; o pypdfium2 contou **7 páginas** (o parágrafo ocupa as páginas 5, 6 e 7). Resultados citados como
> "sonda" abaixo.
>
> **Valores da sonda**: todo número atribuído à sonda neste documento (contagens de quebras, de `\f`, listas de
> `prov`, pedaços e tamanhos de mapa medidos na etapa de pesquisa) é um **registro histórico**, observado numa sonda
> exploratória cujo script não foi guardado e que **não é reproduzível**. Não há promessa de substituí-los: eles
> documentam o que motivou cada decisão, não são critério de aceite. Onde existe medição versionada, ela é citada
> na própria decisão: a cobertura por motor está em "Cobertura medida por motor" (`tools/measure_page_provenance.py`,
> `coverage-measurement.md`) e o pior caso do tamanho do mapa no evento está em
> `tests/test_jobqueue_schema.py::test_worst_case_page_map_fits_the_event_limit`.

## Decision 1: Docling informa a página de cada item, não de cada trecho do Markdown

**Fonte**:

- `docling_core/types/doc/common/reference.py:315-325`: `ProvenanceItem` tem `page_no`, `bbox` e `charspan`;
  cada item do documento traz uma lista `prov`.
- `docling/pipeline/base_pipeline.py:366`: `Page(page_no=i + 1)`, portanto a numeração é a partir de 1.
- `docling_core/types/doc/document.py:4148-4164`: `export_to_markdown(..., page_no=None, ...,
  page_break_placeholder=None)`.
- `docling_core/transforms/serializer/common.py:172-225`: a quebra de página é inserida só quando
  `prov[0].page_no` de um item é maior que o do item anterior; `markdown.py:1338-1342` troca a quebra pelo
  `page_break_placeholder`, que é um texto fixo, sem o número da página.
- Sonda (valores históricos da sonda exploratória; script não guardado, não reproduzível, sem promessa de
  substituição): `doc.pages` = páginas 1 a 7; o Markdown com `page_break_placeholder` tem **3** quebras (1→2, 2→3, 3→4);
  um único item (o cabeçalho da página 4 fundido com o parágrafo longo) tem `prov` com as páginas
  `[4, 5, 5, 6, 6, 7]`; nenhum item sem `prov`. Tirando as quebras (`"\n\n" + placeholder + "\n\n"` →
  `"\n\n"`), o Markdown fica **idêntico** ao `export_to_markdown()` sem quebras.

**Decision**: o adaptador do Docling passa a exportar o Markdown com um `page_break_placeholder` sentinela e
devolve, além do Markdown sem sentinelas (idêntico ao de hoje), a lista de segmentos: o texto entre duas
sentinelas e o conjunto de páginas dos itens daquele trecho (união dos `prov[].page_no`, lidos pela API pública
`iterate_items()`). A sequência das páginas iniciais de cada segmento é derivada pela mesma regra pública (maior
`prov[0].page_no` visto até ali); se o número de sentinelas não bater com o número de transições calculadas, o
sinal do motor é descartado e o documento inteiro vai para a reserva (Decision 5), com aviso.

**Sentinela**: o `page_break_placeholder` é um token aleatório gerado a cada execução (`uuid4().hex`). Antes de
usá-lo, o adaptador confirma que o token não aparece no Markdown exportado sem placeholder; só então exporta com
ele. Assim, uma cópia do token plantada no PDF não interfere na divisão dos segmentos.

**Rationale**: é a única informação de página que o Docling dá, e vem do motor (procedência `engine`). Um item que
atravessa páginas vira um segmento ligado a todas elas (cenário 4 da US1), sem escolher uma.

**Alternatives considered**:

- `export_to_markdown(page_no=N)` por página: muda a junção do texto entre páginas (FR-001 exige o texto idêntico).
- Usar o `charspan` de cada `prov` para cortar o item no ponto exato da troca de página: o `charspan` é relativo ao
  `item.text`, e o texto serializado no Markdown pode diferir dele (escape, formatação); a correspondência não foi
  verificada, então não é adotada nesta feature.
- Ler o marcador interno `#_#_DOCLING_DOC_PAGE_BREAK_{prev}_{next}_#_#` (`common.py:958`): é detalhe privado do
  serializador; não é usado.

## Decision 2: MarkItDown informa páginas só pelo caractere `\f` do pdfminer, e só no caminho de prosa

**Fonte**:

- `markitdown/converters/_pdf_converter.py:552-574`: o conversor percorre as páginas com pdfplumber; se nenhuma
  página tem conteúdo de formulário, usa `pdfminer.high_level.extract_text` no documento inteiro (linhas
  570-572); senão, junta os pedaços das páginas com `"\n\n"`, descartando as páginas vazias (linhas 558-574),
  sem nenhum separador de página.
- `pdfminer/converter.py:363`: o `TextConverter` escreve `"\f"` no fim de cada página.
- `markitdown/_markitdown.py:683-685`: o resultado passa por `rstrip()` linha a linha e pela redução de 3+
  quebras de linha a 2.
- Sonda (PDF de 7 páginas, caminho de prosa; valores históricos da sonda exploratória; script não guardado, não
  reproduzível, sem promessa de substituição): **6** caracteres `\f`, cada um precedido de `"\n"` (início de
  linha); o `\f` final some no `rstrip()`.

**Decision**: quando o número de `\f` no resultado é `N - 1` ou `N` (N = páginas do PDF contadas pelo
pypdfium2), cada `\f` é uma fronteira de página informada pelo motor e o `\f` permanece no Markdown, intacto. Em
qualquer outra contagem (caminho do pdfplumber sem `\f`, página vazia no fim engolida pelo `rstrip()`), o sinal
não é confiável e o documento vai para a reserva (Decision 5).

**Rationale**: o `\f` vem do próprio pdfminer, uma vez por página; a checagem de contagem impede que um sinal
parcial vire página errada (FR-003).

**Alternatives considered**: chamar o pdfminer por página (`page_numbers`) em vez do MarkItDown: mudaria o
Markdown produzido hoje (FR-001, FR-007).

## Decision 3: pymupdf4llm informa a página de forma exata com `page_chunks=True`

**Fonte**:

- `pymupdf4llm/helpers/document_layout.py:1003-1107`: com `page_chunks=False` o Markdown é a concatenação do
  `md_string` de cada página (linha 1104); com `page_chunks=True` cada página vira um item com o mesmo
  `md_string` (linhas 1105-1107) e `metadata.page_number` (linhas 148-153), que é `page.number + 1` (linha 1585).
- `pymupdf4llm/__init__.py:27` (`_use_layout`) e `:204-237`: com `pymupdf_layout` instalado (é o caso: pacote
  `pymupdf_layout-2.1` no venv) o caminho usado é o de `document_layout.py`.
- Sonda (valores históricos da sonda exploratória; script não guardado, não reproduzível, sem promessa de
  substituição): 7 pedaços,
  `page_number` 1 a 7, e `"".join(chunk["text"])` **igual** ao `to_markdown()` de hoje; cada
  pedaço termina em `"\n\n"`.

**Decision**: o adaptador passa a chamar `to_markdown(path, page_chunks=True)` e monta o Markdown juntando os
pedaços; as fronteiras e as páginas vêm do motor (procedência `engine`).

**Rationale**: sinal exato do motor, sem custo extra (uma chamada só) e com o Markdown idêntico.

**Não verificado**: o caminho antigo `pymupdf4llm/helpers/pymupdf_rag.py:359`, usado só sem `pymupdf_layout`. Um
teste do adaptador confere a igualdade `join == to_markdown()` no ambiente instalado; se ela falhar, o
adaptador volta à chamada de hoje e o documento vai para a reserva.

**Versão do pymupdf4llm (verificado, tarefa 1.4, onda-007)**: esta decisão vale para o pymupdf4llm 2.1, que o
`uv.lock` resolve para Python >= 3.11. Em Python 3.10 (o projeto aceita `>=3.10`, `pyproject.toml:7`) o `uv.lock`
resolve o pymupdf4llm 2.0 (`uv.lock:3782-3790`, marcador `python_full_version < '3.11'`). Verificação: o wheel
`pymupdf4llm-2.0-py3-none-any.whl` (sha256 `43d4b4a2...e392dd`, igual ao do `uv.lock:3789`) foi baixado e aberto (sem
executar): contém só `pymupdf4llm-2.0.dist-info/` (RECORD, WHEEL, METADATA), **nenhum módulo Python**, e a descrição
diz: "This is an empty package that is required by pymupdf-2.x [...] The pymupdf-2.x package now contains the 4llm
code that used to be in pymupdf4llm-1.x". O `pymupdf` 2.1 do lock só tem wheels `cp311-abi3` (`uv.lock:3763`). Logo,
em Python 3.10 a extra `pymupdf` não instala código do pymupdf4llm: `import pymupdf4llm` falha e `_installed()`
(`src/artigo2md/engines.py:259`) reporta o motor como não instalado, o adaptador nunca roda e **não há sinal de
página a tratar** nesse ambiente. Não foi sondado `page_chunks` na 2.0 porque ela não tem código. O teste de reserva
(2.3) continua cobrindo qualquer conversão em que o motor não informe páginas.

## Decision 4: MinerU — comportamento de página não verificado

**Fonte**: `which mineru` não encontra o comando neste ambiente, e `engines.mineru_status()` responde
"não instalado" sem ele (`src/artigo2md/engines.py:273-290`). O adaptador atual lê só o maior `*.md` gerado pelo
processo externo (`src/artigo2md/engines.py:312-333`).

**Decision**: nesta feature o MinerU é tratado como motor que **não informa** página: o Markdown dele passa pela
reserva (Decision 5). Nenhum arquivo auxiliar do MinerU é lido, porque o formato desses arquivos não foi
verificado em fonte nem em execução. Usar informação de página do MinerU fica para uma feature futura, depois de
verificada com o MinerU 3.x instalado.

**Rationale**: Princípio V: nada sobre o MinerU é suposto. A reserva garante marcadores e mapa (FR-004), com
procedência `fallback` ou `unknown`.

## Decision 5: recurso de reserva por evidência de texto, com pypdfium2

**Fonte**: pypdfium2 já é dependência obrigatória (`pyproject.toml:10`, `pypdfium2>=4.30`) e já lê o PDF na
inspeção (`src/artigo2md/pdfscan.py`). Sonda: `PdfDocument(...)[i].get_textpage().get_text_range()` devolve o
texto de cada página (página 4: só o cabeçalho, 28 caracteres).

**Decision**: a reserva divide o Markdown em blocos (separados por linha em branco), normaliza o texto do bloco e
o de cada página (NFKC, minúsculas, sem sintaxe de Markdown, só letras e dígitos, espaços colapsados) e procura
sequências de palavras do bloco (n-gramas) no texto das páginas. Um bloco recebe página somente quando a maioria
das suas sequências aparece numa única página, ou em páginas consecutivas (bloco que atravessa a quebra). Bloco
curto demais, sem correspondência ou com correspondência em páginas não consecutivas (cabeçalho repetido,
legenda igual) fica `unknown`. Tamanho do n-grama, mínimo de palavras e fração mínima são valores de projeto
**[PROPOSTA]**, sem valor externo a citar; ver "Regra de evidência" abaixo para os valores, a medição e o seu limite.

**Regra de evidência (tarefa 9.3.1) — `NGRAM_WORDS` = 5, `MIN_EVIDENCE_FRACTION` = 0,5 [PROPOSTA]**: um bloco só recebe
página quando pelo menos metade (0,5) das suas sequências de 5 palavras aparece numa única página, e as páginas
votadas são consecutivas (`src/artigo2md/pagemap.py`, `_PageTexts.locate`). Blocos com menos de 5 palavras não geram
sequência e ficam `unknown`. Os dois valores são decisão de projeto, não vêm de fonte externa e **aguardam
ratificação do dono do produto**; o código e este documento mantêm a marca `[PROPOSTA]` até lá.
Justificativa do desenho: 5 palavras reduzem coincidências (cabeçalho, legenda repetida: sequência que aparece em mais
de uma página não vota) sem exigir bloco longo; exigir mais da metade deixaria blocos que atravessam a quebra de
página sem página, e menos da metade aceitaria blocos com maioria de sequências sem evidência.
Evidência medida (`coverage-measurement.md`, `tools/measure_page_provenance.py`, 2026-12-02): no único caso em que a
reserva atuou (markitdown em `tables.pdf`, sem sinal de página do motor), 15 de 15 trechos receberam página exata, com
0 errados. Limite dessa medição: PDFs sintéticos gerados com tokens únicos por página, que não exercitam a fronteira
de 0,5; nenhum valor próximo de 0,5 foi comparado, e não há medição em documentos reais. O valor não está calibrado:
trocar 5 ou 0,5 exige repetir a medição com PDFs reais antes de ratificar.

**Rationale**: local (Princípio I), sem dependência nova (Princípio II), e só atribui página com evidência
(FR-005, FR-003). PDF escaneado sem camada de texto não dá evidência: os blocos ficam `unknown` (US3, cenário 5).

**Alternatives considered**: interpolar a página pelos blocos vizinhos (proibido por FR-003); usar o pdfminer
(dependência transitiva do MarkItDown, mas mais lento e redundante com o pypdfium2 já usado).

**Orçamento de trabalho de `annotate` (tarefa 1.3, onda-007)**: medido com script temporário (fpdf2 gera PDFs de
10/100/500 páginas com ~835 palavras por página; pypdfium2 5.15.2 extrai o texto por página; índice por hash de
sequências de 5 palavras): 10 páginas = 0,060 s (8361 sequências), 100 = 0,098 s (83601), 500 = 0,560 s (418001),
das quais extração 0,325 s e índice 0,235 s. Escala aproximadamente linear. Orçamento fixado: 3000000 sequências
indexadas e 30 s de tempo de parede por conversão (teto de 3000 páginas ≈ 2,5 milhões de sequências ≈ 3,4 s
extrapolados). Medida em máquina de desenvolvimento, uma execução por tamanho: serve de âncora de ordem de grandeza,
não de garantia; `tools/measure_page_provenance.py` mede a cobertura por motor, não este orçamento de tempo: estes números
são históricos, sem medição versionada correspondente nem promessa de substituição.

## Decision 6: marcador de página como comentário HTML numa linha própria

**Fonte**: o app desktop renderiza com markdown-it e `html: false` (`desktop/src/lib/markdown.ts:37-38`,
"FR-017: HTML bruto é exibido como texto"); a interface web legada mostra o Markdown cru num `<pre>`
(`src/artigo2md/static/index.html:202`).

**Decision**: marcadores `<!-- artigo2md:page=N -->`, `<!-- artigo2md:pages=A-B -->` e
`<!-- artigo2md:page=unknown -->`, sempre inseridos no início de uma linha e seguidos de `"\n"`; a remoção
exata deles devolve o Markdown original (contrato em [contracts/page-markers.md](./contracts/page-markers.md)).
O app desktop remove os marcadores antes de renderizar, mantendo `html: false`.

**Rationale**: comentário HTML não aparece nos renderizadores que aceitam HTML; no app, a remoção explícita
mantém a proteção atual. A inserção só em início de linha garante a inversão exata (FR-001). As fronteiras dos
três motores verificados já caem em início de linha (Decisions 1 a 3, sonda).

**Alternatives considered**: definição de referência de link (`[x]: #`) — não pode interromper parágrafo, exigiria
inserir linhas em branco e mudaria o texto; ligar `html: true` no app — enfraquece a proteção do desktop.

## Decision 7: conflito entre "um marcador por página" e "nunca inventar"

FR-001/SC-002 pedem um marcador por página; FR-003 (Princípio V, inegociável) proíbe atribuir página sem
evidência. Quando uma página não tem posição conhecida no Markdown (a reserva não localizou nenhum bloco dela e o
motor não informou), não há onde pôr o marcador sem inventar a posição.

**Decision**: o Princípio V prevalece. A página entra no mapa em `unlocated_pages` e não recebe marcador; os
números dos marcadores são não decrescentes (data-model.md, invariante 3). Para o pymupdf4llm e o MarkItDown no
caminho de prosa, cujo sinal cobre todas as páginas, o teste exige um marcador `page=N` por página (SC-002). Para o
Docling, o teste exige que toda página esteja num marcador de uma página, num marcador de intervalo `pages=A-B`
(segmento de várias páginas, Decision 1) ou em `unlocated_pages`.

## Decision 8: o mapa viaja como campo opcional do evento `result`, com limite de evento próprio

**Fonte**:

- `docs/specs/conversion-queue/contracts/queue-messages.md:152-163`: acrescentar campo opcional a um evento é
  mudança compatível, sem nova `schema_version`.
- `src/artigo2md/api/consumer.py:161-163`: a API descarta evento com corpo acima de `schema.MAX_BODY_BYTES`
  (16384, `src/artigo2md/jobqueue/schema.py:27`), limite escrito para o **job**
  (`queue-messages.md:34-43`, política [PROPOSTA]).
- Medição desta etapa (JSON compacto do formato de [data-model.md](./data-model.md), offsets de 7 dígitos;
  valores históricos da sonda exploratória, não reproduzíveis e sem promessa de substituição; o pior caso
  dentro dos limites do data-model tem medição versionada em
  `tests/test_jobqueue_schema.py::test_worst_case_page_map_fits_the_event_limit`):
  10 páginas ≈ 0,6 KB; 100 ≈ 6,1 KB; 500 ≈ 31 KB; 1000 ≈ 63 KB; 2000 ≈ 128 KB; pior caso com 3 segmentos por
  página: 2000 páginas ≈ 385 KB.

**Decision**: o evento `result` ganha o campo opcional `page_map` (`schema_version` continua 1). O limite de 16 KiB
continua valendo para o job; os eventos passam a ter limite próprio, `MAX_EVENT_BYTES` = 1 MiB
(2,7 vezes o pior caso medido de 2000 páginas; limite de política do projeto, verificado contra o broker abaixo). Se o evento com mapa passar do limite, o worker publica o resultado
sem o mapa e com `page_map.status = "unavailable"` e aviso (FR-013).

**Verificado (tarefa 1.1, onda-007)**: o tamanho máximo de mensagem do RabbitMQ da stack
(`rabbitmq:4.4-management`, `stack/compose.yaml:30`) é o padrão do broker, 16777216 bytes (16 MiB); a `compose.yaml`
não define `max_message_size`. Fonte: observação direta numa instância efêmera da mesma imagem (RabbitMQ 4.4.1 — versão observada da tag flutuante
`rabbitmq:4.4-management` na data da verificação, 2026-12-02; a tag pode passar a apontar para outra 4.4.x), só em
`127.0.0.1`, removida ao fim: `rabbitmqctl eval 'application:get_env(rabbit, max_message_size).'` devolveu
`{ok,16777216}`; uma mensagem persistente de 1048576 bytes foi publicada e entregue íntegra (`basic_get` devolveu
1048576 bytes); uma de 16777217 bytes foi recusada com `406 PRECONDITION_FAILED - message size 16777217 is larger than
configured max size 16777216`. Conclusão: 1 MiB cabe com folga (16x); `MAX_EVENT_BYTES` = 1048576 permanece, abaixo do
limite do broker. Ressalva: o limite do broker é padrão da imagem; se a `compose.yaml` passar a configurá-lo, o valor
tem de ser revisto.

**Alternatives considered**: o worker gravar o mapa num arquivo ao lado do Markdown e o evento levar só o caminho —
contraria FR-008 ("publicá-lo no evento de resultado") e a US4, cenário 1.

## Decision 9: persistência em tabela própria, com o estado do mapa no resultado

**Fonte**: `job_results` (`src/artigo2md/store/migrations/0001_initial.sql:153-173`) guarda um resultado por job;
`Repository.complete_job` grava estado final, resultado e evento numa transação
(`src/artigo2md/store/repository.py:635-654`); o consumidor descarta evento de job em estado final
(`src/artigo2md/api/consumer.py:186-200`).

**Decision**: migração `0003_page_maps.sql` acrescenta a `job_results` as colunas `page_map_status`
(`NULL` = resultado anterior à feature, "sem mapa de páginas") e `page_map_warnings`, e cria a tabela
`job_page_maps` (um mapa por resultado, `jsonb`, chave `job_id`). `complete_job` passa a receber o mapa e grava
tudo na mesma transação (FR-009). A reentrega não duplica: o job já está final e o evento é descartado antes de
qualquer gravação, e a chave primária impede um segundo mapa.

**Rationale**: o mapa grande fica fora das leituras de lista de resultados; `jsonb` preserva a ordem dos arrays
(FR-012). Persistência principal (Postgres) não muda; nenhum eixo estrutural é decidido aqui.

## Decision 10: exposição na consulta de resultado existente

**Fonte**: `src/artigo2md/api/routes/results.py:49-58` (`result_to_json`), rotas `GET /v1/documents/{id}/result`
e `GET /v1/jobs/{id}/result` (`results.py:81-97`, `docs/specs/project-api/contracts/http-api.md:139,153`); o
núcleo Rust do desktop aceita campos desconhecidos (`desktop/src-tauri/src/api_types.rs:3`).

**Decision**: o objeto `Result` ganha `page_map` com `status` (`present`, `unavailable`, `none`), `warnings` e
`map` (o mapa, ou `null`). `ResultSummary` (listas) não muda. Contrato em
[contracts/http-result.md](./contracts/http-result.md).

## Cobertura medida por motor (SC-007)

Medição final com script versionado (`tools/measure_page_provenance.py`; relatório em
[coverage-measurement.md](./coverage-measurement.md), saída bruta em
[coverage-measurement.raw.json](./coverage-measurement.raw.json), reproduzível com `make-batch`, `run` e `report`).
Três PDFs sintéticos de verdade conhecida por construção (prosa de 8 páginas, tabelas de 5, uma com página em branco
de 6), 54 trechos medidos por motor. Esta tabela **substitui** os números da sonda preliminar (descartável, script
não guardado). Os valores abaixo vêm do relatório; a medição é de um corpus pequeno e sintético, não de PDFs reais.

| Motor | Trechos | Exato | Intervalo (`pages=A-B` com a correta) | Errado | Desconhecido | Observação |
|-------|---------|-------|---------------------------------------|--------|--------------|------------|
| Docling 2.151.1 | 54 | 39 | 15 | 0 | 0 | sinal `docling-prov`; no PDF de tabelas os 15 trechos saíram ligados a intervalos (nenhum a página única) e o mapa registrou o aviso de trecho localizado em página anterior à de um trecho já localizado (`WARN_NON_MONOTONIC`, ver o raw); a causa não foi investigada nesta medição |
| MarkItDown 0.1.9 | 54 | 54 | 0 | 0 | 0 | sinal `pdfminer-formfeed` em prosa e em página em branco; no PDF de tabelas o motor não informou páginas e a reserva por texto (pypdfium2) reconstruiu as 15 |
| pymupdf4llm 2.1 | 54 | 54 | 0 | 0 | 0 | sinal `pymupdf-chunks` em todos os PDFs |
| MinerU | não medido | — | — | — | — | executável `mineru` 3.x não instalado no ambiente (dec-025); o script mede quando ele existir |

Nenhuma página errada (inventada) nos 162 trechos medidos dos três motores; SC-001 vale para este corpus.

## Memória e latência com mapas de pior caso (tarefa 7.3, medido em 2026-12-02)

Mapa no teto dos limites do data-model (9000 entradas, 2999 páginas não localizadas, 20 avisos de 2000 caracteres;
`page_count` 3000). Medido por `tests/test_api_results.py` (seção "page-provenance 7.3", `pytest -s`), neste ambiente
(macOS arm64, Python 3.12), com a camada de resultado sobre o **repositório falso** (`tests/fake_store.py`):

| Medida | Valor observado |
|--------|-----------------|
| JSON da resposta de `GET /v1/jobs/{id}/result` com o mapa de pior caso, reserializado pelo teste com `json.dumps` e separadores padrão (o corpo HTTP real, compacto, é um pouco menor) | 940228 bytes |
| Latência da rota (TestClient, sem rede) | 47 ms |
| Pico de memória da consulta (tracemalloc) | 3,5 MiB |
| 16 chamadas de `consumer._page_map_record` sobre o mesmo mapa de pior caso já decodificado (`prefetch_count` 16); o pico exclui os 16 corpos brutos e o `json.loads` de cada evento | 1705 ms; pico 24,9 MiB |

Os números só saem da execução do teste com `-s` (não há registro além deste texto). Os testes afirmam orçamentos folgados (corpo < 2 MiB, rota < 5 s e < 256 MiB, 16 eventos < 30 s e < 512 MiB), bem
acima do observado; nenhum limite da tarefa 1.2 precisou ser reduzido (7.3.4 sem ação). **Limite desta medição**: o
caminho de gravação e leitura SQL (jsonb em Postgres) não foi exercitado, só o repositório falso; isso segue como
pendência real junto de dec-030 (`tests/test_store_page_map_integration.py` com `ARTIGO2MD_DB_TESTS=1`).
