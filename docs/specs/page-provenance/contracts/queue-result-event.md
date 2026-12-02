# Contrato: campo `page_map` no evento `result` da fila

Delta sobre `docs/specs/conversion-queue/contracts/queue-messages.md`. Campos existentes do evento `result`
(fonte: `src/artigo2md/jobqueue/schema.py`, `result_event` e `validate_event`): `schema_version`, `type`, `job_id`, `attempt`,
`emitted_at`, `markdown_path`, `engine`, `report`. Esta feature **acrescenta** um campo; nada existente muda.

## Campo novo

| Campo | Tipo | Obrigatório | Regra |
|-------|------|-------------|-------|
| `page_map` | objeto `PageMap` ([data-model.md](../data-model.md)) | não | produzido pelo worker para o resultado mantido pelo roteador (FR-004, FR-008) |

- **Compatibilidade**: campo opcional em evento é mudança compatível; `schema_version` continua `1`
  (`queue-messages.md`, §Evolução). Worker antigo não manda o campo; a API grava o resultado com
  `page_map_status = NULL` ("sem mapa de páginas", FR-010).
- **`report` não muda**: o mapa não entra no `report` (`ConversionResult.report()` continua sem ele), para não
  alterar o contrato do `report` nem a avaliação de qualidade (FR-007).
- **Profundidade JSON**: evento (1) → `page_map` (2) → `entries` (3) → entrada (4) → `pages` (5), dentro de
  `MAX_JSON_DEPTH = 8` (`schema.py`).

## Limite de tamanho

| Mensagem | Limite hoje | Limite com esta feature |
|----------|-------------|-------------------------|
| job | 16384 bytes (`schema.MAX_BODY_BYTES`) | sem mudança |
| eventos (`progress`, `result`, `error`) | 16384 bytes (a API aplica o mesmo limite, `src/artigo2md/api/consumer.py`, ramo `corpo-grande`) | `MAX_EVENT_BYTES` = 1048576 bytes, ver research, Decision 8 |

O limite de mensagem do RabbitMQ da stack foi verificado (16777216 bytes, padrão do broker; mensagem de 1 MiB
entregue — research, Decision 8), logo `MAX_EVENT_BYTES` = 1048576 está abaixo do limite do broker. Se o evento com mapa passar de `MAX_EVENT_BYTES`, o worker publica o evento com
`page_map = {"format_version": 1, "status": "unavailable", "page_count": N, "entries": [], "unlocated_pages": [],
"warnings": ["O mapa de páginas ficou grande demais para a mensagem da fila e não foi gravado."]}`.

## Limites numéricos do mapa

`page_count` <= 3000, `entries` <= 9000, `unlocated_pages` <= 3000, `warnings` <= 20 (cada aviso <= 2000
caracteres), evento <= `MAX_EVENT_BYTES`. Valores e justificativa em [data-model.md](../data-model.md), "Limites
numéricos do mapa". Excedido qualquer um: `status = "unavailable"` com o aviso fixo "O mapa de páginas excedeu os
limites de tamanho e não foi gravado."

## Exemplo — valores ilustrativos de um PDF de 3 páginas

```json
{"schema_version": 1, "type": "result", "job_id": "42", "attempt": 1,
 "emitted_at": "2026-12-02T12:00:00Z", "markdown_path": "/caminho/do/resultado.md", "engine": "pymupdf",
 "report": {"...": "inalterado"},
 "page_map": {"format_version": 1, "status": "present", "page_count": 3,
   "entries": [
     {"start": 26, "end": 121, "pages": [1], "kind": "content", "source": "engine"},
     {"start": 147, "end": 147, "pages": [2], "kind": "empty_page", "source": "engine"},
     {"start": 173, "end": 263, "pages": [3], "kind": "content", "source": "engine"}],
   "unlocated_pages": [], "warnings": []}}
```

Offsets coerentes com os invariantes 1 e 2 de [data-model.md](../data-model.md): cada linha de marcador
`<!-- artigo2md:page=N -->` seguida de `"\n"` tem 26 code points (N de um dígito). Markdown gravado: marcador da
página 1 em 0–26; conteúdo da página 1 em 26–121 (95 code points ilustrativos); marcador da página 2 em 121–147;
página 2 vazia em 147; marcador da página 3 em 147–173; conteúdo da página 3 em 173–263 (90 code points
ilustrativos, até o fim do texto).

## Ordem de implantação

A API (imagem da `stack/`) é atualizada **antes** do worker: uma API anterior descarta qualquer evento acima de
16384 bytes (`schema.MAX_BODY_BYTES`, `src/artigo2md/api/consumer.py`, ramo `corpo-grande`). Alternativa: o worker publica o mapa
como `unavailable` quando o evento passar de 16384 bytes.

**Verificado (tarefa 5.4.2, reexecutado na convergência — tarefa 9.4.2)**: o validador de `main`
(`src/artigo2md/jobqueue/schema.py` na revisão `4fa127c`, anterior a esta feature), carregado isoladamente, aceita
um evento `result` pequeno com o campo `page_map` desconhecido (`validate_event` ignora campos extras em eventos).
O número "474 bytes" registrado antes não tinha comando que o reproduzisse e foi removido. Comando reproduzível
(sem a stack; escreve só num diretório temporário) e a saída observada em 2026-12-02 (480 bytes, com o relatório
mínimo abaixo; o tamanho muda com o conteúdo do evento):

```sh
TMP=$(mktemp -d)
git show 4fa127c:src/artigo2md/jobqueue/schema.py > "$TMP/schema_main.py"
uv run python - "$TMP/schema_main.py" <<'PY'
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("schema_main", sys.argv[1])
schema = importlib.util.module_from_spec(spec); sys.modules["schema_main"] = schema; spec.loader.exec_module(schema)
report = {"source": "a.pdf", "engine": "pymupdf", "attempts": [], "analysis": {
    "pages": 3, "text_pages": 3, "scanned_pages": 0, "total_chars": 10, "table_hints": 0,
    "formula_score": 0, "article_score": 0, "fully_scanned": False}}
event = schema.build_result("job-1", 1, "/data/a.md", "pymupdf", report)
event["page_map"] = {"format_version": 1, "status": "present", "page_count": 3, "entries": [],
                     "unlocated_pages": [1, 2, 3], "warnings": []}
body = schema.encode(event)
print(len(body), "bytes;", schema.validate_event(json.loads(body))["type"])
PY
# saída observada: 480 bytes; result
```

O risco da API anterior é só o tamanho: corpo acima de 16384 bytes é descartado (`corpo-grande`). Registrado também
em `stack/up.sh` (comentário de cabeçalho) e em [quickstart.md](../quickstart.md), cenário 10. Worker antigo + API
nova é válido (campo opcional).

## Validação na API (FR-014)

Antes de gravar, a API confere: tipos e enums; `format_version = 1`; `page_count = report.analysis.pages`; cada
página em `1..page_count`; entradas em ordem, sem sobreposição, `start <= end`; `source = unknown` ⇔ `pages = []`;
`unlocated_pages` crescente e dentro do intervalo. Mapa reprovado não é gravado: o resultado é gravado com
`page_map_status = 'unavailable'` e o aviso "Mapa de páginas recebido do worker é inválido e foi descartado:
<motivo>." O job continua concluído (FR-013).

## Validação

Validado em 2026-12-02 pelo agente de execução (feature-00c, `page-provenance`, onda-009), conferindo cada afirmação do contrato contra o código e os testes reais:

- Campo opcional `page_map` no evento `result`, `report` sem o mapa e `schema_version` 1: `schema.result_event`, `contract.py` (o `report()` exclui `markdown` e `page_map`); `tests/test_jobqueue_schema.py`, `tests/test_jobqueue_contract.py`.
- Limites numéricos, `MAX_EVENT_BYTES = 1048576` e os avisos fixos (`WARN_EVENT_TOO_BIG`, `WARN_LIMITS`): `schema.py` e o rebaixamento a `unavailable` em `result_event`; `tests/test_jobqueue_slot.py` (limite reduzido por `monkeypatch`).
- Validação na API (FR-014): `schema.check_page_map`/`fit_page_map` usados pelo `consumer._page_map_record`; mapa reprovado grava `unavailable` com `WARN_PAGE_MAP_INVALID`; `tests/test_api_consumer.py`.
- Evento entre 16384 bytes e `MAX_EVENT_BYTES` é aceito pela API nova (`tests/test_api_consumer.py`, ramo `corpo-grande` só acima de `MAX_EVENT_BYTES`); API anterior descarta acima de 16384 bytes (risco documentado e testado na tarefa 5.4).
- Offsets do exemplo: o marcador `<!-- artigo2md:page=N -->` com `\n` tem 26 code points para N de um dígito (25 caracteres + `\n`), como no exemplo.
- Pendência real, não validada aqui: a migração `0003_page_maps.sql` e as consultas do store não foram executadas contra um Postgres real (dec-030); a validação de contrato acima cobre fila e API com o repositório falso.
