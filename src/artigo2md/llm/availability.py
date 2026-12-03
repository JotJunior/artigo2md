"""Disponibilidade do assistente: estado calculado, nunca exceção (FR-023, FR-024, FR-025; data-model Availability).

Combina o provedor escolhido (configurações), o cofre da chave, o aceite do aviso e a sonda do Ollama. Regras:

- "indisponível" é um ESTADO (`state="unavailable"` com `missing` e `message`); este módulo nunca levanta por falta de
  chave, de aceite, de Ollama ou de configuração legível, e nunca devolve erro HTTP (FR-024);
- nunca troca de provedor sozinho (FR-025): chave removida com o remoto escolhido fica indisponível, sem passar ao local;
- `credential_not_delivered` cobre "chave ausente" e "chave não entregue à API" (tarefa 1.5): a API só sabe se tem a
  chave em memória; quem distingue as duas situações é o app, pelo Keychain (`assistant_key_status`);
- só a sonda do Ollama faz E/S de rede, e só quando o provedor local é o escolhido; nada aqui toca em conversão,
  índice ou busca;
- nunca lê nem devolve a chave: só `present` do cofre.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from .credentials import CredentialVault
from .notice import NoticeReader, is_notice_accepted

if TYPE_CHECKING:
    from .ollama import LocalProviderProbe

log = logging.getLogger("artigo2md.llm")

# Códigos de `missing` (data-model, Availability).
CREDENTIAL_NOT_DELIVERED = "credential_not_delivered"
NOTICE_NOT_ACCEPTED = "notice_not_accepted"
LOCAL_PROVIDER_NOT_READY = "local_provider_not_ready"
LOCAL_PROVIDER_UNREACHABLE = "local_provider_unreachable_from_runtime"
SETTINGS_UNREADABLE = "settings_unreadable"
MISSING_CODES = (
    CREDENTIAL_NOT_DELIVERED,
    NOTICE_NOT_ACCEPTED,
    LOCAL_PROVIDER_NOT_READY,
    LOCAL_PROVIDER_UNREACHABLE,
    SETTINGS_UNREADABLE,
)

# Provedor informado quando a escolha persistida não pode ser lida: o padrão documentado (FR-025), sem afirmar escolha.
DEFAULT_PROVIDER = "anthropic"

MESSAGES: dict[str, str] = {
    CREDENTIAL_NOT_DELIVERED: (
        "A chave da Anthropic não está disponível na API: cadastre a chave no app ou, se ela já estiver cadastrada, "
        "abra o app para entregá-la de novo."
    ),
    NOTICE_NOT_ACCEPTED: "O aviso sobre o envio de dados à Anthropic ainda não foi aceito.",
    LOCAL_PROVIDER_UNREACHABLE: (
        "A API não consegue falar com o Ollama a partir do container: confira se o Ollama está em execução, se a "
        "porta em Configurações é a dele e se o runtime de containers a alcança."
    ),
    LOCAL_PROVIDER_NOT_READY: (
        "O Ollama responde, mas o modelo local escolhido não está instalado ou nenhum modelo local foi escolhido."
    ),
    SETTINGS_UNREADABLE: "Não foi possível ler as configurações do assistente; tente de novo em instantes.",
}
READY_MESSAGES = {
    "anthropic": "Assistente pronto, usando o provedor remoto (Anthropic).",
    "ollama": "Assistente pronto, usando o provedor local (Ollama).",
}

SettingsLoader = Callable[[], Awaitable[Any]]
Probe = Callable[[], Awaitable["LocalProviderProbe"]]


@dataclass(frozen=True)
class Availability:
    """Resultado de `compute_availability`. `local_*` é `None` quando a sonda não foi feita (provedor remoto)."""

    provider: str
    state: str  # "ready" | "unavailable"
    missing: tuple[str, ...]
    message: str
    credential_present: bool
    notice_accepted: bool
    local_reachable: bool | None = None
    local_model_present: bool | None = None

    @property
    def ready(self) -> bool:
        return self.state == "ready"

    def to_json(self) -> dict[str, Any]:
        """Forma de `GET /v1/assistant/availability` (contracts/assistant-http.md). Nunca contém a chave."""
        return {
            "provider": self.provider,
            "state": self.state,
            "missing": list(self.missing),
            "message": self.message,
            "remote": {"credential_present": self.credential_present, "notice_accepted": self.notice_accepted},
            "local": {"reachable": self.local_reachable, "model_present": self.local_model_present},
        }


def _unavailable_message(missing: tuple[str, ...]) -> str:
    return "Assistente indisponível. " + " ".join(MESSAGES[code] for code in missing)


async def _safe_probe(probe: Probe | None) -> "LocalProviderProbe | None":
    """Sonda do Ollama; qualquer falha é "inalcançável" (`None`), nunca exceção."""
    if probe is None:
        return None
    try:
        result = await probe()
    except Exception as exc:  # noqa: BLE001 - indisponível é estado, não erro (FR-024)
        log.warning("sonda do provedor local falhou (%s); tratado como inalcançável", type(exc).__name__)
        return None
    return result if getattr(result, "reachable", False) is True else None


async def compute_availability(
    *,
    load_settings: SettingsLoader,
    vault: CredentialVault,
    notice_reader: NoticeReader | None,
    probe: Probe | None = None,
) -> Availability:
    """Calcula a disponibilidade. Nunca levanta; nunca troca de provedor; nunca expõe a chave."""
    credential_present = vault.status().present
    notice_accepted = await is_notice_accepted(notice_reader)  # fail-closed: erro de leitura é "não aceito"

    try:
        settings = await load_settings()
        provider = str(getattr(settings.provider, "value", settings.provider))
        local_model = settings.local_model
        if provider not in ("anthropic", "ollama"):
            raise ValueError("provedor desconhecido")
    except Exception as exc:  # noqa: BLE001 - configuração ilegível é estado (`settings_unreadable`)
        log.warning("leitura das configurações do assistente falhou (%s)", type(exc).__name__)
        missing = (SETTINGS_UNREADABLE,)
        return Availability(
            provider=DEFAULT_PROVIDER, state="unavailable", missing=missing,
            message=_unavailable_message(missing), credential_present=credential_present,
            notice_accepted=notice_accepted,
        )

    if provider == "anthropic":
        missing_remote = []
        if not credential_present:
            missing_remote.append(CREDENTIAL_NOT_DELIVERED)
        if not notice_accepted:
            missing_remote.append(NOTICE_NOT_ACCEPTED)
        missing = tuple(missing_remote)
        return Availability(
            provider=provider, state="unavailable" if missing else "ready", missing=missing,
            message=_unavailable_message(missing) if missing else READY_MESSAGES[provider],
            credential_present=credential_present, notice_accepted=notice_accepted,
        )

    # Provedor local escolhido: pronto ⇔ sonda alcançável e modelo local escolhido presente na lista.
    probed = await _safe_probe(probe)
    if probed is None:
        missing = (LOCAL_PROVIDER_UNREACHABLE,)
        reachable, model_present = False, False
    else:
        models = tuple(getattr(probed, "models", ()) or ())
        reachable = True
        model_present = bool(local_model) and local_model in models
        missing = () if model_present else (LOCAL_PROVIDER_NOT_READY,)
    return Availability(
        provider=provider, state="unavailable" if missing else "ready", missing=missing,
        message=_unavailable_message(missing) if missing else READY_MESSAGES[provider],
        credential_present=credential_present, notice_accepted=notice_accepted,
        local_reachable=reachable, local_model_present=model_present,
    )
