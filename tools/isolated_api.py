#!/usr/bin/env python3
"""API local para MEDIÇÃO contra a stack ISOLADA, com a topologia de indexação do escopo de teste (`document-index`).

Fora do pacote instalado: o código de produção não muda. A API serve só o índice `real` e, nesse escopo, publica e
consome pelos nomes reais de fila (`topology_for_scope("real")`). Para que o `embed-worker` rode com `--test-scope`
(filas `artigo2md.test.<token>.*`) mesmo assim, este script troca, SÓ NESTE PROCESSO, o objeto `REAL` do módulo de
topologia pelo do escopo de teste antes de criar a aplicação. Nada mais é alterado.

Isolamento (conferido antes de subir qualquer coisa): o arquivo de ambiente (`ARTIGO2MD_STACK_ENV`) precisa definir
portas de Postgres e RabbitMQ diferentes das da stack do operador (5432 e 5672) e a porta da API diferente da 8778;
variáveis de banco/broker herdadas do ambiente são removidas (o ambiente venceria o arquivo). Escuta só em 127.0.0.1.

    ARTIGO2MD_STACK_ENV=<env isolado> python tools/isolated_api.py --scope-token <token> --port <porta>
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

OPERATOR_PORTS = {"ARTIGO2MD_POSTGRES_PORT": 5432, "ARTIGO2MD_RABBITMQ_PORT": 5672, "ARTIGO2MD_API_PORT": 8778}
INHERITED_PREFIXES = ("ARTIGO2MD_", "POSTGRES_", "RABBITMQ_")
KEEP = ("ARTIGO2MD_STACK_ENV",)


def parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def check_isolation(values: dict[str, str], port: int) -> None:
    """Recusa (SystemExit) um arquivo de ambiente que aponte para a stack do operador."""
    for var, operator_port in OPERATOR_PORTS.items():
        if values.get(var, "") == "":
            raise SystemExit(f"Recusado: {var} não está no arquivo de ambiente isolado.")
        if values[var] == str(operator_port):
            raise SystemExit(f"Recusado: {var}={operator_port} é a porta da stack do operador.")
    if port == OPERATOR_PORTS["ARTIGO2MD_API_PORT"] or port in (OPERATOR_PORTS["ARTIGO2MD_POSTGRES_PORT"],
                                                                 OPERATOR_PORTS["ARTIGO2MD_RABBITMQ_PORT"]):
        raise SystemExit(f"Recusado: a porta {port} é de um serviço da stack do operador.")
    if values.get("ARTIGO2MD_DATA_DIR", "") == "":
        raise SystemExit("Recusado: ARTIGO2MD_DATA_DIR não está no arquivo de ambiente isolado.")


def clean_environment(environ: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in environ.items() if k in KEEP or not k.startswith(INHERITED_PREFIXES)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--scope-token", required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args(argv)
    env_path = os.environ.get("ARTIGO2MD_STACK_ENV", "").strip()
    if not env_path:
        raise SystemExit("Defina ARTIGO2MD_STACK_ENV com o arquivo de ambiente da stack ISOLADA.")
    values = parse_env_file(Path(env_path))
    check_isolation(values, args.port)
    cleaned = clean_environment(dict(os.environ))
    os.environ.clear()
    os.environ.update(cleaned)
    data_dir = values["ARTIGO2MD_DATA_DIR"]
    os.environ.update({"ARTIGO2MD_DATA_DIR_HOST": data_dir, "ARTIGO2MD_DATA_DIR_MOUNT": data_dir,
                       "ARTIGO2MD_RABBITMQ_HOST": "127.0.0.1", "ARTIGO2MD_POSTGRES_HOST": "127.0.0.1",
                       "HF_HUB_OFFLINE": "1"})
    from artigo2md.embedding import topology

    topology.REAL = topology.scoped_test_topology(args.scope_token)  # só neste processo (medição)
    import uvicorn

    from artigo2md.api.app import create_app

    uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
