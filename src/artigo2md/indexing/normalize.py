"""Normalização do texto para a busca por palavra exata (research.md Decision 6, FR-018, FR-019).

A MESMA função normaliza o trecho (coluna `chunks.search_text`) e a consulta antes de
`websearch_to_tsquery('simple', ...)`, o que torna a busca sem acento e sem diferença de maiúsculas e garante a
simetria testável sem banco. Só `unicodedata` (biblioteca padrão): não depende da extensão `unaccent` do Postgres.

O texto normalizado serve só à busca; o trecho guarda o original. Aspas, barras, hífens, dígitos e siglas passam
intactos: a consulta chega ao banco sempre como parâmetro posicional, nunca como comando (FR-018).
"""
from __future__ import annotations

import unicodedata


def _strip_combining(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


def normalize_text(text: str) -> str:
    """NFKD, remoção das marcas combinantes e `casefold`; idempotente (`normalize(normalize(x)) == normalize(x)`).

    O `casefold` pode criar marcas combinantes novas (`İ` vira `i` + ponto combinante), então a remoção roda de novo
    depois dele. Letras sem decomposição (`ø`, `đ`) ficam como estão; a busca as trata como letras próprias.
    """
    if not isinstance(text, str):
        raise TypeError("O texto a normalizar precisa ser str.")
    return _strip_combining(_strip_combining(text).casefold())
