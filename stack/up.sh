#!/bin/sh
# Sobe a infraestrutura local do artigo2md (Postgres, RabbitMQ, API do app e o gateway externo do chat).
#
# Uso:  sh stack/up.sh [--atualizar-imagens] [--management-panel]
#
# O painel de gestão do RabbitMQ NÃO é publicado por padrão (risco de DNS rebinding). Só com
# --management-panel o script acrescenta stack/compose.management.yaml e publica o painel em 127.0.0.1.
# Rodar `sh stack/up.sh` sem a opção sobre uma stack com o painel publicado recria o RabbitMQ sem ele.
#
# Roda de qualquer diretório. Valida o stack/.env ANTES de chamar o Docker e nunca imprime o valor
# de nenhuma credencial: as mensagens citam só o nome da variável.
#
# Credencial interna do gateway (ARTIGO2MD_GATEWAY_ENGINE_KEY): na primeira subida o script a gera (32 bytes aleatórios, 64
# hexadecimais, distinta do token do app), a acrescenta ao stack/.env com permissão 0600 e NUNCA a imprime nem a sobrescreve.
# Para rotacionar: apague a linha (ou troque o valor) em stack/.env e rode `sh stack/down.sh` e `sh stack/up.sh`; os dois
# serviços que a usam (`api` e `gateway`) são recriados com o valor novo. O token do túnel da Cloudflare NUNCA é gerado aqui.
#
# Ordem de implantação (page-provenance): atualize a imagem da API (--atualizar-imagens) ANTES de reiniciar o worker.
# O worker novo publica o mapa de páginas no evento `result`, que passa de 16384 bytes; uma API anterior
# descartaria esse evento. Worker antigo com API nova segue válido (campo opcional).
#
# Códigos de saída: 0 ok | 2 parâmetros inválidos | 3 Docker indisponível | 4 porta ocupada |
#                   5 serviço não ficou saudável.

set -u

STACK_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 1
ENV_FILE="$STACK_DIR/.env"
COMPOSE_FILE="$STACK_DIR/compose.yaml"
MANAGEMENT_FILE="$STACK_DIR/compose.management.yaml"
EXAMPLE_PASSWORD="troque-esta-senha"
API_IMAGE="artigo2md-api:local"
SERVICES="postgres rabbitmq api gateway"

say() { printf '%s\n' "$*"; }
fail() { code=$1; shift; printf '%s\n' "$*" >&2; exit "$code"; }

MANAGEMENT_PANEL=0

dc() {
    if [ "$MANAGEMENT_PANEL" = 1 ]; then
        docker compose --project-directory "$STACK_DIR" --env-file "$ENV_FILE" -f "$COMPOSE_FILE" -f "$MANAGEMENT_FILE" "$@"
    else
        docker compose --project-directory "$STACK_DIR" --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "$@"
    fi
}

# ── opções ───────────────────────────────────────────────────────────────────────
UPDATE_IMAGES=0
for arg in "$@"; do
    case $arg in
        --atualizar-imagens) UPDATE_IMAGES=1 ;;
        --management-panel) MANAGEMENT_PANEL=1 ;;
        *) fail 2 "Opção não reconhecida. Uso: sh stack/up.sh [--atualizar-imagens] [--management-panel]" ;;
    esac
done

# ── passo 1: stack/.env existe ───────────────────────────────────────────────────
[ -f "$ENV_FILE" ] || fail 2 "O arquivo stack/.env não existe. Crie-o com: cp stack/.env.example stack/.env (e preencha as senhas)."

# ── passo 2: leitura do .env (sem eval/source: nada do arquivo é executado) ──────
trim() { printf '%s' "$1" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//'; }

PAIRS=""
SEEN=""
while IFS= read -r raw || [ -n "$raw" ]; do
    line=$(trim "$raw")
    case $line in
        "" | "#"*) continue ;;
    esac
    case $line in
        "export "* | "export	"*) line=$(trim "${line#export}") ;;
    esac
    case $line in
        *=*) ;;
        *) continue ;;
    esac
    key=$(trim "${line%%=*}")
    value=$(trim "${line#*=}")
    case $value in
        \"*\") value=${value#\"}; value=${value%\"} ;;
        \'*\') value=${value#\'}; value=${value%\'} ;;
    esac
    case $key in
        "" | *[!A-Za-z0-9_]*) continue ;;
    esac
    case "
$SEEN
" in
        *"
$key
"*) fail 2 "A variável $key aparece mais de uma vez em stack/.env. Deixe só uma linha." ;;
    esac
    SEEN="$SEEN
$key"
    PAIRS="$PAIRS
$key=$value"
    case $value in
        *'$'*) fail 2 "O valor de $key em stack/.env contém o caractere \$, que o Compose interpretaria. Remova-o." ;;
    esac
done < "$ENV_FILE"

get_var() {
    printf '%s\n' "$PAIRS" | while IFS= read -r pair; do
        case $pair in
            "$1="*) printf '%s' "${pair#*=}"; break ;;
        esac
    done
}

has_var() {
    case "
$SEEN
" in
        *"
$1
"*) return 0 ;;
    esac
    return 1
}

if has_var POSTGRES_HOST_AUTH_METHOD; then
    fail 2 "POSTGRES_HOST_AUTH_METHOD não pode ser definida em stack/.env (poderia desligar a autenticação do Postgres). Remova a linha."
fi

# ── passo 2b: credenciais ────────────────────────────────────────────────────────
for name in POSTGRES_USER POSTGRES_DB RABBITMQ_DEFAULT_USER; do
    [ -n "$(get_var "$name")" ] || fail 2 "$name está vazia ou ausente: preencha no stack/.env."
done
for name in POSTGRES_PASSWORD RABBITMQ_DEFAULT_PASS; do
    pass=$(get_var "$name")
    [ -n "$pass" ] || fail 2 "$name está vazia ou ausente: preencha no stack/.env."
    [ "$pass" != "$EXAMPLE_PASSWORD" ] || fail 2 "$name ainda tem o valor de exemplo: preencha no stack/.env com uma senha própria."
    [ "${#pass}" -ge 12 ] || fail 2 "$name tem menos de 12 caracteres: preencha no stack/.env com uma senha maior."
done

# ── passo 2c: token do app (ARTIGO2MD_API_APP_TOKEN), opcional ───────────────────
# Ausente: o passo 4b o gera. Presente e preenchido: precisa ter 16 ou mais caracteres. Presente e vazio: o assistente
# fica desligado (a API responde 503 nas rotas dele) e o resto da API segue normal. O valor nunca é impresso.
if has_var ARTIGO2MD_API_APP_TOKEN; then
    APP_TOKEN_VALUE=$(get_var ARTIGO2MD_API_APP_TOKEN)
    if [ -n "$APP_TOKEN_VALUE" ] && [ "${#APP_TOKEN_VALUE}" -lt 16 ]; then
        fail 2 "ARTIGO2MD_API_APP_TOKEN tem menos de 16 caracteres: apague a linha (o up.sh gera um token) ou use um valor maior."
    fi
fi

# ── passo 2d: credencial interna do gateway (ARTIGO2MD_GATEWAY_ENGINE_KEY), opcional ─
# Ausente: o passo 4c a gera. Presente: precisa ter 16 ou mais caracteres e ser diferente do token do app (o gateway nunca
# pode ter o poder do token do app). O valor nunca é impresso.
if has_var ARTIGO2MD_GATEWAY_ENGINE_KEY; then
    ENGINE_KEY_VALUE=$(get_var ARTIGO2MD_GATEWAY_ENGINE_KEY)
    if [ "${#ENGINE_KEY_VALUE}" -lt 16 ]; then
        fail 2 "ARTIGO2MD_GATEWAY_ENGINE_KEY está vazia ou tem menos de 16 caracteres: apague a linha (o up.sh gera uma credencial) ou use um valor maior."
    fi
    if [ -n "${APP_TOKEN_VALUE:-}" ] && [ "$ENGINE_KEY_VALUE" = "$APP_TOKEN_VALUE" ]; then
        fail 2 "ARTIGO2MD_GATEWAY_ENGINE_KEY não pode ser igual a ARTIGO2MD_API_APP_TOKEN: apague a linha (o up.sh gera uma credencial) ou use outro valor."
    fi
fi

# ── passo 3: portas ──────────────────────────────────────────────────────────────
# A porta do painel só é exigida com --management-panel; sem a opção nada dela é validado.
PORT_VARS="ARTIGO2MD_POSTGRES_PORT ARTIGO2MD_RABBITMQ_PORT ARTIGO2MD_API_PORT"
[ "$MANAGEMENT_PANEL" = 1 ] && PORT_VARS="$PORT_VARS ARTIGO2MD_RABBITMQ_MANAGEMENT_PORT"
for name in $PORT_VARS; do
    port=$(get_var "$name")
    case $port in
        "" | *[!0-9]*) fail 2 "$name precisa ser um número de 1 a 65535 em stack/.env." ;;
    esac
    { [ "$port" -ge 1 ] && [ "$port" -le 65535 ]; } 2>/dev/null || fail 2 "$name precisa ser um número de 1 a 65535 em stack/.env."
done

# ── passo 3a: porta do Ollama (ARTIGO2MD_OLLAMA_PORT), opcional ──────────────────
# Ausente ou vazia: vale o padrão (11434). Preenchida: só a porta, um número de 1 a 65535 (nunca endereço).
if has_var ARTIGO2MD_OLLAMA_PORT; then
    ollama_port=$(get_var ARTIGO2MD_OLLAMA_PORT)
    if [ -n "$ollama_port" ]; then
        case $ollama_port in
            *[!0-9]*) fail 2 "ARTIGO2MD_OLLAMA_PORT precisa ser só um número de 1 a 65535 (a porta do Ollama, sem endereço) em stack/.env." ;;
        esac
        { [ "$ollama_port" -ge 1 ] && [ "$ollama_port" -le 65535 ]; } 2>/dev/null || fail 2 "ARTIGO2MD_OLLAMA_PORT precisa ser só um número de 1 a 65535 (a porta do Ollama, sem endereço) em stack/.env."
    fi
fi

# ── passo 3b: pasta de dados do app (ARTIGO2MD_DATA_DIR) ─────────────────────────
# Precisa ser um caminho absoluto, de uma pasta existente e já em forma canônica (igual a `pwd -P`):
# a API compara este caminho com o que os workers gravam, e uma diferença quebraria essa comparação.
DATA_DIR=$(get_var ARTIGO2MD_DATA_DIR)
[ -n "$DATA_DIR" ] || fail 2 "ARTIGO2MD_DATA_DIR está vazia ou ausente: preencha no stack/.env com o caminho absoluto da pasta de dados do app (o mesmo de 'artigo2md worker --data-dir')."
case $DATA_DIR in
    /*) ;;
    *) fail 2 "ARTIGO2MD_DATA_DIR precisa ser um caminho absoluto (começando por /) em stack/.env." ;;
esac
[ -e "$DATA_DIR" ] || fail 2 "ARTIGO2MD_DATA_DIR aponta para uma pasta que não existe: crie a pasta ou corrija o caminho em stack/.env."
[ -d "$DATA_DIR" ] || fail 2 "ARTIGO2MD_DATA_DIR precisa ser uma pasta, mas o caminho em stack/.env é de outro tipo de arquivo."
CANONICAL_DATA_DIR=$(CDPATH= cd -- "$DATA_DIR" 2>/dev/null && pwd -P) \
    || fail 2 "ARTIGO2MD_DATA_DIR não pôde ser aberta (permissão negada?): corrija o caminho em stack/.env."
[ "$CANONICAL_DATA_DIR" = "$DATA_DIR" ] \
    || fail 2 "ARTIGO2MD_DATA_DIR não está em forma canônica (tem link simbólico, '..', '.', barra repetida ou final). Use o caminho real: $CANONICAL_DATA_DIR"

# ── passo 4: Docker e Docker Compose ─────────────────────────────────────────────
# A saída de erro original destes comandos é descartada e trocada por mensagem em português.
if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
    fail 3 "Docker não está disponível. Instale o Docker ou abra o Docker Desktop (e espere ele iniciar) e tente de novo."
fi
if ! docker compose version >/dev/null 2>&1; then
    fail 3 "Docker Compose não está disponível. Instale o plugin 'docker compose' (ele acompanha o Docker Desktop) e tente de novo."
fi

# ── passo 4b: gerar o token do app quando ausente ────────────────────────────────
# Acrescenta ARTIGO2MD_API_APP_TOKEN ao stack/.env (permissão 0600 antes de gravar), sem imprimir o valor.
TOKEN_GENERATED=0
if ! has_var ARTIGO2MD_API_APP_TOKEN; then
    NEW_TOKEN=$(LC_ALL=C od -An -N32 -tx1 /dev/urandom 2>/dev/null | tr -d ' \n')
    [ "${#NEW_TOKEN}" -eq 64 ] || fail 2 "Não foi possível gerar o token do app (ARTIGO2MD_API_APP_TOKEN): /dev/urandom indisponível."
    chmod 600 "$ENV_FILE" 2>/dev/null || fail 2 "Não foi possível restringir a permissão de stack/.env (chmod 600) para gravar o token do app."
    if [ -s "$ENV_FILE" ] && [ "$(tail -c 1 "$ENV_FILE" | od -An -c | tr -d ' ')" != '\n' ]; then
        printf '\n' >> "$ENV_FILE" || fail 2 "Não foi possível gravar em stack/.env."
    fi
    printf 'ARTIGO2MD_API_APP_TOKEN=%s\n' "$NEW_TOKEN" >> "$ENV_FILE" || fail 2 "Não foi possível gravar em stack/.env."
    unset NEW_TOKEN
    TOKEN_GENERATED=1
    say "Token do app gerado e gravado em stack/.env (ARTIGO2MD_API_APP_TOKEN), com permissão 0600."
fi

# ── passo 4c: gerar a credencial interna do gateway quando ausente ───────────────
# Mesma técnica do token do app (32 bytes de /dev/urandom em hexadecimal), sem imprimir o valor e sem nunca sobrescrever.
KEY_GENERATED=0
if ! has_var ARTIGO2MD_GATEWAY_ENGINE_KEY; then
    NEW_KEY=$(LC_ALL=C od -An -N32 -tx1 /dev/urandom 2>/dev/null | tr -d ' \n')
    [ "${#NEW_KEY}" -eq 64 ] || fail 2 "Não foi possível gerar a credencial interna do gateway (ARTIGO2MD_GATEWAY_ENGINE_KEY): /dev/urandom indisponível."
    chmod 600 "$ENV_FILE" 2>/dev/null || fail 2 "Não foi possível restringir a permissão de stack/.env (chmod 600) para gravar a credencial interna do gateway."
    if [ -s "$ENV_FILE" ] && [ "$(tail -c 1 "$ENV_FILE" | od -An -c | tr -d ' ')" != '\n' ]; then
        printf '\n' >> "$ENV_FILE" || fail 2 "Não foi possível gravar em stack/.env."
    fi
    printf 'ARTIGO2MD_GATEWAY_ENGINE_KEY=%s\n' "$NEW_KEY" >> "$ENV_FILE" || fail 2 "Não foi possível gravar em stack/.env."
    unset NEW_KEY
    KEY_GENERATED=1
    say "Credencial interna do gateway gerada e gravada em stack/.env (ARTIGO2MD_GATEWAY_ENGINE_KEY), com permissão 0600."
fi

RUNNING=$(dc ps --status running --services 2>/dev/null)

is_running() {
    printf '%s\n' "$RUNNING" | grep -qx "$1"
}

if [ "$UPDATE_IMAGES" = 1 ]; then
    for svc in $SERVICES; do
        if is_running "$svc"; then
            fail 2 "A infraestrutura está no ar. Derrube-a com 'sh stack/down.sh' antes de usar --atualizar-imagens."
        fi
    done
fi

PANEL_URL="http://127.0.0.1:$(get_var ARTIGO2MD_RABBITMQ_MANAGEMENT_PORT)/"

# O painel está publicado agora? (consulta o Compose; qualquer falha ou porta 0 conta como "não publicado")
panel_published() {
    out=$(dc port rabbitmq 15672 2>/dev/null) || return 1
    num=${out##*:}
    case $num in
        "" | *[!0-9]*) return 1 ;;
    esac
    [ "$num" -gt 0 ]
}

print_panel_status() {
    if [ "$MANAGEMENT_PANEL" = 1 ]; then
        say "Painel do RabbitMQ: $PANEL_URL"
        say "Atenção: com o painel publicado, ele fica sem proteção contra DNS rebinding. Para fechá-lo, rode 'sh stack/up.sh' sem --management-panel ou 'sh stack/down.sh'."
    else
        say "Painel do RabbitMQ: não publicado (use --management-panel)"
    fi
}

# Tudo já rodando: nada a fazer (FR-015), mas só quando a publicação atual do painel bate com o modo
# pedido: sem a opção, um painel publicado não pode ficar aberto (o `up` recria o RabbitMQ sem ele).
ALL_RUNNING=1
for svc in $SERVICES; do
    is_running "$svc" || ALL_RUNNING=0
done
# Token ou credencial recém-gerados com tudo no ar: a API (e o gateway) precisam ser recriados para recebê-los, então não há atalho.
if [ "$ALL_RUNNING" = 1 ] && [ "$TOKEN_GENERATED" = 0 ] && [ "$KEY_GENERATED" = 0 ]; then
    if panel_published; then PANEL_NOW=1; else PANEL_NOW=0; fi
    if [ "$PANEL_NOW" = "$MANAGEMENT_PANEL" ]; then
        say "A infraestrutura já estava no ar."
        print_panel_status
        exit 0
    fi
fi

# ── passo 5: porta ocupada (só para serviços que ainda não estão rodando) ────────
port_busy() {
    nc -z -w 1 127.0.0.1 "$1" >/dev/null 2>&1
}

check_ports() {
    svc=$1
    shift
    is_running "$svc" && return 0
    for var in "$@"; do
        port=$(get_var "$var")
        if port_busy "$port"; then
            fail 4 "A porta $port já está em uso (serviço $svc). Troque $var em stack/.env ou libere a porta."
        fi
    done
}

if command -v nc >/dev/null 2>&1; then
    check_ports postgres ARTIGO2MD_POSTGRES_PORT
    check_ports rabbitmq ARTIGO2MD_RABBITMQ_PORT
    # Porta do painel: só com --management-panel e só se o painel ainda não está publicado por nós.
    if [ "$MANAGEMENT_PANEL" = 1 ] && ! panel_published; then
        mport=$(get_var ARTIGO2MD_RABBITMQ_MANAGEMENT_PORT)
        if port_busy "$mport"; then
            fail 4 "A porta $mport já está em uso (serviço rabbitmq, painel de gestão). Troque ARTIGO2MD_RABBITMQ_MANAGEMENT_PORT em stack/.env ou libere a porta."
        fi
    fi
    check_ports api ARTIGO2MD_API_PORT
else
    say "Aviso: o comando 'nc' não foi encontrado; a verificação de portas ocupadas foi pulada."
fi

# ── passo 6: subir ───────────────────────────────────────────────────────────────
if [ "$UPDATE_IMAGES" = 1 ]; then
    PULL="always"
    BUILD="--build"
elif docker image inspect "$API_IMAGE" >/dev/null 2>&1; then
    PULL="missing"
    BUILD="--no-build"
else
    PULL="missing"
    BUILD="--build"
fi

say "Subindo a infraestrutura (a primeira execução baixa as imagens e pode demorar)..."
# A saída do Docker Compose é exibida sem alteração: é o diagnóstico detalhado.
if ! dc up --detach --wait --wait-timeout 120 --pull "$PULL" "$BUILD"; then
    say "" >&2
    say "A infraestrutura não ficou saudável em até 120 segundos." >&2
    PROBLEMS=""
    for svc in $SERVICES; do
        # Estado e saúde conforme o Compose; serviço que não está "running" e saudável é o problema.
        info=$(dc ps --all --format '{{.Service}} {{.State}} {{.Health}}' 2>/dev/null | grep "^$svc " | head -n 1)
        case $info in
            "$svc running healthy" | "$svc running") ;;
            *) PROBLEMS="$PROBLEMS $svc" ;;
        esac
    done
    [ -n "$PROBLEMS" ] || PROBLEMS=" $SERVICES"
    for svc in $PROBLEMS; do
        say "Serviço com problema: $svc. Veja os registros com: docker compose -p artigo2md logs $svc" >&2
    done
    exit 5
fi

say ""
say "Infraestrutura no ar:"
for svc in $SERVICES; do
    say "  $svc: saudável"
done
print_panel_status
exit 0
