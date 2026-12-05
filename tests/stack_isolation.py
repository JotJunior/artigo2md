"""Guarda de isolamento dos testes que mexem no Docker (document-index, tarefa 11.4; FR-037, SC-010).

A stack REAL do operador é o projeto Compose `artigo2md` (volumes `artigo2md_pgdata` e `artigo2md_rabbitmqdata`,
rede `artigo2md_default`). `stack/compose.yaml` declara `name: artigo2md` e `stack/up.sh` não passa `-p`: qualquer
teste que chamasse `up.sh`/`down.sh` ou usasse esse projeto poderia trocar a imagem ou apagar o volume do banco real.

Por isso os testes de 11.4 só falam com o Docker por `IsolatedCompose`, que:

- FALHA FECHADO, antes de qualquer comando docker, se o projeto resolvido não for um nome descartável próprio
  (`artigo2md-it-<hex>`), se for `artigo2md`, ou se algum volume/rede/recurso do alvo for do operador;
- SEMPRE passa `-p <projeto isolado>` (precedência máxima do Compose), nunca depende de `name:` nem de variável de
  ambiente;
- nunca chama `stack/up.sh` nem `stack/down.sh`; recusa qualquer argumento que as cite;
- só usa `down` com `--volumes` DEPOIS de conferir de novo que o projeto é o isolado.

Nada aqui imprime credenciais: a senha só vive no arquivo de ambiente temporário (modo 600) e é mascarada na saída.

Extensão da tarefa 13.6 (block-014, dec-091), para os testes de stack anteriores à feature (`test_stack_integration`,
`test_api_integration`, `test_desktop_stack_integration`, `test_jobqueue_integration`, `test_api_assistant`):

- IMAGEM: a tag `artigo2md-api:local` é do operador. Os testes só constroem e usam uma tag própria do processo
  (`artigo2md-api:it-<hex>`, `PROCESS_IMAGE`); qualquer comando que cite a tag do operador é recusado; ao fim do processo
  só a tag exata criada aqui é removida (nunca `image prune`, nunca outra imagem);
- PORTAS: 5432, 5672, 8778 e 15672 são do operador; as portas de teste são sempre livres e nunca estas;
- SCRIPTS: `stack/up.sh` e `stack/down.sh` do repositório nunca rodam. Os testes DOS PRÓPRIOS scripts rodam uma CÓPIA
  dentro da pasta temporária do teste, com a tag da imagem trocada pela do teste, e só depois de o Compose, consultado
  nas mesmas condições (mesmo ambiente, sem `-p`), resolver o projeto isolado e volumes isolados (falha fechado);
- DOCKER CRU: `image rm/prune`, `volume rm/prune`, `network rm/prune` e `system prune` são recusados, e qualquer
  argumento que cite um recurso do operador também.
"""
from __future__ import annotations

import atexit
import re
import secrets
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

OPERATOR_PROJECT = "artigo2md"
OPERATOR_RESOURCES = frozenset({
    "artigo2md", "artigo2md_pgdata", "artigo2md_rabbitmqdata", "artigo2md_default",
    "artigo2md-postgres-1", "artigo2md-rabbitmq-1", "artigo2md-api-1",
})
ISOLATED_PATTERN = re.compile(r"^artigo2md-it-[a-z0-9]{6,32}$")
FORBIDDEN_SCRIPTS = ("up.sh", "down.sh")
OPERATOR_IMAGE = "artigo2md-api:local"
ISOLATED_IMAGE_PATTERN = re.compile(r"^artigo2md-api:it-[a-z0-9]{6,32}$")
OPERATOR_PORTS = frozenset({5432, 5672, 8778, 15672})
DESTRUCTIVE_DOCKER = frozenset({
    ("image", "rm"), ("image", "prune"), ("volume", "rm"), ("volume", "prune"), ("network", "rm"),
    ("network", "prune"), ("system", "prune"), ("container", "prune"), ("rmi",), ("builder", "prune"),
})
# Tag da imagem da API própria deste processo de teste (construída uma vez, removida ao fim; nunca `artigo2md-api:local`).
PROCESS_IMAGE = f"artigo2md-api:it-{secrets.token_hex(4)}"


class IsolationRefused(RuntimeError):
    """Recusa de tocar o Docker porque o alvo poderia ser a stack real do operador (nada foi executado)."""


def assert_isolated_project(project: str) -> str:
    """Valida o nome do projeto Compose do teste. Função pura: não chama o Docker."""
    if not isinstance(project, str) or project.strip() != project:
        raise IsolationRefused("Recusado: nome de projeto Compose inválido; nenhum comando docker foi executado.")
    if project == OPERATOR_PROJECT or project in OPERATOR_RESOURCES:
        raise IsolationRefused("Recusado: o alvo é a stack real do operador (projeto artigo2md); nada foi executado.")
    if ISOLATED_PATTERN.fullmatch(project) is None:
        raise IsolationRefused(
            "Recusado: o projeto do teste precisa se chamar artigo2md-it-<sufixo aleatório>; nada foi executado."
        )
    return project


def assert_resources_isolated(project: str, names: list[str]) -> None:
    """Todo volume/rede/container do alvo precisa pertencer ao projeto isolado e nunca ao operador."""
    assert_isolated_project(project)
    for name in names:
        if name in OPERATOR_RESOURCES:
            raise IsolationRefused("Recusado: o alvo inclui um recurso da stack real do operador; nada foi executado.")
        if not name.startswith(project):
            raise IsolationRefused("Recusado: o alvo inclui um recurso que não é do projeto isolado; nada foi executado.")


def assert_isolated_image(tag: str) -> str:
    """A única tag de imagem da API que os testes constroem/usam: `artigo2md-api:it-<hex>`; nunca a do operador."""
    if not isinstance(tag, str) or tag == OPERATOR_IMAGE or ISOLATED_IMAGE_PATTERN.fullmatch(tag) is None:
        raise IsolationRefused(
            "Recusado: a imagem do teste precisa se chamar artigo2md-api:it-<sufixo aleatório> (nunca a do operador); "
            "nada foi executado."
        )
    return tag


def assert_no_operator_ports(ports: Iterable[int]) -> None:
    """As portas padrão do operador (5432, 5672, 8778, 15672) nunca são usadas por teste."""
    for port in ports:
        if int(port) in OPERATOR_PORTS:
            raise IsolationRefused("Recusado: o teste usaria uma porta da stack real do operador; nada foi executado.")


def assert_safe_docker_argv(argv: Iterable[str]) -> None:
    """Comando cru (`docker ...`/`sh ...`) de um teste: sem remoção em massa e sem citar recurso do operador."""
    items = [str(a) for a in argv]
    if items and items[0] == "docker":
        words = [a for a in items[1:] if not a.startswith("-")][:2]
        for forbidden in DESTRUCTIVE_DOCKER:
            if tuple(words[:len(forbidden)]) == forbidden:
                raise IsolationRefused("Recusado: comando docker destrutivo fora do projeto isolado; nada foi executado.")
    for text in items:
        if text in OPERATOR_RESOURCES or text == OPERATOR_IMAGE or text.endswith("project=artigo2md"):
            raise IsolationRefused("Recusado: o comando cita um recurso da stack real do operador; nada foi executado.")
        if any(script in text for script in FORBIDDEN_SCRIPTS) and not Path(text).is_absolute():
            raise IsolationRefused("Recusado: os testes nunca chamam stack/up.sh nem stack/down.sh do repositório.")


def assert_script_copy(work: Path, script: Path, repo_root: Path) -> None:
    """Só a CÓPIA de `up.sh`/`down.sh` dentro da pasta temporária do teste pode rodar; nunca a do repositório."""
    real_script, real_work, real_repo = script.resolve(), work.resolve(), repo_root.resolve()
    if script.name not in FORBIDDEN_SCRIPTS:
        raise IsolationRefused("Recusado: só as cópias de up.sh e down.sh têm esta via; nada foi executado.")
    if real_work == real_repo or real_repo in real_work.parents or real_work in (real_repo / "stack").parents:
        raise IsolationRefused("Recusado: a pasta de trabalho do teste é (ou está dentro d)o repositório; nada foi executado.")
    if real_work not in real_script.parents or real_repo / "stack" in real_script.parents:
        raise IsolationRefused("Recusado: o script não é a cópia da pasta temporária do teste; nada foi executado.")
    if not real_script.is_file():
        raise IsolationRefused("Recusado: a cópia do script não existe; nada foi executado.")


def _code_lines(path: Path) -> list[str]:
    return [ln for ln in path.read_text(encoding="utf-8").splitlines() if not ln.lstrip().startswith("#")]


def pin_copy_to_test_image(stack_dir: Path, tag: str) -> None:
    """Na CÓPIA de `stack/`, troca a tag do operador pela do teste (compose.yaml e up.sh) e confere que não restou nenhuma
    linha de código com a tag do operador. O repositório nunca é alterado."""
    assert_isolated_image(tag)
    swaps = {"compose.yaml": ("image: " + OPERATOR_IMAGE, "image: " + tag),
             "up.sh": (f'API_IMAGE="{OPERATOR_IMAGE}"', f'API_IMAGE="{tag}"')}
    for name, (old, new) in swaps.items():
        path = stack_dir / name
        text = path.read_text(encoding="utf-8")
        if old not in text:
            raise IsolationRefused("Recusado: a cópia de stack/ não tem a linha da imagem esperada; nada foi executado.")
        path.write_text(text.replace(old, new), encoding="utf-8")
    for path in stack_dir.glob("*"):
        if path.suffix in (".yaml", ".sh") and any(OPERATOR_IMAGE in ln for ln in _code_lines(path)):
            raise IsolationRefused("Recusado: a cópia de stack/ ainda usa a tag da imagem do operador; nada foi executado.")


def confirm_env_resolution(project: str, env_file: Path, compose_files: tuple[Path, ...], env: dict[str, str],
                           cwd: Path, image: str | None = None) -> None:
    """Para scripts que NÃO recebem `-p`: lê (sem subir nada), no MESMO ambiente em que o script vai rodar, o projeto, os
    volumes e a imagem da API que o Compose resolve, e falha fechado se algum não for o isolado."""
    import json

    assert_isolated_project(project)
    if env.get("COMPOSE_PROJECT_NAME") != project:
        raise IsolationRefused("Recusado: o ambiente do teste não fixa o projeto isolado; nada foi iniciado.")
    files: list[str] = []
    for path in compose_files:
        files += ["-f", str(path)]
    result = subprocess.run(
        ["docker", "compose", "--env-file", str(env_file), *files, "config", "--format", "json"],
        capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env, cwd=cwd, timeout=120)
    if result.returncode != 0:
        raise IsolationRefused("Recusado: não foi possível resolver o projeto Compose; nada foi iniciado.")
    data = json.loads(result.stdout)
    if str(data.get("name", "")) != project:
        raise IsolationRefused("Recusado: o Compose resolveu um projeto diferente do isolado; nada foi iniciado.")
    assert_resources_isolated(project, [str(v.get("name", "")) for v in (data.get("volumes") or {}).values()])
    if image is not None:
        resolved = str(((data.get("services") or {}).get("api") or {}).get("image", ""))
        if resolved != image or resolved == OPERATOR_IMAGE:
            raise IsolationRefused("Recusado: a imagem da API resolvida não é a do teste; nada foi iniciado.")


_state = {"built": False}


def remove_process_image() -> None:
    """Remove SÓ a tag exata construída por este processo (nunca a do operador, nunca `prune`)."""
    if not _state["built"]:
        return
    _state["built"] = False
    assert_isolated_image(PROCESS_IMAGE)
    subprocess.run(["docker", "image", "rm", PROCESS_IMAGE], capture_output=True, stdin=subprocess.DEVNULL)


def ensure_process_image(compose: "IsolatedCompose") -> str:
    """Constrói UMA vez por processo a imagem da API do código atual com a tag própria do teste.

    Recusa se a tag já existir (não seria nossa) e registra a remoção da tag exata ao fim do processo."""
    assert_isolated_image(PROCESS_IMAGE)
    if _state["built"]:
        return PROCESS_IMAGE
    existing = subprocess.run(["docker", "image", "inspect", PROCESS_IMAGE], capture_output=True,
                              stdin=subprocess.DEVNULL)
    if existing.returncode == 0:
        raise IsolationRefused("Recusado: a tag do teste já existia antes (não foi criada por este processo).")
    result = compose.run("build", "api", timeout=1800)
    if result.returncode != 0:
        raise AssertionError(compose.show(result))
    _state["built"] = True
    atexit.register(remove_process_image)
    return PROCESS_IMAGE


def assert_safe_args(args: tuple[str, ...]) -> None:
    for arg in args:
        text = str(arg)
        if text == OPERATOR_IMAGE:
            raise IsolationRefused("Recusado: a imagem do operador nunca é usada pelos testes.")
        if any(script in text for script in FORBIDDEN_SCRIPTS):
            raise IsolationRefused("Recusado: os testes de imagem nunca chamam stack/up.sh nem stack/down.sh.")
        if text in ("-p", "--project-name"):
            raise IsolationRefused("Recusado: o projeto é fixado pelo wrapper; não o passe nos argumentos.")


@dataclass
class IsolatedCompose:
    """`docker compose -p <isolado> --env-file <env> -f <compose> [-f <override>] ...` com guarda antes de tudo."""

    project: str
    env_file: Path
    compose_files: tuple[Path, ...]
    secrets: tuple[str, ...] = ()
    log: list[tuple[str, ...]] = field(default_factory=list)  # comandos montados, para os testes da guarda
    env: dict[str, str] | None = None  # ambiente do subprocesso (None = herdado)
    cwd: Path | None = None

    def __post_init__(self) -> None:
        assert_isolated_project(self.project)
        for volume in (f"{self.project}_pgdata", f"{self.project}_rabbitmqdata"):
            assert_resources_isolated(self.project, [volume])

    def command(self, *args: str) -> list[str]:
        assert_isolated_project(self.project)
        assert_safe_args(args)
        files: list[str] = []
        for path in self.compose_files:
            files += ["-f", str(path)]
        return ["docker", "compose", "-p", self.project, "--env-file", str(self.env_file), *files, *args]

    def run(self, *args: str, timeout: int = 300) -> subprocess.CompletedProcess[str]:
        command = self.command(*args)
        self.log.append(tuple(command))
        return subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout,
                              env=self.env, cwd=self.cwd)

    def mask(self, text: str) -> str:
        for secret in self.secrets:
            if secret:
                text = text.replace(secret, "***")
        return text

    def show(self, result: subprocess.CompletedProcess[str]) -> str:
        return self.mask(f"rc={result.returncode}\n{result.stdout[-1200:]}\n{result.stderr[-1200:]}")

    def labelled(self, kind: str) -> list[str]:
        """Containers (`ps`) ou volumes do projeto, pelo rótulo do Compose."""
        label = f"label=com.docker.compose.project={self.project}"
        command = ["docker", "ps", "--all", "--quiet", "--filter", label] if kind == "containers" else [
            "docker", "volume", "ls", "--quiet", "--filter", label]
        return sorted(subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.split())

    def resolved_project(self) -> tuple[str, list[str]]:
        """Lê (sem subir nada) o nome e os volumes que o Compose RESOLVE; o chamador confere antes do primeiro `up`."""
        import json

        result = self.run("config", "--format", "json")
        if result.returncode != 0:
            raise IsolationRefused("Recusado: não foi possível resolver o projeto Compose; nada foi iniciado.")
        data = json.loads(result.stdout)
        volumes = [str(v.get("name", "")) for v in (data.get("volumes") or {}).values()]
        return str(data.get("name", "")), volumes

    def confirm_resolution(self) -> None:
        """Falha fechado se o Compose resolveu outro projeto ou volumes que não são do isolado (antes de `up`)."""
        name, volumes = self.resolved_project()
        if name != self.project:
            raise IsolationRefused("Recusado: o Compose resolveu um projeto diferente do isolado; nada foi iniciado.")
        assert_resources_isolated(self.project, volumes)

    def teardown(self) -> None:
        """`down --volumes` SÓ do projeto isolado (reconferido), e confere que nada sobrou."""
        assert_isolated_project(self.project)
        self.run("down", "--volumes", "--remove-orphans")
        left = self.labelled("containers") + self.labelled("volumes")
        assert not left, f"recursos de teste órfãos: {left}"
