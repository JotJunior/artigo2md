"""Testes das funções do script `desktop/scripts/build-dmg.sh` (feature desktop-release, tarefa 6.1).

O script é carregado com `BUILD_DMG_SOURCE_ONLY=1` e cada função é exercitada isoladamente, sem
refazer o build completo (contrato `build:dmg`, cenários 3.4 a 3.6 do quickstart). A execução real
do build, com `hdiutil` e `codesign` sobre o `.dmg` verdadeiro, é a tarefa 6.2.
"""
from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "desktop" / "scripts" / "build-dmg.sh"


def run_fn(*call: str, path: str | None = None) -> subprocess.CompletedProcess[str]:
    env = {"BUILD_DMG_SOURCE_ONLY": "1", "PATH": path if path is not None else os.environ["PATH"]}
    return subprocess.run(
        ["/bin/sh", "-c", '. "$1"; shift; "$@"', "sh", str(SCRIPT), *call],
        capture_output=True, text=True, env=env, check=False,
    )


def make_volume(root: Path, *, extra_visible=(), extra_hidden=(), app=True, link=True) -> Path:
    if app:
        (root / "artigo2md.app" / "Contents").mkdir(parents=True)
    if link:
        (root / "Applications").symlink_to("/Applications")
    for name in extra_visible:
        (root / name).mkdir()
    for name in extra_hidden:
        (root / name).write_text("x")
    return root


def fake_tool(bin_dir: Path, name: str, exit_code: int) -> None:
    f = bin_dir / name
    f.write_text(f"#!/bin/sh\nexit {exit_code}\n")
    f.chmod(f.stat().st_mode | stat.S_IEXEC)


def test_script_has_strict_shell_flags_and_no_eval():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "set -eu" in text
    assert "eval " not in text
    assert "trap cleanup" in text
    assert "-readonly -nobrowse" in text


def test_arch_other_than_arm64_fails_in_portuguese():
    proc = run_fn("check_arch", "x86_64")

    assert proc.returncode != 0
    assert "Apple Silicon" in proc.stderr
    assert "x86_64" in proc.stderr


def test_arch_arm64_passes():
    assert run_fn("check_arch", "arm64").returncode == 0


def test_missing_tool_fails_naming_the_tool(tmp_path):
    proc = run_fn("check_tools", "ferramenta-que-nao-existe-xyz", path=str(tmp_path))

    assert proc.returncode != 0
    assert "ferramenta-que-nao-existe-xyz" in proc.stderr
    assert "desktop/README.md" in proc.stderr


def test_broken_signature_fails_without_printing_dmg_path_or_sha(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_tool(bin_dir, "codesign", 1)

    proc = run_fn("verify_signature", str(tmp_path / "x.app"), path=f"{bin_dir}:/usr/bin:/bin")

    assert proc.returncode != 0
    assert "assinatura" in proc.stderr
    assert ".dmg" not in proc.stdout and "SHA-256" not in proc.stdout


def test_valid_signature_passes(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_tool(bin_dir, "codesign", 0)

    assert run_fn("verify_signature", str(tmp_path / "x.app"), path=f"{bin_dir}:/usr/bin:/bin").returncode == 0


def test_old_dmgs_are_removed_and_exactly_one_new_is_required(tmp_path):
    dmg_dir = tmp_path / "dmg"
    dmg_dir.mkdir()
    (dmg_dir / "antigo.dmg").write_bytes(b"velho")
    (dmg_dir / "outro.txt").write_text("fica")

    assert run_fn("clean_old_dmgs", str(dmg_dir)).returncode == 0
    assert not (dmg_dir / "antigo.dmg").exists()
    assert (dmg_dir / "outro.txt").exists()

    sem_dmg = run_fn("select_new_dmg", str(dmg_dir))
    assert sem_dmg.returncode != 0 and "exatamente um .dmg" in sem_dmg.stderr

    (dmg_dir / "novo.dmg").write_bytes(b"novo")
    um = run_fn("select_new_dmg", str(dmg_dir))
    assert um.returncode == 0 and um.stdout.strip() == str(dmg_dir / "novo.dmg")

    (dmg_dir / "outro.dmg").write_bytes(b"outro")
    dois = run_fn("select_new_dmg", str(dmg_dir))
    assert dois.returncode != 0


def test_volume_with_only_app_and_drop_link_passes_and_lists_hidden(tmp_path):
    # `.VolumeIcon.icns` é a única entrada oculta observada no primeiro build real (research.md, H-9).
    vol = make_volume(tmp_path, extra_hidden=[".VolumeIcon.icns"])

    proc = run_fn("check_volume_contents", str(vol))

    assert proc.returncode == 0, proc.stderr
    assert "Entrada oculta no volume: .VolumeIcon.icns" in proc.stdout


def test_volume_with_unobserved_hidden_entry_fails(tmp_path):
    # SC-009: entradas ocultas são toleradas só as observadas (tarefa 7.3.2); `.DS_Store` não foi observado.
    vol = make_volume(tmp_path, extra_hidden=[".DS_Store"])

    proc = run_fn("check_volume_contents", str(vol))

    assert proc.returncode != 0
    assert "Entrada oculta no volume: .DS_Store" in proc.stdout
    assert ".DS_Store" in proc.stderr
    assert "não foi observada" in proc.stderr
    assert "TOLERATED_HIDDEN" in proc.stderr


def test_volume_with_extra_visible_entry_fails(tmp_path):
    vol = make_volume(tmp_path, extra_visible=["Documentos"])

    proc = run_fn("check_volume_contents", str(vol))

    assert proc.returncode != 0
    assert "Documentos" in proc.stderr


def test_volume_with_forbidden_names_fails_even_when_hidden(tmp_path):
    for name in ("stack", ".worker", "site-packages", ".venv"):
        sub = tmp_path / name.strip(".")
        sub.mkdir()
        vol = make_volume(sub, extra_hidden=[name] if name.startswith(".") else [], extra_visible=[] if name.startswith(".") else [name])

        proc = run_fn("check_volume_contents", str(vol))

        assert proc.returncode != 0, name
        assert name in proc.stderr


def test_volume_without_app_fails(tmp_path):
    vol = make_volume(tmp_path, app=False)

    proc = run_fn("check_volume_contents", str(vol))

    assert proc.returncode != 0
    assert ".app" in proc.stderr
