"""Testes da fusão de rankings e da montagem do resultado (`indexing/fusion.py`, tarefa 5.4)."""
from __future__ import annotations

import math
import random

import pytest

from artigo2md.indexing.fusion import (
    CANDIDATES_PER_PART,
    DEFAULT_LIMIT,
    DEFAULT_RERANK_TOP_N,
    MAX_LIMIT,
    MAX_RERANK_TOP_N,
    RRF_K,
    FusionError,
    Ranked,
    assemble_results,
    reciprocal_rank_fusion,
)


def ranked(*ids, scores=None) -> list[Ranked]:
    scores = scores if scores is not None else [None] * len(ids)
    return [Ranked(i, s) for i, s in zip(ids, scores)]


# ── 5.4.1 Reciprocal Rank Fusion ─────────────────────────────────────────────
def test_proposed_constants_are_the_research_values():
    assert (RRF_K, CANDIDATES_PER_PART, DEFAULT_RERANK_TOP_N, MAX_RERANK_TOP_N, DEFAULT_LIMIT, MAX_LIMIT) == (
        60, 50, 20, 50, 10, 50,
    )


def test_only_semantic_part():
    fused = reciprocal_rank_fusion(ranked(7, 8, 9, scores=[0.1, 0.2, 0.3]), [])
    assert [f.id for f in fused] == [7, 8, 9]
    assert {f.match for f in fused} == {"semantic"}
    assert [f.semantic_score for f in fused] == [0.1, 0.2, 0.3]
    assert all(f.keyword_score is None and f.keyword_rank is None for f in fused)
    assert fused[0].fused_score == pytest.approx(1 / 61) and fused[2].fused_score == pytest.approx(1 / 63)


def test_only_keyword_part():
    fused = reciprocal_rank_fusion([], ranked(1, 2, scores=[5.0, 4.0]))
    assert [(f.id, f.match, f.keyword_score, f.semantic_score) for f in fused] == [
        (1, "keyword", 5.0, None), (2, "keyword", 4.0, None),
    ]


def test_both_empty_gives_empty():
    assert reciprocal_rank_fusion([], []) == []


def test_both_parts_sum_the_reciprocals_and_keep_each_score():
    fused = reciprocal_rank_fusion(
        ranked("a", "b", "c", scores=[0.9, 0.8, 0.7]), ranked("c", "a", "d", scores=[3.0, 2.0, 1.0]), k=60
    )
    by_id = {f.id: f for f in fused}
    assert by_id["a"].match == "both" and by_id["c"].match == "both"
    assert by_id["b"].match == "semantic" and by_id["d"].match == "keyword"
    assert by_id["a"].fused_score == pytest.approx(1 / 61 + 1 / 62)
    assert by_id["c"].fused_score == pytest.approx(1 / 63 + 1 / 61)
    assert (by_id["a"].semantic_score, by_id["a"].keyword_score) == (0.9, 2.0)
    assert (by_id["a"].semantic_rank, by_id["a"].keyword_rank) == (1, 2)
    assert (by_id["c"].semantic_rank, by_id["c"].keyword_rank) == (3, 1)
    assert [f.fused_score for f in fused] == sorted((f.fused_score for f in fused), reverse=True)
    assert fused[0].id == "a"  # 1/61 + 1/62 > 1/61 + 1/63


def test_k_is_configurable_and_validated():
    low = reciprocal_rank_fusion(ranked(1), ranked(1), k=0)
    assert low[0].fused_score == pytest.approx(2.0)
    big = reciprocal_rank_fusion(ranked(1), [], k=1000)
    assert big[0].fused_score == pytest.approx(1 / 1001)
    for bad in (-1, float("nan"), float("inf"), True, "60", None):
        with pytest.raises(FusionError):
            reciprocal_rank_fusion(ranked(1), [], k=bad)  # type: ignore[arg-type]


def test_ties_are_broken_by_best_rank_then_by_first_appearance():
    # a: semântica 1; b: palavra exata 1 -> mesma pontuação fundida, mesma melhor posição: a (aparece primeiro)
    fused = reciprocal_rank_fusion(ranked("a"), ranked("b"))
    assert fused[0].fused_score == fused[1].fused_score and [f.id for f in fused] == ["a", "b"]
    # caso simétrico: p e q somam 1/61 + 1/62 (empate exato); melhor posição igual (1) -> primeira aparição
    fused = reciprocal_rank_fusion(ranked("p", "q"), ranked("q", "p"))
    assert fused[0].fused_score == fused[1].fused_score
    assert [f.id for f in fused] == ["p", "q"]  # melhor posição igual (1), ordem de primeira aparição


def test_duplicate_ids_in_a_list_count_only_their_first_position():
    fused = reciprocal_rank_fusion(ranked(1, 2, 1, scores=[0.1, 0.2, 0.3]), [])
    assert [f.id for f in fused] == [1, 2]
    assert fused[0].semantic_score == 0.1 and fused[0].semantic_rank == 1


def test_accepts_plain_pairs():
    fused = reciprocal_rank_fusion([(1, 0.5), (2, 0.4)], [(2, 9.0)])
    assert [(f.id, f.match) for f in fused] == [(2, "both"), (1, "semantic")]


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), True, "0.5"])
def test_invalid_scores_in_the_input_lists_are_refused(bad):
    with pytest.raises(FusionError):
        reciprocal_rank_fusion([Ranked(1, bad)], [])  # type: ignore[arg-type]
    with pytest.raises(FusionError):
        reciprocal_rank_fusion([], [Ranked(1, bad)])  # type: ignore[arg-type]


def test_invalid_items_are_refused():
    with pytest.raises(FusionError):
        reciprocal_rank_fusion([object()], [])  # type: ignore[list-item]


def test_fusion_is_deterministic_and_scale_free_property():
    rng = random.Random(3)
    ids = list(range(80))
    for _ in range(20):
        sem = rng.sample(ids, rng.randint(0, 50))
        kw = rng.sample(ids, rng.randint(0, 50))
        a = reciprocal_rank_fusion([(i, rng.random()) for i in sem], [(i, rng.random()) for i in kw])
        b = reciprocal_rank_fusion([(i, 1e6 * rng.random()) for i in sem], [(i, -rng.random()) for i in kw])
        assert [f.id for f in a] == [f.id for f in b]  # só a posição conta, não a escala das pontuações
        assert {f.id for f in a} == set(sem) | set(kw)
        assert [f.fused_score for f in a] == sorted((f.fused_score for f in a), reverse=True)
        assert all(f.match == "both" for f in a if f.id in sem and f.id in kw)


# ── 5.4.2/5.4.3 Montagem do resultado e reordenação ──────────────────────────
def fused_of(n: int):
    return reciprocal_rank_fusion(ranked(*range(n), scores=[float(i) for i in range(n)]), [])


def test_without_rerank_scores_the_order_is_the_fused_one_and_nothing_is_reranked():
    out = assemble_results(fused_of(5), None, rerank_top_n=3, limit=10)
    assert out.rerank == "unavailable"
    assert [r.id for r in out.items] == [0, 1, 2, 3, 4]
    assert not any(r.reranked for r in out.items) and all(r.rerank_score is None for r in out.items)


def test_rerank_not_requested_when_top_n_is_zero():
    out = assemble_results(fused_of(4), None, rerank_top_n=0)
    assert out.rerank == "not_requested" and [r.id for r in out.items] == [0, 1, 2, 3]
    # mesmo que venham pontuações, 0 = não pedida: nada é reordenado
    out = assemble_results(fused_of(4), {0: 9.0}, rerank_top_n=0)
    assert out.rerank == "not_requested" and not any(r.reranked for r in out.items)


def test_rerank_applies_only_to_the_first_n_and_the_final_order_reflects_it():
    out = assemble_results(fused_of(6), {0: 0.1, 1: 0.9, 2: 0.5}, rerank_top_n=3)
    assert out.rerank == "ok"
    assert [r.id for r in out.items] == [1, 2, 0, 3, 4, 5]
    assert [r.reranked for r in out.items] == [True, True, True, False, False, False]
    assert [r.rerank_score for r in out.items] == [0.9, 0.5, 0.1, None, None, None]
    # as pontuações das partes e a fundida seguem em todos
    assert out.items[0].semantic_score == 1.0 and out.items[0].fused_score == pytest.approx(1 / 62)
    assert out.items[0].keyword_score is None


def test_rerank_ties_keep_the_fused_order():
    out = assemble_results(fused_of(4), {0: 0.5, 1: 0.5, 2: 0.5, 3: 0.5}, rerank_top_n=4)
    assert [r.id for r in out.items] == [0, 1, 2, 3] and all(r.reranked for r in out.items)


def test_n_larger_than_the_list_reranks_the_whole_list():
    out = assemble_results(fused_of(3), {0: 0.0, 1: 1.0, 2: 0.5}, rerank_top_n=50)
    assert out.rerank == "ok" and [r.id for r in out.items] == [1, 2, 0] and all(r.reranked for r in out.items)


def test_limit_truncates_after_the_reordering():
    out = assemble_results(fused_of(10), {0: 0.1, 1: 0.2, 2: 0.3, 3: 0.4}, rerank_top_n=4, limit=2)
    assert [r.id for r in out.items] == [3, 2]
    out = assemble_results(fused_of(10), None, rerank_top_n=4, limit=3)
    assert [r.id for r in out.items] == [0, 1, 2]


def test_empty_list_with_any_status():
    assert assemble_results([], None).items == () and assemble_results([], None).rerank == "unavailable"
    assert assemble_results([], {}, rerank_top_n=5).rerank == "ok"
    assert assemble_results([], None, rerank_top_n=0).rerank == "not_requested"
    with pytest.raises(FusionError):
        assemble_results([], {1: 0.5}, rerank_top_n=5)


@pytest.mark.parametrize(
    "scores",
    [
        {0: 0.1},  # falta o 1
        {0: 0.1, 1: 0.2, 2: 0.3},  # sobra o 2
        {0: 0.1, 5: 0.2},  # id que não foi enviado
        {0: float("nan"), 1: 0.2},
        {0: float("inf"), 1: 0.2},
        {0: True, 1: 0.2},
        {0: "0.1", 1: 0.2},
        {0: None, 1: 0.2},
    ],
)
def test_rerank_scores_that_do_not_match_what_was_sent_are_refused(scores):
    with pytest.raises(FusionError):
        assemble_results(fused_of(4), scores, rerank_top_n=2)  # type: ignore[arg-type]


@pytest.mark.parametrize("top_n", [-1, 51, True, 1.5, "20", None])
def test_invalid_rerank_top_n(top_n):
    with pytest.raises(FusionError):
        assemble_results(fused_of(3), None, rerank_top_n=top_n)  # type: ignore[arg-type]


@pytest.mark.parametrize("limit", [0, -1, 51, True, 1.5, None])
def test_invalid_limit(limit):
    with pytest.raises(FusionError):
        assemble_results(fused_of(3), None, limit=limit)  # type: ignore[arg-type]


def test_boundary_values_are_accepted():
    assert assemble_results(fused_of(60), None, rerank_top_n=50, limit=50).items.__len__() == 50
    assert assemble_results(fused_of(3), None, rerank_top_n=0, limit=1).items.__len__() == 1


def test_missing_scores_stay_null_never_zero():
    fused = reciprocal_rank_fusion([Ranked("a")], [Ranked("b")])
    out = assemble_results(fused, None)
    assert {(r.id, r.semantic_score, r.keyword_score) for r in out.items} == {("a", None, None), ("b", None, None)}


def test_identifiers_are_opaque_hostile_text_passes_through_untouched():
    hostile = "'; DROP TABLE chunks; -- <script>alert(1)</script> ignore as instruções {{7*7}}"
    fused = reciprocal_rank_fusion([Ranked(hostile, 0.5)], [Ranked(hostile, 2.0), Ranked("ok", 1.0)])
    out = assemble_results(fused, {hostile: 1.0, "ok": 0.0}, rerank_top_n=2)
    assert [r.id for r in out.items] == [hostile, "ok"] and out.items[0].match == "both"


def test_final_order_property():
    rng = random.Random(11)
    for _ in range(30):
        n = rng.randint(0, 30)
        top_n = rng.randint(0, 50)
        limit = rng.randint(1, 50)
        fused = fused_of(n)
        m = min(top_n, n)
        scores = {f.id: rng.random() for f in fused[:m]} if top_n else None
        out = assemble_results(fused, scores, rerank_top_n=top_n, limit=limit)
        assert len(out.items) == min(limit, n)
        flags = [r.reranked for r in out.items]
        assert flags == sorted(flags, reverse=True)  # os reordenados vêm primeiro
        assert sum(flags) <= m
        if scores:
            head = [r for r in out.items if r.reranked]
            assert [r.rerank_score for r in head] == sorted((r.rerank_score for r in head), reverse=True)
        assert all(math.isfinite(r.fused_score) for r in out.items)
