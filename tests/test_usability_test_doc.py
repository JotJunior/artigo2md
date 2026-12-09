"""FR-049 (desktop-chat, tarefa 8.5): o modelo do teste de usabilidade copia o protocolo da spec e não traz resultado."""

from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs" / "specs" / "desktop-chat"
SPEC = (DOCS / "spec.md").read_text(encoding="utf-8")
MODEL = (DOCS / "usability-test.md").read_text(encoding="utf-8")


def protocol_of_spec() -> str:
    start = SPEC.index("## Protocolo do teste de usabilidade")
    body = SPEC[start:SPEC.index("\n## ", start + 5)]
    return body.split("\n", 1)[1].strip("\n")


def test_the_model_copies_the_protocol_of_the_spec_verbatim():
    assert protocol_of_spec() in MODEL


def test_the_record_table_has_the_agreed_columns_and_five_empty_rows():
    header = next(line for line in MODEL.splitlines() if line.startswith("| Participante"))
    columns = [c.strip() for c in header.strip("|").split("|")]
    assert columns == [
        "Participante",
        'Chegou a "pronto" (sim/não)',
        "Tempo (minutos)",
        "Passo do guia em que travou",
        "Pediu ajuda (sim/não)",
        "Trechos do guia que confundiram",
        "Dificuldades na parte 2",
        "Observação livre",
    ]
    rows = [line for line in MODEL.splitlines() if re.match(r"\| P[1-9] \|", line)]
    assert [r.split("|")[1].strip() for r in rows] == ["P1", "P2", "P3", "P4", "P5"]
    for row in rows:
        assert all(cell.strip() == "" for cell in row.strip("|").split("|")[1:]), row


def test_the_model_has_the_sc009_formula_and_no_result_or_personal_data():
    assert "`N >= 4`" in MODEL and "SC-009" in MODEL
    for field in ("Data da execução:", "`N` =", "SC-009 (aprovado/reprovado):"):
        assert re.search(re.escape(field) + r"\s*$", MODEL, re.MULTILINE), field  # campos em branco
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", MODEL), "e-mail no modelo"
    assert not re.search(r"\b(aprovado|reprovado) com N\b|\bN = \d", MODEL)
