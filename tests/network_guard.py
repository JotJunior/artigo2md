"""Guarda de rede dos testes da camada de LLM (tarefa 3.5.1; SC-001, plan SEC-02).

Dentro do contexto, qualquer tentativa de abrir conexão real (resolução de nome ou `connect`) é registrada e
barrada, e o teste falha ao sair se houve alguma. Quem testa um destino fixo declara o host esperado em `expected`;
host fora dessa lista também faz o teste falhar.
"""

from __future__ import annotations

import socket
from contextlib import contextmanager
from typing import Iterator

ALLOWED_HOSTS = frozenset({"api.anthropic.com", "host.docker.internal"})


class NetworkAttempt(AssertionError):
    """Tentativa de conexão real durante um teste."""


class NetworkGuard:
    def __init__(self, expected: frozenset[str] | set[str] = frozenset()) -> None:
        self.expected = frozenset(expected)
        self.attempts: list[str] = []

    def _record(self, host: object, port: object = None) -> None:
        if isinstance(host, (bytes, bytearray)):
            host = bytes(host).decode("ascii", "replace")
        label = f"{host}:{port}" if port else str(host)
        self.attempts.append(label)

    @property
    def hosts(self) -> set[str]:
        return {a.split(":")[0] for a in self.attempts}

    def assert_no_connection(self) -> None:
        assert not self.attempts, f"conexão aberta sem permissão: {self.attempts}"

    def assert_only(self, *hosts: str) -> None:
        assert self.hosts and self.hosts <= set(hosts), f"hosts contatados: {sorted(self.hosts)}, esperado: {hosts}"


@contextmanager
def network_guard(*, expected: frozenset[str] | set[str] = frozenset(), strict: bool = True) -> Iterator[NetworkGuard]:
    """Barra `getaddrinfo`, `create_connection` e `socket.connect`; falha se algo foi tentado fora do esperado."""
    guard = NetworkGuard(expected)
    real_getaddrinfo, real_create, real_connect = socket.getaddrinfo, socket.create_connection, socket.socket.connect

    def fake_getaddrinfo(host, port, *args, **kwargs):
        guard._record(host, port)
        raise socket.gaierror(socket.EAI_NONAME, "bloqueado pelo guarda de rede dos testes")

    def fake_create(address, *args, **kwargs):
        guard._record(address[0], address[1])
        raise OSError("bloqueado pelo guarda de rede dos testes")

    def fake_connect(self, address):
        guard._record(address[0] if isinstance(address, tuple) else address)
        raise OSError("bloqueado pelo guarda de rede dos testes")

    socket.getaddrinfo, socket.create_connection, socket.socket.connect = fake_getaddrinfo, fake_create, fake_connect  # type: ignore[assignment]
    try:
        yield guard
    finally:
        socket.getaddrinfo, socket.create_connection, socket.socket.connect = real_getaddrinfo, real_create, real_connect  # type: ignore[assignment]
    if strict:
        outside = guard.hosts - guard.expected
        assert not outside, f"host fora da lista fixa: {sorted(outside)}"
