"""Disponibilidade do assistente (tarefa 4.3; FR-023, FR-024, FR-025; quickstart cenário 10)."""

from __future__ import annotations

import asyncio
import itertools
import json
from dataclasses import dataclass

import pytest
from fake_store import FakeStore
from llm_support import KEY, FakeNotice, make_vault

from artigo2md.llm import availability as av
from artigo2md.llm.availability import Availability, compute_availability
from artigo2md.llm.notice import NOTICE_VERSION
from artigo2md.store import errors as store_errors


@dataclass
class Settings:
    provider: str = "anthropic"
    remote_model: str = "claude-haiku-5-5"
    local_model: str | None = None


@dataclass
class Probe:
    reachable: bool = True
    models: tuple[str, ...] = ()
    version: str | None = "0.1"


class Loader:
    def __init__(self, settings=None, exc=None):
        self.settings, self.exc, self.calls = settings or Settings(), exc, 0

    async def __call__(self):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.settings


class Prober:
    def __init__(self, result=None, exc=None):
        self.result, self.exc, self.calls = result, exc, 0

    async def __call__(self):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.result


def run(*, settings=None, key=KEY, notice=None, probe=None, loader=None) -> Availability:
    return asyncio.run(
        compute_availability(
            load_settings=loader or Loader(settings), vault=make_vault(key),
            notice_reader=notice if notice is not None else FakeNotice(), probe=probe,
        )
    )


# --- Remoto: chave x aviso -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "key,accepted", list(itertools.product((KEY, None), (True, False)))
)
def test_remote_is_ready_only_with_key_and_accepted_notice(key, accepted):
    result = run(key=key, notice=FakeNotice(versions=[NOTICE_VERSION] if accepted else []))
    expected = []
    if key is None:
        expected.append("credential_not_delivered")
    if not accepted:
        expected.append("notice_not_accepted")
    assert result.provider == "anthropic"
    assert result.missing == tuple(expected)
    assert result.state == ("ready" if not expected else "unavailable")
    assert (result.credential_present, result.notice_accepted) == (key is not None, accepted)
    assert result.local_reachable is None and result.local_model_present is None  # sem sonda no remoto


def test_remote_never_probes_the_local_provider():
    prober = Prober(Probe(models=("llama3.1",)))
    result = run(probe=prober)
    assert result.ready and prober.calls == 0


def test_notice_read_error_means_not_accepted_without_failing():
    result = run(notice=FakeNotice(exc=store_errors.DatabaseUnavailableError("fora")))
    assert result.state == "unavailable" and result.missing == ("notice_not_accepted",)
    assert result.notice_accepted is False


def test_notice_reader_absent_means_not_accepted():
    result = asyncio.run(
        compute_availability(load_settings=Loader(), vault=make_vault(), notice_reader=None)
    )
    assert result.missing == ("notice_not_accepted",)


def test_messages_are_portuguese_and_describe_every_missing_item():
    result = run(key=None, notice=FakeNotice(versions=[]))
    assert result.message.startswith("Assistente indisponível.")
    assert av.MESSAGES["credential_not_delivered"] in result.message and av.MESSAGES["notice_not_accepted"] in result.message
    assert "abra o app" in av.MESSAGES["credential_not_delivered"]  # cobre "ausente" e "não entregue" (1.5)
    assert run().message == av.READY_MESSAGES["anthropic"]


# --- Local: sonda x modelo ------------------------------------------------------------------------------------------


def local(**kw) -> Settings:
    return Settings(provider="ollama", local_model=kw.get("model", "llama3.1"))


def test_local_ready_needs_reachable_probe_and_chosen_model_in_the_list():
    result = run(settings=local(), probe=Prober(Probe(models=("qwen3", "llama3.1"))), key=None, notice=FakeNotice(versions=[]))
    assert (result.provider, result.state, result.missing) == ("ollama", "ready", ())
    assert (result.local_reachable, result.local_model_present) == (True, True)
    assert result.message == av.READY_MESSAGES["ollama"]
    assert (result.credential_present, result.notice_accepted) == (False, False)  # remoto não é exigido no local


@pytest.mark.parametrize("settings,models", [
    (local(), ("qwen3",)), (local(), ()), (Settings(provider="ollama", local_model=None), ("llama3.1",)),
])
def test_local_reachable_without_the_chosen_model_is_not_ready(settings, models):
    result = run(settings=settings, probe=Prober(Probe(models=models)))
    assert (result.state, result.missing) == ("unavailable", ("local_provider_not_ready",))
    assert (result.local_reachable, result.local_model_present) == (True, False)


@pytest.mark.parametrize("prober", [
    Prober(Probe(reachable=False)), Prober(exc=OSError("sem rota")), Prober(exc=asyncio.TimeoutError()), Prober(None), None,
])
def test_local_unreachable_from_the_runtime_is_a_state_not_an_error(prober):
    result = run(settings=local(), probe=prober)
    assert (result.state, result.missing) == ("unavailable", ("local_provider_unreachable_from_runtime",))
    assert (result.local_reachable, result.local_model_present) == (False, False)
    assert "container" in result.message


# --- Nunca troca de provedor, nunca levanta --------------------------------------------------------------------------


def test_removed_key_with_remote_chosen_is_unavailable_and_does_not_fall_back_to_local():
    prober = Prober(Probe(models=("llama3.1",)))
    result = run(settings=Settings(provider="anthropic", local_model="llama3.1"), key=None, probe=prober)
    assert (result.provider, result.state, result.missing) == ("anthropic", "unavailable", ("credential_not_delivered",))
    assert prober.calls == 0


def test_unreadable_settings_is_a_state_with_the_default_provider():
    for exc in (store_errors.DatabaseUnavailableError("fora"), RuntimeError("x"), ValueError("lixo")):
        result = run(loader=Loader(exc=exc))
        assert (result.state, result.missing) == ("unavailable", ("settings_unreadable",))
        assert result.provider == "anthropic" and result.message.startswith("Assistente indisponível.")


def test_unknown_provider_in_settings_is_unreadable():
    result = run(settings=Settings(provider="openai"))
    assert result.missing == ("settings_unreadable",)


def test_missing_codes_are_the_documented_closed_set():
    assert set(av.MISSING_CODES) == {
        "credential_not_delivered", "notice_not_accepted", "local_provider_not_ready",
        "local_provider_unreachable_from_runtime", "settings_unreadable",
    }
    assert set(av.MESSAGES) == set(av.MISSING_CODES)


def test_to_json_matches_the_http_contract_and_never_carries_the_key():
    payload = run().to_json()
    assert list(payload) == ["provider", "state", "missing", "message", "remote", "local"]
    assert payload["remote"] == {"credential_present": True, "notice_accepted": True}
    assert payload["local"] == {"reachable": None, "model_present": None}
    assert KEY not in json.dumps(payload) and KEY[-4:] not in json.dumps(payload)
    assert "provider" in json.dumps(run(settings=local(), probe=Prober(Probe(models=("llama3.1",)))).to_json())


# --- Persistência da escolha (quickstart cenário 10) -----------------------------------------------------------------


def test_choice_persists_across_restarts_and_is_never_changed_by_availability():
    async def scenario():
        async with FakeStore() as store:
            await store.save_assistant_settings("ollama", "claude-haiku-5-5", "llama3.1")
            vault = make_vault(None)
            reader_calls = []

            class Reader:
                async def accepted_versions(self):
                    reader_calls.append(1)
                    return [a.notice_version for a in await store.list_notice_acceptances()]

            outcomes = []
            for probe in (Prober(Probe(reachable=False)), Prober(Probe(models=())), Prober(Probe(models=("llama3.1",)))):
                outcomes.append(await compute_availability(
                    load_settings=store.get_assistant_settings, vault=vault, notice_reader=Reader(), probe=probe))
                assert (await store.get_assistant_settings()).provider == "ollama"  # a escolha não mudou
            return outcomes

    outcomes = asyncio.run(scenario())
    assert [o.state for o in outcomes] == ["unavailable", "unavailable", "ready"]
    assert {o.provider for o in outcomes} == {"ollama"}


def test_notice_acceptance_flows_from_the_store_to_availability():
    async def scenario():
        async with FakeStore() as store:
            class Reader:
                async def accepted_versions(self):
                    return [a.notice_version for a in await store.list_notice_acceptances()]

            async def current():
                return await compute_availability(
                    load_settings=store.get_assistant_settings, vault=make_vault(), notice_reader=Reader())

            before = await current()
            await store.accept_notice(NOTICE_VERSION)
            after = await current()
            return before, after

    before, after = asyncio.run(scenario())
    assert before.missing == ("notice_not_accepted",) and after.ready


def test_failing_store_gives_unavailable_never_an_exception():
    async def scenario():
        async with FakeStore() as store:
            store.inject_failure("get_assistant_settings", store_errors.DatabaseUnavailableError("fora"))
            store.inject_failure("list_notice_acceptances", store_errors.DatabaseUnavailableError("fora"))

            class Reader:
                async def accepted_versions(self):
                    return [a.notice_version for a in await store.list_notice_acceptances()]

            return await compute_availability(
                load_settings=store.get_assistant_settings, vault=make_vault(), notice_reader=Reader())

    result = asyncio.run(scenario())
    assert (result.state, result.missing) == ("unavailable", ("settings_unreadable",))
    assert result.notice_accepted is False
