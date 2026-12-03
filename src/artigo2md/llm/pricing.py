"""Tabela de preços e cálculo do custo por mensagem (FR-015..FR-018, SC-004; research D4).

Regra de ouro: nenhum custo errado aparece como certo. Tudo o que a tabela e as regras de segurança da research D4
não cobrem vira `unknown` (ou `unavailable` quando o uso é parcial ou ausente). O custo usa `Decimal` e é
serializado como texto decimal, nunca `float`.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .types import CostLine, MessageCost, ProviderId, TokenUsage

log = logging.getLogger("artigo2md.llm")

SCHEMA_VERSION = 1
PRICING_PATH = Path(__file__).with_name("pricing.json")
MTOK = Decimal(1_000_000)
CATEGORIES = ("input", "cache_write_5m", "cache_write_1h", "cache_read", "output")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Valores de nível de serviço que correspondem à tabela de preços padrão (research D4, confirmado em S1/S4 em
# 2026-12-02). `global` é a única inferência: S4 o mostra só como exemplo de `inference_geo` e S1 diz que o
# roteamento global é o padrão com preço padrão. Qualquer outro valor gera custo `unknown`.
STANDARD_SERVICE_TIERS = frozenset({None, "standard"})
STANDARD_SPEEDS = frozenset({None, "standard"})
STANDARD_INFERENCE_GEOS = frozenset({None, "global"})


class PriceTableError(ValueError):
    """Tabela de preços inválida (carga falha; todo custo vira `unknown`)."""


@dataclass(frozen=True)
class PriceTier:
    max_prompt_tokens: int | None
    prices: dict[str, Decimal]
    texts: dict[str, str]


@dataclass(frozen=True)
class PriceEntry:
    model: str
    source_url: str
    recorded_on: str
    tiers: tuple[PriceTier, ...]

    def tier_for(self, prompt_tokens: int) -> tuple[PriceTier, str]:
        previous: int | None = None
        for tier in self.tiers:
            if tier.max_prompt_tokens is None or prompt_tokens <= tier.max_prompt_tokens:
                if len(self.tiers) == 1:
                    label = "single"
                elif tier.max_prompt_tokens is None:
                    label = f"prompt_over_{previous}"
                else:
                    label = f"prompt_up_to_{tier.max_prompt_tokens}"
                return tier, label
            previous = tier.max_prompt_tokens
        raise PriceTableError("faixa não encontrada")  # inalcançável após a validação


@dataclass(frozen=True)
class PriceTable:
    entries: dict[str, PriceEntry] = field(default_factory=dict)
    load_error: str | None = None

    def get(self, model: str) -> PriceEntry | None:
        return self.entries.get(model)


def _text_decimal(value: object, where: str) -> tuple[Decimal, str]:
    if not isinstance(value, str):
        raise PriceTableError(f"{where}: preço precisa ser texto decimal")
    try:
        d = Decimal(value)
    except InvalidOperation as exc:
        raise PriceTableError(f"{where}: preço inválido") from exc
    if not d.is_finite() or d < 0:
        raise PriceTableError(f"{where}: preço inválido")
    return d, value


def _parse_entry(raw: object) -> PriceEntry:
    if not isinstance(raw, dict):
        raise PriceTableError("entrada de preço inválida")
    model = raw.get("model")
    if not isinstance(model, str) or not model:
        raise PriceTableError("entrada sem modelo")
    where = f"modelo {model}"
    url = raw.get("source_url")
    if not isinstance(url, str) or not url.startswith("https://") or len(url) <= len("https://"):
        raise PriceTableError(f"{where}: source_url https obrigatório (FR-016)")
    recorded = raw.get("recorded_on")
    if not isinstance(recorded, str) or not _DATE_RE.match(recorded):
        raise PriceTableError(f"{where}: recorded_on obrigatório no formato AAAA-MM-DD (FR-016)")
    raw_tiers = raw.get("tiers")
    if not isinstance(raw_tiers, list) or not raw_tiers:
        raise PriceTableError(f"{where}: ao menos uma faixa")
    tiers: list[PriceTier] = []
    last_max: int | None = 0
    for i, t in enumerate(raw_tiers):
        if not isinstance(t, dict):
            raise PriceTableError(f"{where}: faixa inválida")
        limit = t.get("max_prompt_tokens")
        is_last = i == len(raw_tiers) - 1
        if is_last:
            if limit is not None:
                raise PriceTableError(f"{where}: a última faixa não tem teto")
        else:
            if isinstance(limit, bool) or not isinstance(limit, int) or limit <= (last_max or 0):
                raise PriceTableError(f"{where}: faixas fora de ordem, sobrepostas ou não contíguas")
            last_max = limit
        prices: dict[str, Decimal] = {}
        texts: dict[str, str] = {}
        for cat in CATEGORIES:
            if cat not in t:
                raise PriceTableError(f"{where}: faixa sem preço de {cat}")
            prices[cat], texts[cat] = _text_decimal(t[cat], f"{where}/{cat}")
        tiers.append(PriceTier(limit, prices, texts))
    return PriceEntry(model, url, recorded, tuple(tiers))


def parse_price_table(data: object) -> PriceTable:
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise PriceTableError("schema_version desconhecido")
    if data.get("currency") != "USD":
        raise PriceTableError("moeda diferente de USD")
    raw_entries = data.get("entries")
    if not isinstance(raw_entries, list):
        raise PriceTableError("entries ausente")
    entries: dict[str, PriceEntry] = {}
    for raw in raw_entries:
        entry = _parse_entry(raw)
        if entry.model in entries:
            raise PriceTableError(f"modelo repetido: {entry.model}")
        entries[entry.model] = entry
    return PriceTable(entries)


def load_price_table(path: Path | None = None) -> PriceTable:
    """Carrega e valida a tabela. Levanta `PriceTableError` se algo estiver errado."""
    target = path or PRICING_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PriceTableError("arquivo de preços ilegível ou corrompido") from exc
    return parse_price_table(data)


def safe_load_price_table(path: Path | None = None) -> PriceTable:
    """Como `load_price_table`, mas nunca derruba o chamador: tabela inválida vira tabela vazia (custo `unknown`)."""
    try:
        return load_price_table(path)
    except PriceTableError as exc:
        log.error("tabela de preços recusada: %s", exc)
        return PriceTable(load_error=str(exc))


def _text(value: Decimal) -> str:
    return format(value.normalize(), "f")


def compute_cost(table: PriceTable, provider: ProviderId, model: str, usage: TokenUsage) -> MessageCost:
    """Custo da mensagem segundo as regras da research D4. Nunca devolve zero ou estimativa onde o certo é
    `unknown` ou `unavailable`."""
    if provider is ProviderId.OLLAMA:
        return MessageCost(status="local_zero", amount_usd="0")
    if usage.completeness != "complete":
        return MessageCost(status="unavailable")
    entry = table.get(model)
    if entry is None:
        return MessageCost(status="unknown")
    if (
        usage.service_tier not in STANDARD_SERVICE_TIERS
        or usage.speed not in STANDARD_SPEEDS
        or usage.inference_geo not in STANDARD_INFERENCE_GEOS
    ):
        return MessageCost(status="unknown")
    if usage.input_tokens is None or usage.output_tokens is None:
        return MessageCost(status="unknown")
    # Cache ausente na resposta equivale a nenhum uso de cache (a camada não pede cache explícito).
    cache_read = usage.cache_read_input_tokens or 0
    cache_created = usage.cache_creation_input_tokens or 0
    write_5m = usage.cache_creation_5m_tokens
    write_1h = usage.cache_creation_1h_tokens
    if cache_created > 0:
        if write_5m is None or write_1h is None or write_5m + write_1h != cache_created:
            return MessageCost(status="unknown")
    else:
        write_5m = write_1h = 0
    counts = {
        "input": usage.input_tokens,
        "cache_write_5m": write_5m,
        "cache_write_1h": write_1h,
        "cache_read": cache_read,
        "output": usage.output_tokens,
    }
    if any(n < 0 for n in counts.values()):
        return MessageCost(status="unknown")
    prompt_total = usage.input_tokens + cache_read + cache_created
    tier, label = entry.tier_for(prompt_total)
    lines: list[CostLine] = []
    total = Decimal(0)
    for cat in CATEGORIES:
        n = counts[cat]
        if n <= 0:
            continue
        amount = Decimal(n) * tier.prices[cat] / MTOK
        total += amount
        lines.append(CostLine(cat, n, tier.texts[cat], _text(amount)))
    return MessageCost(
        status="computed",
        amount_usd=_text(total),
        breakdown=tuple(lines),
        price_source_url=entry.source_url,
        price_recorded_on=entry.recorded_on,
        price_tier=label,
    )
