"""Conferência de citações `[ref:N]` e de números feita pelo servidor (FR-005, FR-016, FR-017, FR-018).

Lógica pura (só biblioteca padrão e os modelos do store): nunca altera o texto do modelo, só devolve anotações com a
posição em code points (a mesma unidade de `artigo2md.pagemap`). O que o modelo escreve nunca é a fonte de documento,
projeto, páginas ou texto de uma citação: tudo vem do registro dos trechos recuperados da conversa.

Citações: um marcador `[ref:N]` (N em dígitos ASCII) é `verified` só se `N` é a `ref` de um trecho recuperado NA
CONVERSA; senão é `unverified`. `verified` não afirma que o trecho sustenta a frase (FR-016). Marcador malformado
(`[ref:]`, `[ref:abc]`, `[ref: 3]`, `[ref:-1]`) não vira citação. Um número acima do inteiro de 32 bits fica registrado
como 2147483647 (limite da coluna), sempre `unverified`; a posição (`start`/`end`) preserva o texto original.

Números (Princípio V; decisão dec-034, `docs/specs/chat-engine/research.md` Decision 4): número sobre o acervo só é
verificado pelo numeral ESTRUTURADO que o servidor produz (`get_collection_stats` e os contadores `coverage` de
`search_passages`). Numeral que só aparece em texto de trecho recuperado (conteúdo não confiável, FR-014) NUNCA
verifica: vira `passage_text_only`. Sem leitura em nenhuma das duas bases, vira `unverified`.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from ...store.models import CitationInput, RetrievedPassage

# Dígitos ASCII: `\d` aceitaria dígitos de outras escritas, que não são marcadores válidos.
CITATION_RE = re.compile(r"\[ref:([0-9]+)\]")
MAX_STORED_REF = 2**31 - 1

# Numeral de FR-018: dígitos com separadores `.` ou `,` e `%` opcional. `\d` (Unicode) de propósito: dígito de outra
# escrita também é número e não pode escapar da conferência.
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*%?")
YEAR_MIN, YEAR_MAX = 1000, 2999  # [PROPOSTA — a validar na implementação]; ano = 4 dígitos sem separador e sem `%`

NUMBER_STATUSES = ("unverified", "passage_text_only")


# --- Citações -------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CitationCheck:
    """Uma ocorrência de `[ref:N]`. `passage` é o registro da conversa (nunca texto do modelo) quando `verified`."""

    ref: int
    start: int
    end: int
    status: str
    passage: RetrievedPassage | None = None


@dataclass(frozen=True)
class CitationReport:
    citations: tuple[CitationCheck, ...]
    rejected_citations: int

    @property
    def citations_rejected(self) -> bool:
        """Condição do aviso `citations_rejected` (FR-016)."""
        return self.rejected_citations > 0

    def to_inputs(self) -> list[CitationInput]:
        """Citações no formato de gravação do store (`record_citations`)."""
        return [
            CitationInput(
                ref=c.ref, passage_id=None if c.passage is None else c.passage.id, status=c.status,
                span_start=c.start, span_end=c.end,
            )
            for c in self.citations
        ]


def check_citations(text: str, passages: Iterable[RetrievedPassage]) -> CitationReport:
    """Confere cada `[ref:N]` de `text` contra os trechos recuperados da conversa (`passages`)."""
    by_ref: dict[int, RetrievedPassage] = {}
    for passage in passages:
        by_ref.setdefault(passage.ref, passage)
    checks: list[CitationCheck] = []
    for match in CITATION_RE.finditer(text):
        ref = min(int(match.group(1)), MAX_STORED_REF)
        passage = by_ref.get(ref) if int(match.group(1)) <= MAX_STORED_REF else None
        checks.append(
            CitationCheck(
                ref=ref, start=match.start(), end=match.end(),
                status="verified" if passage is not None else "unverified", passage=passage,
            )
        )
    rejected = sum(1 for check in checks if check.status == "unverified")
    return CitationReport(citations=tuple(checks), rejected_citations=rejected)


# --- Números --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolResultRecord:
    """Resultado de ferramenta, com a ferramenta de ORIGEM (`name`) e o `outcome`: só `outcome = ok` entra nas bases."""

    name: str
    outcome: str
    result: Mapping[str, Any] | None


@dataclass(frozen=True)
class StructuredBase:
    """Numerais estruturados produzidos pelo servidor (a única base que verifica). Só `structured_base` o constrói
    a partir de resultados de ferramenta; `check_numbers` recusa qualquer outro tipo no seu lugar."""

    readings: frozenset[Decimal]


@dataclass(frozen=True)
class NumberFinding:
    """Numeral NÃO conferido, com a posição no texto (code points)."""

    start: int
    end: int
    text: str
    status: str  # `unverified` | `passage_text_only`


@dataclass(frozen=True)
class NumberReport:
    findings: tuple[NumberFinding, ...]

    @property
    def unverified_numbers(self) -> int:
        """As duas anotações contam (FR-018): nenhuma é número conferido."""
        return len(self.findings)

    @property
    def numbers_unverified(self) -> bool:
        """Condição do aviso `numbers_unverified`."""
        return bool(self.findings)


def _grouped_thousands(parts: Sequence[str]) -> bool:
    """`parts` são grupos de milhar válidos: primeiro de 1 a 3 dígitos sem zero à esquerda, demais com 3 dígitos."""
    first, rest = parts[0], parts[1:]
    return 1 <= len(first) <= 3 and not first.startswith("0") and all(len(part) == 3 for part in rest)


def _decimal(text: str) -> Decimal | None:
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def numeral_readings(numeral: str) -> frozenset[Decimal]:
    """Todas as leituras possíveis do numeral em `Decimal`, sem escolher por idioma (research, Decision 4, passo 3).

    `1.234` → {1234, 1.234}; `12,5` → {12.5}; `1.234,5` → {1234.5}; `40%` → {40}; `1.2.3` → {} (sem leitura válida).
    Duas leituras só quando o separador único pode ser de milhar (grupo de 3 dígitos depois de 1 a 3 dígitos sem zero
    à esquerda) ou decimal.
    """
    body = numeral[:-1] if numeral.endswith("%") else numeral
    has_dot, has_comma = "." in body, "," in body
    readings: set[Decimal] = set()
    if not has_dot and not has_comma:
        value = _decimal(body)
        return frozenset() if value is None else frozenset({value})
    if has_dot and has_comma:
        # O ÚLTIMO separador é o decimal; o outro agrupa milhares (leitura leniente: só reduz falsos positivos).
        decimal_sep = "." if body.rfind(".") > body.rfind(",") else ","
        thousands_sep = "," if decimal_sep == "." else "."
        integer, _, fraction = body.rpartition(decimal_sep)
        value = _decimal(integer.replace(thousands_sep, "") + "." + fraction)
        return frozenset() if value is None else frozenset({value})
    sep = "." if has_dot else ","
    parts = body.split(sep)
    if len(parts) == 2:
        decimal_reading = _decimal(parts[0] + "." + parts[1])
        if decimal_reading is not None:
            readings.add(decimal_reading)
    if _grouped_thousands(parts):
        thousands_reading = _decimal("".join(parts))
        if thousands_reading is not None:
            readings.add(thousands_reading)
    return frozenset(readings)


def _is_year(numeral: str) -> bool:
    return len(numeral) == 4 and numeral.isdecimal() and YEAR_MIN <= int(numeral) <= YEAR_MAX


def _citation_spans(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in CITATION_RE.finditer(text)]


def extract_numerals(text: str, *, exempt_years: bool = True) -> list[tuple[int, int, str]]:
    """Numerais do texto fora de marcadores `[ref:N]`, como `(início, fim, texto)` em code points."""
    spans = _citation_spans(text)
    found: list[tuple[int, int, str]] = []
    for match in NUMBER_RE.finditer(text):
        start, end = match.start(), match.end()
        if any(s <= start and end <= e for s, e in spans):
            continue
        numeral = match.group(0)
        if exempt_years and _is_year(numeral):
            continue
        found.append((start, end, numeral))
    return found


def _numeric_values(value: Any) -> Iterable[Decimal]:
    """Valores numéricos JSON (inteiros e decimais, nunca booleanos) de um objeto, em qualquer profundidade."""
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        converted = _decimal(str(value))
        if converted is not None:
            yield converted
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _numeric_values(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _numeric_values(item)


def structured_base(results: Iterable[ToolResultRecord | Any]) -> StructuredBase:
    """Base estruturada (Decision 4, passo 4): os valores numéricos de `get_collection_stats` (`index.counts`,
    `searchable_chunks`, `conversion`) e os contadores `indexed`/`eligible` de `coverage` em `search_passages`.
    Identificadores e posições (`ref`, `page_start`, `page_end`, `project_id`, `document_id`, `ordinal`) NÃO entram.
    Só resultados com `outcome = ok`; texto de trecho nunca entra aqui."""
    readings: set[Decimal] = set()
    for record in results:
        if record.outcome != "ok" or not isinstance(record.result, Mapping):
            continue
        if record.name == "get_collection_stats":
            for project in record.result.get("projects") or ():
                if not isinstance(project, Mapping):
                    continue
                index = project.get("index")
                conversion = project.get("conversion")
                if isinstance(index, Mapping):
                    readings.update(_numeric_values(index.get("counts")))
                    readings.update(_numeric_values(index.get("searchable_chunks")))
                readings.update(_numeric_values(conversion))
        elif record.name == "search_passages":
            for entry in record.result.get("coverage") or ():
                if isinstance(entry, Mapping):
                    readings.update(_numeric_values(entry.get("indexed")))
                    readings.update(_numeric_values(entry.get("eligible")))
    return StructuredBase(readings=frozenset(readings))


def passage_texts(results: Iterable[ToolResultRecord | Any]) -> list[str]:
    """Textos de trecho dos resultados `ok` (`passages[].text` de `search_passages`, `passage.text` de
    `get_neighbor_passage`): servem só para escolher a anotação `passage_text_only`, nunca para verificar."""
    texts: list[str] = []
    for record in results:
        if record.outcome != "ok" or not isinstance(record.result, Mapping):
            continue
        if record.name == "search_passages":
            for passage in record.result.get("passages") or ():
                if isinstance(passage, Mapping) and isinstance(passage.get("text"), str):
                    texts.append(passage["text"])
        elif record.name == "get_neighbor_passage":
            passage = record.result.get("passage")
            if isinstance(passage, Mapping) and isinstance(passage.get("text"), str):
                texts.append(passage["text"])
    return texts


def check_numbers(text: str, structured: StructuredBase, passage_text: Iterable[str]) -> NumberReport:
    """Anota cada numeral de `text` sem leitura na base ESTRUTURADA. `structured` e `passage_text` são argumentos
    distintos e de tipos distintos: texto de trecho não pode ser misturado à base que verifica por engano."""
    if not isinstance(structured, StructuredBase):
        raise TypeError("A base de verificação precisa vir de structured_base(); texto de trecho nunca verifica.")
    if isinstance(passage_text, str):
        raise TypeError("passage_text precisa ser uma coleção de textos de trecho, não um texto só.")
    in_passages: set[Decimal] = set()
    for chunk in passage_text:
        for _start, _end, numeral in extract_numerals(chunk, exempt_years=False):
            in_passages |= numeral_readings(numeral)
    findings: list[NumberFinding] = []
    for start, end, numeral in extract_numerals(text):
        readings = numeral_readings(numeral)
        if readings & structured.readings:
            continue
        status = "passage_text_only" if readings & in_passages else "unverified"
        findings.append(NumberFinding(start=start, end=end, text=numeral, status=status))
    return NumberReport(findings=tuple(findings))
