//! Servidor SSE simulado em `127.0.0.1:0`, só para os testes do núcleo Rust do monitor (feature
//! `desktop-processing`; nenhum teste depende da stack real).
//!
//! O formato reproduz o que `src/artigo2md/api/live.py` emite de fato: `event: <nome>\ndata: <json numa linha>\n\n`
//! (`format_event`), o comentário `: keep-alive\n\n` (`KEEPALIVE_FRAME`), cabeçalhos `Content-Type:
//! text/event-stream`, `Cache-Control: no-cache` e `X-Accel-Buffering: no` (`routes/events.py`, `SSE_HEADERS`) e o
//! corpo em `Transfer-Encoding: chunked`, como o servidor ASGI entrega um `StreamingResponse`. Antes de abrir o
//! fluxo a API responde JSON de erro (404 `not_found`, 503 `too_many_streams`; `contracts/live-events.md`).
//!
//! Cada conexão roda numa thread própria, para os testes de reconexão e de abertura que substitui a anterior.

use std::io::Write;
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde_json::{json, Value};

use crate::test_http::{error_json, read_request, Canned, Captured};

/// Um passo do roteiro de uma conexão de fluxo.
#[derive(Debug, Clone)]
pub(crate) enum Step {
    /// Bytes enviados como um único pedaço (chunk HTTP). Um quadro pode ser dividido em vários `Raw`.
    Raw(Vec<u8>),
    /// Espera antes do próximo passo (quadros espaçados no tempo).
    Pause(Duration),
    /// Mantém a conexão aberta e muda até o servidor parar ou o cliente desconectar (leitura parada).
    Hold,
    /// Encerramento normal: pedaço final `0\r\n\r\n` e fechamento.
    Close,
    /// Encerramento brusco: fecha o socket sem o pedaço final.
    Abort,
}

/// O que o servidor responde a um pedido.
pub(crate) enum Reply {
    /// JSON de erro (ou qualquer corpo com `Content-Length`) antes de abrir o fluxo.
    Json(Canned),
    /// Abre `text/event-stream` e executa o roteiro.
    Stream(Vec<Step>),
}

/// Quadro `event:` + `data:` no formato de `live.py::format_event` (JSON compacto numa linha, sem `id:`). A ordem das
/// chaves do objeto não é semântica em JSON (aqui saem em ordem alfabética).
pub(crate) fn frame(name: &str, data: &Value) -> Vec<u8> {
    format!(
        "event: {name}\ndata: {}\n\n",
        serde_json::to_string(data).unwrap()
    )
    .into_bytes()
}

/// Quadro `progress` com os campos de `live.py::progress_data`.
pub(crate) fn progress(job_id: i64, document_id: i64, attempt: i64, message: &str) -> Vec<u8> {
    frame(
        "progress",
        &json!({"job_id": job_id, "document_id": document_id, "attempt": attempt,
                "message": message, "emitted_at": "2026-01-01T00:00:00Z"}),
    )
}

/// Quadro `warning`, com o mesmo formato de `progress` (`contracts/live-events.md`).
pub(crate) fn warning(job_id: i64, document_id: i64, attempt: i64, message: &str) -> Vec<u8> {
    frame(
        "warning",
        &json!({"job_id": job_id, "document_id": document_id, "attempt": attempt,
                "message": message, "emitted_at": "2026-01-01T00:00:00Z"}),
    )
}

/// Quadro `job_state` com os campos de `live.py::job_state_data` (`attempt` pode ser `None` = `null`).
pub(crate) fn job_state(
    job_id: i64,
    document_id: i64,
    attempt: Option<i64>,
    status: &str,
    message: &str,
) -> Vec<u8> {
    frame(
        "job_state",
        &json!({"job_id": job_id, "document_id": document_id, "attempt": attempt,
                "status": status, "message": message}),
    )
}

/// Comentário de keep-alive (`live.py::KEEPALIVE_FRAME`).
pub(crate) fn keep_alive() -> Vec<u8> {
    b": keep-alive\n\n".to_vec()
}

/// Quadro com `data:` que não é JSON (malformado).
pub(crate) fn malformed() -> Vec<u8> {
    b"event: progress\ndata: {isto nao e json\n\n".to_vec()
}

/// Quadro `progress` válido cuja `message` faz o quadro inteiro passar de `total_bytes`.
pub(crate) fn oversized(total_bytes: usize) -> Vec<u8> {
    let filler = "x".repeat(total_bytes);
    progress(1, 1, 1, &filler)
}

/// 404 `not_found` em JSON antes de abrir o fluxo (projeto inexistente).
pub(crate) fn not_found() -> Reply {
    Reply::Json(error_json(404, "not_found", "Projeto não encontrado."))
}

/// 503 `too_many_streams` em JSON antes de abrir o fluxo (teto de 32 conexões).
pub(crate) fn too_many_streams() -> Reply {
    Reply::Json(error_json(
        503,
        "too_many_streams",
        "Conexões ao vivo demais abertas.",
    ))
}

type Script = Arc<dyn Fn(usize, &Captured) -> Reply + Send + Sync>;

/// Servidor de SSE simulado. O roteiro recebe o índice da conexão (0, 1, ...) e o pedido capturado.
pub(crate) struct SseServer {
    pub(crate) port: u16,
    pub(crate) requests: Arc<Mutex<Vec<Captured>>>,
    pub(crate) stop: Arc<AtomicBool>,
}

impl SseServer {
    pub(crate) fn start(
        script: impl Fn(usize, &Captured) -> Reply + Send + Sync + 'static,
    ) -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let requests = Arc::new(Mutex::new(Vec::new()));
        let stop = Arc::new(AtomicBool::new(false));
        let counter = Arc::new(AtomicUsize::new(0));
        let script: Script = Arc::new(script);
        let (reqs, stop_flag) = (Arc::clone(&requests), Arc::clone(&stop));
        std::thread::spawn(move || {
            for stream in listener.incoming() {
                if stop_flag.load(Ordering::SeqCst) {
                    break;
                }
                let Ok(stream) = stream else { continue };
                let index = counter.fetch_add(1, Ordering::SeqCst);
                let (script, reqs, stop_flag) = (
                    Arc::clone(&script),
                    Arc::clone(&reqs),
                    Arc::clone(&stop_flag),
                );
                std::thread::spawn(move || serve(stream, index, &script, &reqs, &stop_flag));
            }
        });
        Self {
            port,
            requests,
            stop,
        }
    }

    /// Servidor que responde a toda conexão com o mesmo roteiro.
    pub(crate) fn streaming(steps: Vec<Step>) -> Self {
        Self::start(move |_, _| Reply::Stream(steps.clone()))
    }

    pub(crate) fn requests(&self) -> Vec<Captured> {
        self.requests.lock().unwrap().clone()
    }
}

impl Drop for SseServer {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        let _ = TcpStream::connect(("127.0.0.1", self.port));
    }
}

fn serve(
    mut stream: TcpStream,
    index: usize,
    script: &Script,
    reqs: &Mutex<Vec<Captured>>,
    stop: &AtomicBool,
) {
    let Some(req) = read_request(&mut stream) else {
        return;
    };
    let reply = script(index, &req);
    reqs.lock().unwrap().push(req);
    match reply {
        Reply::Json(canned) => write_json(&mut stream, &canned),
        Reply::Stream(steps) => write_stream(&mut stream, &steps, stop),
    }
}

fn write_json(stream: &mut TcpStream, canned: &Canned) {
    let mut head = format!(
        "HTTP/1.1 {} X\r\nContent-Length: {}\r\nConnection: close\r\n",
        canned.status,
        canned.body.len()
    );
    for (k, v) in &canned.headers {
        head.push_str(&format!("{k}: {v}\r\n"));
    }
    head.push_str("\r\n");
    let _ = stream.write_all(head.as_bytes());
    let _ = stream.write_all(&canned.body);
    let _ = stream.flush();
}

fn write_stream(stream: &mut TcpStream, steps: &[Step], stop: &AtomicBool) {
    let head = "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-cache\r\n\
                X-Accel-Buffering: no\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n";
    if stream.write_all(head.as_bytes()).is_err() || stream.flush().is_err() {
        return;
    }
    for step in steps {
        match step {
            Step::Raw(bytes) => {
                let mut chunk = format!("{:x}\r\n", bytes.len()).into_bytes();
                chunk.extend_from_slice(bytes);
                chunk.extend_from_slice(b"\r\n");
                if stream.write_all(&chunk).is_err() || stream.flush().is_err() {
                    return; // o cliente desconectou
                }
            }
            Step::Pause(d) => std::thread::sleep(*d),
            Step::Hold => {
                // Sonda de escrita vazia não existe em HTTP chunked; basta esperar o servidor parar.
                while !stop.load(Ordering::SeqCst) {
                    std::thread::sleep(Duration::from_millis(20));
                }
                return;
            }
            Step::Close => {
                let _ = stream.write_all(b"0\r\n\r\n");
                let _ = stream.flush();
                return;
            }
            Step::Abort => return,
        }
    }
    // Roteiro sem `Close`/`Abort` explícito termina como `Close`.
    let _ = stream.write_all(b"0\r\n\r\n");
    let _ = stream.flush();
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_http::run;

    async fn read_all(port: u16, path: &str) -> (u16, Vec<(String, String)>, Vec<Vec<u8>>) {
        let client = reqwest::Client::builder().no_proxy().build().unwrap();
        let mut response = client
            .get(format!("http://127.0.0.1:{port}{path}"))
            .send()
            .await
            .unwrap();
        let status = response.status().as_u16();
        let headers = response
            .headers()
            .iter()
            .map(|(k, v)| (k.to_string(), v.to_str().unwrap().to_string()))
            .collect();
        let mut chunks = Vec::new();
        while let Ok(Some(chunk)) = response.chunk().await {
            chunks.push(chunk.to_vec());
        }
        (status, headers, chunks)
    }

    #[test]
    fn frames_follow_the_wire_format_of_live_py() {
        assert_eq!(
            String::from_utf8(progress(3, 9, 2, "Lendo")).unwrap(),
            "event: progress\ndata: {\"attempt\":2,\"document_id\":9,\"emitted_at\":\"2026-01-01T00:00:00Z\",\
             \"job_id\":3,\"message\":\"Lendo\"}\n\n"
        );
        let state = String::from_utf8(job_state(3, 9, None, "pending", "Job criado.")).unwrap();
        assert!(state.starts_with("event: job_state\ndata: {"));
        assert!(state.contains("\"attempt\":null"));
        assert!(state.ends_with("}\n\n"));
        assert_eq!(keep_alive(), b": keep-alive\n\n");
    }

    #[test]
    fn smoke_opens_sends_two_frames_and_closes() {
        let server = SseServer::streaming(vec![
            Step::Raw(job_state(1, 1, None, "pending", "Job criado.")),
            Step::Pause(Duration::from_millis(30)),
            Step::Raw(progress(1, 1, 1, "Convertendo")),
            Step::Close,
        ]);
        let (status, headers, chunks) = run(read_all(server.port, "/v1/projects/7/events"));
        assert_eq!(status, 200);
        let header = |name: &str| {
            headers
                .iter()
                .find(|(k, _)| k.eq_ignore_ascii_case(name))
                .map(|(_, v)| v.as_str())
        };
        assert_eq!(header("content-type"), Some("text/event-stream"));
        assert_eq!(header("cache-control"), Some("no-cache"));
        assert_eq!(chunks.len(), 2, "dois quadros, um por pedaço");
        assert!(chunks[0].starts_with(b"event: job_state\n"));
        assert!(chunks[1].starts_with(b"event: progress\n"));
        let reqs = server.requests();
        assert_eq!(reqs.len(), 1);
        assert_eq!(reqs[0].method, "GET");
        assert_eq!(reqs[0].target, "/v1/projects/7/events");
    }

    #[test]
    fn answers_json_errors_before_opening_the_stream() {
        let server = SseServer::start(|i, _| {
            if i == 0 {
                not_found()
            } else {
                too_many_streams()
            }
        });
        let (status, headers, chunks) = run(read_all(server.port, "/v1/projects/9/events"));
        assert_eq!(status, 404);
        assert!(headers
            .iter()
            .any(|(k, v)| k == "content-type" && v == "application/json"));
        let body: Value = serde_json::from_slice(&chunks.concat()).unwrap();
        assert_eq!(body["error"]["code"], "not_found");
        let (status, _, chunks) = run(read_all(server.port, "/v1/projects/9/events"));
        assert_eq!(status, 503);
        let body: Value = serde_json::from_slice(&chunks.concat()).unwrap();
        assert_eq!(body["error"]["code"], "too_many_streams");
    }

    #[test]
    fn can_emit_keep_alive_malformed_split_and_oversized_frames() {
        let whole = progress(1, 2, 1, "Dividido");
        let (a, b) = whole.split_at(10);
        let big = oversized(2 * 1024 * 1024);
        let server = SseServer::streaming(vec![
            Step::Raw(keep_alive()),
            Step::Raw(malformed()),
            Step::Raw(a.to_vec()),
            Step::Raw(b.to_vec()),
            Step::Raw(warning(1, 2, 1, "Falha passageira")),
            Step::Raw(big.clone()),
            Step::Abort,
        ]);
        let (status, _, chunks) = run(read_all(server.port, "/v1/projects/7/events"));
        assert_eq!(status, 200);
        let all = chunks.concat();
        assert!(all.starts_with(b": keep-alive\n\n"));
        assert!(all.windows(whole.len()).any(|w| w == whole.as_slice()));
        assert!(all.len() > big.len(), "o quadro grande chegou inteiro");
        assert!(String::from_utf8_lossy(&all).contains("event: warning\n"));
    }

    #[test]
    fn every_connection_gets_its_own_index() {
        let server = SseServer::start(|i, _| {
            Reply::Stream(vec![Step::Raw(progress(i as i64, 1, 1, "n")), Step::Close])
        });
        for expected in 0..3 {
            let (_, _, chunks) = run(read_all(server.port, "/v1/projects/7/events"));
            let text = String::from_utf8(chunks.concat()).unwrap();
            assert!(text.contains(&format!("\"job_id\":{expected}")), "{text}");
        }
        assert_eq!(server.requests().len(), 3);
    }

    #[test]
    fn hold_keeps_the_connection_open_until_the_reader_times_out() {
        let server = SseServer::streaming(vec![Step::Raw(keep_alive()), Step::Hold]);
        let outcome = run(async {
            let client = reqwest::Client::builder()
                .no_proxy()
                .read_timeout(Duration::from_millis(200))
                .build()
                .unwrap();
            let mut response = client
                .get(format!(
                    "http://127.0.0.1:{}/v1/projects/7/events",
                    server.port
                ))
                .send()
                .await
                .unwrap();
            let first = response.chunk().await.unwrap().unwrap().to_vec();
            let second = response.chunk().await;
            (first, second.is_err())
        });
        assert_eq!(outcome.0, b": keep-alive\n\n");
        assert!(outcome.1, "sem novos bytes o read_timeout dispara");
    }
}
