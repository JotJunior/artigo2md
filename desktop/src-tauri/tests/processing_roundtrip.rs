//! Roundtrip da área de processamento com a stack REAL (quickstart.md, Cenário 9; tarefas 6.2.1 a 6.2.3).
//!
//! Atrás de `ARTIGO2MD_STACK=1`: sem a variável os testes são pulados (passam sem tocar a rede). Com ela, exigem a
//! stack do projeto no ar (`stack/up.sh`, feito pelo operador) e não criam nem derrubam nada, exceto onde dito abaixo.
//!
//! Variáveis lidas (todas do ambiente do próprio teste; nunca do `stack/.env`):
//! - `ARTIGO2MD_STACK=1`: liga os testes;
//! - `ARTIGO2MD_API_PORT`: porta da API no host (padrão `8778`, `http-api.md`, "Regras gerais", linha "Base");
//! - `ARTIGO2MD_PROJECT_ID`: id de um projeto que já exista na stack e tenha ao menos um documento convertido
//!   (precondição do Cenário 9, passo 1); sem ela, os testes ligados falham com a mensagem do que preparar;
//! - `ARTIGO2MD_ROUNDTRIP_ENQUEUE=1` (opcional): além de ler, pede UM job `auto` para o primeiro documento
//!   convertido do projeto, para provar que a API entrega o `job_state` do job real no fluxo ao vivo. Isso CRIA um
//!   job (e a conversão roda de verdade) nos dados do operador; sem a variável nada é criado.
//!
//! O teste de leitura só faz `GET`; o de exportação grava um arquivo temporário numa pasta temporária do teste.
//!
//! Contratos: `docs/specs/desktop-processing/contracts/project-api-usage.md` (A1, A2, A3, A5, A6, A8, A9, A10, A11) e
//! `src/artigo2md/api/{live.py,routes/*.py}`. Cada objeto recebido tem o conjunto de chaves conferido contra as listas
//! dos `*_to_json` da API (chave faltando ou renomeada reprova; chave a mais é compatível e só é avisada no stderr) e
//! é desserializado nos DTOs de `processing_types.rs`. Divergência de shape = falha do teste: corrija a partir do
//! código da API, nunca ajustando o DTO ou a lista ao "esperado" (tarefa 6.2.3).

use std::collections::BTreeSet;
use std::fs;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use artigo2md_desktop_lib::api_client::ApiClient;
use artigo2md_desktop_lib::api_types::Job;
use artigo2md_desktop_lib::error::AppError;
use artigo2md_desktop_lib::live_stream::FrameParser;
use artigo2md_desktop_lib::processing_types::{
    AttemptList, ConsumerStatus, DocumentResult, DocumentStatusDetailedList, HistoryPage,
};
use artigo2md_desktop_lib::zip_export::save_export;
use serde::de::DeserializeOwned;
use serde_json::Value;

// Listas de chaves: uma por `*_to_json` de `src/artigo2md/api/routes/*.py` e por `*_data` de `live.py`.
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
const RESULT_SUMMARY_KEYS: &[&str] = &[
    "job_id",
    "markdown_path",
    "engine",
    "score",
    "accepted",
    "created_at",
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
const QUALITY_KEYS: &[&str] = &[
    "score",
    "accepted",
    "tables_found",
    "tables_expected",
    "chars_per_page",
    "issues",
];
const ATTEMPT_KEYS: &[&str] = &[
    "id",
    "job_id",
    "position",
    "engine",
    "seconds",
    "quality",
    "error",
    "created_at",
];
const RESULT_KEYS: &[&str] = &[
    "job_id",
    "markdown_path",
    "engine",
    "quality",
    "warnings",
    "created_at",
];
const HISTORY_KEYS: &[&str] = &[
    "id",
    "project_id",
    "document_id",
    "job_id",
    "event_type",
    "occurred_at",
    "message",
];
const PROGRESS_KEYS: &[&str] = &["job_id", "document_id", "attempt", "message", "emitted_at"];
const JOB_STATE_KEYS: &[&str] = &["job_id", "document_id", "attempt", "status", "message"];

/// Janela do fluxo ao vivo: maior que o keep-alive de 15 s (`live.py`, `KEEPALIVE_SECONDS`).
const STREAM_WINDOW: Duration = Duration::from_secs(20);

fn stack_enabled() -> bool {
    std::env::var("ARTIGO2MD_STACK").as_deref() == Ok("1")
}

fn enqueue_enabled() -> bool {
    std::env::var("ARTIGO2MD_ROUNDTRIP_ENQUEUE").as_deref() == Ok("1")
}

fn api_port() -> u16 {
    std::env::var("ARTIGO2MD_API_PORT")
        .ok()
        .and_then(|v| v.parse().ok())
        .unwrap_or(8778)
}

fn project_id() -> u64 {
    std::env::var("ARTIGO2MD_PROJECT_ID")
        .ok()
        .and_then(|v| v.parse().ok())
        .filter(|id| *id > 0)
        .expect(
            "defina ARTIGO2MD_PROJECT_ID com o id de um projeto existente na stack e com ao menos um documento \
             convertido (quickstart, Cenário 9, passo 1)",
        )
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

fn assert_quality(what: &str, quality: &Value) {
    if !quality.is_null() {
        assert_keys(&format!("{what}.quality"), quality, QUALITY_KEYS);
    }
}

fn assert_attempts(what: &str, attempts: &Value) {
    for (i, attempt) in attempts
        .as_array()
        .unwrap_or_else(|| panic!("{what}: não é uma lista"))
        .iter()
        .enumerate()
    {
        assert_keys(&format!("{what}[{i}]"), attempt, ATTEMPT_KEYS);
        assert_quality(&format!("{what}[{i}]"), &attempt["quality"]);
    }
}

fn parse<T: DeserializeOwned>(what: &str, value: &Value) -> T {
    serde_json::from_value(value.clone())
        .unwrap_or_else(|e| panic!("{what}: não desserializa no DTO do app: {e}; corpo: {value}"))
}

/// GET cru (sem `Origin`, sem proxy, sem redirecionamento), para ler o JSON recebido como veio.
async fn get_json(port: u16, path: &str) -> Value {
    let http = reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .build()
        .expect("cliente HTTP do teste");
    let resp = http
        .get(format!("http://127.0.0.1:{port}{path}"))
        .send()
        .await
        .unwrap_or_else(|e| panic!("GET {path}: sem resposta da API ({e}); a stack está no ar?"));
    let status = resp.status().as_u16();
    let bytes = resp.bytes().await.expect("corpo da resposta");
    assert_eq!(status, 200, "GET {path}: HTTP {status}");
    serde_json::from_slice(&bytes).unwrap_or_else(|e| panic!("GET {path}: corpo não é JSON: {e}"))
}

struct Frame {
    event: String,
    data: Value,
}

/// Separa os quadros `event:`/`data:` e conta os comentários `: keep-alive` de um fluxo SSE já lido.
fn split_frames(bytes: &[u8]) -> (Vec<Frame>, usize) {
    let text = String::from_utf8_lossy(bytes);
    let (mut frames, mut keep_alives) = (Vec::new(), 0);
    for block in text.split("\n\n").filter(|b| !b.trim().is_empty()) {
        let (mut event, mut data) = (None, None);
        for line in block.lines() {
            if line.starts_with(": keep-alive") {
                keep_alives += 1;
            } else if let Some(v) = line.strip_prefix("event: ") {
                event = Some(v.to_string());
            } else if let Some(v) = line.strip_prefix("data: ") {
                data = Some(v.to_string());
            }
        }
        if let (Some(event), Some(data)) = (event, data) {
            let data = serde_json::from_str(&data).unwrap_or_else(|e| {
                panic!("quadro `{event}` com data que não é JSON: {e}: {data}")
            });
            frames.push(Frame { event, data });
        }
    }
    (frames, keep_alives)
}

#[test]
fn processing_reads_and_live_stream_deserialize_against_the_real_api() {
    if !stack_enabled() {
        eprintln!("pulado: defina ARTIGO2MD_STACK=1 (exige a stack no ar)");
        return;
    }
    let (port, project) = (api_port(), project_id());
    let client = ApiClient::new(port).expect("cliente da API");

    // A1: documentos do projeto, com os campos que o monitor lê.
    let documents = tauri::async_runtime::block_on(get_json(
        port,
        &format!("/v1/projects/{project}/documents"),
    ));
    let list = documents["documents"].as_array().expect("A1: `documents`");
    for (i, doc) in list.iter().enumerate() {
        assert_keys(&format!("A1.documents[{i}]"), doc, DOCUMENT_STATUS_KEYS);
        if !doc["last_result"].is_null() {
            assert_keys(
                &format!("A1.documents[{i}].last_result"),
                &doc["last_result"],
                RESULT_SUMMARY_KEYS,
            );
        }
    }
    let parsed: DocumentStatusDetailedList = parse("A1", &documents);
    let converted = parsed
        .documents
        .iter()
        .find(|d| d.last_result.is_some() && d.status != "pending" && d.status != "running")
        .unwrap_or_else(|| {
            panic!("o projeto {project} não tem documento convertido e fora de job ativo (Cenário 9, passo 1)")
        });
    let (document_id, job_id) = (
        u64::try_from(converted.document_id).unwrap(),
        u64::try_from(converted.last_result.as_ref().unwrap().job_id).unwrap(),
    );

    // A11: saúde do consumidor e da publicadora.
    let status = tauri::async_runtime::block_on(get_json(port, "/v1/status"));
    assert_keys("A11", &status, &["consumer", "publisher"]);
    assert_keys(
        "A11.consumer",
        &status["consumer"],
        &["connected", "last_event_at"],
    );
    assert_keys("A11.publisher", &status["publisher"], &["connected"]);
    let _: ConsumerStatus = parse("A11", &status);
    tauri::async_runtime::block_on(client.consumer_status()).expect("A11 pelo ApiClient");

    // A3 e A5: o job do último resultado e as tentativas.
    let job = tauri::async_runtime::block_on(get_json(port, &format!("/v1/jobs/{job_id}")));
    assert_keys("A3", &job, JOB_KEYS);
    let _: Job = parse("A3", &job);
    let attempts =
        tauri::async_runtime::block_on(get_json(port, &format!("/v1/jobs/{job_id}/attempts")));
    assert_attempts("A5.attempts", &attempts["attempts"]);
    let _: AttemptList = parse("A5", &attempts);

    // A6: resultado vigente com as tentativas.
    let result = tauri::async_runtime::block_on(get_json(
        port,
        &format!("/v1/documents/{document_id}/result"),
    ));
    assert_keys("A6", &result, &["result", "attempts"]);
    assert_keys("A6.result", &result["result"], RESULT_KEYS);
    assert_quality("A6.result", &result["result"]["quality"]);
    assert_attempts("A6.attempts", &result["attempts"]);
    let _: DocumentResult = parse("A6", &result);
    tauri::async_runtime::block_on(client.document_result(document_id)).expect("A6 pelo ApiClient");

    // A8: primeira página do histórico (limit=100, como o app).
    let history = tauri::async_runtime::block_on(get_json(
        port,
        &format!("/v1/documents/{document_id}/history?limit=100&offset=0"),
    ));
    let events = history["events"].as_array().expect("A8: `events`");
    for (i, event) in events.iter().enumerate() {
        assert_keys(&format!("A8.events[{i}]"), event, HISTORY_KEYS);
    }
    let _: HistoryPage = parse("A8", &history);
    tauri::async_runtime::block_on(client.document_history(document_id, 0))
        .expect("A8 pelo ApiClient");

    // A2: abre o fluxo por 20 s (mais que o keep-alive de 15 s) lendo em segundo plano.
    let stream_client = ApiClient::new(port).expect("cliente do fluxo");
    let response = tauri::async_runtime::block_on(
        stream_client.open_events_with_read_timeout(project, Duration::from_secs(45)),
    )
    .unwrap_or_else(|e: AppError| panic!("A2: a API recusou o fluxo: {e:?}"));
    let received = Arc::new(Mutex::new(Vec::<u8>::new()));
    let sink = Arc::clone(&received);
    let reader = tauri::async_runtime::spawn(async move {
        let mut response = response;
        while let Ok(Some(chunk)) = response.chunk().await {
            sink.lock().unwrap().extend_from_slice(&chunk);
        }
    });

    // Opcional (cria um job de verdade): o `job_state pending` do job pedido tem de chegar ao fluxo.
    let enqueued: Option<Job> = enqueue_enabled().then(|| {
        let queued =
            tauri::async_runtime::block_on(client.enqueue_document_engine(document_id, "auto"))
                .unwrap_or_else(|e| panic!("A9: pedido de job recusado: {e:?}"));
        queued.job
    });

    std::thread::sleep(STREAM_WINDOW);
    reader.abort();
    let bytes = received.lock().unwrap().clone();
    let (frames, keep_alives) = split_frames(&bytes);
    assert!(
        keep_alives >= 1,
        "A2: nenhum `: keep-alive` em {}s ({} bytes recebidos)",
        STREAM_WINDOW.as_secs(),
        bytes.len()
    );
    for frame in &frames {
        match frame.event.as_str() {
            "progress" | "warning" => {
                assert_keys(&format!("A2 `{}`", frame.event), &frame.data, PROGRESS_KEYS)
            }
            "job_state" => assert_keys("A2 `job_state`", &frame.data, JOB_STATE_KEYS),
            other => panic!("A2: evento `{other}` fora do contrato (progress, job_state, warning)"),
        }
    }
    // O parser do app aceita todos os quadros que a API mandou (nenhum descartado por shape).
    let mut parser = FrameParser::new();
    let parsed_events = parser.feed(&bytes).expect("quadro dentro do teto");
    assert_eq!(
        parsed_events.len(),
        frames.len(),
        "o parser do app descartou quadros reais da API"
    );
    if let Some(job) = enqueued {
        assert!(
            frames.iter().any(|f| f.event == "job_state"
                && f.data["job_id"] == job.id
                && f.data["status"] == "pending"),
            "A2: o `job_state pending` do job {} não chegou ao fluxo",
            job.id
        );
    }
}

#[test]
fn export_of_a_real_project_matches_the_content_length() {
    if !stack_enabled() {
        eprintln!("pulado: defina ARTIGO2MD_STACK=1 (exige a stack no ar)");
        return;
    }
    let (port, project) = (api_port(), project_id());
    let client = ApiClient::new(port).expect("cliente da API");

    // Primeiro pedido: cabeçalhos e corpo inteiro lido; o corpo tem de ter exatamente o `Content-Length`.
    let (declared, read_len, starts_with_zip, disposition) =
        tauri::async_runtime::block_on(async {
            let mut response = client
                .open_export(project)
                .await
                .unwrap_or_else(|e| panic!("A10: a API recusou a exportação: {e:?}"));
            let declared = response.content_length();
            let disposition = response
                .headers()
                .get("content-disposition")
                .and_then(|v| v.to_str().ok())
                .map(str::to_string);
            let (mut length, mut head) = (0u64, Vec::new());
            while let Some(chunk) = response.chunk().await.expect("corpo da exportação") {
                if head.len() < 2 {
                    head.extend_from_slice(&chunk[..chunk.len().min(2)]);
                }
                length += chunk.len() as u64;
            }
            (declared, length, head.starts_with(b"PK"), disposition)
        });
    assert_eq!(
        declared,
        Some(read_len),
        "A10: Content-Length × bytes recebidos"
    );
    assert!(
        starts_with_zip,
        "A10: o corpo não começa com a assinatura de zip"
    );
    assert_eq!(
        disposition.as_deref(),
        Some(format!("attachment; filename=\"projeto-{project}.zip\"").as_str()),
        "A10: Content-Disposition"
    );

    // Segundo pedido pelo caminho real do app (`save_export`): confere o total e troca o destino por `rename`. A API
    // libera a exportação ao terminar de enviar; uma recusa 409 `export_in_progress` logo depois é reconsultada.
    let dir = std::env::temp_dir().join(format!("artigo2md-roundtrip-{}", std::process::id()));
    fs::create_dir_all(&dir).expect("pasta temporária do teste");
    let dest = dir.join("saida.zip");
    let size = {
        let mut attempt = 0;
        loop {
            match tauri::async_runtime::block_on(save_export(&client, project, &dest)) {
                Ok(size) => break size,
                Err(e) if attempt < 10 && format!("{e:?}").contains("export_in_progress") => {
                    attempt += 1;
                    std::thread::sleep(Duration::from_millis(500));
                }
                Err(e) => panic!("A10: save_export falhou: {e:?}"),
            }
        }
    };
    let on_disk = fs::metadata(&dest).expect("arquivo gravado").len();
    let entries = fs::read_dir(&dir).unwrap().count();
    let magic = fs::read(&dest).unwrap();
    let _ = fs::remove_dir_all(&dir);
    assert_eq!(size, on_disk, "tamanho devolvido × arquivo gravado");
    assert!(
        magic.starts_with(b"PK"),
        "arquivo gravado sem assinatura de zip"
    );
    assert_eq!(entries, 1, "sobrou temporário na pasta de destino");
}
