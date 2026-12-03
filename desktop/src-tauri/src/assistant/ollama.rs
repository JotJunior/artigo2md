//! Diagnóstico do Ollama no Mac (spec FR-019, FR-020, SC-006; research D8 e D9; data-model OllamaDiagnosis).
//!
//! Só leitura: consulta `http://127.0.0.1:<porta>` (`/api/version`, `/api/tags` e `/api/show`, S11/S12) sem
//! proxy e sem redirecionamento, com tempo-limite total de 5 s. Nada é iniciado, baixado nem instalado
//! (FR-019) e nenhuma conexão sai do loopback: o tipo recebe só a porta, nunca host nem URL. A porta é a
//! configurada pelo usuário (padrão 11434, dec-047); só ela é consultada: o app não procura o Ollama em outras
//! portas, não lista processos e não lê o ambiente do `launchd`. Porta sem resposta com o executável presente é
//! "instalado e parado" (a interface lembra de conferir a porta). A sonda a partir do container
//! (`GET /v1/assistant/local-provider`) entra como dado já lido pelo chamador.

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, Instant};

use reqwest::{Client, Method};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::stack::exec::{self, ExecSpec, Stream};
use crate::stack::locate::{current_uid, is_trusted_executable};
use crate::stack::runtime::RuntimeKind;
use crate::stack::secret::Masker;

/// Porta padrão do Ollama (S11: "Ollama binds 127.0.0.1 port 11434 by default").
pub const OLLAMA_PORT: u16 = 11434;
/// Tempo total do diagnóstico (SC-006).
pub const TOTAL_TIMEOUT: Duration = Duration::from_secs(5);
/// Teto de bytes lidos de cada resposta do Ollama.
const MAX_BODY_BYTES: usize = 1024 * 1024;
/// Quantos modelos têm as capacidades lidas por `/api/show` (o resto fica `unknown`).
const MAX_SHOWN_MODELS: usize = 50;
/// Tempo do shell de login que procura o `ollama` no `PATH` (cabe no total de 5 s).
const SHELL_LOOKUP_TIMEOUT: Duration = Duration::from_secs(2);

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OllamaState {
    NotInstalled,
    InstalledStopped,
    RunningNoModels,
    Ready,
    Unreachable,
}

/// Suporte a ferramentas (research D8): `tools` em `capabilities` → `supported`; `/api/show` sem `tools`
/// → `unsupported`; falha ou lista ausente → `unknown`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ToolSupport {
    Supported,
    Unsupported,
    Unknown,
}

/// Streaming é o padrão de `/api/chat` em todos os modelos (research D8).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum StreamingSupport {
    Supported,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct LocalModel {
    pub name: String,
    pub tools: ToolSupport,
    pub streaming: StreamingSupport,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct OllamaDiagnosis {
    pub state: OllamaState,
    /// Porta consultada em `127.0.0.1` (a configurada pelo usuário; padrão 11434).
    pub port: u16,
    pub models: Vec<LocalModel>,
    /// Tipo de runtime de containers em uso (`None` sem stack ou sem runtime identificado).
    pub runtime: Option<RuntimeKind>,
    /// A sonda do container alcançou o Ollama? `None` quando não foi feita (stack fora do ar).
    pub container_reachable: Option<bool>,
    /// A consulta à stack (sonda do container) falhou: a interface mostra "Não foi possível consultar o
    /// assistente da stack." sem apagar o resultado local (contracts/desktop-assistant.md, CHK075).
    pub stack_query_failed: bool,
}

/// Falha de uma chamada ao Ollama.
#[derive(Debug, PartialEq, Eq)]
enum Failure {
    /// Nada escuta na porta (conexão recusada).
    Closed,
    /// Tempo esgotado, resposta inválida ou outro serviço na porta.
    Other,
}

struct Probe {
    base: String,
    http: Client,
    deadline: Instant,
}

impl Probe {
    fn new(port: u16, total: Duration) -> Option<Self> {
        let http = Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .build()
            .ok()?;
        Some(Self {
            base: format!("http://127.0.0.1:{port}"),
            http,
            deadline: Instant::now() + total,
        })
    }

    fn remaining(&self) -> Option<Duration> {
        self.deadline
            .checked_duration_since(Instant::now())
            .filter(|d| !d.is_zero())
    }

    /// Chama o Ollama e devolve o JSON de uma resposta 200 com até `MAX_BODY_BYTES`.
    async fn call(
        &self,
        method: Method,
        path: &str,
        body: Option<Value>,
    ) -> Result<Value, Failure> {
        let remaining = self.remaining().ok_or(Failure::Other)?;
        let mut request = self
            .http
            .request(method, format!("{}{path}", self.base))
            .timeout(remaining);
        if let Some(body) = body {
            request = request.json(&body);
        }
        let mut response = request.send().await.map_err(|e| {
            if e.is_connect() && !e.is_timeout() {
                Failure::Closed
            } else {
                Failure::Other
            }
        })?;
        if response.status().as_u16() != 200 {
            return Err(Failure::Other);
        }
        let mut bytes: Vec<u8> = Vec::new();
        while let Some(chunk) = response.chunk().await.map_err(|_| Failure::Other)? {
            if bytes.len() + chunk.len() > MAX_BODY_BYTES {
                return Err(Failure::Other);
            }
            bytes.extend_from_slice(&chunk);
        }
        serde_json::from_slice(&bytes).map_err(|_| Failure::Other)
    }

    /// `/api/version` com o formato esperado (`{"version": "<texto>"}`); outro serviço na porta falha.
    async fn version(&self) -> Result<(), Failure> {
        let value = self.call(Method::GET, "/api/version", None).await?;
        match value.get("version").and_then(Value::as_str) {
            Some(v) if !v.is_empty() => Ok(()),
            _ => Err(Failure::Other),
        }
    }

    /// Nomes de `/api/tags` (`{"models": [{"name": "<texto>"}, ...]}`); item sem nome é formato inesperado.
    async fn tags(&self) -> Result<Vec<String>, Failure> {
        let value = self.call(Method::GET, "/api/tags", None).await?;
        let items = value
            .get("models")
            .and_then(Value::as_array)
            .ok_or(Failure::Other)?;
        items
            .iter()
            .map(|item| {
                item.get("name")
                    .and_then(Value::as_str)
                    .filter(|n| !n.is_empty())
                    .map(str::to_string)
                    .ok_or(Failure::Other)
            })
            .collect()
    }

    /// `capabilities` de `/api/show` (research D8). Qualquer falha ou lista ausente vira `unknown`.
    async fn tool_support(&self, model: &str) -> ToolSupport {
        let Ok(value) = self
            .call(Method::POST, "/api/show", Some(json!({ "model": model })))
            .await
        else {
            return ToolSupport::Unknown;
        };
        match value.get("capabilities").and_then(Value::as_array) {
            Some(list) if list.iter().any(|c| c.as_str() == Some("tools")) => {
                ToolSupport::Supported
            }
            Some(_) => ToolSupport::Unsupported,
            None => ToolSupport::Unknown,
        }
    }
}

/// Diagnóstico completo em até `TOTAL_TIMEOUT`. `installed` só roda quando a porta está fechada.
pub async fn diagnose(
    port: u16,
    installed: Arc<dyn Fn() -> bool + Send + Sync>,
    runtime: Option<RuntimeKind>,
    container_reachable: Option<bool>,
) -> OllamaDiagnosis {
    diagnose_within(port, TOTAL_TIMEOUT, installed, runtime, container_reachable).await
}

async fn diagnose_within(
    port: u16,
    total: Duration,
    installed: Arc<dyn Fn() -> bool + Send + Sync>,
    runtime: Option<RuntimeKind>,
    container_reachable: Option<bool>,
) -> OllamaDiagnosis {
    let result = |state: OllamaState, models: Vec<LocalModel>| OllamaDiagnosis {
        state,
        port,
        models,
        runtime,
        container_reachable,
        stack_query_failed: false,
    };
    let Some(probe) = Probe::new(port, total) else {
        return result(OllamaState::Unreachable, Vec::new());
    };
    match probe.version().await {
        Ok(()) => {}
        Err(Failure::Closed) => {
            // Porta fechada: com o executável instalado o Ollama está parado; sem ele, não instalado. Não há
            // busca em outra porta (dec-047): a interface orienta a conferir a porta configurada.
            let found = tauri::async_runtime::spawn_blocking(move || installed())
                .await
                .unwrap_or(false);
            let state = if found {
                OllamaState::InstalledStopped
            } else {
                OllamaState::NotInstalled
            };
            return result(state, Vec::new());
        }
        Err(Failure::Other) => return result(OllamaState::Unreachable, Vec::new()),
    }
    let Ok(names) = probe.tags().await else {
        return result(OllamaState::Unreachable, Vec::new());
    };
    if names.is_empty() {
        return result(OllamaState::RunningNoModels, Vec::new());
    }
    let mut models = Vec::with_capacity(names.len());
    for (index, name) in names.into_iter().enumerate() {
        let tools = if index < MAX_SHOWN_MODELS {
            probe.tool_support(&name).await
        } else {
            ToolSupport::Unknown
        };
        models.push(LocalModel {
            name,
            tools,
            streaming: StreamingSupport::Supported,
        });
    }
    result(OllamaState::Ready, models)
}

// ---- Instalação (só o executável conta; research D9 e tarefa 1.3) ----

/// Candidatos fixos do executável, como os de `stack::locate` (Homebrew e instalação do app).
pub fn candidate_paths() -> Vec<PathBuf> {
    vec![
        PathBuf::from("/usr/local/bin/ollama"),
        PathBuf::from("/opt/homebrew/bin/ollama"),
    ]
}

fn last_stdout_path(lines: &[exec::ExecLine]) -> Option<PathBuf> {
    lines
        .iter()
        .rev()
        .filter(|l| l.stream == Stream::Stdout)
        .map(|l| l.text.as_str().trim())
        .find(|t| !t.is_empty())
        .map(PathBuf::from)
}

/// O `ollama` existe e é confiável? Candidatos fixos primeiro (sem processo); depois o `PATH` do shell
/// de login (`whence -p`, o mesmo método de `stack::locate`), que só procura e nunca executa o Ollama.
pub fn executable_installed(shell: &Path, candidates: &[PathBuf], uid: u32) -> bool {
    if candidates.iter().any(|c| is_trusted_executable(c, uid)) {
        return true;
    }
    let spec = ExecSpec::new(shell, SHELL_LOOKUP_TIMEOUT)
        .arg("-l")
        .arg("-c")
        .arg("whence -p ollama");
    match exec::run_collect(spec, &Masker::new()) {
        Ok((outcome, lines)) if outcome.success() => {
            last_stdout_path(&lines).is_some_and(|found| is_trusted_executable(&found, uid))
        }
        _ => false,
    }
}

/// Verificação de produção para o diagnóstico.
pub fn system_installed() -> Arc<dyn Fn() -> bool + Send + Sync> {
    Arc::new(|| executable_installed(Path::new("/bin/zsh"), &candidate_paths(), current_uid()))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_http::*;
    use std::net::TcpListener;
    use std::os::unix::fs::PermissionsExt;

    fn not_installed() -> Arc<dyn Fn() -> bool + Send + Sync> {
        Arc::new(|| false)
    }
    fn installed() -> Arc<dyn Fn() -> bool + Send + Sync> {
        Arc::new(|| true)
    }

    fn free_port() -> u16 {
        TcpListener::bind("127.0.0.1:0")
            .unwrap()
            .local_addr()
            .unwrap()
            .port()
    }

    fn ollama(models: Value, shows: Value) -> TestServer {
        TestServer::start(
            move |req| match (req.method.as_str(), req.target.as_str()) {
                ("GET", "/api/version") => ok_json(200, json!({"version": "0.0.0-teste"})),
                ("GET", "/api/tags") => ok_json(200, models.clone()),
                ("POST", "/api/show") => {
                    let name = req.json()["model"].as_str().unwrap().to_string();
                    match shows.get(&name) {
                        Some(v) if v.is_null() => error_json(500, "x", "falhou"),
                        Some(v) => ok_json(200, v.clone()),
                        None => error_json(404, "x", "sem modelo"),
                    }
                }
                _ => error_json(404, "not_found", "rota"),
            },
        )
    }

    fn diagnose_on(port: u16, inst: Arc<dyn Fn() -> bool + Send + Sync>) -> OllamaDiagnosis {
        run(diagnose_within(
            port,
            Duration::from_secs(5),
            inst,
            Some(RuntimeKind::Orbstack),
            Some(true),
        ))
    }

    #[test]
    fn ready_lists_models_with_tool_support_from_show() {
        let server = ollama(
            json!({"models": [{"name": "com-ferramentas:1b"}, {"name": "sem-ferramentas:1b"},
                              {"name": "sem-lista:1b"}, {"name": "falha-na-leitura:1b"}]}),
            json!({
                "com-ferramentas:1b": {"capabilities": ["completion", "tools"]},
                "sem-ferramentas:1b": {"capabilities": ["completion"]},
                "sem-lista:1b": {"details": {}},
                "falha-na-leitura:1b": null,
            }),
        );
        let d = diagnose_on(server.port, not_installed());
        assert_eq!(d.state, OllamaState::Ready);
        assert_eq!(d.runtime, Some(RuntimeKind::Orbstack));
        assert_eq!(d.container_reachable, Some(true));
        let tools: Vec<(&str, ToolSupport)> = d
            .models
            .iter()
            .map(|m| (m.name.as_str(), m.tools))
            .collect();
        assert_eq!(
            tools,
            vec![
                ("com-ferramentas:1b", ToolSupport::Supported),
                ("sem-ferramentas:1b", ToolSupport::Unsupported),
                ("sem-lista:1b", ToolSupport::Unknown),
                ("falha-na-leitura:1b", ToolSupport::Unknown),
            ]
        );
        assert!(d
            .models
            .iter()
            .all(|m| m.streaming == StreamingSupport::Supported));
        // Só rotas de leitura do contrato do Ollama, todas em loopback.
        for r in server.requests() {
            assert!(matches!(
                (r.method.as_str(), r.target.as_str()),
                ("GET", "/api/version") | ("GET", "/api/tags") | ("POST", "/api/show")
            ));
        }
    }

    #[test]
    fn running_without_models() {
        let server = ollama(json!({"models": []}), json!({}));
        let d = diagnose_on(server.port, not_installed());
        assert_eq!((d.state, d.models.len()), (OllamaState::RunningNoModels, 0));
    }

    #[test]
    fn closed_port_is_installed_stopped_or_not_installed() {
        let port = free_port();
        assert_eq!(
            diagnose_on(port, installed()).state,
            OllamaState::InstalledStopped
        );
        assert_eq!(
            diagnose_on(port, not_installed()).state,
            OllamaState::NotInstalled
        );
    }

    #[test]
    fn only_the_configured_port_is_probed_and_it_is_reported_in_the_diagnosis() {
        // Um Ollama respondendo na porta A não é visto quando a porta configurada é B (dec-047):
        // "instalado e parado", sem varrer outras portas.
        let elsewhere = ollama(json!({"models": [{"name": "m:1b"}]}), json!({}));
        let closed = free_port();
        assert_ne!(closed, elsewhere.port);
        let d = diagnose_on(closed, installed());
        assert_eq!((d.state, d.port), (OllamaState::InstalledStopped, closed));
        assert!(elsewhere.requests().is_empty(), "outra porta foi consultada");
        let d = diagnose_on(closed, not_installed());
        assert_eq!((d.state, d.port), (OllamaState::NotInstalled, closed));
        assert!(elsewhere.requests().is_empty());
        // E, com a porta configurada na do servidor, o diagnóstico o encontra.
        let d = diagnose_on(elsewhere.port, not_installed());
        assert_eq!((d.state, d.port), (OllamaState::Ready, elsewhere.port));
    }

    #[test]
    fn diagnosis_serializes_the_probed_port() {
        let d = diagnose_on(free_port(), installed());
        let v = serde_json::to_value(&d).unwrap();
        assert_eq!(v["port"], d.port);
        assert_eq!(v["state"], "installed_stopped");
    }

    #[test]
    fn installation_check_runs_only_when_the_port_is_closed() {
        let server = ollama(json!({"models": []}), json!({}));
        let probe: Arc<dyn Fn() -> bool + Send + Sync> =
            Arc::new(|| panic!("não deveria verificar a instalação com o Ollama respondendo"));
        assert_eq!(
            diagnose_on(server.port, probe).state,
            OllamaState::RunningNoModels
        );
    }

    #[test]
    fn another_service_or_unexpected_format_is_unreachable() {
        type Handler = Box<dyn Fn(&Captured) -> Canned + Send + Sync>;
        let cases: Vec<(&str, Handler)> = vec![
            (
                "html",
                Box::new(|_| Canned {
                    status: 200,
                    headers: vec![],
                    body: b"<html>".to_vec(),
                }),
            ),
            (
                "sem version",
                Box::new(|_| ok_json(200, json!({"nome": "x"}))),
            ),
            ("status 500", Box::new(|_| error_json(500, "x", "y"))),
            (
                "tags sem models",
                Box::new(|req| {
                    if req.target == "/api/version" {
                        ok_json(200, json!({"version": "1"}))
                    } else {
                        ok_json(200, json!({"itens": []}))
                    }
                }),
            ),
            (
                "modelo sem nome",
                Box::new(|req| {
                    if req.target == "/api/version" {
                        ok_json(200, json!({"version": "1"}))
                    } else {
                        ok_json(200, json!({"models": [{"id": "x"}]}))
                    }
                }),
            ),
        ];
        for (label, handler) in cases {
            let server = TestServer::start(move |req| handler(req));
            let d = diagnose_on(server.port, installed());
            assert_eq!(d.state, OllamaState::Unreachable, "{label}");
            assert!(d.models.is_empty(), "{label}");
        }
    }

    #[test]
    fn silent_port_ends_within_the_total_timeout() {
        // Aceita conexões e nunca responde.
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let started = Instant::now();
        let d = run(diagnose_within(
            port,
            Duration::from_millis(600),
            installed(),
            None,
            None,
        ));
        assert_eq!(d.state, OllamaState::Unreachable);
        assert!(started.elapsed() < Duration::from_secs(5));
        drop(listener);
    }

    #[test]
    fn container_probe_failure_does_not_change_the_local_result() {
        let server = ollama(
            json!({"models": [{"name": "m:1b"}]}),
            json!({"m:1b": {"capabilities": ["tools"]}}),
        );
        let d = run(diagnose_within(
            server.port,
            Duration::from_secs(5),
            not_installed(),
            Some(RuntimeKind::DockerDesktop),
            Some(false),
        ));
        assert_eq!(d.state, OllamaState::Ready);
        assert_eq!(d.container_reachable, Some(false));
        let json = serde_json::to_value(&d).unwrap();
        assert_eq!(json["state"], "ready");
        assert_eq!(json["models"][0]["tools"], "supported");
        assert_eq!(json["container_reachable"], false);
    }

    #[test]
    fn production_probe_only_talks_to_the_loopback_default_port() {
        let probe = Probe::new(OLLAMA_PORT, TOTAL_TIMEOUT).unwrap();
        assert_eq!(probe.base, "http://127.0.0.1:11434");
        assert_eq!(TOTAL_TIMEOUT, Duration::from_secs(5));
    }

    #[test]
    fn executable_check_uses_trusted_candidates_and_never_runs_them() {
        let tmp = tempfile::tempdir().unwrap();
        let missing = tmp.path().join("ollama-ausente");
        // O shell inexistente impede a busca no PATH: só os candidatos contam.
        let no_shell = tmp.path().join("sem-shell");
        assert!(!executable_installed(
            &no_shell,
            std::slice::from_ref(&missing),
            current_uid()
        ));

        // Um "executável" que, se rodasse, deixaria um rastro: só é verificado, nunca executado.
        let marker = tmp.path().join("rodou");
        let fake = tmp.path().join("ollama");
        std::fs::write(&fake, format!("#!/bin/sh\ntouch {}\n", marker.display())).unwrap();
        std::fs::set_permissions(&fake, std::fs::Permissions::from_mode(0o755)).unwrap();
        assert!(executable_installed(
            &no_shell,
            std::slice::from_ref(&fake),
            current_uid()
        ));
        assert!(!marker.exists());

        // Escrita para grupo/outros: não é confiável.
        std::fs::set_permissions(&fake, std::fs::Permissions::from_mode(0o777)).unwrap();
        assert!(!executable_installed(&no_shell, &[fake], current_uid()));
    }
}
