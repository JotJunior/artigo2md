//! Roundtrip da borda Rust <-> project-api com a stack REAL (quickstart.md, Cenário 12; tarefas 9.2.1 e 9.2.2).
//!
//! Atrás de `ARTIGO2MD_STACK=1`: sem a variável o teste é pulado (passa sem tocar a rede). Com ela, exige a stack
//! do projeto no ar (`stack/up.sh`, feito pelo operador) e não cria nem derruba nada.
//!
//! Variáveis lidas (todas do ambiente do próprio teste; nunca do `stack/.env`):
//! - `ARTIGO2MD_STACK=1`: liga o teste;
//! - `ARTIGO2MD_API_PORT`: porta da API no host (padrão `8778`, `http-api.md`, "Regras gerais", linha "Base");
//! - `ARTIGO2MD_DATA_DIR`: pasta de dados do host, a mesma montada na stack, para o passo da fonte copiada
//!   (`<dataDir>/sources/<project_id>/`); sem ela o passo da cópia falha o teste com mensagem clara.
//!
//! Contratos usados: `docs/specs/project-api/contracts/http-api.md` ("Regras gerais", "Representações", "Projetos",
//! "Fontes e documentos", "Jobs"). Cada objeto JSON recebido é desserializado nos DTOs de `api_types.rs` e tem o
//! conjunto de chaves conferido contra as listas de "Representações": chave faltando ou com outro nome reprova
//! (campo a mais é compatível, `http-api.md`, "Versionamento", e só é avisado no stderr).
//!
//! Os pedidos de mutação são feitos com um `reqwest::Client` cru, de modo a ler o JSON recebido; as leituras e o
//! "Processar" repetido passam também pelo `ApiClient` real do app.

use std::collections::BTreeSet;
use std::fs;
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

use artigo2md_desktop_lib::api_client::ApiClient;
use artigo2md_desktop_lib::api_types::{
    ArchiveResult, DocumentList, DocumentOutcomes, EnqueueBatch, Project, SourceList,
};
use reqwest::Method;
use serde::de::DeserializeOwned;
use serde_json::{json, Value};

const PROJECT_KEYS: &[&str] = &["id", "name", "status", "created_at", "updated_at"];
const SOURCE_KEYS: &[&str] = &["id", "project_id", "kind", "mode", "path", "created_at"];
const DOCUMENT_KEYS: &[&str] = &["id", "project_id", "source_id", "path", "created_at"];
const DOCUMENT_STATUS_KEYS: &[&str] = &[
    "document_id",
    "project_id",
    "source_id",
    "path",
    "status",
    "latest_job_id",
    "latest_job_requested_at",
    "last_result",
];
const JOB_KEYS: &[&str] = &[
    "id",
    "project_id",
    "document_id",
    "requested_engine",
    "status",
    "requested_at",
    "started_at",
    "finished_at",
    "error_summary",
];

fn stack_enabled() -> bool {
    std::env::var("ARTIGO2MD_STACK").as_deref() == Ok("1")
}

fn api_port() -> u16 {
    std::env::var("ARTIGO2MD_API_PORT")
        .ok()
        .and_then(|v| v.parse().ok())
        .unwrap_or(8778)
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

struct Raw {
    http: reqwest::Client,
    base: String,
}

impl Raw {
    fn new(port: u16) -> Self {
        let http = reqwest::Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .build()
            .expect("cliente HTTP do teste");
        Self {
            http,
            base: format!("http://127.0.0.1:{port}"),
        }
    }

    /// Sem `Origin` (cliente nativo é aceito); `Content-Type: application/json` só quando há corpo.
    async fn call(&self, method: Method, path: &str, body: Option<Value>) -> (u16, Value) {
        let mut req = self
            .http
            .request(method.clone(), format!("{}{path}", self.base));
        if let Some(b) = &body {
            req = req.json(b);
        }
        let resp = req.send().await.unwrap_or_else(|e| {
            panic!("{method} {path}: sem resposta da API ({e}); a stack está no ar?")
        });
        let status = resp.status().as_u16();
        let bytes = resp.bytes().await.expect("corpo da resposta");
        let value = serde_json::from_slice(&bytes)
            .unwrap_or_else(|e| panic!("{method} {path}: corpo (HTTP {status}) não é JSON: {e}"));
        (status, value)
    }
}

fn unique_name() -> String {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    format!("roundtrip-{}-{nanos}", std::process::id())
}

fn write_pdf(path: &PathBuf) {
    // A API não lê o disco ("Fontes e documentos"): o conteúdo só precisa existir para o teste ser honesto.
    fs::write(path, b"%PDF-1.4\n% arquivo de teste do roundtrip\n").expect("gravar PDF de teste");
}

#[test]
fn project_source_documents_and_process_roundtrip_against_the_real_api() {
    if !stack_enabled() {
        eprintln!("api_roundtrip pulado: defina ARTIGO2MD_STACK=1 com a stack no ar");
        return;
    }
    tauri::async_runtime::block_on(roundtrip());
}

async fn roundtrip() {
    let port = api_port();
    let raw = Raw::new(port);
    let client = ApiClient::new(port).expect("ApiClient");

    // /health fica sem prefixo (`http-api.md`, "Versionamento").
    let health = client
        .health()
        .await
        .expect("GET /health: a stack está no ar?");
    assert_eq!(health.status, "ok");

    // 1. POST /v1/projects com nome único -> 201 Project.
    let name = unique_name();
    let (status, body) = raw
        .call(Method::POST, "/v1/projects", Some(json!({ "name": name })))
        .await;
    assert_eq!(status, 201, "POST /v1/projects: {body}");
    assert_keys("Project (criação)", &body, PROJECT_KEYS);
    let project: Project = parse("Project (criação)", &body);
    assert_eq!(project.name, name);
    assert_eq!(project.status, "active");
    let pid = project.id;

    // 2. POST .../sources folder in_place com dois PDFs de uma pasta temporária -> 201.
    let folder = tempfile::tempdir().expect("pasta temporária");
    let pdf_a = folder.path().join("a.pdf");
    let pdf_b = folder.path().join("b.pdf");
    write_pdf(&pdf_a);
    write_pdf(&pdf_b);
    let folder_path = folder.path().to_string_lossy().into_owned();
    let docs_in_place = vec![
        pdf_a.to_string_lossy().into_owned(),
        pdf_b.to_string_lossy().into_owned(),
    ];
    let (status, body) = raw
        .call(
            Method::POST,
            &format!("/v1/projects/{pid}/sources"),
            Some(json!({
                "kind": "folder", "mode": "in_place",
                "path": folder_path, "documents": docs_in_place,
            })),
        )
        .await;
    assert_eq!(status, 201, "POST sources folder/in_place: {body}");
    assert_keys("AddSourceResult.source", &body["source"], SOURCE_KEYS);
    for doc in body["documents"]["created"].as_array().expect("created") {
        assert_keys("Document (created)", doc, DOCUMENT_KEYS);
    }
    let outcome: DocumentOutcomes = parse("DocumentOutcomes", &body["documents"]);
    assert_eq!(outcome.created.len(), 2, "dois PDFs criados: {body}");
    assert!(outcome.rejected.is_empty(), "nenhum rejeitado: {body}");
    assert_eq!(body["source"]["kind"], "folder");
    assert_eq!(body["source"]["mode"], "in_place");

    // 3. GET .../sources e GET .../documents (cru, para as chaves; e pelo ApiClient, para o tipo).
    let (status, body) = raw
        .call(Method::GET, &format!("/v1/projects/{pid}/sources"), None)
        .await;
    assert_eq!(status, 200, "GET sources: {body}");
    for src in body["sources"].as_array().expect("sources") {
        assert_keys("Source (lista)", src, SOURCE_KEYS);
    }
    let _: SourceList = parse("SourceList", &body);
    let (status, body) = raw
        .call(Method::GET, &format!("/v1/projects/{pid}/documents"), None)
        .await;
    assert_eq!(status, 200, "GET documents: {body}");
    let documents = body["documents"].as_array().expect("documents");
    assert_eq!(documents.len(), 2);
    for doc in documents {
        assert_keys("DocumentStatus", doc, DOCUMENT_STATUS_KEYS);
        assert_eq!(doc["status"], "not_processed", "recém-registrado: {doc}");
        assert!(doc["last_result"].is_null());
    }
    let typed_docs = client
        .list_documents(pid as u64)
        .await
        .expect("ApiClient.list_documents");
    assert_eq!(typed_docs.documents.len(), 2);
    let typed_sources = client
        .list_sources(pid as u64)
        .await
        .expect("ApiClient.list_sources");
    assert_eq!(typed_sources.sources.len(), 1);

    // 4. Cópia para <dataDir>/sources/<id>/ e registro `file` `copied`.
    let data_dir = std::env::var("ARTIGO2MD_DATA_DIR").unwrap_or_else(|_| {
        panic!("defina ARTIGO2MD_DATA_DIR (pasta de dados do host montada na stack) para o passo da cópia")
    });
    let copy_dir = PathBuf::from(&data_dir)
        .join("sources")
        .join(pid.to_string());
    fs::create_dir_all(&copy_dir).expect("criar <dataDir>/sources/<id>/");
    let copied_pdf = copy_dir.join("copia.pdf");
    fs::copy(&pdf_a, &copied_pdf).expect("copiar PDF para a pasta de dados");
    let copied_path = copied_pdf.to_string_lossy().into_owned();
    let (status, body) = raw
        .call(
            Method::POST,
            &format!("/v1/projects/{pid}/sources"),
            Some(json!({
                "kind": "file", "mode": "copied",
                "path": copied_path, "documents": [copied_path],
            })),
        )
        .await;
    let copy_result = (status, body);

    // 5. POST /v1/projects/{id}/jobs com {"engine": "auto", "not_processed": true} (sem worker no ar).
    let (job_status, job_body) = raw
        .call(
            Method::POST,
            &format!("/v1/projects/{pid}/jobs"),
            Some(json!({ "engine": "auto", "not_processed": true })),
        )
        .await;

    // 6/7. Arquivar e desarquivar, para o projeto não ficar ativo ao fim do teste.
    let (arch_status, arch_body) = raw
        .call(Method::POST, &format!("/v1/projects/{pid}/archive"), None)
        .await;
    let (unarch_status, unarch_body) = raw
        .call(Method::POST, &format!("/v1/projects/{pid}/unarchive"), None)
        .await;
    // Limpeza: deixa o projeto arquivado (a API do app nunca exclui) e remove a cópia.
    let _ = raw
        .call(Method::POST, &format!("/v1/projects/{pid}/archive"), None)
        .await;
    let _ = fs::remove_dir_all(&copy_dir);

    // Asserções dos passos 4 a 7 depois da limpeza, para uma falha não deixar rastro ativo.
    let (status, body) = copy_result;
    assert_eq!(status, 201, "POST sources file/copied: {body}");
    assert_keys(
        "AddSourceResult.source (copied)",
        &body["source"],
        SOURCE_KEYS,
    );
    let outcome: DocumentOutcomes = parse("DocumentOutcomes (copied)", &body["documents"]);
    assert_eq!(outcome.created.len(), 1, "a cópia vira documento: {body}");

    assert_eq!(job_status, 202, "POST project jobs: {job_body}");
    let batch: EnqueueBatch = parse("EnqueueBatch", &job_body);
    for job in job_body["enqueued"].as_array().expect("enqueued") {
        assert_keys("Job (enqueued)", job, JOB_KEYS);
    }
    for job in job_body["failed"].as_array().expect("failed") {
        assert_keys("Job (failed)", job, JOB_KEYS);
    }
    // Os três documentos `not_processed` do passo 3 e da cópia: enqueued + skipped + failed os cobre.
    assert_eq!(
        batch.enqueued.len() + batch.skipped.len() + batch.failed.len(),
        3,
        "enqueued + skipped + failed deve bater com os documentos not_processed: {job_body}"
    );

    assert_eq!(arch_status, 200, "archive: {arch_body}");
    assert_keys("ArchiveResult.project", &arch_body["project"], PROJECT_KEYS);
    let archived: ArchiveResult = parse("ArchiveResult", &arch_body);
    assert_eq!(archived.project.status, "archived");
    assert_eq!(unarch_status, 200, "unarchive: {unarch_body}");
    assert_keys("Project (unarchive)", &unarch_body, PROJECT_KEYS);
    let reactivated: Project = parse("Project (unarchive)", &unarch_body);
    assert_eq!(reactivated.status, "active");
}

/// Leituras e "Processar" repetido pelo `ApiClient` real: só desserialização e coerência, sem afirmar contagens
/// que dependem de haver worker ou broker.
#[test]
fn api_client_reads_and_repeated_process_deserialize_against_the_real_api() {
    if !stack_enabled() {
        eprintln!("api_roundtrip pulado: defina ARTIGO2MD_STACK=1 com a stack no ar");
        return;
    }
    tauri::async_runtime::block_on(async {
        let port = api_port();
        let client = ApiClient::new(port).expect("ApiClient");
        let name = unique_name();
        let project = client.create_project(&name).await.expect("create_project");
        assert_eq!(project.name, name);
        let listed: Vec<Project> = client.list_projects(false).await.expect("list_projects");
        assert!(listed.iter().any(|p| p.id == project.id));
        let fetched = client
            .get_project(project.id as u64)
            .await
            .expect("get_project");
        assert_eq!(fetched.id, project.id);
        let docs: DocumentList = client
            .list_documents(project.id as u64)
            .await
            .expect("list_documents");
        assert!(docs.documents.is_empty(), "projeto novo sem documentos");
        // Sem documento `not_processed`, o lote é vazio nas três listas.
        let batch = client
            .enqueue_project(project.id as u64)
            .await
            .expect("enqueue_project");
        assert_eq!(
            batch.enqueued.len() + batch.skipped.len() + batch.failed.len(),
            0
        );
        client
            .archive_project(project.id as u64)
            .await
            .expect("archive_project");
    });
}
