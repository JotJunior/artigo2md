"""Cofre da chave da Anthropic, só em memória, e mascaramento (FR-003, FR-004, FR-012, FR-028; research D6, D12).

Limite conhecido (research D6): Python não permite zerar uma `str` com garantia; o valor sai da memória quando o
objeto é descartado. A chave nunca vai a disco, banco, volume nem log.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime, timezone

MAX_KEY_BYTES = 512
SUFFIX_LEN = 4
MASK = "***"
# Janela mínima de coincidência com a chave no mascaramento de trechos (escolha de design; evita mascarar
# palavras comuns e ainda cobre pedaços grandes da chave).
MASK_WINDOW = 8


class CredentialInvalid(ValueError):
    """Chave recusada na entrega (`credential_invalid`). A mensagem nunca contém a chave."""

    code = "credential_invalid"

    def __init__(self, reason: str) -> None:
        super().__init__(f"Chave inválida: {reason}.")


def normalize_key(raw: object) -> str:
    """Remove espaços e quebras de linha das pontas e recusa vazia, longa demais ou com caractere de controle."""
    if not isinstance(raw, str):
        raise CredentialInvalid("tipo inesperado")
    key = raw.strip()
    if not key:
        raise CredentialInvalid("chave vazia")
    if len(key.encode("utf-8")) > MAX_KEY_BYTES:
        raise CredentialInvalid("chave acima do tamanho máximo")
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in key):
        raise CredentialInvalid("caractere de controle")
    return key


def mask_text(text: str, key: str | None) -> str:
    """Troca por `***` a chave inteira e qualquer trecho dela com `MASK_WINDOW` ou mais caracteres seguidos."""
    if not text or not key:
        return text
    if len(key) < MASK_WINDOW:
        return text.replace(key, MASK)
    windows = {key[i : i + MASK_WINDOW] for i in range(len(key) - MASK_WINDOW + 1)}
    covered = [False] * len(text)
    for i in range(len(text) - MASK_WINDOW + 1):
        if text[i : i + MASK_WINDOW] in windows:
            for j in range(i, i + MASK_WINDOW):
                covered[j] = True
    if not any(covered):
        return text
    out: list[str] = []
    in_mask = False
    for ch, hit in zip(text, covered):
        if hit:
            if not in_mask:
                out.append(MASK)
                in_mask = True
        else:
            out.append(ch)
            in_mask = False
    return "".join(out)


@dataclass(frozen=True)
class CredentialStatus:
    present: bool
    suffix: str | None
    delivered_at: datetime | None


class CredentialVault:
    """Guarda a chave entregue pelo app. Sem `repr` útil, sem serialização."""

    __slots__ = ("_key", "_delivered_at", "_lock")

    def __init__(self) -> None:
        self._key: str | None = None
        self._delivered_at: datetime | None = None
        self._lock = threading.Lock()

    def deliver(self, raw_key: object) -> CredentialStatus:
        key = normalize_key(raw_key)
        with self._lock:
            self._key = key
            self._delivered_at = datetime.now(timezone.utc)
        return self.status()

    def clear(self) -> None:
        """Remove a chave; idempotente."""
        with self._lock:
            self._key = None
            self._delivered_at = None

    def status(self) -> CredentialStatus:
        with self._lock:
            key, at = self._key, self._delivered_at
        if key is None:
            return CredentialStatus(False, None, None)
        return CredentialStatus(True, key[-SUFFIX_LEN:], at)

    def snapshot(self) -> str | None:
        """Chave atual, só para a chamada em curso: quem chama guarda o valor e não o repassa."""
        with self._lock:
            return self._key

    def mask(self, text: str) -> str:
        return mask_text(text, self.snapshot())

    def __repr__(self) -> str:
        return "CredentialVault(present=%s)" % (self._key is not None)

    __str__ = __repr__

    def __reduce__(self):
        raise TypeError("CredentialVault não pode ser serializado")

    def __copy__(self):
        raise TypeError("CredentialVault não pode ser copiado")

    def __deepcopy__(self, memo):
        raise TypeError("CredentialVault não pode ser copiado")
