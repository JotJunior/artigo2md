"""Tabela de preços e custo (tarefa 2.4). Os valores esperados foram recalculados à mão (SC-004)."""

from __future__ import annotations

import copy
import json
from decimal import Decimal

import pytest

from artigo2md.llm.pricing import (
    PRICING_PATH,
    PriceTableError,
    compute_cost,
    load_price_table,
    parse_price_table,
    safe_load_price_table,
)
from artigo2md.llm.types import ProviderId, TokenUsage

A = ProviderId.ANTHROPIC
TABLE = load_price_table()


def usage(**kw) -> TokenUsage:
    base = dict(completeness="complete", input_tokens=0, output_tokens=0)
    base.update(kw)
    return TokenUsage(**base)


def test_tabela_distribuida_carrega_com_fonte_e_data():
    assert set(TABLE.entries) == {"claude-haiku-5-5", "claude-haiku-4-5"}
    for e in TABLE.entries.values():
        assert e.source_url.startswith("https://") and e.recorded_on == "2026-12-02"


def test_haiku55_ate_100000_tokens():
    # 100.000*0,10/1e6 = 0,01 ; 1.000*0,50/1e6 = 0,0005
    c = compute_cost(TABLE, A, "claude-haiku-5-5", usage(input_tokens=100_000, output_tokens=1_000))
    assert c.status == "computed" and c.amount_usd == "0.0105" and c.price_tier == "prompt_up_to_100000"
    assert [(l.category, l.tokens, l.usd_per_mtok, l.amount_usd) for l in c.breakdown] == [
        ("input", 100_000, "0.10", "0.01"),
        ("output", 1_000, "0.50", "0.0005"),
    ]


def test_haiku55_acima_de_100000_muda_todas_as_categorias():
    # 100.001*0,50/1e6 = 0,0500005 ; 1.000*2,50/1e6 = 0,0025
    c = compute_cost(TABLE, A, "claude-haiku-5-5", usage(input_tokens=100_001, output_tokens=1_000))
    assert c.amount_usd == "0.0525005" and c.price_tier == "prompt_over_100000"


def test_faixa_conta_cache_na_soma_do_prompt():
    # prompt = 50.000 + 30.000 + 20.001 = 100.001 -> faixa alta
    # 50.000*0,50 + 20.001*0,625 + 30.000*0,05 (por 1e6) = 0,025 + 0,012500625 + 0,0015 = 0,039000625
    u = usage(
        input_tokens=50_000,
        cache_read_input_tokens=30_000,
        cache_creation_input_tokens=20_001,
        cache_creation_5m_tokens=20_001,
        cache_creation_1h_tokens=0,
    )
    c = compute_cost(TABLE, A, "claude-haiku-5-5", u)
    assert c.status == "computed" and c.amount_usd == "0.039000625"
    assert [l.category for l in c.breakdown] == ["input", "cache_write_5m", "cache_read"]
    # no limite exato (100.000) permanece na faixa baixa
    u2 = usage(input_tokens=50_000, cache_read_input_tokens=30_000, cache_creation_input_tokens=20_000,
               cache_creation_5m_tokens=10_000, cache_creation_1h_tokens=10_000)
    c2 = compute_cost(TABLE, A, "claude-haiku-5-5", u2)
    # 50.000*0,10 + 10.000*0,125 + 10.000*0,20 + 30.000*0,01 = 5000+1250+2000+300 = 8550 /1e6... em USD/MTok
    assert c2.price_tier == "prompt_up_to_100000" and c2.amount_usd == "0.00855"


def test_haiku45_faixa_unica():
    # 2.000*1/1e6 = 0,002 ; 500*5/1e6 = 0,0025
    c = compute_cost(TABLE, A, "claude-haiku-4-5", usage(input_tokens=2_000, output_tokens=500))
    assert c.amount_usd == "0.0045" and c.price_tier == "single"
    assert c.price_source_url.startswith("https://") and c.price_recorded_on == "2026-12-02"


def test_modelo_fora_da_tabela_e_desconhecido():
    c = compute_cost(TABLE, A, "claude-qualquer", usage(input_tokens=10, output_tokens=10))
    assert c.status == "unknown" and c.amount_usd is None and c.breakdown == ()


@pytest.mark.parametrize("completeness", ["partial", "absent"])
def test_uso_parcial_ou_ausente_e_indisponivel(completeness):
    c = compute_cost(TABLE, A, "claude-haiku-5-5", usage(completeness=completeness, input_tokens=10))
    assert c.status == "unavailable" and c.amount_usd is None


@pytest.mark.parametrize(
    "kw",
    [
        dict(service_tier="priority"),
        dict(service_tier="batch"),
        dict(speed="fast"),
        dict(inference_geo="us"),
    ],
)
def test_nivel_de_servico_fora_do_padrao_e_desconhecido(kw):
    c = compute_cost(TABLE, A, "claude-haiku-5-5", usage(input_tokens=10, output_tokens=10, **kw))
    assert c.status == "unknown" and c.amount_usd is None


def test_nivel_de_servico_padrao_e_calculado():
    c = compute_cost(TABLE, A, "claude-haiku-4-5",
                     usage(input_tokens=10, output_tokens=10, service_tier="standard", speed="standard",
                           inference_geo="global"))
    assert c.status == "computed"


def test_escrita_de_cache_sem_divisao_ou_inconsistente_e_desconhecida():
    base = dict(input_tokens=10, output_tokens=10, cache_creation_input_tokens=100)
    assert compute_cost(TABLE, A, "claude-haiku-4-5", usage(**base)).status == "unknown"
    assert compute_cost(TABLE, A, "claude-haiku-4-5",
                        usage(**base, cache_creation_5m_tokens=60, cache_creation_1h_tokens=30)).status == "unknown"
    assert compute_cost(TABLE, A, "claude-haiku-4-5",
                        usage(**base, cache_creation_5m_tokens=60, cache_creation_1h_tokens=40)).status == "computed"


def test_tokens_faltando_nao_viram_zero():
    u = TokenUsage(completeness="complete", input_tokens=None, output_tokens=5)
    assert compute_cost(TABLE, A, "claude-haiku-4-5", u).status == "unknown"


def test_modo_local_e_zero_marcado():
    c = compute_cost(TABLE, ProviderId.OLLAMA, "llama-qualquer", TokenUsage())
    assert c.status == "local_zero" and c.amount_usd == "0"
    c = compute_cost(TABLE, ProviderId.OLLAMA, "x", usage(completeness="partial", input_tokens=3))
    assert c.status == "local_zero"


def test_valor_serializado_e_texto_decimal_nunca_float():
    c = compute_cost(TABLE, A, "claude-haiku-4-5", usage(input_tokens=1, output_tokens=1))
    assert isinstance(c.amount_usd, str) and "e" not in c.amount_usd.lower()
    assert Decimal(c.amount_usd) == Decimal("0.000006")


# ---- carga e validação da tabela ----

RAW = json.loads(PRICING_PATH.read_text(encoding="utf-8"))


def mutated(fn) -> dict:
    d = copy.deepcopy(RAW)
    fn(d)
    return d


@pytest.mark.parametrize(
    "fn",
    [
        lambda d: d["entries"][0].pop("source_url"),
        lambda d: d["entries"][0].update(source_url="http://exemplo.invalido/preco"),
        lambda d: d["entries"][0].pop("recorded_on"),
        lambda d: d["entries"][0].update(recorded_on="ontem"),
        lambda d: d["entries"][0]["tiers"][0].update(max_prompt_tokens=0),
        lambda d: d["entries"][0]["tiers"][1].update(max_prompt_tokens=200000),
        lambda d: d["entries"][0]["tiers"][0].update(input="-1"),
        lambda d: d["entries"][0]["tiers"][0].update(input=0.1),
        lambda d: d["entries"][0]["tiers"][0].update(input="NaN"),
        lambda d: d["entries"][0]["tiers"][0].pop("output"),
        lambda d: d["entries"][0].update(tiers=[]),
        lambda d: d.update(schema_version=2),
        lambda d: d.update(currency="BRL"),
        lambda d: d["entries"].append(copy.deepcopy(d["entries"][0])),
    ],
)
def test_entradas_invalidas_fazem_a_carga_falhar(fn):
    with pytest.raises(PriceTableError):
        parse_price_table(mutated(fn))


def test_arquivo_corrompido_ou_ausente_vira_tabela_vazia_e_custo_desconhecido(tmp_path):
    bad = tmp_path / "pricing.json"
    bad.write_text("{nao e json", encoding="utf-8")
    with pytest.raises(PriceTableError):
        load_price_table(bad)
    table = safe_load_price_table(bad)
    assert table.load_error and table.entries == {}
    assert compute_cost(table, A, "claude-haiku-5-5", usage(input_tokens=1, output_tokens=1)).status == "unknown"
    assert safe_load_price_table(tmp_path / "nao-existe.json").load_error
