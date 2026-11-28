//! Servidor HTTP mínimo em `127.0.0.1:0` e amostras de JSON da API, só para os testes do cliente e dos
//! comandos de projeto (nenhum teste depende da stack real).

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};

use serde_json::{json, Value};

use crate::api_client::ApiClient;

/// Pedido capturado pelo servidor simulado.
#[derive(Debug, Clone)]
pub(crate) struct Captured {
    pub(crate) method: String,
    pub(crate) target: String,
    pub(crate) headers: Vec<(String, String)>,
    pub(crate) body: Vec<u8>,
}

impl Captured {
    pub(crate) fn header(&self, name: &str) -> Option<&str> {
        self.headers
            .iter()
            .find(|(k, _)| k.eq_ignore_ascii_case(name))
            .map(|(_, v)| v.as_str())
    }
    pub(crate) fn json(&self) -> Value {
        serde_json::from_slice(&self.body).unwrap()
    }
}

pub(crate) struct Canned {
    pub(crate) status: u16,
    pub(crate) headers: Vec<(&'static str, String)>,
    pub(crate) body: Vec<u8>,
}

pub(crate) fn ok_json(status: u16, value: Value) -> Canned {
    Canned {
        status,
        headers: vec![("Content-Type", "application/json".into())],
        body: serde_json::to_vec(&value).unwrap(),
    }
}

pub(crate) fn error_json(status: u16, code: &str, message: &str) -> Canned {
    ok_json(status, json!({"error": {"code": code, "message": message}}))
}

pub(crate) type Handler = Arc<dyn Fn(&Captured) -> Canned + Send + Sync>;

/// Servidor HTTP mínimo em `127.0.0.1:0` (só nos testes), uma conexão por vez.
pub(crate) struct TestServer {
    pub(crate) port: u16,
    pub(crate) requests: Arc<Mutex<Vec<Captured>>>,
    pub(crate) stop: Arc<AtomicBool>,
}

impl TestServer {
    pub(crate) fn start(handler: impl Fn(&Captured) -> Canned + Send + Sync + 'static) -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let requests = Arc::new(Mutex::new(Vec::new()));
        let stop = Arc::new(AtomicBool::new(false));
        let handler: Handler = Arc::new(handler);
        let (reqs, stop_flag) = (Arc::clone(&requests), Arc::clone(&stop));
        std::thread::spawn(move || {
            for stream in listener.incoming() {
                if stop_flag.load(Ordering::SeqCst) {
                    break;
                }
                let Ok(mut stream) = stream else { continue };
                let Some(req) = read_request(&mut stream) else {
                    continue;
                };
                let canned = handler(&req);
                reqs.lock().unwrap().push(req);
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
        });
        Self {
            port,
            requests,
            stop,
        }
    }

    pub(crate) fn client(&self) -> ApiClient {
        ApiClient::new(self.port).unwrap()
    }

    pub(crate) fn requests(&self) -> Vec<Captured> {
        self.requests.lock().unwrap().clone()
    }
}

impl Drop for TestServer {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        let _ = TcpStream::connect(("127.0.0.1", self.port));
    }
}

pub(crate) fn read_request(stream: &mut TcpStream) -> Option<Captured> {
    let mut buf = Vec::new();
    let mut chunk = [0u8; 4096];
    let head_end = loop {
        if let Some(pos) = buf.windows(4).position(|w| w == b"\r\n\r\n") {
            break pos + 4;
        }
        let n = stream.read(&mut chunk).ok()?;
        if n == 0 {
            return None;
        }
        buf.extend_from_slice(&chunk[..n]);
    };
    let head = String::from_utf8_lossy(&buf[..head_end]).to_string();
    let mut lines = head.split("\r\n");
    let mut first = lines.next()?.split(' ');
    let method = first.next()?.to_string();
    let target = first.next()?.to_string();
    let headers: Vec<(String, String)> = lines
        .filter(|l| !l.is_empty())
        .filter_map(|l| l.split_once(':'))
        .map(|(k, v)| (k.trim().to_string(), v.trim().to_string()))
        .collect();
    let length = headers
        .iter()
        .find(|(k, _)| k.eq_ignore_ascii_case("content-length"))
        .and_then(|(_, v)| v.parse::<usize>().ok())
        .unwrap_or(0);
    let mut body = buf[head_end..].to_vec();
    while body.len() < length {
        let n = stream.read(&mut chunk).ok()?;
        if n == 0 {
            break;
        }
        body.extend_from_slice(&chunk[..n]);
    }
    Some(Captured {
        method,
        target,
        headers,
        body,
    })
}

pub(crate) fn run<T>(f: impl std::future::Future<Output = T>) -> T {
    tauri::async_runtime::block_on(f)
}

// Amostras só de teste, montadas campo a campo a partir de `api_types.rs`; ids e nomes são fictícios.
pub(crate) fn project_json(id: i64, name: &str, status: &str) -> Value {
    json!({"id": id, "name": name, "status": status,
           "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00"})
}
pub(crate) fn source_json(id: i64) -> Value {
    json!({"id": id, "project_id": 7, "kind": "folder", "mode": "in_place",
           "path": "/x/a", "created_at": "2026-01-01T00:00:00+00:00"})
}
pub(crate) fn job_json(id: i64, document_id: i64, status: &str) -> Value {
    json!({"id": id, "project_id": 7, "document_id": document_id, "requested_engine": "auto",
           "status": status, "requested_at": "2026-01-01T00:00:00+00:00",
           "started_at": null, "finished_at": null, "error_summary": null})
}
