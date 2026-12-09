"""Decisão 1.4.1 (desktop-chat, tarefa 8.3.3): o Ollama só é acessado em `host.docker.internal` e nada dele sai.

Servidores falsos (`fake_llm.py`) e guarda de rede (`network_guard.py`): nenhum provedor real. Complementa
`test_llm_ollama.py` e `test_llm_network_guard.py` com os casos que o app expõe: porta configurada, proxy do ambiente,
tentativa de informar host e porta inválida.
"""

from __future__ import annotations

import dataclasses

import pytest
from fake_llm import FakeOllamaServer
from llm_support import collect, make_deps, make_vault, request, run
from network_guard import network_guard

from artigo2md.llm.ollama import OLLAMA_HOST, OllamaEndpoints, OllamaProvider
from artigo2md.llm.provider import LLMDeps, build_provider

MODEL = "fake-model:latest"


class Settings:
    def __init__(self, provider="ollama", remote_model="claude-haiku-5-5", local_model=MODEL):
        self.provider, self.remote_model, self.local_model = provider, remote_model, local_model


def test_the_only_configurable_part_of_the_endpoints_is_the_port():
    assert OLLAMA_HOST == "host.docker.internal"
    assert [f.name for f in dataclasses.fields(OllamaEndpoints)] == ["port"]
    for port in (1, 11434, 65535):
        endpoints = OllamaEndpoints(port)
        for url in (endpoints.base, endpoints.chat):
            assert url.startswith(f"http://host.docker.internal:{port}")
    with pytest.raises(TypeError):
        OllamaEndpoints(host="evil.example")  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        LLMDeps(vault=make_vault(None), notice_reader=None, ollama_host="evil.example")  # type: ignore[call-arg]


@pytest.mark.parametrize("port", [0, -1, 65536, 99999, True, "11434", 11434.0, None])
def test_an_invalid_port_fails_before_any_connection(port):
    with network_guard() as guard:
        with pytest.raises(ValueError):
            OllamaProvider(make_deps(FakeOllamaServer(), key=None, ollama_port=port))
    guard.assert_no_connection()


def test_generation_probe_and_capabilities_with_a_custom_port_reach_only_the_fixed_host(monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.setenv(name, "http://proxy.invalido.example:3128")
    server = FakeOllamaServer()
    p = OllamaProvider(make_deps(server, key=None, ollama_port=12345))
    events = run(collect(p.stream(request("Oi"), model=MODEL)))
    assert events, "o servidor falso deveria ter respondido"
    assert run(p.probe()).reachable is True
    run(p.capabilities(MODEL))
    assert server.hosts == {"host.docker.internal:12345"}
    assert {(r.scheme, r.host, r.port) for r in server.requests} == {("http", "host.docker.internal", 12345)}
    run(p.aclose())


def test_the_real_client_with_a_custom_port_attempts_only_the_fixed_host_and_port(monkeypatch):
    monkeypatch.setenv("ALL_PROXY", "http://proxy.invalido.example:3128")
    deps = LLMDeps(vault=make_vault(None), notice_reader=None, ollama_port=12345)
    provider = build_provider(Settings(), deps)
    with network_guard(expected={"host.docker.internal"}) as guard:
        run(collect(provider.stream(request(), model=MODEL)))
        probe = run(provider.probe())
    guard.assert_only("host.docker.internal")
    assert {a.split(":")[1] for a in guard.attempts} == {"12345"}
    assert probe.reachable is False
    run(provider.aclose())
