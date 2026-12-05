"""Fusão dos rankings da busca híbrida e montagem do resultado final (FR-011, FR-012, FR-014; research.md Decision 8).

Lógica pura, só biblioteca padrão. Trabalha só com IDENTIFICADORES e pontuações: o texto do trecho (conteúdo não
confiável do documento) nunca passa por aqui; quem chama junta o trecho ao identificador depois da montagem. Nada
do que vem do documento é interpretado ou executado.

Valores numéricos que os artefatos não fixam (todos configuráveis; a calibração é a tarefa 12.x, sobre a amostra):

- `RRF_K = 60` — [PROPOSTA] research.md Decision 8 ("Reciprocal Rank Fusion com k = 60"; k a calibrar na amostra);
- `CANDIDATES_PER_PART = 50` — [PROPOSTA] Decision 8 (candidatos por parte);
- `DEFAULT_RERANK_TOP_N = 20`, `MAX_RERANK_TOP_N = 50` — [PROPOSTA] Decision 8 / contracts/http-index.md;
- `DEFAULT_LIMIT = 10`, `MAX_LIMIT = 50` — [PROPOSTA] Decision 8 / contracts/http-index.md.

Decisões desta implementação (os artefatos não as fixam; [PROPOSTA], operacionais):

- a pontuação de cada parte é PRESERVADA como recebida (o módulo não a interpreta nem a converte: distância ou
  similaridade é escolha de quem monta o ranking de entrada); a posição na lista é o que alimenta o RRF;
- desempate da fusão: maior pontuação fundida, depois a melhor posição em qualquer das listas, depois a ordem de
  primeira aparição (sentido antes de palavra exata); identificador repetido numa lista vale só na primeira vez;
- reordenação: os `N` primeiros da lista fundida são reordenados por pontuação decrescente (empate mantém a ordem
  fundida) e vêm ANTES dos demais, que seguem na ordem fundida com `reranked = false`.
"""
from __future__ import annotations

import math
from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass

RRF_K = 60
CANDIDATES_PER_PART = 50
DEFAULT_RERANK_TOP_N = 20
MAX_RERANK_TOP_N = 50
DEFAULT_LIMIT = 10
MAX_LIMIT = 50

MATCH_SEMANTIC = "semantic"
MATCH_KEYWORD = "keyword"
MATCH_BOTH = "both"

RERANK_OK = "ok"
RERANK_UNAVAILABLE = "unavailable"
RERANK_NOT_REQUESTED = "not_requested"


class FusionError(ValueError):
    """Entrada inconsistente (pontuação não finita, parâmetro fora do domínio, reordenação que não confere)."""


@dataclass(frozen=True)
class Ranked:
    """Item de uma lista já ordenada (o primeiro é o melhor). `score` é guardado como veio; `None` = sem pontuação."""

    id: Hashable
    score: float | None = None


@dataclass(frozen=True)
class FusedItem:
    id: Hashable
    match: str  # "semantic" | "keyword" | "both"
    semantic_score: float | None
    keyword_score: float | None
    fused_score: float
    semantic_rank: int | None  # posição 1-based na lista de origem
    keyword_rank: int | None


@dataclass(frozen=True)
class ResultItem:
    id: Hashable
    match: str
    semantic_score: float | None
    keyword_score: float | None
    fused_score: float
    rerank_score: float | None
    reranked: bool


@dataclass(frozen=True)
class Assembled:
    items: tuple[ResultItem, ...]
    rerank: str  # "ok" | "unavailable" | "not_requested"


def _finite(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise FusionError(f"A pontuação {label} precisa ser um número finito.")
    return float(value)


def _as_ranked(items: Iterable[Ranked | tuple], label: str) -> list[Ranked]:
    out: list[Ranked] = []
    seen: set[Hashable] = set()
    for item in items:
        if isinstance(item, tuple):
            item = Ranked(*item)
        if not isinstance(item, Ranked):
            raise FusionError(f"A lista {label} só aceita itens Ranked ou pares (id, pontuação).")
        if item.score is not None:
            _finite(item.score, label)
        if item.id in seen:
            continue  # repetido: vale a primeira posição
        seen.add(item.id)
        out.append(item)
    return out


def reciprocal_rank_fusion(
    semantic: Iterable[Ranked | tuple],
    keyword: Iterable[Ranked | tuple],
    *,
    k: float = RRF_K,
) -> list[FusedItem]:
    """Reciprocal Rank Fusion: `fundida(d) = Σ 1 / (k + posição_na_lista)` sobre as listas onde `d` aparece.

    As duas listas já vêm ordenadas do melhor ao pior. Cada item guarda as pontuações de origem e de onde veio o
    acerto (`semantic`, `keyword` ou `both`). Lista vazia = só a outra parte (degradação da busca, FR-017).
    """
    k = _finite(k, "k")
    if k < 0:
        raise FusionError("O parâmetro k da fusão não pode ser negativo.")
    sem = _as_ranked(semantic, "semântica")
    kw = _as_ranked(keyword, "de palavra exata")
    sem_pos = {item.id: (i, item) for i, item in enumerate(sem, start=1)}
    kw_pos = {item.id: (i, item) for i, item in enumerate(kw, start=1)}
    order: list[Hashable] = [item.id for item in sem] + [item.id for item in kw if item.id not in sem_pos]
    fused: list[FusedItem] = []
    for identifier in order:
        s = sem_pos.get(identifier)
        w = kw_pos.get(identifier)
        score = (1.0 / (k + s[0]) if s else 0.0) + (1.0 / (k + w[0]) if w else 0.0)
        fused.append(
            FusedItem(
                id=identifier,
                match=MATCH_BOTH if s and w else (MATCH_SEMANTIC if s else MATCH_KEYWORD),
                semantic_score=s[1].score if s else None,
                keyword_score=w[1].score if w else None,
                fused_score=score,
                semantic_rank=s[0] if s else None,
                keyword_rank=w[0] if w else None,
            )
        )
    best = {f.id: min(r for r in (f.semantic_rank, f.keyword_rank) if r is not None) for f in fused}
    position = {f.id: i for i, f in enumerate(fused)}
    fused.sort(key=lambda f: (-f.fused_score, best[f.id], position[f.id]))
    return fused


def _limit(value: object, label: str, *, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise FusionError(f"O parâmetro {label} precisa ser um inteiro de {minimum} a {maximum}.")
    return value


def assemble_results(
    fused: Sequence[FusedItem],
    rerank_scores: Mapping[Hashable, float] | None = None,
    *,
    rerank_top_n: int = DEFAULT_RERANK_TOP_N,
    limit: int = DEFAULT_LIMIT,
) -> Assembled:
    """Resultado final: reordenação só nos `N` primeiros da lista fundida, `reranked` por item e corte em `limit`.

    - `rerank_top_n = 0`: reordenação não pedida (`rerank = "not_requested"`); a ordem é a fundida.
    - `rerank_scores = None` com `rerank_top_n > 0`: reordenador indisponível (`"unavailable"`); a ordem é a
      fundida e `reranked = False` em todos (FR-012: nunca fingir que reordenou).
    - `rerank_scores` presente: precisa trazer EXATAMENTE os identificadores dos `N` primeiros (`N` = menor entre
      `rerank_top_n` e o tamanho da lista), todos finitos; senão `FusionError` (quem chama trata como indisponível).
    - Pontuação ausente é `None`, nunca zero inventado.
    """
    top_n = _limit(rerank_top_n, "rerank_top_n", minimum=0, maximum=MAX_RERANK_TOP_N)
    limit = _limit(limit, "limit", minimum=1, maximum=MAX_LIMIT)
    ordered = list(fused)
    n = min(top_n, len(ordered))
    if top_n == 0:
        status = RERANK_NOT_REQUESTED
    elif rerank_scores is None:
        status = RERANK_UNAVAILABLE
    else:
        status = RERANK_OK
    head: list[ResultItem] = []
    tail_start = 0
    if status == RERANK_OK:
        assert rerank_scores is not None
        wanted = [f.id for f in ordered[:n]]
        if set(rerank_scores) != set(wanted):
            raise FusionError("As pontuações da reordenação não cobrem exatamente os itens enviados.")
        scores = {i: _finite(rerank_scores[i], "da reordenação") for i in wanted}
        reordered = sorted(range(n), key=lambda i: (-scores[wanted[i]], i))
        head = [_result(ordered[i], scores[wanted[i]], True) for i in reordered]
        tail_start = n
    items = head + [_result(f, None, False) for f in ordered[tail_start:]]
    return Assembled(tuple(items[:limit]), status)


def _result(item: FusedItem, rerank_score: float | None, reranked: bool) -> ResultItem:
    return ResultItem(
        id=item.id,
        match=item.match,
        semantic_score=item.semantic_score,
        keyword_score=item.keyword_score,
        fused_score=item.fused_score,
        rerank_score=rerank_score,
        reranked=reranked,
    )
