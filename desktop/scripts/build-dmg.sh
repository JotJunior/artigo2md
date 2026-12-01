#!/bin/sh
# Gera o .dmg do app desktop (só o .app), verifica a assinatura ad hoc e imprime caminho, SHA-256 e commit.
# Contrato: docs/specs/desktop-release/contracts/build-dmg.md (feature desktop-release, FR-009, FR-010, FR-013).
# Uso: cd desktop && npm run build:dmg   (sem argumentos).
#
# Com BUILD_DMG_SOURCE_ONLY=1 o script só define as funções (usado pelos testes em tests/test_build_dmg.py).

set -eu

TARGET="aarch64-apple-darwin"
# Padrões de nome (PROPOSTA a validar no primeiro build real, tarefa 6.2): entrada do volume que aponta
# para stack, código do worker ou ambiente Python reprova o build (FR-013, SC-009).
FORBIDDEN_NAMES='stack|worker|site-packages|venv|python|compose'
# Entradas ocultas toleradas na raiz do volume: só as observadas num build real (SC-009; tarefa 7.3.2,
# research.md H-9). Separadas por espaço. Uma entrada nova só entra aqui depois de observada e registrada.
TOLERATED_HIDDEN='.VolumeIcon.icns'

erro() {
    printf 'Erro: %s\n' "$1" >&2
}

aviso() {
    printf 'Aviso: %s\n' "$1" >&2
}

# Confere a arquitetura: o .dmg só é gerado em Mac Apple Silicon. Argumento: saída de `uname -m`.
check_arch() {
    if [ "$1" != "arm64" ]; then
        erro "o .dmg só é gerado em Mac Apple Silicon (arm64); esta máquina é '$1'. Veja os pré-requisitos em desktop/README.md."
        return 1
    fi
}

# Confere as ferramentas no PATH. Argumentos: nomes das ferramentas.
check_tools() {
    for tool in "$@"; do
        if ! command -v "$tool" >/dev/null 2>&1; then
            erro "a ferramenta '$tool' não está no PATH. Veja os pré-requisitos em desktop/README.md (o cargo fica em ~/.cargo/bin: inclua-o no PATH)."
            return 1
        fi
    done
}

# Verifica a assinatura do .app como o Gatekeeper (FR-010). Argumento: caminho do .app.
# Em falha não imprime caminho nem SHA-256 de .dmg (cenário 3.6 do quickstart).
verify_signature() {
    if ! codesign --verify --deep --strict --verbose=2 "$1" >/dev/null 2>&1; then
        erro "a verificação de assinatura do app falhou (codesign --verify --deep --strict). O build foi reprovado: a assinatura ad hoc precisa estar válida."
        return 1
    fi
}

# Remove os .dmg antigos do diretório (artefato de build, não versionado). Argumento: diretório.
clean_old_dmgs() {
    if [ -d "$1" ]; then
        find "$1" -maxdepth 1 -type f -name '*.dmg' -exec rm -f {} +
    fi
}

# Exige exatamente um .dmg no diretório e imprime o caminho dele. Argumento: diretório.
select_new_dmg() {
    count=0
    found=""
    if [ -d "$1" ]; then
        for f in "$1"/*.dmg; do
            if [ -f "$f" ]; then
                count=$((count + 1))
                found="$f"
            fi
        done
    fi
    if [ "$count" -ne 1 ]; then
        erro "esperava exatamente um .dmg novo em '$1', mas encontrei $count. O build foi reprovado."
        return 1
    fi
    printf '%s\n' "$found"
}

# Regra de conteúdo do volume (FR-013, SC-009). Argumento: ponto de montagem.
# Reprova entrada visível além do app e do destino de arrastar (atalho para /Applications), entrada oculta
# fora de TOLERATED_HIDDEN e qualquer entrada, visível ou oculta, cujo nome aponte para stack, código do
# worker ou ambiente Python. Lista as entradas ocultas no stdout (H-9).
is_tolerated_hidden() {
    for tolerated in $TOLERATED_HIDDEN; do
        if [ "$1" = "$tolerated" ]; then
            return 0
        fi
    done
    return 1
}

check_volume_contents() {
    mnt="$1"
    apps=0
    status=0
    for entry in "$mnt"/* "$mnt"/.[!.]*; do
        [ -e "$entry" ] || [ -L "$entry" ] || continue
        name=$(basename "$entry")
        case "$name" in
            .*)
                printf 'Entrada oculta no volume: %s\n' "$name"
                if ! is_tolerated_hidden "$name"; then
                    erro "a entrada oculta '$name' na raiz do volume não foi observada em build anterior (SC-009). Confira o que a criou; se for do bundler, registre-a em research.md (H-9) e acrescente-a a TOLERATED_HIDDEN em desktop/scripts/build-dmg.sh."
                    status=1
                fi
                ;;
            *.app)
                apps=$((apps + 1))
                ;;
            *)
                if [ -L "$entry" ] && [ "$(readlink "$entry")" = "/Applications" ]; then
                    :
                else
                    erro "entrada visível inesperada na raiz do volume: '$name' (só o app e o destino de arrastar são permitidos)."
                    status=1
                fi
                ;;
        esac
        if printf '%s' "$name" | grep -Eiq "$FORBIDDEN_NAMES"; then
            erro "a entrada '$name' na raiz do volume aponta para stack, código do worker ou ambiente Python (FR-013)."
            status=1
        fi
    done
    if [ "$apps" -ne 1 ]; then
        erro "esperava exatamente um .app na raiz do volume, mas encontrei $apps."
        status=1
    fi
    return "$status"
}

main() {
    script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
    desktop_dir=$(dirname "$script_dir")
    repo_dir=$(dirname "$desktop_dir")
    bundle_dir="$desktop_dir/src-tauri/target/$TARGET/release/bundle"

    check_arch "$(uname -m)"
    check_tools npm cargo codesign hdiutil shasum git

    clean_old_dmgs "$bundle_dir/dmg"
    (cd "$desktop_dir" && tauri build --bundles app,dmg --target "$TARGET")

    (cd "$desktop_dir" && npm run verify:app)

    dmg=$(select_new_dmg "$bundle_dir/dmg")

    mnt=$(mktemp -d "${TMPDIR:-/tmp}/artigo2md-dmg.XXXXXX")
    attached=0
    # Desmonta sempre, mesmo em falha (S-5).
    cleanup() {
        if [ "$attached" -eq 1 ]; then
            hdiutil detach "$mnt" >/dev/null 2>&1 || hdiutil detach -force "$mnt" >/dev/null 2>&1 || true
        fi
        rmdir "$mnt" 2>/dev/null || true
    }
    trap cleanup EXIT INT TERM
    hdiutil attach "$dmg" -readonly -nobrowse -noautoopen -mountpoint "$mnt" >/dev/null
    attached=1

    check_volume_contents "$mnt"
    for app in "$mnt"/*.app; do
        verify_signature "$app"
    done

    cleanup
    attached=0
    trap - EXIT INT TERM

    sha=$(shasum -a 256 "$dmg" | awk '{print $1}')
    commit=$(git -C "$repo_dir" rev-parse HEAD)
    if [ -n "$(git -C "$repo_dir" status --porcelain)" ]; then
        aviso "há mudanças não commitadas; o commit abaixo não descreve o pacote."
    fi
    printf 'Caminho: %s\n' "$dmg"
    printf 'SHA-256: %s\n' "$sha"
    printf 'Commit: %s\n' "$commit"
}

if [ "${BUILD_DMG_SOURCE_ONLY:-0}" != "1" ]; then
    main "$@"
fi
