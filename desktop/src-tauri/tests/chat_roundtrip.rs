//! Roundtrip do assistente (borda Rust <-> API do chat) contra a API REAL em container (desktop-chat, tarefa 8.2;
//! SC-006, SC-010; quickstart, cenários de criar, perguntar, apagar e reabrir, e de confirmar com cliques repetidos).
//!
//! Atrás de `ARTIGO2MD_STACK=1`: sem a variável os testes são pulados (passam sem tocar a rede). Com ela, NUNCA falam com
//! a stack do operador: exigem uma stack isolada, o projeto Compose `artigo2md-it-<hex>`, subida pelo teste Python
//! `tests/test_chat_desktop_roundtrip.py`, que usa `tests/stack_isolation.py` (nunca `stack/up.sh`/`down.sh`, a imagem
//! `artigo2md-api:local` nem as portas 5432, 5672, 8778 e 15672) e um servidor Ollama falso no host. É esse teste Python
//! que roda este arquivo, com o ambiente abaixo; rodar este teste à mão exige os mesmos valores de uma stack isolada.
//!
//! Variáveis lidas (todas do ambiente do próprio teste):
//! - `ARTIGO2MD_STACK=1`: liga os testes;
//! - `ARTIGO2MD_CHAT_ROUNDTRIP_PORT`: porta da API ISOLADA no host (obrigatória; nunca 8778, 5432, 5672 nem 15672);
//! - `ARTIGO2MD_CHAT_ROUNDTRIP_TOKEN`: token do app daquela stack;
//! - `ARTIGO2MD_CHAT_ROUNDTRIP_PROJECT_ID`: projeto com um documento indexado (para criar a conversa);
//! - `ARTIGO2MD_CHAT_ROUNDTRIP_PROPOSAL`: `<conversation_id>:<proposal_id>` de uma proposta pendente, criada pelo teste
//!   Python com um roteiro do modelo falso (para o teste de cliques repetidos);
//! - `ARTIGO2MD_CHAT_ROUNDTRIP_SAMPLES` (opcional): caminho do arquivo em que gravar os exemplos reais recebidos
//!   (padrão `target/chat-roundtrip-samples.json`), conferidos por `desktop/tests/contract.test.ts`. Arquivo próprio, e não o
//!   `contract-samples.json`: este é regravado por inteiro, com valores de teste, a cada `cargo test` da biblioteca.
//!
//! Contratos: `docs/specs/chat-engine/contracts/chat-http.md` e `desktop-chat/contracts`; cada resposta é desserializada
//! nos tipos de `chat::types`. Divergência de forma reprova: corrija a partir do código da API, nunca ao "esperado".

use std::fs;
use std::path::PathBuf;
use std::time::{Duration, Instant};

use artigo2md_desktop_lib::api_client::ApiClient;
use artigo2md_desktop_lib::chat::types::{ActionProposal, Conversation, Message};
use artigo2md_desktop_lib::stack::secret::Secret;
use serde_json::{json, Value};

/// Portas da stack do operador: nunca são alvo de um teste (CLAUDE.md, regras de testes com Docker).
const OPERATOR_PORTS: [u16; 4] = [5432, 5672, 8778, 15672];

fn stack_enabled() -> bool {
    std::env::var("ARTIGO2MD_STACK").as_deref() == Ok("1")
}

fn env(name: &str) -> String {
    std::env::var(name).unwrap_or_else(|_| {
        panic!("{name} não definida: este teste só roda pelo teste Python da stack isolada (tests/test_chat_desktop_roundtrip.py)")
    })
}

/// Porta da API isolada; recusa qualquer porta da stack do operador antes de abrir uma conexão.
fn isolated_port() -> u16 {
    let port: u16 = env("ARTIGO2MD_CHAT_ROUNDTRIP_PORT")
        .parse()
        .expect("porta inválida");
    assert!(
        !OPERATOR_PORTS.contains(&port),
        "recusado: a porta {port} é da stack do operador"
    );
    port
}

fn samples_path() -> PathBuf {
    std::env::var("ARTIGO2MD_CHAT_ROUNDTRIP_SAMPLES")
        .map(PathBuf::from)
        .unwrap_or_else(|_| {
            PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("target/chat-roundtrip-samples.json")
        })
}

fn record(samples: &mut Value, key: &str, value: &impl serde::Serialize) {
    samples[key] = serde_json::to_value(value).expect("exemplo serializável");
}

fn write_samples(samples: &Value) {
    let path = samples_path();
    fs::create_dir_all(path.parent().unwrap()).expect("pasta dos exemplos");
    // Mescla com o que o outro teste já gravou (os dois rodam no mesmo processo, em ordem qualquer).
    let mut merged: Value = fs::read_to_string(&path)
        .ok()
        .and_then(|text| serde_json::from_str(&text).ok())
        .unwrap_or_else(|| json!({}));
    for (key, value) in samples.as_object().unwrap() {
        merged[key] = value.clone();
    }
    fs::write(&path, serde_json::to_string_pretty(&merged).unwrap()).expect("gravar exemplos");
}

#[test]
fn create_ask_delete_and_reopen_roundtrip() {
    if !stack_enabled() {
        eprintln!("pulado: defina ARTIGO2MD_STACK=1 (stack isolada, ver tests/test_chat_desktop_roundtrip.py)");
        return;
    }
    tauri::async_runtime::block_on(async {
        let port = isolated_port();
        let token = Secret::new(env("ARTIGO2MD_CHAT_ROUNDTRIP_TOKEN"));
        let project: u64 = env("ARTIGO2MD_CHAT_ROUNDTRIP_PROJECT_ID")
            .parse()
            .expect("id do projeto");
        let client = ApiClient::new(port).expect("ApiClient");
        let mut samples = json!({});

        // Criar: a conversa nasce vazia, no projeto pedido, e aparece na lista.
        let created: Conversation = client
            .create_conversation(&token, Some(project), Some("Roundtrip do app"))
            .await
            .expect("criar conversa");
        assert_eq!(created.title, "Roundtrip do app");
        assert_eq!(created.project_id, Some(project as i64));
        record(&mut samples, "conversation", &created);
        let id = created.id as u64;
        let listed = client
            .list_conversations(&token, Some(project), None, None)
            .await
            .expect("listar");
        assert!(
            listed.iter().any(|c| c.id == created.id),
            "conversa fora da lista"
        );

        // Perguntar: o fluxo SSE do modelo falso termina com `message_final`.
        let response = client
            .open_message_stream(
                &token,
                id,
                "O que o contrato CPF-2024 diz sobre o prazo?",
                Duration::from_secs(30),
                Instant::now() + Duration::from_secs(60),
            )
            .await
            .expect("abrir o fluxo");
        let body = response.text().await.expect("corpo do fluxo");
        assert!(
            body.contains("event: message_started"),
            "sem message_started"
        );
        assert!(body.contains("event: message_final"), "sem message_final");

        let messages: Vec<Message> = client
            .list_messages(&token, id, None, None)
            .await
            .expect("mensagens")
            .messages;
        assert_eq!(messages.len(), 2, "pergunta e resposta persistidas");
        assert_eq!(messages[0].role, "user");
        assert_eq!(messages[1].role, "assistant");
        assert_eq!(messages[1].status, "completed");
        record(&mut samples, "userMessage", &messages[0]);
        record(&mut samples, "assistantMessage", &messages[1]);

        // Reabrir (SC-006): um cliente novo, sem estado do anterior, lê a mesma conversa e as mesmas mensagens.
        let reopened = ApiClient::new(port).expect("ApiClient novo");
        let again = reopened
            .get_conversation(&token, id)
            .await
            .expect("reabrir");
        assert_eq!(again.id, created.id);
        let same: Vec<Message> = reopened
            .list_messages(&token, id, None, None)
            .await
            .expect("mensagens reabertas")
            .messages;
        assert_eq!(same, messages);

        // Apagar: some da lista e a leitura passa a falhar com a mensagem da API (404).
        client.drop_conversation(&token, id).await.expect("apagar");
        let after = reopened
            .list_conversations(&token, Some(project), None, None)
            .await
            .expect("listar depois");
        assert!(
            after.iter().all(|c| c.id != created.id),
            "conversa apagada ainda listada"
        );
        let gone = reopened.get_conversation(&token, id).await;
        assert!(gone.is_err(), "conversa apagada ainda abre");
        write_samples(&samples);
    });
}

#[test]
fn repeated_confirm_creates_at_most_one_job() {
    if !stack_enabled() {
        eprintln!("pulado: defina ARTIGO2MD_STACK=1 (stack isolada, ver tests/test_chat_desktop_roundtrip.py)");
        return;
    }
    tauri::async_runtime::block_on(async {
        let port = isolated_port();
        let token = Secret::new(env("ARTIGO2MD_CHAT_ROUNDTRIP_TOKEN"));
        let raw = env("ARTIGO2MD_CHAT_ROUNDTRIP_PROPOSAL");
        let (conversation, proposal) = raw.split_once(':').expect("<conversa>:<proposta>");
        let conversation: u64 = conversation.parse().expect("id da conversa");
        let proposal: u64 = proposal.parse().expect("id da proposta");
        let client = ApiClient::new(port).expect("ApiClient");

        // Cliques repetidos e simultâneos no "Confirmar".
        let attempts = futures_join(&client, &token, conversation, proposal).await;
        let confirmed: Vec<&ActionProposal> =
            attempts.iter().filter_map(|r| r.as_ref().ok()).collect();
        assert!(
            !confirmed.is_empty(),
            "nenhuma confirmação aceita: {attempts:?}"
        );
        let jobs: std::collections::BTreeSet<i64> = confirmed
            .iter()
            .filter_map(|p| p.job.as_ref().map(|j| j.id))
            .collect();
        assert!(
            jobs.len() <= 1,
            "mais de um job para a mesma proposta: {jobs:?}"
        );
        assert!(
            confirmed.iter().all(|p| p.status == "confirmed"),
            "estado inesperado"
        );

        let mut samples = json!({});
        record(&mut samples, "proposal", confirmed[0]);
        write_samples(&samples);
        // O número de jobs no banco é conferido pelo teste Python, que tem a conexão com o Postgres isolado.
    });
}

/// Cinco confirmações ao mesmo tempo (o clique repetido do usuário), cada uma por um cliente próprio.
async fn futures_join(
    _client: &ApiClient,
    token: &Secret,
    conversation: u64,
    proposal: u64,
) -> Vec<Result<ActionProposal, artigo2md_desktop_lib::error::AppError>> {
    let port = isolated_port();
    let mut handles = Vec::new();
    for _ in 0..5 {
        let token = Secret::new(token.expose().to_string());
        handles.push(tauri::async_runtime::spawn(async move {
            let client = ApiClient::new(port).expect("ApiClient");
            client
                .confirm_proposal(&token, conversation, proposal)
                .await
        }));
    }
    let mut results = Vec::new();
    for handle in handles {
        results.push(handle.await.expect("tarefa"));
    }
    results
}
