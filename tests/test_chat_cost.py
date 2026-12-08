"""Custo por resposta e total da conversa (chat-engine, tarefa 3.3; SC-007, FR-020)."""
from __future__ import annotations

from decimal import Decimal

from artigo2md.api.chat import cost
from artigo2md.llm.types import CostLine, MessageCost
from artigo2md.store.models import ChatCostTotals


def computed(amount: str) -> MessageCost:
    return MessageCost(status="computed", amount_usd=amount, price_source_url="https://exemplo.invalido/preco",
                       price_recorded_on="2026-12-01", price_tier="padrao")


def test_three_calls_of_an_answer_with_tools_are_summed():
    """Resposta com duas rodadas de ferramenta = três chamadas ao provedor (quickstart, cenário 6)."""
    summary = cost.aggregate_message_cost([computed("0.0010"), computed("0.0004"), computed("0.0001")])
    assert summary == cost.MessageCostSummary("computed", "0.0015")


def test_all_local_zero_is_local_zero_with_amount_zero_never_computed():
    summary = cost.aggregate_message_cost([MessageCost(status="local_zero", amount_usd="0")] * 2)
    assert summary == cost.MessageCostSummary("local_zero", "0")


def test_unavailable_prevails_over_unknown_and_computed():
    unknown, unavailable = MessageCost(status="unknown"), MessageCost(status="unavailable")
    assert cost.aggregate_message_cost([computed("0.1"), unknown, unavailable]).status == "unavailable"
    assert cost.aggregate_message_cost([computed("0.1"), unknown]) == cost.MessageCostSummary("unknown", None)
    assert cost.aggregate_message_cost([unknown, unknown]) == cost.MessageCostSummary("unknown", None)
    assert cost.aggregate_message_cost([unavailable]) == cost.MessageCostSummary("unavailable", None)


def test_amount_only_in_computed_and_local_zero():
    for calls in ([MessageCost(status="unknown")], [MessageCost(status="unavailable")],
                  [computed("0.1"), MessageCost(status="unknown")]):
        assert cost.aggregate_message_cost(calls).amount_usd is None


def test_no_call_or_inconsistent_data_never_becomes_a_total():
    assert cost.aggregate_message_cost([]) == cost.MessageCostSummary("unavailable", None)
    assert cost.aggregate_message_cost([MessageCost(status="computed", amount_usd=None)]).status == "unknown"
    assert cost.aggregate_message_cost([MessageCost(status="computed", amount_usd="abc")]).status == "unknown"
    assert cost.aggregate_message_cost([MessageCost(status="computed", amount_usd="-1")]).status == "unknown"
    # Mistura que a Decision 12 não cobre (impossível com um provedor só): sem total inventado.
    assert cost.aggregate_message_cost([computed("0.1"), MessageCost(status="local_zero", amount_usd="0")]).status == "unknown"


def test_model_outside_the_price_table_and_partial_usage_stay_unknown():
    """Modelo fora da tabela / uso parcial chegam como `unknown` da camada de LLM e nunca viram valor (SC-007)."""
    assert cost.aggregate_message_cost([MessageCost(status="unknown")]).amount_usd is None


def test_conversation_total_sums_only_computed_and_counts_the_rest_apart():
    rows = [("computed", "0.0012"), ("computed", Decimal("0.0003")), ("local_zero", "0"), ("unknown", None),
            ("unavailable", None), (None, None), ("computed", None)]
    total = cost.conversation_totals(rows)
    assert total == cost.ConversationCost("0.0015", 3, 1, 1, 1)


def test_conversation_total_is_zero_text_without_computed_messages():
    assert cost.conversation_totals([]).computed_usd == "0"
    only_rest = cost.conversation_totals([("unknown", None), ("local_zero", "0"), ("unavailable", None)])
    assert only_rest.computed_usd == "0" and only_rest.computed_messages == 0
    assert (only_rest.local_zero_messages, only_rest.unknown_messages, only_rest.unavailable_messages) == (1, 1, 1)


def test_format_has_no_scientific_notation():
    assert cost.format_amount(Decimal("0E-7")) == "0" and cost.format_amount(Decimal("1E-7")) == "0.0000001"
    assert cost.format_amount(Decimal("12.50")) == "12.50"


def test_store_totals_are_converted_to_the_serializable_form():
    totals = ChatCostTotals(Decimal("0.0015"), 2, 1, 0, 3)
    assert cost.totals_from_store(totals) == cost.ConversationCost("0.0015", 2, 1, 0, 3)


def test_calls_are_serialized_with_the_llm_provider_names():
    line = CostLine(category="input", tokens=10, usd_per_mtok="1", amount_usd="0.00001")
    call = MessageCost(status="computed", amount_usd="0.00001", breakdown=(line,), price_source_url="https://x.invalido",
                       price_recorded_on="2026-12-01", price_tier="padrao")
    [item] = cost.calls_as_dicts([call])
    assert set(item) == {"status", "amount_usd", "breakdown", "price_source_url", "price_recorded_on", "price_tier"}
    assert item["breakdown"] == [{"category": "input", "tokens": 10, "usd_per_mtok": "1", "amount_usd": "0.00001"}]
