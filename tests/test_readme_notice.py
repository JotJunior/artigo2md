"""SC-012 (desktop-chat, tarefa 8.4.3): a seção do assistente no README usa a redação do aviso, sem paráfrase."""

from __future__ import annotations

from pathlib import Path

from artigo2md.llm.notice import NOTICE_STAYS, NOTICE_VERSION, NOTICE_SENDS

README = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
HEADING = "### O assistente do acervo: o que sai da máquina"


def section() -> str:
    start = README.index(HEADING)
    end = README.index("\n## ", start)
    return README[start:end]


def bullets(block: str) -> list[str]:
    return [line[2:] for line in block.splitlines() if line.startswith("- ")]


def test_the_readme_lists_exactly_what_the_notice_says_leaves_and_stays():
    leaves_block, stays_block = section().split("*O que fica na máquina*")
    stays_block = stays_block.split("\n\n**")[0]  # até o próximo parágrafo em negrito
    assert bullets(leaves_block) == list(NOTICE_SENDS)
    assert bullets(stays_block) == list(NOTICE_STAYS)


def test_the_readme_states_the_notice_version_and_the_four_modes_of_the_spec():
    text = section()
    assert f"versão {NOTICE_VERSION}" in text
    assert "Claude Haiku" in text and "sua chave" in text
    assert "nada sai da máquina" in text  # Ollama
    assert "nunca saem" in text  # arquivo original e Markdown completo
    assert "Visualizador de PDF: local" in text
    assert "provisório" not in text  # o texto foi aprovado em 2026-12-08 (dec-046)


def test_the_readme_no_longer_says_the_pdf_viewer_is_pending():
    # Tarefa 10.13: a FASE 5 entregou o visualizador; o README não pode mais dizer o contrário.
    text = section()
    assert "ainda não está entregue" not in text
    assert "pendente" not in text
