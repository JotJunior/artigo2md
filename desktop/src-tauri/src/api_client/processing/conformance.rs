//! Conformidade de contrato e de rede (tarefas 6.1.1 e 6.1.2; SC-008, FR-001, FR-002, FR-029).
//!
//! 6.1.1: percorre todos os comandos do núcleo Rust contra o servidor simulado, captura método, alvo e corpo de cada
//! pedido e confere tudo contra a tabela "Rotas consumidas" de `contracts/project-api-usage.md` (lida do arquivo, não
//! copiada para o teste). A própria tabela é conferida contra o código da API (`src/artigo2md/api/`), que vale mais
//! que o documento: rota que o documento cita e a API não declara, motor fora de `REQUESTED_ENGINES` e par
//! status+código de erro fora de `errors.py` reprovam.
//!
//! 6.1.2: nenhum caminho de produção constrói cliente HTTP fora de `ApiClient`/cliente de streaming (sempre sem proxy,
//! sem seguir redirecionamento, base `http://127.0.0.1:<porta>`), e um proxy de ambiente não recebe conexão do
//! cliente de streaming.

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Duration;

use serde_json::json;

use super::REQUESTED_ENGINES;
use crate::processing_commands::{
    cancel_job_with, export_project_with, get_consumer_status_with, get_document_history_with,
    get_document_result_with, get_job_details_with, get_jobs_with, get_processing_snapshot_with,
    open_project_events_with, reprocess_document_with, retry_document_with, ProcessingState,
};
use crate::test_http::{error_json, job_json, ok_json, run, Canned, TestServer};

// ---- leitura do contrato e do código da API ----

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn read(relative: &str) -> String {
    let path = repo_root().join(relative);
    std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("não leu {}: {e}", path.display()))
}

/// Linha da tabela "Rotas consumidas" do contrato.
#[derive(Debug)]
struct DocRoute {
    id: String,
    method: String,
    /// Caminho como escrito no documento, sem a query.
    path: String,
    /// Texto da coluna "Corpo enviado".
    body: String,
    /// Pares (status, código) da coluna "Erros tratados".
    errors: Vec<(u16, String)>,
}

/// Troca `{nome}` e `<n>` por `#`, para comparar caminhos com ids concretos.
fn normalize_doc_path(path: &str) -> String {
    let mut out = String::new();
    let mut skip_until: Option<char> = None;
    for c in path.chars() {
        match (skip_until, c) {
            (Some(end), c) if c == end => skip_until = None,
            (Some(_), _) => {}
            (None, '{') => {
                skip_until = Some('}');
                out.push('#');
            }
            (None, '<') => {
                skip_until = Some('>');
                out.push('#');
            }
            (None, c) => out.push(c),
        }
    }
    out
}

/// `/v1/documents/3/history?limit=100&offset=200` → `/v1/documents/#/history?limit=100&offset=#`: ids e `offset`
/// viram `#`; `limit` continua literal (ele é fixo).
fn normalize_target(target: &str) -> String {
    let (path, query) = match target.split_once('?') {
        Some((p, q)) => (p, Some(q)),
        None => (target, None),
    };
    let path: Vec<String> = path
        .split('/')
        .map(|s| {
            if !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit()) {
                "#".to_string()
            } else {
                s.to_string()
            }
        })
        .collect();
    let mut out = path.join("/");
    if let Some(q) = query {
        let pairs: Vec<String> = q
            .split('&')
            .map(|p| match p.split_once('=') {
                Some(("offset", _)) => "offset=#".to_string(),
                _ => p.to_string(),
            })
            .collect();
        out.push('?');
        out.push_str(&pairs.join("&"));
    }
    out
}

/// Extrai os pares `NNN \`codigo\`` de um texto (coluna "Erros tratados").
fn status_code_pairs(cell: &str) -> Vec<(u16, String)> {
    let b = cell.as_bytes();
    let mut out = Vec::new();
    let mut i = 0;
    while i + 5 < b.len() {
        if b[i..i + 3].iter().all(u8::is_ascii_digit) && b[i + 3] == b' ' && b[i + 4] == b'`' {
            let status: u16 = cell[i..i + 3].parse().unwrap();
            let rest = &cell[i + 5..];
            if let Some(end) = rest.find('`') {
                out.push((status, rest[..end].to_string()));
                i += 5 + end;
                continue;
            }
        }
        i += 1;
    }
    out
}

fn documented_routes(doc: &str) -> Vec<DocRoute> {
    let mut rows = Vec::new();
    for line in doc.lines().filter(|l| l.starts_with("| A")) {
        let cells: Vec<&str> = line.split('|').map(str::trim).collect();
        let id = cells[1];
        let is_route_id =
            id.len() > 1 && id.starts_with('A') && id[1..].bytes().all(|b| b.is_ascii_digit());
        if !is_route_id {
            continue;
        }
        assert!(
            cells.len() >= 7,
            "linha da tabela com colunas a menos: {line}"
        );
        let (method, target) = cells[2]
            .trim_matches('`')
            .split_once(' ')
            .unwrap_or_else(|| panic!("método e caminho ilegíveis em {id}: {}", cells[2]));
        rows.push(DocRoute {
            id: id.to_string(),
            method: method.to_string(),
            // A query fica: a conferência de `limit=100` depende dela.
            path: normalize_doc_path(target),
            body: cells[3].to_string(),
            errors: status_code_pairs(cells[5]),
        });
    }
    rows
}

/// Motores da linha "`<motor>` ∈ ..." do contrato.
fn documented_engines(doc: &str) -> Vec<String> {
    let line = doc
        .lines()
        .find(|l| l.contains("`<motor>` ∈"))
        .expect("linha dos motores no contrato");
    let list = line.split('∈').nth(1).unwrap();
    let list = list.split(" (fonte").next().unwrap();
    list.split('`')
        .skip(1)
        .step_by(2)
        .map(str::to_string)
        .collect()
}

/// `REQUESTED_ENGINES` de `store/models.py`.
fn api_engines() -> Vec<String> {
    let models = read("src/artigo2md/store/models.py");
    let line = models
        .lines()
        .find(|l| l.starts_with("REQUESTED_ENGINES ="))
        .expect("REQUESTED_ENGINES em store/models.py");
    let inside = line.split('(').nth(1).unwrap().split(')').next().unwrap();
    inside
        .split(',')
        .map(|s| s.trim().trim_matches('"').to_string())
        .filter(|s| !s.is_empty())
        .collect()
}

/// Rotas declaradas em `src/artigo2md/api/routes/*.py`: (MÉTODO, caminho normalizado com `#`).
fn api_routes() -> BTreeSet<(String, String)> {
    let prefix_v1 = read("src/artigo2md/api/routes/__init__.py")
        .lines()
        .find(|l| l.starts_with("V1_PREFIX ="))
        .and_then(|l| l.split('"').nth(1).map(str::to_string))
        .expect("V1_PREFIX em routes/__init__.py");
    let dir = repo_root().join("src/artigo2md/api/routes");
    let mut out = BTreeSet::new();
    for entry in std::fs::read_dir(&dir).expect("pasta das rotas da API") {
        let path = entry.unwrap().path();
        if path.extension().and_then(|e| e.to_str()) != Some("py") {
            continue;
        }
        let text = std::fs::read_to_string(&path).unwrap();
        let prefix = text
            .lines()
            .find(|l| l.starts_with("router = APIRouter("))
            .and_then(|l| l.split("prefix=\"").nth(1))
            .and_then(|r| r.split('"').next())
            .unwrap_or("");
        for line in text.lines() {
            let Some(rest) = line.strip_prefix("@router.") else {
                continue;
            };
            let Some((method, tail)) = rest.split_once("(\"") else {
                continue;
            };
            let route = tail.split('"').next().unwrap();
            out.insert((
                method.to_ascii_uppercase(),
                normalize_doc_path(&format!("{prefix_v1}{prefix}{route}")),
            ));
        }
    }
    out
}

/// `ERRORS` de `api/errors.py`: código → status.
fn api_error_table() -> BTreeMap<String, u16> {
    let text = read("src/artigo2md/api/errors.py");
    let lines: Vec<&str> = text.lines().collect();
    let mut table = BTreeMap::new();
    for (i, line) in lines.iter().enumerate() {
        let Some((head, tail)) = line.split_once("\": ErrorSpec(") else {
            continue;
        };
        let code = head.trim().trim_start_matches('"').to_string();
        let tail = if tail.trim().is_empty() {
            lines[i + 1].trim()
        } else {
            tail.trim()
        };
        let status: u16 = tail
            .chars()
            .take_while(char::is_ascii_digit)
            .collect::<String>()
            .parse()
            .unwrap_or_else(|_| panic!("status ilegível para {code}"));
        table.insert(code, status);
    }
    table
}

// ---- servidor simulado de todas as rotas ----

const SAMPLE_TIME: &str = "2026-01-01T00:00:00+00:00";

fn handler(req: &crate::test_http::Captured) -> Canned {
    let doc = json!({"document_id": 3, "project_id": 7, "source_id": 1, "path": "/x/doc3.pdf",
                     "status": "failed", "latest_job_id": 13, "latest_job_requested_at": SAMPLE_TIME,
                     "last_result": {"job_id": 9, "markdown_path": "/x/m.md", "engine": "docling",
                                     "score": 80.0, "accepted": true, "created_at": SAMPLE_TIME}});
    let attempt = json!({"id": 1, "job_id": 5, "position": 1, "engine": "docling", "seconds": 1.5,
                         "quality": null, "error": null, "created_at": SAMPLE_TIME});
    let (method, target) = (req.method.as_str(), req.target.as_str());
    match (method, target) {
        ("GET", "/v1/projects/7/documents") => ok_json(200, json!({"documents": [doc]})),
        ("GET", "/v1/projects/7/events") => Canned {
            status: 200,
            headers: vec![("Content-Type", "text/event-stream".into())],
            body: b": keep-alive\n\n".to_vec(),
        },
        ("GET", "/v1/jobs/5") => ok_json(200, job_json(5, 3, "running")),
        ("GET", "/v1/jobs/13") => {
            let mut job = job_json(13, 3, "failed");
            job["requested_engine"] = json!("docling");
            ok_json(200, job)
        }
        ("POST", "/v1/jobs/5/cancel") => ok_json(200, job_json(5, 3, "cancelled")),
        ("GET", "/v1/jobs/5/attempts") => ok_json(200, json!({"attempts": [attempt]})),
        ("GET", "/v1/documents/3/result") => ok_json(
            200,
            json!({"result": {"job_id": 9, "markdown_path": "/x/m.md", "engine": "docling", "quality": null,
                              "warnings": [], "created_at": SAMPLE_TIME},
                   "attempts": [attempt]}),
        ),
        ("GET", "/v1/documents/3/history?limit=100&offset=0") => ok_json(
            200,
            json!({"events": [{"id": 1, "project_id": 7, "document_id": 3, "job_id": null,
                               "event_type": "job_created", "occurred_at": SAMPLE_TIME,
                               "message": "Job criado."}]}),
        ),
        ("GET", "/v1/status") => ok_json(
            200,
            json!({"consumer": {"connected": true, "last_event_at": null}, "publisher": {"connected": true}}),
        ),
        ("POST", "/v1/documents/3/jobs") => ok_json(202, job_json(20, 3, "pending")),
        ("GET", "/v1/projects/7/export") => Canned {
            status: 200,
            headers: vec![("Content-Type", "application/zip".into())],
            body: b"PK-conteudo".to_vec(),
        },
        _ => error_json(404, "not_found", "Rota fora do contrato."),
    }
}

/// Aciona cada comando do núcleo Rust (as funções `*_with` que os comandos Tauri chamam) uma vez, mais um
/// `reprocess_document_with` por motor.
fn drive_every_command(server: &TestServer, export_to: &Path) {
    let client = server.client();
    let processing = ProcessingState::default();
    run(async {
        open_project_events_with(&processing, &client, 7, Duration::from_secs(5), |_| true)
            .await
            .unwrap();
        get_processing_snapshot_with(&client, 7).await.unwrap();
        get_jobs_with(&client, &[5]).await.unwrap();
        get_consumer_status_with(&client).await.unwrap();
        cancel_job_with(&client, 5).await.unwrap();
        get_job_details_with(&client, 5).await.unwrap();
        get_document_result_with(&client, 3).await.unwrap();
        get_document_history_with(&client, 3, 0).await.unwrap();
        retry_document_with(&client, 7, 3).await.unwrap();
        for engine in REQUESTED_ENGINES {
            reprocess_document_with(&client, 7, 3, engine)
                .await
                .unwrap();
        }
        let dest = export_to.to_path_buf();
        export_project_with(
            &processing,
            &client,
            7,
            move |_| async move { Ok(Some(dest)) },
        )
        .await
        .unwrap();
    });
}

// ---- 6.1.1 ----

#[test]
fn the_documented_table_matches_the_api_source_code() {
    let doc = read("docs/specs/desktop-processing/contracts/project-api-usage.md");
    let rows = documented_routes(&doc);
    assert_eq!(
        rows.iter().map(|r| r.id.as_str()).collect::<Vec<_>>(),
        ["A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9", "A10", "A11"],
        "a tabela precisa ter A1..A11"
    );
    let real = api_routes();
    for row in &rows {
        let path = row.path.split('?').next().unwrap().to_string();
        assert!(
            real.contains(&(row.method.clone(), path.clone())),
            "{} ({} {path}) não existe em src/artigo2md/api/routes: vale o código da API",
            row.id,
            row.method
        );
    }
    let errors = api_error_table();
    for row in &rows {
        for (status, code) in &row.errors {
            assert_eq!(
                errors.get(code),
                Some(status),
                "{}: {status} `{code}` não confere com src/artigo2md/api/errors.py",
                row.id
            );
        }
    }
    assert_eq!(
        documented_engines(&doc),
        api_engines(),
        "motores do contrato × REQUESTED_ENGINES de store/models.py"
    );
}

#[test]
fn the_client_engine_list_is_the_documented_and_the_api_one() {
    let doc = read("docs/specs/desktop-processing/contracts/project-api-usage.md");
    let client: Vec<String> = REQUESTED_ENGINES.iter().map(|s| s.to_string()).collect();
    assert_eq!(client, documented_engines(&doc));
    assert_eq!(client, api_engines());
}

#[test]
fn the_route_builders_produce_exactly_the_documented_paths() {
    use super::route;
    let doc = read("docs/specs/desktop-processing/contracts/project-api-usage.md");
    let by_id: BTreeMap<String, DocRoute> = documented_routes(&doc)
        .into_iter()
        .map(|r| (r.id.clone(), r))
        .collect();
    let built: [(&str, &str, String); 11] = [
        ("A1", "GET", route::documents(7)),
        ("A2", "GET", route::events(7)),
        ("A3", "GET", route::job(5)),
        ("A4", "POST", route::cancel_job(5)),
        ("A5", "GET", route::job_attempts(5)),
        ("A6", "GET", route::document_result(3)),
        ("A7", "GET", route::job_result(5)),
        ("A8", "GET", route::document_history(3, 100, 200)),
        ("A9", "POST", route::document_jobs(3)),
        ("A10", "GET", route::export(7)),
        ("A11", "GET", route::status()),
    ];
    for (id, method, path) in built {
        let row = &by_id[id];
        assert_eq!(row.method, method, "{id}: método");
        assert_eq!(row.path, normalize_target(&path), "{id}: caminho");
    }
}

#[test]
fn every_request_of_every_command_is_in_the_table_with_the_documented_body() {
    let doc = read("docs/specs/desktop-processing/contracts/project-api-usage.md");
    let rows = documented_routes(&doc);
    let engines = documented_engines(&doc);
    let server = TestServer::start(handler);
    let dir = tempfile::tempdir().unwrap();
    drive_every_command(&server, &dir.path().join("saida.zip"));

    let requests = server.requests();
    assert!(!requests.is_empty());
    let mut seen_rows: BTreeSet<String> = BTreeSet::new();
    let mut engines_sent: BTreeSet<String> = BTreeSet::new();
    for req in &requests {
        let target = normalize_target(&req.target);
        let row = rows
            .iter()
            .find(|r| r.method == req.method && r.path == target)
            .unwrap_or_else(|| {
                panic!(
                    "{} {} não está na tabela de contracts/project-api-usage.md",
                    req.method, req.target
                )
            });
        seen_rows.insert(row.id.clone());
        if row.body.contains("\"engine\"") {
            let body = req.json();
            let object = body.as_object().expect("corpo de A9 é um objeto");
            assert_eq!(object.len(), 1, "A9 envia só `engine`: {body}");
            let engine = object["engine"].as_str().expect("engine é texto");
            assert!(engines.iter().any(|e| e == engine), "motor {engine:?}");
            engines_sent.insert(engine.to_string());
        } else {
            assert!(
                req.body.is_empty(),
                "{} {}: a tabela diz `{}` e o pedido levou corpo",
                req.method,
                req.target,
                row.body
            );
        }
    }
    // A7 não é usada pelo desenho (o contrato diz "sem uso obrigatório"); todas as outras, sim.
    let expected: BTreeSet<String> = rows
        .iter()
        .map(|r| r.id.clone())
        .filter(|id| id != "A7")
        .collect();
    assert_eq!(seen_rows, expected, "linhas da tabela exercitadas");
    let all: BTreeSet<String> = engines.into_iter().collect();
    assert_eq!(engines_sent, all, "os cinco motores chegam em A9");
}

// ---- 6.1.2 ----

#[test]
fn every_request_goes_to_loopback_without_origin() {
    let server = TestServer::start(handler);
    let dir = tempfile::tempdir().unwrap();
    drive_every_command(&server, &dir.path().join("saida.zip"));
    let expected_host = format!("127.0.0.1:{}", server.port);
    for req in server.requests() {
        assert_eq!(
            req.header("host"),
            Some(expected_host.as_str()),
            "{} {}",
            req.method,
            req.target
        );
        assert!(
            req.header("origin").is_none(),
            "{} {}",
            req.method,
            req.target
        );
    }
}

/// Código de produção de um arquivo: até o módulo `tests` de fim de arquivo, sem linhas de comentário.
fn production_code(text: &str) -> String {
    let cut = text.split("#[cfg(test)]\nmod tests").next().unwrap_or(text);
    cut.lines()
        .filter(|l| !l.trim_start().starts_with("//"))
        .collect::<Vec<_>>()
        .join("\n")
}

fn rust_sources(dir: &Path, out: &mut Vec<PathBuf>) {
    for entry in std::fs::read_dir(dir).unwrap() {
        let path = entry.unwrap().path();
        if path.is_dir() {
            rust_sources(&path, out);
        } else if path.extension().and_then(|e| e.to_str()) == Some("rs") {
            out.push(path);
        }
    }
}

#[test]
fn production_code_builds_http_clients_only_without_proxy_and_without_redirects() {
    let src = Path::new(env!("CARGO_MANIFEST_DIR")).join("src");
    let mut files = Vec::new();
    rust_sources(&src, &mut files);
    // Arquivos inteiros de teste (declarados com `#[cfg(test)] mod` em lib.rs).
    files.retain(|p| {
        !matches!(
            p.file_name().and_then(|n| n.to_str()),
            Some("test_http.rs" | "test_sse.rs" | "conformance.rs")
        )
    });
    let mut builders = Vec::new();
    for file in &files {
        let code = production_code(&std::fs::read_to_string(file).unwrap());
        let name = file.strip_prefix(&src).unwrap().display().to_string();
        for forbidden in ["reqwest::get(", "reqwest::blocking", "ClientBuilder"] {
            assert!(!code.contains(forbidden), "{name} usa {forbidden}");
        }
        // `Client::new(` do reqwest não passa por `.no_proxy()`; `ApiClient::new(` é o nosso e não conta.
        for (at, _) in code.match_indices("Client::new(") {
            assert!(
                code[..at].ends_with("Api"),
                "{name} constrói um cliente HTTP sem `.no_proxy()`"
            );
        }
        // `assistant/guide.rs` é dado do guia do Ollama (endereços oficiais como texto copiável e fontes
        // citadas): não abre conexão; `the_guide_builds_no_http_client` garante que ele não tem cliente.
        if name != "assistant/guide.rs" {
            assert!(!code.contains("https://"), "{name} cita um endereço https");
        }
        for (at, _) in code.match_indices("http://") {
            assert!(
                code[at..].starts_with("http://127.0.0.1"),
                "{name} cita um endereço http fora de 127.0.0.1"
            );
        }
        for (at, _) in code.match_indices("Client::builder(") {
            let window: String = code[at..].chars().take(400).collect();
            assert!(
                window.contains(".no_proxy()"),
                "{name}: cliente sem `.no_proxy()`"
            );
            assert!(
                window.contains("redirect(reqwest::redirect::Policy::none())"),
                "{name}: cliente que segue redirecionamento"
            );
            builders.push(name.clone());
        }
    }
    builders.sort();
    assert_eq!(
        builders,
        [
            "api_client.rs",
            "api_client/processing.rs",
            "assistant/ollama.rs"
        ],
        "só o `ApiClient` e o cliente de streaming constroem clientes HTTP"
    );
}

#[test]
fn the_streaming_client_does_not_connect_to_an_environment_proxy() {
    use std::net::TcpListener;
    let proxy = TcpListener::bind("127.0.0.1:0").unwrap();
    proxy.set_nonblocking(true).unwrap();
    let proxy_port = proxy.local_addr().unwrap().port();
    let accepted = Arc::new(AtomicUsize::new(0));
    let counter = Arc::clone(&accepted);
    let stop = Arc::new(std::sync::atomic::AtomicBool::new(false));
    let stop_flag = Arc::clone(&stop);
    let watcher = std::thread::spawn(move || {
        while !stop_flag.load(Ordering::SeqCst) {
            if proxy.accept().is_ok() {
                counter.fetch_add(1, Ordering::SeqCst);
            }
            std::thread::sleep(Duration::from_millis(5));
        }
    });

    // `all_proxy` em minúsculas: nenhum teste herdado usa esse nome (o herdado mexe em HTTP_PROXY/http_proxy/
    // ALL_PROXY), então este teste não disputa a variável com ele.
    std::env::set_var("all_proxy", format!("http://127.0.0.1:{proxy_port}"));
    let server = TestServer::start(handler);
    let client = server.client();
    run(async {
        // Controle: um cliente sem `.no_proxy()` PASSA pelo proxy; sem isso o teste não provaria nada.
        let control = reqwest::Client::builder().build().unwrap();
        let _ = control
            .get(format!("{}/v1/status", client.base_url()))
            .timeout(Duration::from_millis(300))
            .send()
            .await;
        let after_control = accepted.load(Ordering::SeqCst);
        assert!(
            after_control >= 1,
            "o controle não alcançou o proxy: o teste de ausência de proxy seria vazio"
        );
        let mut events = client.open_events(7).await.unwrap();
        while events.chunk().await.unwrap().is_some() {}
        let mut export = client.open_export(7).await.unwrap();
        while export.chunk().await.unwrap().is_some() {}
        client.consumer_status().await.unwrap();
        assert_eq!(
            accepted.load(Ordering::SeqCst),
            after_control,
            "o cliente do app abriu conexão com o proxy do ambiente"
        );
    });
    std::env::remove_var("all_proxy");
    stop.store(true, Ordering::SeqCst);
    watcher.join().unwrap();
    let paths: Vec<String> = server.requests().iter().map(|r| r.target.clone()).collect();
    assert!(paths.contains(&"/v1/projects/7/events".to_string()));
    assert!(paths.contains(&"/v1/projects/7/export".to_string()));
    assert!(paths.contains(&"/v1/status".to_string()));
}
