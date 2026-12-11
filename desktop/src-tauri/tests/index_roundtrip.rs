//! Roundtrip da API do índice com a stack REAL (desktop-index, quickstart.md cenário 7; tarefas 5.4.1 e 5.4.2).
//!
//! Atrás de `ARTIGO2MD_STACK=1`: sem a variável o teste é pulado (passa sem tocar a rede). Com ela, exige a API do
//! índice no ar numa stack ISOLADA (`tests/test_index_desktop_roundtrip.py` sobe o projeto Compose `artigo2md-it-<hex>`
//! e chama este teste); nunca use a stack do operador (porta 8778) para isto: o teste PEDE UMA AMOSTRA de verdade.
//!
//! Variáveis lidas (todas do ambiente do próprio teste, nunca do `stack/.env`):
//! - `ARTIGO2MD_STACK=1`: liga o teste;
//! - `ARTIGO2MD_INDEX_ROUNDTRIP_PORT`: porta da API isolada no host (obrigatória: sem padrão, para nunca cair na
//!   porta da stack do operador);
//! - `ARTIGO2MD_INDEX_ROUNDTRIP_PROJECT_ID`: id de um projeto SEM amostra pedida e com ao menos um documento apto;
//! - `ARTIGO2MD_INDEX_ROUNDTRIP_SAMPLES` (opcional): arquivo onde gravar os exemplos reais (camelCase, a forma do
//!   IPC) para o `desktop/tests/contract.test.ts`; padrão `target/index-roundtrip-samples.json`.
//!
//! Contratos: `docs/specs/document-index/contracts/http-index.md` e `src/artigo2md/api/routes/index.py`. Cada
//! objeto recebido tem o conjunto de chaves conferido contra as listas dos `*_to_json` da API (chave faltando ou
//! renomeada reprova; chave a mais é compatível e só é avisada no stderr) e é desserializado nos DTOs de
//! `index_types.rs`. Divergência de shape = falha: corrija a partir do código da API, nunca ajustando o DTO ou a
//! lista ao "esperado".
//!
//! Só rotas de leitura e a amostra SEM corpo são chamadas (a carga completa, a nova tentativa e as configurações
//! alterariam o estado do índice além do necessário para provar o formato).

use std::collections::BTreeSet;
use std::fs;
use std::path::PathBuf;

use artigo2md_desktop_lib::api_client::ApiClient;
use artigo2md_desktop_lib::error::ErrorCode;
use artigo2md_desktop_lib::index_types::{
    IndexDocumentPage, IndexStatus, SampleProposal, SampleRequested, SampleResult,
};
use serde::de::DeserializeOwned;
use serde_json::{json, Value};

// Listas de chaves: uma por `*_to_json` / resposta de `src/artigo2md/api/routes/index.py`.
/// `status_to_json`.
const STATUS_KEYS: &[&str] = &[
    "project_id",
    "embedding_model",
    "counts",
    "searchable_chunks",
    "auto_index",
    "full_load_confirmed_at",
    "current_request",
];
/// `embedding_model_to_json`.
const EMBEDDING_MODEL_KEYS: &[&str] = &["name", "revision", "dimension"];
/// `counts_to_json`.
const COUNTS_KEYS: &[&str] = &[
    "total",
    "eligible",
    "indexed",
    "failed",
    "pending",
    "in_progress",
    "outdated",
    "not_eligible",
    "absent",
];
/// `current_request_to_json`.
const CURRENT_REQUEST_KEYS: &[&str] = &["id", "kind", "done", "total"];
/// `list_index_documents`.
const DOCUMENT_PAGE_KEYS: &[&str] = &["documents", "total", "limit", "offset"];
/// `document_state_to_json`.
const DOCUMENT_KEYS: &[&str] = &[
    "document_id",
    "path",
    "state",
    "reason",
    "message",
    "attempts",
    "failed_at",
    "indexed_job_id",
    "chunk_count",
];
/// `get_sample_proposal`.
const PROPOSAL_KEYS: &[&str] = &["document_ids", "size", "eligible", "is_full_load"];
/// `post_sample`.
const SAMPLE_REQUESTED_KEYS: &[&str] = &["request_id", "kind", "document_count", "is_full_load"];
/// `get_sample_result`.
const SAMPLE_RESULT_KEYS: &[&str] = &[
    "request_id",
    "finished",
    "documents",
    "indexed",
    "failed",
    "failure_rate",
    "measured",
    "full_load_estimate",
];
const MEASURED_KEYS: &[&str] = &["seconds", "bytes", "chunks"];
const ESTIMATE_KEYS: &[&str] = &["label", "documents", "seconds", "bytes"];

fn stack_enabled() -> bool {
    std::env::var("ARTIGO2MD_STACK").as_deref() == Ok("1")
}

fn api_port() -> u16 {
    std::env::var("ARTIGO2MD_INDEX_ROUNDTRIP_PORT")
        .ok()
        .and_then(|v| v.parse().ok())
        .expect(
            "defina ARTIGO2MD_INDEX_ROUNDTRIP_PORT com a porta da API da stack ISOLADA \
             (tests/test_index_desktop_roundtrip.py a define); nunca a da stack do operador",
        )
}

fn project_id() -> u64 {
    std::env::var("ARTIGO2MD_INDEX_ROUNDTRIP_PROJECT_ID")
        .ok()
        .and_then(|v| v.parse().ok())
        .filter(|id| *id > 0)
        .expect(
            "defina ARTIGO2MD_INDEX_ROUNDTRIP_PROJECT_ID com o id de um projeto sem amostra pedida e com \
             documento apto (tests/test_index_desktop_roundtrip.py o cria)",
        )
}

fn samples_path() -> PathBuf {
    std::env::var("ARTIGO2MD_INDEX_ROUNDTRIP_SAMPLES")
        .map(PathBuf::from)
        .unwrap_or_else(|_| {
            PathBuf::from(env!("CARGO_MANIFEST_DIR"))
                .join("target")
                .join("index-roundtrip-samples.json")
        })
}

/// Falha se alguma chave esperada faltar; avisa (sem falhar) de chaves a mais.
fn assert_keys(what: &str, value: &Value, expected: &[&str]) {
    let obj = value
        .as_object()
        .unwrap_or_else(|| panic!("{what}: não é um objeto JSON: {value}"));
    let actual: BTreeSet<&str> = obj.keys().map(String::as_str).collect();
    let missing: Vec<&&str> = expected.iter().filter(|k| !actual.contains(**k)).collect();
    assert!(
        missing.is_empty(),
        "{what}: chaves do contrato ausentes {missing:?}; recebido: {actual:?}"
    );
    let extra: Vec<&&str> = actual.iter().filter(|k| !expected.contains(*k)).collect();
    if !extra.is_empty() {
        eprintln!("aviso: {what} trouxe chaves fora do contrato (compatível): {extra:?}");
    }
}

fn parse<T: DeserializeOwned>(what: &str, value: &Value) -> T {
    serde_json::from_value(value.clone())
        .unwrap_or_else(|e| panic!("{what}: não desserializa no DTO do app: {e}; corpo: {value}"))
}

/// Pedido cru (sem `Origin`, sem proxy, sem redirecionamento) que devolve status e JSON como vieram.
async fn raw(method: reqwest::Method, port: u16, path: &str) -> (u16, Value) {
    let http = reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .build()
        .expect("cliente HTTP do teste");
    let resp = http
        .request(method.clone(), format!("http://127.0.0.1:{port}{path}"))
        .send()
        .await
        .unwrap_or_else(|e| {
            panic!("{method} {path}: sem resposta da API ({e}); a stack isolada está no ar?")
        });
    let status = resp.status().as_u16();
    let bytes = resp.bytes().await.expect("corpo da resposta");
    let body = serde_json::from_slice(&bytes)
        .unwrap_or_else(|e| panic!("{method} {path}: corpo não é JSON: {e}"));
    (status, body)
}

fn block_on<F: std::future::Future>(f: F) -> F::Output {
    tauri::async_runtime::block_on(f)
}

fn check_status_keys(what: &str, status: &Value) {
    assert_keys(what, status, STATUS_KEYS);
    assert_keys(
        &format!("{what}.embedding_model"),
        &status["embedding_model"],
        EMBEDDING_MODEL_KEYS,
    );
    assert_keys(&format!("{what}.counts"), &status["counts"], COUNTS_KEYS);
    if !status["current_request"].is_null() {
        assert_keys(
            &format!("{what}.current_request"),
            &status["current_request"],
            CURRENT_REQUEST_KEYS,
        );
    }
}

#[test]
fn index_routes_deserialize_against_the_real_api_and_write_the_samples() {
    if !stack_enabled() {
        eprintln!("pulado: defina ARTIGO2MD_STACK=1 (exige a API do índice numa stack isolada)");
        return;
    }
    let (port, project) = (api_port(), project_id());
    let client = ApiClient::new(port).expect("cliente da API");
    let base = format!("/v1/projects/{project}/index");

    // GET /index: chaves do contrato, DTO e a mesma resposta pelo ApiClient.
    let (code, status_json) = block_on(raw(reqwest::Method::GET, port, &base));
    assert_eq!(code, 200, "GET /index: HTTP {code}: {status_json}");
    check_status_keys("GET /index", &status_json);
    let status_raw: IndexStatus = parse("GET /index", &status_json);
    let status = block_on(client.index_status(project)).expect("GET /index pelo ApiClient");
    assert_eq!(status.project_id, project);
    assert_eq!(status.counts.total, status_raw.counts.total);

    // GET /index/documents: página padrão (limit 100) e uma página com filtro por estado.
    let (code, docs_json) = block_on(raw(
        reqwest::Method::GET,
        port,
        &format!("{base}/documents?limit=100&offset=0"),
    ));
    assert_eq!(code, 200, "GET /index/documents: HTTP {code}: {docs_json}");
    assert_keys("GET /index/documents", &docs_json, DOCUMENT_PAGE_KEYS);
    let items = docs_json["documents"]
        .as_array()
        .expect("`documents` é uma lista");
    assert!(
        !items.is_empty(),
        "o projeto do teste precisa ter documentos"
    );
    for (i, item) in items.iter().enumerate() {
        assert_keys(
            &format!("GET /index/documents.documents[{i}]"),
            item,
            DOCUMENT_KEYS,
        );
    }
    let page_raw: IndexDocumentPage = parse("GET /index/documents", &docs_json);
    let page = block_on(client.index_documents(project, None, None, None))
        .expect("GET /index/documents pelo ApiClient");
    assert_eq!((page.limit, page.offset), (100, 0));
    assert_eq!(page.documents.len(), page_raw.documents.len());
    let filtered = block_on(client.index_documents(project, Some("pending"), Some(1), Some(0)))
        .expect("GET /index/documents?state= pelo ApiClient");
    assert!(filtered.documents.iter().all(|d| d.state == "pending"));

    // GET /index/sample-proposal.
    let (code, proposal_json) = block_on(raw(
        reqwest::Method::GET,
        port,
        &format!("{base}/sample-proposal"),
    ));
    assert_eq!(
        code, 200,
        "GET /index/sample-proposal: HTTP {code}: {proposal_json}"
    );
    assert_keys("GET /index/sample-proposal", &proposal_json, PROPOSAL_KEYS);
    let proposal_raw: SampleProposal = parse("GET /index/sample-proposal", &proposal_json);
    let proposal =
        block_on(client.index_sample_proposal(project)).expect("proposta pelo ApiClient");
    assert_eq!(proposal.size, proposal_raw.size);
    assert!(
        proposal.eligible >= 1,
        "o projeto do teste precisa ter documento apto"
    );

    // GET /index/sample antes de qualquer amostra: 404 `not_found`, repassado como `apiError`.
    let error =
        block_on(client.index_sample(project)).expect_err("sem amostra pedida a API responde 404");
    assert_eq!(error.code, ErrorCode::ApiError);
    let api = error.api().expect("apiError");
    assert_eq!((api.status, api.code.as_str()), (404, "not_found"));

    // POST /index/sample SEM corpo (a proposta). O corpo cru é conferido uma vez; a segunda chamada, pelo
    // ApiClient, cai num dos dois resultados do contrato: 409 `invalid_transition` (amostra em curso) ou 202 (a
    // anterior já fechou e a nova a substitui; `http-index.md`, "Repetição").
    let (code, requested_json) =
        block_on(raw(reqwest::Method::POST, port, &format!("{base}/sample")));
    assert_eq!(
        code, 202,
        "POST /index/sample: HTTP {code}: {requested_json}"
    );
    assert_keys("POST /index/sample", &requested_json, SAMPLE_REQUESTED_KEYS);
    let requested: SampleRequested = parse("POST /index/sample", &requested_json);
    assert_eq!(requested.kind, "sample");
    match block_on(client.request_index_sample(project)) {
        Ok(again) => assert_eq!(again.kind, "sample"),
        Err(e) => {
            let api = e
                .api()
                .unwrap_or_else(|| panic!("erro que não é da API: {e:?}"));
            assert_eq!((api.status, api.code.as_str()), (409, "invalid_transition"));
        }
    }

    // GET /index/sample depois do pedido: 200 (em curso ou concluída) com as chaves do contrato.
    let (code, sample_json) = block_on(raw(reqwest::Method::GET, port, &format!("{base}/sample")));
    assert_eq!(code, 200, "GET /index/sample: HTTP {code}: {sample_json}");
    assert_keys("GET /index/sample", &sample_json, SAMPLE_RESULT_KEYS);
    assert_keys(
        "GET /index/sample.measured",
        &sample_json["measured"],
        MEASURED_KEYS,
    );
    assert_keys(
        "GET /index/sample.full_load_estimate",
        &sample_json["full_load_estimate"],
        ESTIMATE_KEYS,
    );
    let sample_raw: SampleResult = parse("GET /index/sample", &sample_json);
    let sample = block_on(client.index_sample(project)).expect("GET /index/sample pelo ApiClient");
    assert_eq!(sample.request_id, sample_raw.request_id);

    // O status com o pedido em curso (`current_request`) também tem de bater com o contrato.
    let (code, after_json) = block_on(raw(reqwest::Method::GET, port, &base));
    assert_eq!(code, 200);
    check_status_keys("GET /index (depois da amostra)", &after_json);
    let after: IndexStatus = parse("GET /index (depois da amostra)", &after_json);

    // Exemplos reais na forma do IPC (camelCase) para o contrato da interface (tarefa 5.4.2).
    let samples = json!({
        "indexStatus": serde_json::to_value(&status).unwrap(),
        "indexStatusAfterSample": serde_json::to_value(&after).unwrap(),
        "indexDocumentPage": serde_json::to_value(&page).unwrap(),
        "sampleProposal": serde_json::to_value(&proposal).unwrap(),
        "sampleRequested": serde_json::to_value(&requested).unwrap(),
        "sampleResult": serde_json::to_value(&sample).unwrap(),
    });
    let path = samples_path();
    if let Some(dir) = path.parent() {
        fs::create_dir_all(dir).expect("pasta dos exemplos");
    }
    fs::write(&path, serde_json::to_vec_pretty(&samples).unwrap()).expect("gravar os exemplos");
}
