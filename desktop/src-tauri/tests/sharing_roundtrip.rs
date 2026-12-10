//! Roundtrip do compartilhamento (borda Rust <-> API do gateway) contra a API REAL em container (desktop-sharing, tarefa 8.3;
//! FR-040; quickstart, cenário 10; pesquisa, Decision 6 e risco R2).
//!
//! Atrás de `ARTIGO2MD_STACK=1` E `ARTIGO2MD_DB_TESTS=1`: sem as duas variáveis os testes são pulados (passam sem tocar a
//! rede). Com elas, NUNCA falam com a stack do operador: exigem uma stack isolada, o projeto Compose `artigo2md-it-<hex>`,
//! subida pelo teste Python `tests/test_sharing_desktop_roundtrip.py`, que usa `tests/stack_isolation.py` (nunca
//! `stack/up.sh`/`down.sh`, a imagem `artigo2md-api:local` nem as portas 5432, 5672, 8778 e 15672) e NUNCA sobe o perfil
//! `tunnel`. É esse teste Python que roda este arquivo, com o ambiente abaixo.
//!
//! Variáveis lidas (todas do ambiente do próprio teste):
//! - `ARTIGO2MD_STACK=1` e `ARTIGO2MD_DB_TESTS=1`: ligam os testes;
//! - `ARTIGO2MD_SHARING_ROUNDTRIP_PORT`: porta da API ISOLADA no host (obrigatória; nunca 8778, 5432, 5672 nem 15672);
//! - `ARTIGO2MD_SHARING_ROUNDTRIP_TOKEN`: token do app daquela stack;
//! - `ARTIGO2MD_SHARING_ROUNDTRIP_PROJECT_ID`: projeto do escopo dos tokens emitidos;
//! - `ARTIGO2MD_SHARING_ROUNDTRIP_RECORDS_TOKEN_ID`: id de um token (emitido pelo teste Python) que já tem registros de
//!   acesso, feitos por uma chamada real ao gateway;
//! - `ARTIGO2MD_SHARING_ROUNDTRIP_EXPIRES_AT`: validade ISO-8601 (com fuso) dos tokens emitidos pelo teste, dentro do máximo da API;
//! - `ARTIGO2MD_SHARING_ROUNDTRIP_ENV_COPY` e `ARTIGO2MD_SHARING_ROUNDTRIP_SPACED_PATH`: cópia do `.env` do projeto isolado
//!   e um caminho de arquivo de teste com espaço, para a gravação de `ARTIGO2MD_TUNNEL_TOKEN_FILE` (R2).
//!
//! Contrato: `docs/specs/chat-gateway/contracts/gateway-local-http.md`; cada resposta é desserializada nos tipos de
//! `api_client::gateway` e os nomes de campo são conferidos contra a lista do contrato. Divergência de forma reprova:
//! corrija a partir do código da API, nunca ao "esperado".

use std::collections::BTreeSet;
use std::fs;
use std::path::PathBuf;

use artigo2md_desktop_lib::api_client::gateway::{GatewayToken, IssueTokenBody};
use artigo2md_desktop_lib::api_client::ApiClient;
use artigo2md_desktop_lib::sharing::token_file::{self, TokenFileStatus};
use artigo2md_desktop_lib::stack::env_file::{self, EnvEdits};
use artigo2md_desktop_lib::stack::secret::{Masker, Secret};
use serde_json::Value;

/// Portas da stack do operador: nunca são alvo de um teste (CLAUDE.md, regras de testes com Docker).
const OPERATOR_PORTS: [u16; 4] = [5432, 5672, 8778, 15672];

/// Campos de `GatewayToken` (contrato, "Representação `GatewayToken`").
const TOKEN_KEYS: [&str; 14] = [
    "id",
    "label",
    "project_ids",
    "expires_at",
    "cost_cap_usd",
    "state",
    "computed_usd",
    "unpriced_responses",
    "unpriced_limit",
    "local_zero_responses",
    "blocked_reason",
    "created_at",
    "revoked_at",
    "last_used_at",
];

/// Campos de cada registro de acesso (contrato, `GET .../access-records`).
const RECORD_KEYS: [&str; 9] = [
    "id",
    "occurred_at",
    "method",
    "route",
    "status",
    "outcome",
    "origin",
    "occurrences",
    "source",
];

fn enabled() -> bool {
    std::env::var("ARTIGO2MD_STACK").as_deref() == Ok("1")
        && std::env::var("ARTIGO2MD_DB_TESTS").as_deref() == Ok("1")
}

fn env(name: &str) -> String {
    std::env::var(name).unwrap_or_else(|_| {
        panic!("{name} não definida: este teste só roda pelo teste Python da stack isolada (tests/test_sharing_desktop_roundtrip.py)")
    })
}

/// Porta da API isolada; recusa qualquer porta da stack do operador antes de abrir uma conexão.
fn isolated_port() -> u16 {
    let port: u16 = env("ARTIGO2MD_SHARING_ROUNDTRIP_PORT")
        .parse()
        .expect("porta inválida");
    assert!(
        !OPERATOR_PORTS.contains(&port),
        "recusado: a porta {port} é da stack do operador"
    );
    port
}

fn keys(value: &Value) -> BTreeSet<String> {
    value.as_object().expect("objeto").keys().cloned().collect()
}

fn expected(names: &[&str]) -> BTreeSet<String> {
    names.iter().map(|n| (*n).to_string()).collect()
}

/// Os nomes de campo de um `GatewayToken` são exatamente os do contrato (nada a mais, nada a menos).
fn assert_token_shape(token: &GatewayToken) {
    let value = serde_json::to_value(token).expect("serializável");
    assert_eq!(
        keys(&value),
        expected(&TOKEN_KEYS),
        "campos do GatewayToken"
    );
}

/// Validade dos tokens do teste: vem do teste Python (dentro da validade máxima da API da stack isolada), nunca calculada aqui.
fn expiry() -> String {
    env("ARTIGO2MD_SHARING_ROUNDTRIP_EXPIRES_AT")
}

fn body(project: i64, label: &str) -> IssueTokenBody {
    IssueTokenBody {
        label: label.to_string(),
        project_ids: vec![project],
        expires_at: expiry(),
        cost_cap_usd: "1.50".to_string(),
    }
}

#[test]
fn issue_list_revoke_revoke_all_and_records_roundtrip() {
    if !enabled() {
        eprintln!("pulado: defina ARTIGO2MD_STACK=1 e ARTIGO2MD_DB_TESTS=1 (stack isolada, ver tests/test_sharing_desktop_roundtrip.py)");
        return;
    }
    tauri::async_runtime::block_on(async {
        let port = isolated_port();
        let app_token = Secret::new(env("ARTIGO2MD_SHARING_ROUNDTRIP_TOKEN"));
        let project: i64 = env("ARTIGO2MD_SHARING_ROUNDTRIP_PROJECT_ID")
            .parse()
            .expect("id do projeto");
        let records_token_id: u64 = env("ARTIGO2MD_SHARING_ROUNDTRIP_RECORDS_TOKEN_ID")
            .parse()
            .expect("id do token dos registros");
        let client = ApiClient::new(port).expect("ApiClient");
        let mut masker = Masker::new();

        // Emitir: o valor existe só nesta resposta; o `GatewayToken` não o traz e tem os campos do contrato.
        let issued = client
            .issue_gateway_token(&app_token, &body(project, "roundtrip do app"), &mut masker)
            .await
            .expect("emitir");
        assert!(
            issued.token.starts_with("a2m_gw_"),
            "formato do valor emitido"
        );
        assert_token_shape(&issued.gateway_token);
        assert_eq!(issued.gateway_token.label, "roundtrip do app");
        assert_eq!(issued.gateway_token.project_ids, vec![project]);
        assert_eq!(issued.gateway_token.state, "active");
        assert_eq!(issued.gateway_token.cost_cap_usd, "1.50");
        let issued_json = serde_json::to_string(&issued.gateway_token).unwrap();
        assert!(
            !issued_json.contains(&issued.token),
            "o GatewayToken não pode trazer o valor"
        );
        // O `Debug` nunca mostra o valor.
        assert!(!format!("{issued:?}").contains(&issued.token));
        let value = issued.token.clone();
        let id = issued.gateway_token.id as u64;

        // Listar: o token emitido aparece, sem o valor, com os campos do contrato.
        let listed = client
            .list_gateway_tokens(&app_token, 100, 0)
            .await
            .expect("listar");
        let found = listed
            .tokens
            .iter()
            .find(|t| t.id as u64 == id)
            .expect("token fora da lista");
        assert_token_shape(found);
        assert!(
            !serde_json::to_string(&listed).unwrap().contains(&value),
            "a listagem não pode trazer o valor de nenhum token"
        );
        assert_eq!(
            listed.tokens.first().map(|t| t.id),
            listed.tokens.iter().map(|t| t.id).max(),
            "do mais recente ao mais antigo"
        );
        assert_eq!(
            client
                .list_all_gateway_tokens(&app_token)
                .await
                .expect("todas as páginas")
                .iter()
                .filter(|t| t.id as u64 == id)
                .count(),
            1
        );

        // Revogar: `token` + `cancelled_generations`, estado revogado; repetir é idempotente.
        let revoked = client
            .revoke_gateway_token(&app_token, id)
            .await
            .expect("revogar");
        assert_token_shape(&revoked.token);
        assert_eq!(revoked.token.state, "revoked");
        assert!(revoked.token.revoked_at.is_some());
        assert!(revoked.cancelled_generations >= 0);
        let again = client
            .revoke_gateway_token(&app_token, id)
            .await
            .expect("revogar de novo");
        assert_eq!(again.token.state, "revoked");
        let raw_result = serde_json::to_value(&revoked).unwrap();
        assert_eq!(
            keys(&raw_result),
            expected(&["token", "cancelled_generations"])
        );

        // Registros: o token do teste Python já tem acessos reais; ler, conferir os campos, apagar e conferir o vazio.
        let page = client
            .list_access_records(&app_token, records_token_id, 100, 0)
            .await
            .expect("ler registros");
        assert_token_shape(&page.token);
        assert_eq!(page.token.id as u64, records_token_id);
        assert!(
            !page.access_records.is_empty(),
            "o teste Python fez ao menos um acesso real com este token"
        );
        for record in &page.access_records {
            let value = serde_json::to_value(record).unwrap();
            assert_eq!(keys(&value), expected(&RECORD_KEYS), "campos do registro");
            assert!(
                record.source == "api" || record.source == "gateway",
                "source do contrato: {}",
                record.source
            );
        }
        let page_json = serde_json::to_string(&page).unwrap();
        assert!(!page_json.contains("a2m_gw_"), "registro nunca traz token");
        assert!(!page_json.to_lowercase().contains("authorization"));
        client
            .clear_access_records(&app_token, records_token_id)
            .await
            .expect("apagar registros");
        client
            .clear_access_records(&app_token, records_token_id)
            .await
            .expect("apagar de novo é idempotente");
        let empty = client
            .list_access_records(&app_token, records_token_id, 100, 0)
            .await
            .expect("ler depois de apagar");
        assert!(empty.access_records.is_empty(), "registros apagados");
        assert_eq!(
            empty.token.state, page.token.state,
            "apagar registros não toca o token"
        );

        // Revogar todos: as contagens vêm da resposta e batem com os tokens ativos de antes.
        for n in 0..2 {
            client
                .issue_gateway_token(
                    &app_token,
                    &body(project, &format!("para revogar {n}")),
                    &mut masker,
                )
                .await
                .expect("emitir para revogar");
        }
        let active_before = client
            .list_all_gateway_tokens(&app_token)
            .await
            .expect("listar antes")
            .iter()
            .filter(|t| t.state == "active")
            .count() as i64;
        assert!(active_before >= 2);
        let all = client
            .revoke_all_gateway_tokens(&app_token)
            .await
            .expect("revogar todos");
        assert_eq!(all.revoked_tokens, active_before, "revoked_tokens");
        assert!(all.cancelled_generations >= 0);
        assert_eq!(
            keys(&serde_json::to_value(&all).unwrap()),
            expected(&["revoked_tokens", "cancelled_generations"])
        );
        assert!(client
            .list_all_gateway_tokens(&app_token)
            .await
            .expect("listar depois")
            .iter()
            .all(|t| t.state != "active"));
        let none_left = client
            .revoke_all_gateway_tokens(&app_token)
            .await
            .expect("revogar todos de novo");
        assert_eq!(none_left.revoked_tokens, 0);
    });
}

/// R2 (pesquisa, Decision 6): o caminho com espaço é gravado em `ARTIGO2MD_TUNNEL_TOKEN_FILE` pelo editor do app, passa pela
/// validação do app e o Python confere, com `--profile tunnel config`, que o `source` do bind sai igual ao caminho gravado.
/// Este teste só grava na CÓPIA do `.env` do projeto isolado (nunca no `.env` do usuário) e nunca lê o conteúdo do arquivo.
#[test]
fn a_spaced_token_path_is_written_to_the_env_copy_and_passes_the_app_validation() {
    if !enabled() {
        eprintln!("pulado: defina ARTIGO2MD_STACK=1 e ARTIGO2MD_DB_TESTS=1");
        return;
    }
    let env_copy = PathBuf::from(env("ARTIGO2MD_SHARING_ROUNDTRIP_ENV_COPY"));
    let spaced = env("ARTIGO2MD_SHARING_ROUNDTRIP_SPACED_PATH");
    assert!(
        spaced.contains(' '),
        "o caminho de teste precisa ter espaço"
    );
    assert!(
        env_copy.to_string_lossy().contains("artigo2md-it-")
            || env_copy.to_string_lossy().contains("stack-it"),
        "recusado: a cópia do .env não é de um projeto isolado: {}",
        env_copy.display()
    );

    // O app aceita o caminho (arquivo comum, 0600, fora do repositório).
    let home = PathBuf::from(std::env::var("HOME").expect("HOME"));
    let check = token_file::validate(&spaced, &home, None);
    assert_eq!(check.status, TokenFileStatus::Ok, "validação do app");

    // O editor do app grava o caminho como registrado, sem aspas nem escape.
    let outcome = env_file::edit(
        &env_copy,
        &EnvEdits {
            tunnel_token_file: Some(spaced.clone()),
            ..EnvEdits::default()
        },
    )
    .expect("gravar ARTIGO2MD_TUNNEL_TOKEN_FILE na cópia");
    assert!(outcome.changed);
    let text = fs::read_to_string(&env_copy).expect("ler a cópia");
    assert!(
        text.lines()
            .any(|line| line == format!("ARTIGO2MD_TUNNEL_TOKEN_FILE={spaced}")),
        "a linha gravada tem de ser o caminho exato"
    );
}
