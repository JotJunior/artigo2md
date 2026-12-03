"""Leitor de aceite do aviso, fail-closed (tarefa 2.5)."""

from __future__ import annotations

import asyncio

from artigo2md.llm import notice
from artigo2md.llm.notice import NOTICE_VERSION, is_notice_accepted


class Reader:
    def __init__(self, value=None, exc: Exception | None = None):
        self.value, self.exc = value, exc

    async def accepted_versions(self):
        if self.exc:
            raise self.exc
        return self.value


def run(reader, **kw) -> bool:
    return asyncio.run(is_notice_accepted(reader, **kw))


def test_aceito_somente_com_a_versao_atual():
    assert run(Reader([NOTICE_VERSION])) is True
    assert run(Reader([NOTICE_VERSION - 1, NOTICE_VERSION])) is True


def test_versao_antiga_ausente_erro_e_corrompido_sao_nao_aceito():
    assert run(Reader([NOTICE_VERSION - 1])) is False
    assert run(Reader([])) is False
    assert run(None) is False
    assert run(Reader(exc=RuntimeError("banco fora"))) is False
    assert run(Reader(exc=OSError("ilegível"))) is False
    assert run(Reader("1")) is False
    assert run(Reader(None)) is False
    assert run(Reader([True])) is False  # bool não é versão
    assert run(Reader(["1", None, 1.0 + 0.5])) is False


def test_nova_versao_exige_novo_aceite():
    assert run(Reader([NOTICE_VERSION]), version=NOTICE_VERSION + 1) is False


def test_conteudo_minimo_em_portugues_com_o_que_sai_e_o_que_nao_sai():
    c = notice.notice_minimum_content()
    assert c["version"] == NOTICE_VERSION and NOTICE_VERSION > 0
    sends = " ".join(c["sends"]).lower()
    stays = " ".join(c["stays"]).lower()
    assert "pergunta" in sends and "histórico" in sends and "trechos" in sends
    assert "arquivo original" in stays and "markdown completo" in stays
