//! Worker de embeddings do índice do acervo (feature desktop-index, FR-001 a FR-009; research
//! Decisions 1 a 4 e 13; data-model.md `EmbedWorker` e `EmbedWorkerRecord`).
//!
//! Gerente próprio, irmão de `pool.rs` (o pool de conversão não muda): as peças genéricas de sinais,
//! registro e conferência de órfão vêm de `managed_process`.
//!
//! - **Iniciar** (`EmbedWorkerManager::start`): `<uv> run --no-sync --project <repo> artigo2md
//!   embed-worker` em novo grupo de processos, sem opção nenhuma; credenciais e `HF_HUB_OFFLINE=1`
//!   só no ambiente do processo. `starting` vale até a linha fixa de modelos carregados.
//! - **Parar** (`stop`): `SIGTERM` só ao `uv`, espera de até 30 s `[PROPOSTA]`, depois `SIGKILL` ao
//!   grupo (só depois de conferir os membros, M8) e espera de até 5 s `[PROPOSTA]`; fim confirmado por
//!   `killpg(pgid, 0)` = `ESRCH`.
//! - **Registro** (`embed-worker.json`): gravado ao iniciar e apagado ao terminar; ao abrir o app,
//!   `detect_previous` o confere e oferece parar ou continuar usando. Qualquer conferência que falhe
//!   significa NENHUM sinal enviado e registro descartado (falha fechada de M8). Um worker iniciado
//!   fora do app (sem registro) nunca é visto nem encerrado.
//! - **Término inesperado**: uma thread aguarda o filho; o código vira `EmbedExitReason`, o estado
//!   `crashed`, sem reinício automático (FR-004).

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex, MutexGuard};
use std::thread;
use std::time::Duration;

use serde::Serialize;

use crate::error::{AppError, AppResult, ErrorCode};
use crate::stack::clock;
use crate::stack::exec::{self, ExecOutcome, ExecSpec, Stream};
use crate::stack::index_models;
pub use crate::stack::managed_process::RecordRead;
use crate::stack::managed_process::{
    self, check_group, group_gone, now_secs, signal_group, signal_pid, wait_until, GroupCheck,
    ProcessRecord, Verdict, RECORD_SCHEMA,
};
use crate::stack::pool::DetectOutcome;
use crate::stack::procinfo::{ProcInspector, SystemProc};
use crate::stack::secret::{Masker, Secret};

/// Últimas linhas de `stderr` guardadas (data-model.md, `EmbedWorker.lines`, FR-005).
pub const MAX_LINES: usize = 200;
/// Nome do registro na pasta de dados do app do Tauri.
pub const RECORD_FILE: &str = "embed-worker.json";
/// Aviso fixo de M8 quando o processo anterior não pôde ser confirmado como worker deste app.
pub const NOT_VERIFIED_NOTICE: &str = "Não foi possível confirmar com segurança que o processo anterior é um worker de embeddings deste app; nada foi encerrado. Se ele ainda estiver ativo, encerre-o pelo Monitor de Atividade.";

/// Trecho de argv que identifica o worker de embeddings (`... artigo2md embed-worker ...`). O worker de
/// conversão (`artigo2md worker`) nunca casa com ele (o argv é conferido em trecho contíguo).
const EMBED_ARGV: [&str; 2] = ["artigo2md", "embed-worker"];
/// Opção que transforma o comando no download de modelos: esse processo nunca é "o" worker.
const DOWNLOAD_FLAG: &str = "--download-models";

/// Linha fixa de modelos carregados (`cli.py`, `cmd_embed_worker`): leva `starting` a `running`.
const LOADED_MARKER: &str = " — worker de embeddings em ";
/// Prefixo fixo do aviso de memória (`service.py`, `MSG_LOW_MEMORY`): não é falha (FR-009).
const MEMORY_PREFIX: &str = "Memória livre insuficiente para o modelo de embeddings";
/// Mensagens fixas de falha inesperada na saída 1 (`cli.py`, `model_process.py`): não são "modelos
/// indisponíveis" (research Decision 4).
const INFERENCE_NOT_STARTED_PREFIX: &str = "O processo de inferência não iniciou (";
const INFERENCE_BAD_RESULT: &str =
    "O processo de inferência devolveu um resultado fora do esperado.";

/// Um worker não tem tempo máximo próprio; o `ExecSpec` exige um, então usamos um valor que nunca
/// vence na prática (um ano), como o pool.
const WORKER_MAX_RUN: Duration = Duration::from_secs(365 * 24 * 3600);
const SPAWN_WAIT: Duration = Duration::from_secs(10);

/// Esperas da parada calma `[PROPOSTA — a validar na medição de SC-005]` (Decision 13).
#[derive(Debug, Clone, Copy)]
pub struct EmbedTimings {
    /// Espera depois do `SIGTERM` até o grupo esvaziar.
    pub term_wait: Duration,
    /// Espera depois do `SIGKILL` até o grupo esvaziar.
    pub kill_wait: Duration,
}

impl Default for EmbedTimings {
    fn default() -> Self {
        Self {
            term_wait: Duration::from_secs(30),
            kill_wait: Duration::from_secs(5),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum EmbedWorkerState {
    Stopped,
    Starting,
    Running,
    Stopping,
    Crashed,
    OrphanFound,
    Adopted,
}

/// Motivo do término do worker (research Decision 4), mais `unknown` (worker adotado que sumiu ou
/// grupo que não esvaziou: não há código de saída para traduzir).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum EmbedExitReason {
    Stopped,
    Killed,
    Usage,
    EmbeddingsExtraMissing,
    Credentials,
    Topology,
    ModelsUnavailable,
    Failure,
    Unknown,
}

/// Estado do worker exibido em `InfraSnapshot.embedWorker` (data-model.md, `EmbedWorker`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct EmbedWorker {
    pub state: EmbedWorkerState,
    /// Hora da última verificação (FR-001), preenchida por `EmbedWorkerManager::view`.
    pub checked_at: String,
    pub started_at: Option<String>,
    /// `mps` ou `cpu`, lido da linha de modelos carregados.
    pub device: Option<String>,
    pub exit_reason: Option<EmbedExitReason>,
    pub exit_code: Option<i32>,
    pub memory_warning: bool,
    /// Últimas linhas de `stderr` (máximo 200, credenciais mascaradas).
    pub lines: Vec<String>,
}

impl EmbedWorker {
    pub fn stopped() -> Self {
        Self {
            state: EmbedWorkerState::Stopped,
            checked_at: String::new(),
            started_at: None,
            device: None,
            exit_reason: None,
            exit_code: None,
            memory_warning: false,
            lines: Vec::new(),
        }
    }
}

// ---------------------------------------------------------------------------------------------
// Registro (`embed-worker.json`): peças genéricas em `managed_process`
// ---------------------------------------------------------------------------------------------

/// `embed-worker.json` (data-model.md, `EmbedWorkerRecord`): atômico, `0600`, `O_NOFOLLOW`,
/// `deny_unknown_fields`, `schemaVersion = 1`.
pub type EmbedWorkerRecord = ProcessRecord;

pub fn read_record(dir: &Path) -> RecordRead {
    managed_process::read_record(dir, RECORD_FILE)
}

pub fn write_record(dir: &Path, record: &EmbedWorkerRecord) -> AppResult<()> {
    managed_process::write_record(dir, RECORD_FILE, record)
}

pub fn remove_record(dir: &Path) {
    managed_process::remove_record(dir, RECORD_FILE);
}

/// Confere um registro de sessão anterior como `managed_process::verify_orphan`, e ainda exige que o
/// argv NÃO traga `--download-models` (esse processo é o download, nunca o worker).
fn verify_orphan(
    inspector: &dyn ProcInspector,
    record: &EmbedWorkerRecord,
    uv: Option<&Path>,
) -> Verdict {
    let verdict = managed_process::verify_orphan(inspector, record, uv, &EMBED_ARGV);
    if verdict != Verdict::Verified {
        return verdict;
    }
    match inspector.args(record.pid) {
        Some(args) if !args.iter().any(|a| a == DOWNLOAD_FLAG) => Verdict::Verified,
        _ => Verdict::Unverified,
    }
}

// ---------------------------------------------------------------------------------------------
// Comando, ambiente e tradução da saída
// ---------------------------------------------------------------------------------------------

/// Entradas de `start`: tudo o que o worker precisa, já validado pelo chamador.
pub struct EmbedStartParams {
    pub uv: PathBuf,
    pub repo: PathBuf,
    pub path_dirs: Vec<PathBuf>,
    pub rabbitmq_port: u16,
    pub rabbitmq_user: Secret,
    pub rabbitmq_pass: Secret,
}

/// Linha de comando e ambiente do worker (`contracts/external-processes.md` §1). As credenciais vão só
/// no ambiente do processo, nunca em argumentos (FR-002, FR-036); o comando não tem opção nenhuma.
pub fn embed_worker_spec(params: &EmbedStartParams) -> ExecSpec {
    ExecSpec::new(&params.uv, WORKER_MAX_RUN)
        .for_uv()
        .args(["run", "--no-sync", "--project"])
        .arg(&params.repo)
        .args(EMBED_ARGV)
        .current_dir(&params.repo)
        .path_dirs(params.path_dirs.clone())
        .secret_env("RABBITMQ_DEFAULT_USER", params.rabbitmq_user.clone())
        .secret_env("RABBITMQ_DEFAULT_PASS", params.rabbitmq_pass.clone())
        .env("ARTIGO2MD_RABBITMQ_PORT", params.rabbitmq_port.to_string())
        // Defesa em profundidade: o filho de inferência já força o modo offline por conta própria.
        .env("HF_HUB_OFFLINE", "1")
}

/// A última linha de `stderr` é uma das mensagens fixas de falha inesperada (não "modelos
/// indisponíveis")?
fn is_unexpected_failure_line(line: &str) -> bool {
    line.starts_with(INFERENCE_NOT_STARTED_PREFIX) || line == INFERENCE_BAD_RESULT
}

/// Resultado de quando a observação do processo falha depois do lançamento: nenhum código de saída
/// foi devolvido, então nenhum é inventado (FR-004, FR-013). Sem código nem sinal, a tradução cai
/// em `failure` com `exitCode` nulo, que não descarta o registro de modelos.
fn observation_failed_outcome() -> ExecOutcome {
    ExecOutcome {
        code: None,
        signal: None,
        timed_out: false,
    }
}

/// Traduz o fim do processo `uv` (research Decision 4; `contracts/external-processes.md` §1).
///
/// `models_loaded` diz se a linha de modelos carregados já apareceu; `last_line` é a última linha de
/// `stderr`. A saída 1 só vira `modelsUnavailable` antes da linha de modelos e sem as mensagens fixas
/// de falha inesperada.
pub fn translate_embed_exit(
    outcome: &ExecOutcome,
    models_loaded: bool,
    last_line: Option<&str>,
) -> (Option<i32>, EmbedExitReason) {
    if outcome.signal.is_some() {
        return (None, EmbedExitReason::Killed);
    }
    match outcome.code {
        Some(0) => (Some(0), EmbedExitReason::Stopped),
        Some(2) => (Some(2), EmbedExitReason::Usage),
        Some(3) => (Some(3), EmbedExitReason::EmbeddingsExtraMissing),
        Some(4) => (Some(4), EmbedExitReason::Credentials),
        Some(5) => (Some(5), EmbedExitReason::Topology),
        Some(1) if !models_loaded && !last_line.is_some_and(is_unexpected_failure_line) => {
            (Some(1), EmbedExitReason::ModelsUnavailable)
        }
        // 1 depois dos modelos ou com falha inesperada, 130 e qualquer código não documentado
        // (incluindo o tempo máximo estourado).
        other => (other, EmbedExitReason::Failure),
    }
}

// ---------------------------------------------------------------------------------------------
// Execução
// ---------------------------------------------------------------------------------------------

#[derive(Debug, Clone)]
struct Live {
    pid: i32,
    pgid: i32,
    started_at: u64,
    repo: String,
    adopted: bool,
    /// `uv` resolvido, para reconferir um worker adotado antes de sinalizar.
    uv: Option<PathBuf>,
    /// A thread que aguarda o filho já o colheu.
    exited: bool,
    stop_requested: bool,
}

struct Inner {
    view: EmbedWorker,
    live: Option<Live>,
    /// Distingue execuções: uma thread antiga nunca altera o estado de um worker novo.
    generation: u64,
    /// A linha de modelos carregados já apareceu nesta execução.
    models_loaded: bool,
    /// Última linha de `stderr` desta execução (para a regra da saída 1).
    last_line: Option<String>,
}

struct Shared {
    inner: Mutex<Inner>,
    record_dir: Option<PathBuf>,
    inspector: Arc<dyn ProcInspector>,
    timings: EmbedTimings,
    /// O worker saiu com `modelsUnavailable` e o registro de modelos foi descartado: a etapa de
    /// modelos de indexação deve voltar a "pendente" (FR-013; lido por `InfraState`).
    models_invalidated: AtomicBool,
}

/// Gerente do worker de embeddings: estado exibido (`EmbedWorker`) e processo em execução.
#[derive(Clone)]
pub struct EmbedWorkerManager {
    shared: Arc<Shared>,
}

impl Default for EmbedWorkerManager {
    fn default() -> Self {
        Self::new(None)
    }
}

impl EmbedWorkerManager {
    /// `record_dir` = pasta de dados do app do Tauri; `None` desliga o registro em disco (testes de
    /// retrato que não iniciam processos).
    pub fn new(record_dir: Option<PathBuf>) -> Self {
        Self::with_parts(
            record_dir,
            Arc::new(SystemProc),
            EmbedTimings::default(),
            EmbedWorker::stopped(),
        )
    }

    pub fn with_parts(
        record_dir: Option<PathBuf>,
        inspector: Arc<dyn ProcInspector>,
        timings: EmbedTimings,
        view: EmbedWorker,
    ) -> Self {
        Self {
            shared: Arc::new(Shared {
                inner: Mutex::new(Inner {
                    view,
                    live: None,
                    generation: 0,
                    models_loaded: false,
                    last_line: None,
                }),
                record_dir,
                inspector,
                timings,
                models_invalidated: AtomicBool::new(false),
            }),
        }
    }

    fn lock(&self) -> MutexGuard<'_, Inner> {
        self.shared.lock()
    }

    /// Pasta de dados do app onde ficam os registros (`embed-worker.json`, `embedding-models.json`);
    /// `None` quando o registro em disco está desligado.
    pub fn record_dir(&self) -> Option<PathBuf> {
        self.shared.record_dir.clone()
    }

    /// Consome o aviso de que o registro de modelos de indexação foi descartado porque o worker saiu
    /// com `modelsUnavailable` (FR-013): `true` uma única vez por ocorrência.
    pub fn take_models_invalidated(&self) -> bool {
        self.shared.models_invalidated.swap(false, Ordering::SeqCst)
    }

    /// Testes: simula o aviso de `modelsUnavailable` sem lançar processo.
    #[cfg(test)]
    pub fn flag_models_invalidated_for_test(&self) {
        self.shared.models_invalidated.store(true, Ordering::SeqCst);
    }

    /// Estado exibido no retrato, com a hora desta verificação (`checkedAt`, FR-001).
    pub fn view(&self) -> EmbedWorker {
        let mut view = self.lock().view.clone();
        view.checked_at = clock::now_iso8601();
        view
    }

    /// Substitui o estado exibido (testes do retrato).
    pub fn set_view(&self, view: EmbedWorker) {
        self.lock().view = view;
    }

    /// Há worker nosso vivo, ou em parada? (fechar o app deve esperar por ele; `orphanFound` não conta:
    /// ainda não é nosso, só a pessoa o resolve)
    pub fn is_active(&self) -> bool {
        matches!(
            self.lock().view.state,
            EmbedWorkerState::Starting
                | EmbedWorkerState::Running
                | EmbedWorkerState::Stopping
                | EmbedWorkerState::Adopted
        )
    }

    /// PID e grupo do worker vivo, para o registro de remanescentes ao fechar.
    pub fn live_ids(&self) -> Option<(i32, i32)> {
        self.lock().live.as_ref().map(|l| (l.pid, l.pgid))
    }

    /// Conferência de estado que antecede as pré-condições de `start_embed_worker`: `Ok(true)` =
    /// já ativo (`alreadyInState`, nenhuma outra conferência); `Ok(false)` = pode iniciar;
    /// `operationInProgress` em `stopping` ou `orphanFound`.
    pub fn start_gate(&self) -> AppResult<bool> {
        match self.lock().view.state {
            EmbedWorkerState::Running | EmbedWorkerState::Starting | EmbedWorkerState::Adopted => {
                Ok(true)
            }
            EmbedWorkerState::Stopping => Err(AppError::new(
                ErrorCode::OperationInProgress,
                "o worker de embeddings está sendo encerrado",
            )),
            EmbedWorkerState::OrphanFound => Err(AppError::new(
                ErrorCode::OperationInProgress,
                "há um worker de embeddings da sessão anterior a resolver",
            )),
            EmbedWorkerState::Stopped | EmbedWorkerState::Crashed => Ok(false),
        }
    }

    /// Inicia o worker. `Ok(true)` quando já estava ativo (`alreadyInState`, nenhum segundo processo,
    /// FR-002 e FR-007); as pré-condições (repositório, stack, modelos) são do chamador. Aceito em
    /// `stopped` e `crashed` ("Reiniciar", FR-004).
    pub fn start(&self, params: EmbedStartParams) -> AppResult<bool> {
        let generation = {
            let mut inner = self.lock();
            match inner.view.state {
                EmbedWorkerState::Running
                | EmbedWorkerState::Starting
                | EmbedWorkerState::Adopted => return Ok(true),
                EmbedWorkerState::Stopping => {
                    return Err(AppError::new(
                        ErrorCode::OperationInProgress,
                        "o worker de embeddings está sendo encerrado",
                    ))
                }
                EmbedWorkerState::OrphanFound => {
                    return Err(AppError::new(
                        ErrorCode::OperationInProgress,
                        "há um worker de embeddings da sessão anterior a resolver",
                    ))
                }
                EmbedWorkerState::Stopped | EmbedWorkerState::Crashed => {}
            }
            inner.generation += 1;
            inner.live = None;
            inner.models_loaded = false;
            inner.last_line = None;
            inner.view = EmbedWorker {
                state: EmbedWorkerState::Starting,
                ..EmbedWorker::stopped()
            };
            inner.generation
        };

        let mut masker = Masker::new();
        masker.register(&params.rabbitmq_user);
        masker.register(&params.rabbitmq_pass);
        let spec = embed_worker_spec(&params);
        let repo = params.repo.clone();
        let (tx, rx) = mpsc::channel::<AppResult<()>>();
        let shared = Arc::clone(&self.shared);
        thread::Builder::new()
            .name("embed-worker".into())
            .spawn(move || {
                let spawned = std::cell::Cell::new(false);
                let result = exec::run_observed(
                    spec,
                    &masker,
                    |pid| {
                        spawned.set(true);
                        shared.registered(generation, pid as i32, &repo);
                        let _ = tx.send(Ok(()));
                    },
                    |line| shared.on_line(generation, &line),
                );
                match result {
                    Ok(outcome) => shared.on_exit(generation, &outcome),
                    Err(e) if !spawned.get() => {
                        let _ = tx.send(Err(e));
                    }
                    // A observação falhou depois do lançamento (ver `observation_failed_outcome`).
                    Err(_) => shared.on_exit(generation, &observation_failed_outcome()),
                }
            })
            .map_err(|e| {
                self.shared.reset_to_stopped(generation);
                AppError::new(
                    ErrorCode::Io,
                    format!("thread do worker de embeddings: {e}"),
                )
            })?;

        match rx.recv_timeout(SPAWN_WAIT) {
            Ok(Ok(())) => Ok(false),
            Ok(Err(e)) => {
                self.shared.reset_to_stopped(generation);
                Err(e)
            }
            Err(_) => {
                self.shared.reset_to_stopped(generation);
                Err(AppError::new(
                    ErrorCode::Io,
                    "o processo do worker de embeddings não iniciou a tempo",
                ))
            }
        }
    }

    /// Parada calma. `Ok(true)` se já estava parado (`alreadyInState`). `on_force` é chamado quando a
    /// espera calma esgota e o grupo vai receber `SIGKILL`. Aceito em `starting`, `running` e `adopted`.
    pub fn stop(&self, on_force: &mut dyn FnMut()) -> AppResult<bool> {
        {
            let inner = self.lock();
            match inner.view.state {
                EmbedWorkerState::Stopped | EmbedWorkerState::Crashed => return Ok(true),
                EmbedWorkerState::OrphanFound => {
                    return Err(AppError::new(
                        ErrorCode::OperationInProgress,
                        "há um worker de embeddings da sessão anterior a resolver",
                    ))
                }
                EmbedWorkerState::Stopping => {
                    return Err(AppError::new(
                        ErrorCode::OperationInProgress,
                        "o worker de embeddings já está sendo encerrado",
                    ))
                }
                EmbedWorkerState::Starting
                | EmbedWorkerState::Running
                | EmbedWorkerState::Adopted => {}
            }
            if inner.live.is_none() {
                return Err(AppError::new(
                    ErrorCode::OperationInProgress,
                    "o worker de embeddings ainda está iniciando",
                ));
            }
        }
        self.shared.stop_live(on_force)?;
        Ok(false)
    }

    /// Verifica a cada rodada do temporizador (2 s) se um worker adotado ainda tem membros válidos;
    /// se não tiver, vira `crashed` com motivo `unknown`.
    pub fn poll_adopted(&self) {
        let (generation, pgid, started_at) = {
            let inner = self.lock();
            match (&inner.view.state, &inner.live) {
                (EmbedWorkerState::Adopted, Some(l)) if !l.stop_requested => {
                    (inner.generation, l.pgid, l.started_at)
                }
                _ => return,
            }
        };
        match check_group(self.shared.inspector.as_ref(), pgid, started_at) {
            GroupCheck::Valid | GroupCheck::Unknown => {}
            GroupCheck::Empty | GroupCheck::Foreign => {
                let mut inner = self.lock();
                if inner.generation == generation && inner.view.state == EmbedWorkerState::Adopted {
                    inner.view.state = EmbedWorkerState::Crashed;
                    inner.view.exit_code = None;
                    inner.view.exit_reason = Some(EmbedExitReason::Unknown);
                    inner.live = None;
                    drop(inner);
                    self.shared.remove_record();
                }
            }
        }
    }

    /// Ao abrir o app: confere `embed-worker.json` (FR-007). Só a instância com o lock chama isto.
    /// `repo` é o `repoPath` atual; `uv` o executável resolvido.
    pub fn detect_previous(&self, repo: Option<&str>, uv: Option<&Path>) -> DetectOutcome {
        let Some(dir) = self.shared.record_dir.clone() else {
            return DetectOutcome::Nothing;
        };
        if self.lock().view.state != EmbedWorkerState::Stopped {
            return DetectOutcome::Nothing;
        }
        let record = match read_record(&dir) {
            RecordRead::Absent => return DetectOutcome::Nothing,
            RecordRead::Invalid => {
                remove_record(&dir);
                return DetectOutcome::Nothing;
            }
            RecordRead::Valid(r) => r,
        };
        if repo != Some(record.repo_path.as_str()) {
            // Outro repositório: não é "o" worker desta configuração; nada é adotado nem sinalizado.
            remove_record(&dir);
            let alive = self.shared.inspector.start_time(record.pid) == Some(record.started_at);
            if alive {
                self.shared.notice(NOT_VERIFIED_NOTICE);
                return DetectOutcome::Unverified;
            }
            return DetectOutcome::Nothing;
        }
        match verify_orphan(self.shared.inspector.as_ref(), &record, uv) {
            Verdict::Gone => {
                remove_record(&dir);
                DetectOutcome::Nothing
            }
            Verdict::Unverified => {
                remove_record(&dir);
                self.shared.notice(NOT_VERIFIED_NOTICE);
                DetectOutcome::Unverified
            }
            Verdict::Verified => {
                let mut inner = self.lock();
                inner.generation += 1;
                inner.live = Some(Live {
                    pid: record.pid,
                    pgid: record.pgid,
                    started_at: record.started_at,
                    repo: record.repo_path,
                    adopted: true,
                    uv: uv.map(Path::to_path_buf),
                    exited: false,
                    stop_requested: false,
                });
                inner.view.state = EmbedWorkerState::OrphanFound;
                DetectOutcome::Orphan
            }
        }
    }

    /// `resolve_previous_embed_worker` com `keep`: adota o worker da sessão anterior (reconfere antes).
    pub fn keep_previous(&self) -> AppResult<EmbedWorker> {
        let record = self.orphan_record()?;
        let uv = self.lock().live.as_ref().and_then(|l| l.uv.clone());
        match verify_orphan(self.shared.inspector.as_ref(), &record, uv.as_deref()) {
            Verdict::Verified => {
                {
                    let mut inner = self.lock();
                    inner.view.state = EmbedWorkerState::Adopted;
                    inner.view.lines.clear();
                }
                Ok(self.view())
            }
            Verdict::Gone => {
                self.shared.discard_orphan(None);
                Ok(self.view())
            }
            Verdict::Unverified => {
                self.shared.discard_orphan(Some(NOT_VERIFIED_NOTICE));
                Ok(self.view())
            }
        }
    }

    /// `resolve_previous_embed_worker` com `stop`: parada calma do worker da sessão anterior. O
    /// registro é reconferido imediatamente antes de qualquer sinal (FR-007).
    pub fn stop_previous(&self, on_force: &mut dyn FnMut()) -> AppResult<EmbedWorker> {
        let record = self.orphan_record()?;
        let uv = self.lock().live.as_ref().and_then(|l| l.uv.clone());
        match verify_orphan(self.shared.inspector.as_ref(), &record, uv.as_deref()) {
            Verdict::Verified => {
                self.lock().view.state = EmbedWorkerState::Adopted;
                self.shared.stop_live(on_force)?;
            }
            Verdict::Gone => self.shared.discard_orphan(None),
            Verdict::Unverified => self.shared.discard_orphan(Some(NOT_VERIFIED_NOTICE)),
        }
        Ok(self.view())
    }

    fn orphan_record(&self) -> AppResult<EmbedWorkerRecord> {
        let inner = self.lock();
        match (&inner.view.state, &inner.live) {
            (EmbedWorkerState::OrphanFound, Some(l)) => Ok(EmbedWorkerRecord {
                schema_version: RECORD_SCHEMA,
                pid: l.pid,
                pgid: l.pgid,
                started_at: l.started_at,
                repo_path: l.repo.clone(),
            }),
            _ => Err(AppError::new(
                ErrorCode::OperationInProgress,
                "não há worker de embeddings da sessão anterior a resolver",
            )),
        }
    }
}

impl Shared {
    fn lock(&self) -> MutexGuard<'_, Inner> {
        self.inner.lock().unwrap_or_else(|p| p.into_inner())
    }

    fn remove_record(&self) {
        if let Some(dir) = &self.record_dir {
            remove_record(dir);
        }
    }

    /// Acrescenta uma mensagem do app (não do worker) às linhas do retrato.
    fn notice(&self, text: &str) {
        let mut inner = self.lock();
        push_line(&mut inner.view, text.to_string());
    }

    fn reset_to_stopped(&self, generation: u64) {
        let mut inner = self.lock();
        if inner.generation == generation {
            inner.live = None;
            inner.view.state = EmbedWorkerState::Stopped;
        }
    }

    /// Descarta o registro e o worker anterior sem sinalizar nada (falha fechada de M8).
    fn discard_orphan(&self, notice: Option<&str>) {
        self.remove_record();
        let mut inner = self.lock();
        inner.live = None;
        inner.view.state = EmbedWorkerState::Stopped;
        if let Some(text) = notice {
            push_line(&mut inner.view, text.to_string());
        }
    }

    /// Chamado na thread do worker assim que o processo existe. O estado continua `starting` até a
    /// linha de modelos carregados (Decision 3).
    fn registered(&self, generation: u64, pid: i32, repo: &Path) {
        let started_at = self.inspector.start_time(pid).unwrap_or_else(now_secs);
        let repo_text = repo.to_string_lossy().into_owned();
        {
            let mut inner = self.lock();
            if inner.generation != generation {
                return;
            }
            inner.live = Some(Live {
                pid,
                pgid: pid,
                started_at,
                repo: repo_text.clone(),
                adopted: false,
                uv: None,
                exited: false,
                stop_requested: false,
            });
            inner.view.started_at = Some(clock::iso8601_utc(started_at as i64));
        }
        if let Some(dir) = &self.record_dir {
            let record = EmbedWorkerRecord {
                schema_version: RECORD_SCHEMA,
                pid,
                pgid: pid,
                started_at,
                repo_path: repo_text,
            };
            if write_record(dir, &record).is_err() {
                // O worker segue (e para normalmente ao fechar), mas sem o registro um fechamento à
                // força não deixaria rastro para a próxima abertura.
                self.notice(
                    "Não foi possível gravar o registro do worker de embeddings neste computador.",
                );
            }
        }
    }

    /// Reconhece as linhas fixas de `stderr` (research Decision 3); só `stderr` entra no buffer.
    fn on_line(&self, generation: u64, line: &exec::ExecLine) {
        if line.stream != Stream::Stderr {
            return;
        }
        let mut inner = self.lock();
        if inner.generation != generation {
            return;
        }
        let text = line.text.as_str();
        if let Some(at) = text.find(LOADED_MARKER) {
            inner.models_loaded = true;
            if inner.view.state == EmbedWorkerState::Starting {
                inner.view.state = EmbedWorkerState::Running;
                let rest = &text[at + LOADED_MARKER.len()..];
                inner.view.device = rest
                    .split(';')
                    .next()
                    .map(str::trim)
                    .filter(|d| matches!(*d, "mps" | "cpu"))
                    .map(str::to_string);
            }
        }
        if text.starts_with(MEMORY_PREFIX) {
            inner.view.memory_warning = true;
        }
        inner.last_line = Some(text.to_string());
        push_line(&mut inner.view, text.to_string());
    }

    /// Chamado na thread do worker quando o `uv` terminou (e foi colhido).
    fn on_exit(&self, generation: u64, outcome: &ExecOutcome) {
        let (pgid, started_at, unexpected) = {
            let mut inner = self.lock();
            if inner.generation != generation {
                return;
            }
            let Some(live) = inner.live.as_mut() else {
                return;
            };
            live.exited = true;
            (live.pgid, live.started_at, !live.stop_requested)
        };
        if !unexpected {
            // `stop_live` conduz o resto.
            return;
        }
        // Sobras do grupo (filho de inferência) não podem ficar para trás: só depois de conferir.
        managed_process::kill_leftovers(
            self.inspector.as_ref(),
            pgid,
            started_at,
            self.timings.kill_wait,
        );
        let mut inner = self.lock();
        if inner.generation != generation {
            return;
        }
        let (code, reason) =
            translate_embed_exit(outcome, inner.models_loaded, inner.last_line.as_deref());
        inner.live = None;
        inner.view.state = EmbedWorkerState::Crashed;
        inner.view.exit_code = code;
        inner.view.exit_reason = Some(reason);
        drop(inner);
        self.remove_record();
        // Modelos ausentes, adulterados ou fora do registro de integridade: o registro do último
        // download deixa de valer e a etapa de modelos volta a "pendente" (FR-013). Só esta saída
        // descarta; uma falha depois dos modelos carregados mantém o registro.
        if reason == EmbedExitReason::ModelsUnavailable {
            if let Some(dir) = &self.record_dir {
                index_models::remove_record(dir);
            }
            self.models_invalidated.store(true, Ordering::SeqCst);
        }
    }

    /// Parada calma do worker vivo (próprio ou adotado).
    fn stop_live(&self, on_force: &mut dyn FnMut()) -> AppResult<()> {
        let (generation, live) = {
            let mut inner = self.lock();
            let generation = inner.generation;
            let Some(live) = inner.live.as_mut() else {
                return Err(AppError::new(
                    ErrorCode::OperationInProgress,
                    "sem worker de embeddings a parar",
                ));
            };
            live.stop_requested = true;
            let live = live.clone();
            inner.view.state = EmbedWorkerState::Stopping;
            (generation, live)
        };

        // 1. `SIGTERM` só ao processo `uv` (ele repassa ao worker).
        let may_signal_leader = if live.adopted {
            let record = EmbedWorkerRecord {
                schema_version: RECORD_SCHEMA,
                pid: live.pid,
                pgid: live.pgid,
                started_at: live.started_at,
                repo_path: live.repo.clone(),
            };
            verify_orphan(self.inspector.as_ref(), &record, live.uv.as_deref()) == Verdict::Verified
        } else {
            // Filho nosso: enquanto a thread de espera não o colheu, o PID é dele.
            !self.lock().live.as_ref().is_none_or(|l| l.exited)
        };
        if may_signal_leader {
            signal_pid(live.pid, libc::SIGTERM);
        } else if live.adopted {
            // Não confirmado: nenhum sinal e o registro cai (falha fechada).
            self.finish_stop(generation, Some(NOT_VERIFIED_NOTICE));
            return Ok(());
        }

        // 2. Espera calma até o grupo esvaziar.
        if wait_until(self.timings.term_wait, || group_gone(live.pgid)) {
            self.finish_stop(generation, None);
            return Ok(());
        }

        // 3. `SIGKILL` ao grupo, depois de conferir os membros (M8).
        match check_group(self.inspector.as_ref(), live.pgid, live.started_at) {
            GroupCheck::Empty => {
                self.finish_stop(generation, None);
                Ok(())
            }
            GroupCheck::Valid => {
                on_force();
                signal_group(live.pgid, libc::SIGKILL);
                if wait_until(self.timings.kill_wait, || group_gone(live.pgid)) {
                    self.finish_stop(generation, None);
                    Ok(())
                } else {
                    self.mark_unstoppable(generation);
                    Err(AppError::new(
                        ErrorCode::Io,
                        format!("o grupo {} ainda tem processos após o SIGKILL", live.pgid),
                    ))
                }
            }
            GroupCheck::Foreign | GroupCheck::Unknown => {
                self.finish_stop(generation, Some(NOT_VERIFIED_NOTICE));
                Ok(())
            }
        }
    }

    fn finish_stop(&self, generation: u64, notice: Option<&str>) {
        self.remove_record();
        let mut inner = self.lock();
        if inner.generation != generation {
            return;
        }
        inner.live = None;
        inner.view.state = EmbedWorkerState::Stopped;
        inner.view.exit_code = None;
        inner.view.exit_reason = None;
        if let Some(text) = notice {
            push_line(&mut inner.view, text.to_string());
        }
    }

    fn mark_unstoppable(&self, generation: u64) {
        let mut inner = self.lock();
        if inner.generation == generation {
            inner.view.state = EmbedWorkerState::Crashed;
            inner.view.exit_code = None;
            inner.view.exit_reason = Some(EmbedExitReason::Unknown);
        }
    }
}

fn push_line(view: &mut EmbedWorker, text: String) {
    if view.lines.len() == MAX_LINES {
        view.lines.remove(0);
    }
    view.lines.push(text);
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::stack::managed_process::pid_gone;
    use std::collections::HashMap;
    use std::fs;
    use std::os::unix::fs::{MetadataExt, PermissionsExt};
    use std::os::unix::process::CommandExt;
    use std::process::{Child, Command, Stdio};
    use std::sync::atomic::{AtomicBool, Ordering};

    const PASSWORD: &str = "mq-Segredo-Muito-Longo-456";
    const USER: &str = "usr-Sentinela-Longo-789";
    const LOADED_LINE: &str =
        "artigo2md 0.0.0 — worker de embeddings em mps; RabbitMQ em 127.0.0.1:5999";
    const EXTRA_MISSING_LINE: &str = "O worker de embeddings precisa das dependências de indexação. Instale com: uv sync --extra embeddings";

    /// `uv` falso. O modo (arquivo `mode`) escolhe o comportamento; as linhas fixas são as de
    /// `cli.py` e `service.py` (conferidas na fonte).
    const FAKE_UV: &str = r#"#!/bin/sh
d=$(dirname "$0")
echo "$@" > "$d/args.txt"
env > "$d/env.txt"
pwd > "$d/cwd.txt"
echo run >> "$d/runs.txt"
echo "artigo2md 0.0.0 — carregando os modelos de embeddings (sem rede: só o cache local)" >&2
echo "senha=$RABBITMQ_DEFAULT_PASS" >&2
echo "usuario=$RABBITMQ_DEFAULT_USER" >&2
loaded() { echo "artigo2md 0.0.0 — worker de embeddings em mps; RabbitMQ em 127.0.0.1:5999" >&2; }
mode=$(cat "$d/mode")
case "$mode" in
  calm) loaded; trap 'exit 0' TERM; while :; do sleep 0.1; done;;
  slow) while [ ! -e "$d/go" ]; do sleep 0.05; done; loaded; trap 'exit 0' TERM; while :; do sleep 0.1; done;;
  memory) echo "Memória livre insuficiente para o modelo de embeddings; nova verificação em 30 s." >&2; loaded; trap 'exit 0' TERM; while :; do sleep 0.1; done;;
  stubborn) loaded; trap '' TERM; while :; do sleep 1; done;;
  child) loaded; (sleep 60 >/dev/null 2>&1 &); trap 'exit 0' TERM; while :; do sleep 0.1; done;;
  loading-child) (sleep 60 >/dev/null 2>&1 &); while [ ! -e "$d/go" ]; do sleep 0.05; done; loaded; trap 'exit 0' TERM; while :; do sleep 0.1; done;;
  flood) loaded; i=0; while [ $i -lt 250 ]; do echo "linha $i" >&2; i=$((i+1)); done; exit 1;;
  kill) loaded; kill -KILL $$;;
  after1) loaded; exit 1;;
  unexpected-a) echo "O processo de inferência não iniciou (RuntimeError)." >&2; exit 1;;
  unexpected-b) echo "O processo de inferência devolveu um resultado fora do esperado." >&2; exit 1;;
  extra) echo "O worker de embeddings precisa das dependências de indexação. Instale com: uv sync --extra embeddings" >&2; exit 3;;
  exit*) exit ${mode#exit};;
esac
"#;

    struct Fx {
        _tmp: tempfile::TempDir,
        bin: PathBuf,
        repo: PathBuf,
        app: PathBuf,
    }

    impl Fx {
        fn new() -> Fx {
            let tmp = tempfile::tempdir().unwrap();
            let root = fs::canonicalize(tmp.path()).unwrap();
            let (bin, repo, app) = (root.join("bin"), root.join("repo"), root.join("app"));
            for d in [&bin, &repo] {
                fs::create_dir_all(d).unwrap();
            }
            let uv = bin.join("uv");
            fs::write(&uv, FAKE_UV).unwrap();
            fs::set_permissions(&uv, fs::Permissions::from_mode(0o755)).unwrap();
            let fx = Fx {
                _tmp: tmp,
                bin,
                repo,
                app,
            };
            fx.mode("calm");
            fx
        }

        fn mode(&self, mode: &str) {
            fs::write(self.bin.join("mode"), mode).unwrap();
        }

        fn params(&self) -> EmbedStartParams {
            EmbedStartParams {
                uv: self.bin.join("uv"),
                repo: self.repo.clone(),
                path_dirs: vec![self.bin.clone()],
                rabbitmq_port: 5999,
                rabbitmq_user: Secret::new(USER),
                rabbitmq_pass: Secret::new(PASSWORD),
            }
        }

        fn manager(&self, timings: EmbedTimings) -> EmbedWorkerManager {
            EmbedWorkerManager::with_parts(
                Some(self.app.clone()),
                Arc::new(SystemProc),
                timings,
                EmbedWorker::stopped(),
            )
        }

        fn runs(&self) -> usize {
            fs::read_to_string(self.bin.join("runs.txt"))
                .map(|t| t.lines().count())
                .unwrap_or(0)
        }
    }

    fn quick() -> EmbedTimings {
        EmbedTimings {
            term_wait: Duration::from_secs(10),
            kill_wait: Duration::from_secs(5),
        }
    }

    fn wait_for(what: &str, mut f: impl FnMut() -> bool) {
        assert!(
            wait_until(Duration::from_secs(15), &mut f),
            "esperava: {what}"
        );
    }

    fn wait_crashed(mgr: &EmbedWorkerManager) -> EmbedWorker {
        wait_for("estado crashed", || {
            mgr.view().state == EmbedWorkerState::Crashed
        });
        mgr.view()
    }

    fn stop_quietly(mgr: &EmbedWorkerManager) {
        let _ = mgr.stop(&mut || {});
    }

    fn exit(code: Option<i32>, signal: Option<i32>) -> ExecOutcome {
        ExecOutcome {
            code,
            signal,
            timed_out: false,
        }
    }

    // ---- 3.1: estados, comando, ambiente e linhas ----

    #[test]
    fn stopped_worker_serializes_in_camel_case_with_the_documented_fields() {
        let json = serde_json::to_value(EmbedWorker::stopped()).unwrap();
        let mut keys: Vec<_> = json.as_object().unwrap().keys().cloned().collect();
        keys.sort();
        assert_eq!(
            keys,
            [
                "checkedAt",
                "device",
                "exitCode",
                "exitReason",
                "lines",
                "memoryWarning",
                "startedAt",
                "state"
            ]
        );
        assert_eq!(json["state"], "stopped");
        assert_eq!(json["memoryWarning"], false);
        assert_eq!(json["lines"], serde_json::json!([]));
        assert!(json["device"].is_null() && json["exitReason"].is_null());
    }

    #[test]
    fn states_and_reasons_serialize_as_the_documented_literals() {
        let states = [
            (EmbedWorkerState::Stopped, "stopped"),
            (EmbedWorkerState::Starting, "starting"),
            (EmbedWorkerState::Running, "running"),
            (EmbedWorkerState::Stopping, "stopping"),
            (EmbedWorkerState::Crashed, "crashed"),
            (EmbedWorkerState::OrphanFound, "orphanFound"),
            (EmbedWorkerState::Adopted, "adopted"),
        ];
        for (state, text) in states {
            assert_eq!(serde_json::to_value(state).unwrap(), text);
        }
        let reasons = [
            (EmbedExitReason::Stopped, "stopped"),
            (EmbedExitReason::Killed, "killed"),
            (EmbedExitReason::Usage, "usage"),
            (
                EmbedExitReason::EmbeddingsExtraMissing,
                "embeddingsExtraMissing",
            ),
            (EmbedExitReason::Credentials, "credentials"),
            (EmbedExitReason::Topology, "topology"),
            (EmbedExitReason::ModelsUnavailable, "modelsUnavailable"),
            (EmbedExitReason::Failure, "failure"),
            (EmbedExitReason::Unknown, "unknown"),
        ];
        for (reason, text) in reasons {
            assert_eq!(serde_json::to_value(reason).unwrap(), text);
        }
    }

    #[test]
    fn view_stamps_the_check_time_from_the_shared_clock() {
        let mgr = EmbedWorkerManager::default();
        let at = mgr.view().checked_at;
        assert_eq!(at.len(), 20, "{at}");
        assert!(at.ends_with('Z') && at.as_bytes()[10] == b'T');
    }

    #[test]
    fn start_passes_exact_arguments_and_credentials_only_in_the_environment() {
        let fx = Fx::new();
        let mgr = fx.manager(quick());
        assert!(!mgr.start(fx.params()).unwrap());
        wait_for("o worker falso escreveu o ambiente", || {
            fs::read_to_string(fx.bin.join("cwd.txt")).is_ok()
        });

        let args = fs::read_to_string(fx.bin.join("args.txt")).unwrap();
        assert_eq!(
            args,
            format!(
                "run --no-sync --project {} artigo2md embed-worker\n",
                fx.repo.display()
            )
        );
        assert!(!args.contains(PASSWORD));
        assert!(!args.contains("--download-models"));
        assert_eq!(
            fs::read_to_string(fx.bin.join("cwd.txt")).unwrap().trim(),
            fx.repo.to_string_lossy()
        );

        let env = fs::read_to_string(fx.bin.join("env.txt")).unwrap();
        for line in [
            format!("RABBITMQ_DEFAULT_PASS={PASSWORD}"),
            format!("RABBITMQ_DEFAULT_USER={USER}"),
            "ARTIGO2MD_RABBITMQ_PORT=5999".to_string(),
            "HF_HUB_OFFLINE=1".to_string(),
            "UV_OFFLINE=1".to_string(),
        ] {
            assert!(env.lines().any(|l| l == line), "falta {line} no ambiente");
        }

        // A senha não aparece na lista de processos.
        let (pid, _) = mgr.live_ids().unwrap();
        let ps = Command::new("/bin/ps")
            .args(["-ww", "-o", "command=", "-p", &pid.to_string()])
            .output()
            .unwrap();
        let ps = String::from_utf8_lossy(&ps.stdout);
        assert!(
            ps.contains("artigo2md embed-worker") && !ps.contains(PASSWORD),
            "ps: {ps}"
        );
        stop_quietly(&mgr);
    }

    #[test]
    fn starting_lasts_until_the_models_line_and_running_follows_with_the_device() {
        let fx = Fx::new();
        fx.mode("slow");
        let mgr = fx.manager(quick());
        assert!(!mgr.start(fx.params()).unwrap());
        wait_for("linha de carregamento", || {
            mgr.view()
                .lines
                .iter()
                .any(|l| l.contains("carregando os modelos de embeddings"))
        });
        let view = mgr.view();
        assert_eq!(view.state, EmbedWorkerState::Starting);
        assert!(view.device.is_none());
        assert!(view.started_at.is_some());

        fs::write(fx.bin.join("go"), "").unwrap();
        wait_for("estado running", || {
            mgr.view().state == EmbedWorkerState::Running
        });
        let view = mgr.view();
        assert_eq!(view.device.as_deref(), Some("mps"));
        assert!(view.lines.iter().any(|l| l == LOADED_LINE));
        assert!(mgr.is_active());
        stop_quietly(&mgr);
    }

    #[test]
    fn memory_warning_lights_the_flag_without_changing_the_state_or_failing() {
        let fx = Fx::new();
        fx.mode("memory");
        let mgr = fx.manager(quick());
        mgr.start(fx.params()).unwrap();
        wait_for("estado running", || {
            mgr.view().state == EmbedWorkerState::Running
        });
        let view = mgr.view();
        assert!(view.memory_warning);
        assert!(view.exit_reason.is_none() && view.exit_code.is_none());
        assert!(view
            .lines
            .iter()
            .any(|l| l.starts_with("Memória livre insuficiente para o modelo de embeddings")));
        stop_quietly(&mgr);
    }

    #[test]
    fn only_the_last_200_stderr_lines_are_kept() {
        let fx = Fx::new();
        fx.mode("flood");
        let mgr = fx.manager(quick());
        mgr.start(fx.params()).unwrap();
        let view = wait_crashed(&mgr);
        assert_eq!(view.lines.len(), MAX_LINES);
        assert_eq!(view.lines.last().unwrap(), "linha 249");
        // A mais antiga foi descartada: a linha 0 (e as de abertura) já não estão.
        assert!(!view.lines.iter().any(|l| l == "linha 0"));
        assert!(!view
            .lines
            .iter()
            .any(|l| l.contains("carregando os modelos")));
    }

    #[test]
    fn the_injected_password_never_reaches_the_lines_or_the_wire() {
        let fx = Fx::new();
        fx.mode("after1");
        let mgr = fx.manager(quick());
        mgr.start(fx.params()).unwrap();
        let view = wait_crashed(&mgr);
        assert!(
            view.lines.iter().any(|l| l == "senha=***"),
            "{:?}",
            view.lines
        );
        assert!(view.lines.iter().all(|l| !l.contains(PASSWORD)));
        assert!(!serde_json::to_string(&view).unwrap().contains(PASSWORD));
        // O usuário também é segredo (FR-036): sai mascarado das linhas e do IPC.
        assert!(
            view.lines.iter().any(|l| l == "usuario=***"),
            "{:?}",
            view.lines
        );
        assert!(view.lines.iter().all(|l| !l.contains(USER)));
        assert!(!serde_json::to_string(&view).unwrap().contains(USER));
    }

    #[test]
    fn the_app_log_never_holds_the_sentinel_user_or_password() {
        let fx = Fx::new();
        let state = crate::state::AppState::new(fx.app.join("config"), fx.app.join("logs"));

        // Recusa registrada pelo comando: o `uv` não existe e o caminho traz as duas sentinelas,
        // então o texto técnico do erro as cita e só pode chegar ao registro mascarado.
        let mgr = fx.manager(quick());
        let mut params = fx.params();
        params.uv = fx.bin.join(format!("{USER}-{PASSWORD}")).join("uv");
        let refused = mgr.start(params);
        assert!(refused.is_err());
        let _ = state.logged(refused);

        // Fluxo completo com o worker falso: linhas com as sentinelas, saída com falha e retrato.
        fx.mode("after1");
        let mgr = fx.manager(quick());
        mgr.start(fx.params()).unwrap();
        let view = wait_crashed(&mgr);
        assert!(view.lines.iter().any(|l| l == "usuario=***"));

        let log = fs::read_to_string(fx.app.join("logs").join("artigo2md.log")).unwrap();
        assert!(
            log.contains("***"),
            "o registro deveria ter a recusa: {log}"
        );
        assert!(!log.contains(PASSWORD), "{log}");
        assert!(!log.contains(USER), "{log}");
    }

    #[test]
    fn stdout_is_not_kept_only_stderr() {
        let fx = Fx::new();
        let mgr = fx.manager(quick());
        mgr.shared.on_line(
            0,
            &exec::ExecLine {
                stream: Stream::Stdout,
                text: crate::stack::secret::Masked::non_secret("linha do stdout"),
            },
        );
        assert!(mgr.view().lines.is_empty());
        mgr.shared.on_line(
            0,
            &exec::ExecLine {
                stream: Stream::Stderr,
                text: crate::stack::secret::Masked::non_secret("linha do stderr"),
            },
        );
        assert_eq!(mgr.view().lines, ["linha do stderr"]);
    }

    #[test]
    fn a_second_start_with_the_worker_active_creates_no_process() {
        let fx = Fx::new();
        let mgr = fx.manager(quick());
        assert!(!mgr.start(fx.params()).unwrap());
        wait_for("primeira execução", || fx.runs() == 1);
        assert!(mgr.start_gate().unwrap(), "ativo: alreadyInState");
        assert!(mgr.start(fx.params()).unwrap(), "alreadyInState = true");
        std::thread::sleep(Duration::from_millis(300));
        assert_eq!(fx.runs(), 1, "nenhum segundo processo");
        stop_quietly(&mgr);
    }

    #[test]
    fn spawn_failure_leaves_the_worker_stopped_without_a_record() {
        let fx = Fx::new();
        let mgr = fx.manager(quick());
        let mut params = fx.params();
        params.uv = fx.bin.join("nao-existe");
        let err = mgr.start(params).unwrap_err();
        assert_eq!(err.code, ErrorCode::NotFound);
        assert_eq!(mgr.view().state, EmbedWorkerState::Stopped);
        assert_eq!(read_record(&fx.app), RecordRead::Absent);
    }

    // ---- 3.2: tradução da saída e ausência de reinício ----

    #[test]
    fn translate_embed_exit_maps_every_documented_code() {
        // (código, sinal, linha de modelos já vista, última linha de `stderr`, motivo)
        type Case<'a> = (
            Option<i32>,
            Option<i32>,
            bool,
            Option<&'a str>,
            EmbedExitReason,
        );
        let cases: [Case; 13] = [
            (Some(0), None, false, None, EmbedExitReason::Stopped),
            (None, Some(9), true, None, EmbedExitReason::Killed),
            (Some(2), None, false, None, EmbedExitReason::Usage),
            (
                Some(3),
                None,
                false,
                None,
                EmbedExitReason::EmbeddingsExtraMissing,
            ),
            (Some(4), None, true, None, EmbedExitReason::Credentials),
            (Some(5), None, true, None, EmbedExitReason::Topology),
            // 1 antes da linha de modelos, sem as mensagens fixas: modelos indisponíveis.
            (
                Some(1),
                None,
                false,
                None,
                EmbedExitReason::ModelsUnavailable,
            ),
            (
                Some(1),
                None,
                false,
                Some("Os modelos de embeddings não estão disponíveis no cache local."),
                EmbedExitReason::ModelsUnavailable,
            ),
            // 1 antes da linha de modelos, mas com uma das duas mensagens fixas: falha.
            (
                Some(1),
                None,
                false,
                Some("O processo de inferência não iniciou (RuntimeError)."),
                EmbedExitReason::Failure,
            ),
            (
                Some(1),
                None,
                false,
                Some("O processo de inferência devolveu um resultado fora do esperado."),
                EmbedExitReason::Failure,
            ),
            // 1 depois da linha de modelos, 130 e códigos não documentados: falha.
            (Some(1), None, true, None, EmbedExitReason::Failure),
            (Some(130), None, false, None, EmbedExitReason::Failure),
            (Some(9), None, false, None, EmbedExitReason::Failure),
        ];
        for (code, signal, loaded, last, reason) in cases {
            let (out_code, out_reason) = translate_embed_exit(&exit(code, signal), loaded, last);
            assert_eq!(out_reason, reason, "{code:?} {signal:?} {loaded} {last:?}");
            assert_eq!(out_code, if signal.is_some() { None } else { code });
        }
        let timed_out = ExecOutcome {
            code: None,
            signal: None,
            timed_out: true,
        };
        assert_eq!(
            translate_embed_exit(&timed_out, false, None),
            (None, EmbedExitReason::Failure)
        );
    }

    #[test]
    fn each_exit_is_translated_and_never_restarted() {
        // (modo do `uv` falso, código, motivo)
        let cases: [(&str, Option<i32>, EmbedExitReason); 11] = [
            ("exit1", Some(1), EmbedExitReason::ModelsUnavailable),
            ("after1", Some(1), EmbedExitReason::Failure),
            ("unexpected-a", Some(1), EmbedExitReason::Failure),
            ("unexpected-b", Some(1), EmbedExitReason::Failure),
            ("exit2", Some(2), EmbedExitReason::Usage),
            ("extra", Some(3), EmbedExitReason::EmbeddingsExtraMissing),
            ("exit4", Some(4), EmbedExitReason::Credentials),
            ("exit5", Some(5), EmbedExitReason::Topology),
            ("exit0", Some(0), EmbedExitReason::Stopped),
            ("exit9", Some(9), EmbedExitReason::Failure),
            ("kill", None, EmbedExitReason::Killed),
        ];
        for (mode, code, reason) in cases {
            let fx = Fx::new();
            fx.mode(mode);
            let mgr = fx.manager(quick());
            mgr.start(fx.params()).unwrap();
            let view = wait_crashed(&mgr);
            assert_eq!(view.exit_code, code, "{mode}");
            assert_eq!(view.exit_reason, Some(reason), "{mode}");
            assert_eq!(read_record(&fx.app), RecordRead::Absent, "{mode}");
            // Sem laço de reinício: continua `crashed` e o worker rodou uma vez só.
            std::thread::sleep(Duration::from_millis(400));
            assert_eq!(mgr.view().state, EmbedWorkerState::Crashed, "{mode}");
            assert_eq!(fx.runs(), 1, "{mode}");
        }
    }

    fn models_record(fx: &Fx) -> index_models::IndexModelsRecord {
        index_models::IndexModelsRecord {
            schema_version: 1,
            completed_at: "2026-12-10T10:00:00Z".to_string(),
            repo_path: fx.repo.to_string_lossy().into_owned(),
            models: vec![index_models::ModelPin {
                repo_id: "org/embedder".to_string(),
                revision: "aaaaaaaaaaaaaaaa".to_string(),
            }],
        }
    }

    // ---- desktop-index 4.5: `modelsUnavailable` descarta o registro de modelos ----

    #[test]
    fn exit_1_before_the_models_line_discards_the_models_record() {
        let fx = Fx::new();
        index_models::write_record(&fx.app, &models_record(&fx)).unwrap();
        fx.mode("exit1");
        let mgr = fx.manager(quick());
        mgr.start(fx.params()).unwrap();
        let view = wait_crashed(&mgr);
        assert_eq!(view.exit_reason, Some(EmbedExitReason::ModelsUnavailable));
        assert_eq!(
            index_models::read_record(&fx.app),
            index_models::RecordState::Absent
        );
        // O aviso para a etapa voltar a "pendente" vale uma vez só.
        assert!(mgr.take_models_invalidated());
        assert!(!mgr.take_models_invalidated());
    }

    #[test]
    fn a_failed_observation_invents_no_exit_code_and_keeps_the_models_record() {
        let fx = Fx::new();
        index_models::write_record(&fx.app, &models_record(&fx)).unwrap();
        // O worker falso fica "carregando" (sem a linha de modelos): é o caso em que um código 1
        // inventado viraria `modelsUnavailable`.
        fx.mode("slow");
        let mgr = fx.manager(quick());
        mgr.start(fx.params()).unwrap();
        let generation = mgr.shared.lock().generation;
        mgr.shared
            .on_exit(generation, &observation_failed_outcome());
        let view = mgr.view();
        assert_eq!(view.state, EmbedWorkerState::Crashed);
        assert_eq!(view.exit_code, None);
        assert_eq!(view.exit_reason, Some(EmbedExitReason::Failure));
        assert!(!serde_json::to_string(&view)
            .unwrap()
            .contains("\"exitCode\":1"));
        assert!(matches!(
            index_models::read_record(&fx.app),
            index_models::RecordState::Valid(_)
        ));
        assert!(!mgr.take_models_invalidated());
        // Ao contrário do código 1 antes da linha de modelos, nada é presumido.
        assert_eq!(
            translate_embed_exit(&observation_failed_outcome(), false, None),
            (None, EmbedExitReason::Failure)
        );
    }

    #[test]
    fn exit_1_after_the_models_line_and_other_exits_keep_the_models_record() {
        // 1 depois da linha de modelos carregados (`after1`), as duas falhas inesperadas fixas e os
        // demais códigos: o registro continua.
        for mode in [
            "after1",
            "unexpected-a",
            "unexpected-b",
            "extra",
            "exit2",
            "exit4",
            "exit5",
            "exit9",
            "kill",
        ] {
            let fx = Fx::new();
            index_models::write_record(&fx.app, &models_record(&fx)).unwrap();
            fx.mode(mode);
            let mgr = fx.manager(quick());
            mgr.start(fx.params()).unwrap();
            let view = wait_crashed(&mgr);
            assert_ne!(
                view.exit_reason,
                Some(EmbedExitReason::ModelsUnavailable),
                "{mode}"
            );
            assert!(
                matches!(
                    index_models::read_record(&fx.app),
                    index_models::RecordState::Valid(_)
                ),
                "{mode}: o registro deve continuar"
            );
            assert!(!mgr.take_models_invalidated(), "{mode}");
        }
    }

    #[test]
    fn a_calm_stop_keeps_the_models_record() {
        let fx = Fx::new();
        index_models::write_record(&fx.app, &models_record(&fx)).unwrap();
        let mgr = fx.manager(quick());
        mgr.start(fx.params()).unwrap();
        wait_for("estado running", || {
            mgr.view().state == EmbedWorkerState::Running
        });
        mgr.stop(&mut || {}).unwrap();
        assert!(matches!(
            index_models::read_record(&fx.app),
            index_models::RecordState::Valid(_)
        ));
        assert!(!mgr.take_models_invalidated());
    }

    #[test]
    fn missing_extra_exposes_the_install_command_and_installs_nothing() {
        let fx = Fx::new();
        fx.mode("extra");
        let mgr = fx.manager(quick());
        mgr.start(fx.params()).unwrap();
        let view = wait_crashed(&mgr);
        assert_eq!(
            view.exit_reason,
            Some(EmbedExitReason::EmbeddingsExtraMissing)
        );
        assert!(view.lines.iter().any(|l| l == EXTRA_MISSING_LINE));
        // O app só executou o `embed-worker`: nenhum `uv sync` foi lançado.
        assert_eq!(fx.runs(), 1);
        let args = fs::read_to_string(fx.bin.join("args.txt")).unwrap();
        assert!(args.split_whitespace().all(|a| a != "sync"), "{args}");
    }

    #[test]
    fn restart_is_accepted_only_from_crashed_by_an_explicit_start() {
        let fx = Fx::new();
        fx.mode("exit4");
        let mgr = fx.manager(quick());
        mgr.start(fx.params()).unwrap();
        wait_crashed(&mgr);
        assert!(!mgr.start_gate().unwrap(), "crashed aceita Reiniciar");

        fx.mode("calm");
        assert!(!mgr.start(fx.params()).unwrap());
        wait_for("segunda execução", || fx.runs() == 2);
        let view = mgr.view();
        assert!(view.exit_code.is_none() && view.exit_reason.is_none());
        stop_quietly(&mgr);
    }

    // ---- 3.3: parada, registro e órfão ----

    #[test]
    fn record_is_written_at_spawn_with_0600_and_removed_by_the_calm_stop() {
        let fx = Fx::new();
        let mgr = fx.manager(quick());
        mgr.start(fx.params()).unwrap();
        let (pid, pgid) = mgr.live_ids().unwrap();
        assert_eq!(pid, pgid);
        assert_eq!(
            fs::metadata(fx.app.join(RECORD_FILE)).unwrap().mode() & 0o777,
            0o600
        );
        let RecordRead::Valid(record) = read_record(&fx.app) else {
            panic!("registro inválido");
        };
        assert_eq!(
            (record.pid, record.pgid, record.schema_version),
            (pid, pid, 1)
        );
        assert_eq!(record.repo_path, fx.repo.to_string_lossy());
        assert!(record.started_at > 0);

        // Espera o modelo falso "carregar" e o `trap` ser instalado.
        wait_for("estado running", || {
            mgr.view().state == EmbedWorkerState::Running
        });
        std::thread::sleep(Duration::from_millis(300));
        let mut forced = false;
        assert!(!mgr.stop(&mut || forced = true).unwrap());
        assert!(!forced, "a parada calma não deve forçar");
        assert!(group_gone(pgid));
        let view = mgr.view();
        assert_eq!(view.state, EmbedWorkerState::Stopped);
        assert!(view.exit_code.is_none() && view.exit_reason.is_none());
        assert_eq!(read_record(&fx.app), RecordRead::Absent);
        // Parar de novo: já estava parado.
        assert!(mgr.stop(&mut || {}).unwrap());
    }

    #[test]
    fn stop_is_accepted_while_the_models_are_still_loading() {
        let fx = Fx::new();
        fx.mode("slow");
        let mgr = fx.manager(quick());
        mgr.start(fx.params()).unwrap();
        wait_for("linha de carregamento", || {
            mgr.view()
                .lines
                .iter()
                .any(|l| l.contains("carregando os modelos de embeddings"))
        });
        assert_eq!(mgr.view().state, EmbedWorkerState::Starting);
        let (_, pgid) = mgr.live_ids().unwrap();
        assert!(!mgr.stop(&mut || {}).unwrap());
        assert!(group_gone(pgid));
        assert_eq!(mgr.view().state, EmbedWorkerState::Stopped);
        assert_eq!(read_record(&fx.app), RecordRead::Absent);
    }

    #[test]
    fn forced_stop_kills_the_group_when_sigterm_is_ignored() {
        let fx = Fx::new();
        fx.mode("stubborn");
        let mgr = fx.manager(EmbedTimings {
            term_wait: Duration::from_millis(400),
            kill_wait: Duration::from_secs(5),
        });
        mgr.start(fx.params()).unwrap();
        let (_, pgid) = mgr.live_ids().unwrap();
        wait_for("estado running", || {
            mgr.view().state == EmbedWorkerState::Running
        });
        // Dá tempo ao `sh` de instalar o `trap ''` antes do SIGTERM.
        std::thread::sleep(Duration::from_millis(300));

        let mut forced = false;
        mgr.stop(&mut || forced = true).unwrap();
        assert!(forced, "o SIGTERM é ignorado: o grupo deve receber SIGKILL");
        assert!(group_gone(pgid), "sobrou processo no grupo");
        assert_eq!(mgr.view().state, EmbedWorkerState::Stopped);
        assert_eq!(read_record(&fx.app), RecordRead::Absent);
    }

    #[test]
    fn a_group_with_a_live_child_is_fully_terminated_by_the_stop() {
        let fx = Fx::new();
        fx.mode("child");
        // O líder sai com o SIGTERM, mas o "filho de inferência" (sleep) continua no grupo.
        let mgr = fx.manager(EmbedTimings {
            term_wait: Duration::from_millis(800),
            kill_wait: Duration::from_secs(5),
        });
        mgr.start(fx.params()).unwrap();
        let (_, pgid) = mgr.live_ids().unwrap();
        wait_for("estado running", || {
            mgr.view().state == EmbedWorkerState::Running
        });
        std::thread::sleep(Duration::from_millis(400));

        let mut forced = false;
        mgr.stop(&mut || forced = true).unwrap();
        assert!(forced, "o filho vivo exige SIGKILL ao grupo");
        assert!(group_gone(pgid), "nenhum processo do worker pode restar");
        assert_eq!(mgr.view().state, EmbedWorkerState::Stopped);
        assert_eq!(read_record(&fx.app), RecordRead::Absent);
    }

    /// SC-005: o orçamento padrão de parada (SIGTERM e depois SIGKILL) cabe nos 60 s medidos pelo critério.
    #[test]
    fn the_default_stop_budget_fits_inside_sixty_seconds() {
        let timings = EmbedTimings::default();
        assert!(
            timings.term_wait + timings.kill_wait <= Duration::from_secs(60),
            "{:?} + {:?} passa de 60 s",
            timings.term_wait,
            timings.kill_wait
        );
    }

    /// SC-005 (parada durante o carregamento): um filho vivo no grupo enquanto os modelos carregam não sobra e a
    /// parada termina dentro do orçamento de 60 s.
    #[test]
    fn stopping_while_the_models_load_with_a_live_child_leaves_no_process_in_time() {
        let fx = Fx::new();
        fx.mode("loading-child");
        let mgr = fx.manager(EmbedTimings {
            term_wait: Duration::from_millis(800),
            kill_wait: Duration::from_secs(5),
        });
        mgr.start(fx.params()).unwrap();
        wait_for("linha de carregamento", || {
            mgr.view()
                .lines
                .iter()
                .any(|l| l.contains("carregando os modelos de embeddings"))
        });
        assert_eq!(mgr.view().state, EmbedWorkerState::Starting);
        let (_, pgid) = mgr.live_ids().unwrap();
        let started = std::time::Instant::now();
        mgr.stop(&mut || {}).unwrap();
        let elapsed = started.elapsed();
        assert!(group_gone(pgid), "sobrou processo no grupo");
        assert!(
            elapsed < Duration::from_secs(60),
            "a parada levou {elapsed:?}"
        );
        assert_eq!(mgr.view().state, EmbedWorkerState::Stopped);
        assert_eq!(read_record(&fx.app), RecordRead::Absent);
    }

    /// SC-005 (parada de lote em inferência): com o "filho de inferência" vivo depois do SIGTERM, o SIGKILL ao grupo
    /// esvazia tudo dentro do orçamento de 60 s.
    #[test]
    fn stopping_a_batch_in_inference_leaves_no_process_in_time() {
        let fx = Fx::new();
        fx.mode("child");
        let mgr = fx.manager(EmbedTimings {
            term_wait: Duration::from_millis(800),
            kill_wait: Duration::from_secs(5),
        });
        mgr.start(fx.params()).unwrap();
        let (_, pgid) = mgr.live_ids().unwrap();
        wait_for("estado running", || {
            mgr.view().state == EmbedWorkerState::Running
        });
        std::thread::sleep(Duration::from_millis(400));
        let started = std::time::Instant::now();
        let mut forced = false;
        mgr.stop(&mut || forced = true).unwrap();
        let elapsed = started.elapsed();
        assert!(forced);
        assert!(group_gone(pgid), "nenhum processo do worker pode restar");
        assert!(
            elapsed < Duration::from_secs(60),
            "a parada levou {elapsed:?}"
        );
    }

    // M8: o SIGKILL só sai depois de conferir os membros do grupo.
    struct Overlay {
        distrust: AtomicBool,
    }

    impl ProcInspector for Overlay {
        fn group_members(&self, pgid: i32) -> Option<Vec<i32>> {
            SystemProc.group_members(pgid)
        }
        fn start_time(&self, pid: i32) -> Option<u64> {
            if self.distrust.load(Ordering::SeqCst) {
                return Some(1); // começou antes de `startedAt`: não é nosso
            }
            SystemProc.start_time(pid)
        }
        fn group_of(&self, pid: i32) -> Option<i32> {
            SystemProc.group_of(pid)
        }
        fn exe_path(&self, pid: i32) -> Option<PathBuf> {
            SystemProc.exe_path(pid)
        }
        fn args(&self, pid: i32) -> Option<Vec<String>> {
            SystemProc.args(pid)
        }
    }

    #[test]
    fn an_unconfirmed_group_never_gets_sigkill() {
        let fx = Fx::new();
        fx.mode("stubborn");
        let overlay = Arc::new(Overlay {
            distrust: AtomicBool::new(false),
        });
        let mgr = EmbedWorkerManager::with_parts(
            Some(fx.app.clone()),
            overlay.clone(),
            EmbedTimings {
                term_wait: Duration::from_millis(400),
                kill_wait: Duration::from_secs(2),
            },
            EmbedWorker::stopped(),
        );
        mgr.start(fx.params()).unwrap();
        let (_, pgid) = mgr.live_ids().unwrap();
        wait_for("estado running", || {
            mgr.view().state == EmbedWorkerState::Running
        });
        std::thread::sleep(Duration::from_millis(300));

        overlay.distrust.store(true, Ordering::SeqCst);
        let mut forced = false;
        mgr.stop(&mut || forced = true).unwrap();
        assert!(!forced, "sem conferência, nenhum SIGKILL");
        assert!(!group_gone(pgid), "o grupo não deveria ter sido encerrado");
        let view = mgr.view();
        assert_eq!(view.state, EmbedWorkerState::Stopped);
        assert!(view.lines.iter().any(|l| l == NOT_VERIFIED_NOTICE));
        assert_eq!(read_record(&fx.app), RecordRead::Absent);

        // Limpeza do teste (o app não o faria).
        signal_group(pgid, libc::SIGKILL);
        wait_for("grupo do teste encerrado", || group_gone(pgid));
    }

    #[derive(Default)]
    struct FakeProc {
        start: HashMap<i32, u64>,
        group: HashMap<i32, i32>,
        exe: HashMap<i32, PathBuf>,
        args: HashMap<i32, Vec<String>>,
        members: HashMap<i32, Vec<i32>>,
    }

    impl ProcInspector for FakeProc {
        fn group_members(&self, pgid: i32) -> Option<Vec<i32>> {
            self.members.get(&pgid).cloned()
        }
        fn start_time(&self, pid: i32) -> Option<u64> {
            self.start.get(&pid).copied()
        }
        fn group_of(&self, pid: i32) -> Option<i32> {
            self.group.get(&pid).copied()
        }
        fn exe_path(&self, pid: i32) -> Option<PathBuf> {
            self.exe.get(&pid).cloned()
        }
        fn args(&self, pid: i32) -> Option<Vec<String>> {
            self.args.get(&pid).cloned()
        }
    }

    /// `FakeProc` que o teste altera depois de o gerente já tê-lo recebido.
    struct SharedProc(Arc<Mutex<FakeProc>>);

    impl ProcInspector for SharedProc {
        fn group_members(&self, pgid: i32) -> Option<Vec<i32>> {
            self.0.lock().unwrap().group_members(pgid)
        }
        fn start_time(&self, pid: i32) -> Option<u64> {
            self.0.lock().unwrap().start_time(pid)
        }
        fn group_of(&self, pid: i32) -> Option<i32> {
            self.0.lock().unwrap().group_of(pid)
        }
        fn exe_path(&self, pid: i32) -> Option<PathBuf> {
            self.0.lock().unwrap().exe_path(pid)
        }
        fn args(&self, pid: i32) -> Option<Vec<String>> {
            self.0.lock().unwrap().args(pid)
        }
    }

    const STARTED: u64 = 1_700_000_000;

    /// "Worker" real (um `sleep` em grupo próprio) que o teste colhe numa thread; o `FakeProc`
    /// descreve-o como o `uv` do registro.
    struct Orphan {
        pid: i32,
        reaper: Option<thread::JoinHandle<()>>,
        uv: PathBuf,
        repo: String,
    }

    impl Orphan {
        fn spawn(fx: &Fx) -> Orphan {
            let mut child: Child = Command::new("/bin/sleep")
                .arg("60")
                .stdin(Stdio::null())
                .process_group(0)
                .spawn()
                .unwrap();
            let pid = child.id() as i32;
            let reaper = thread::spawn(move || {
                let _ = child.wait();
            });
            Orphan {
                pid,
                reaper: Some(reaper),
                uv: fx.bin.join("uv"),
                repo: fx.repo.to_string_lossy().into_owned(),
            }
        }

        fn proc_ok(&self) -> FakeProc {
            let mut p = FakeProc::default();
            p.start.insert(self.pid, STARTED);
            p.group.insert(self.pid, self.pid);
            p.exe.insert(self.pid, self.uv.clone());
            p.args.insert(
                self.pid,
                ["uv", "run", "--no-sync", "artigo2md", "embed-worker"]
                    .map(String::from)
                    .to_vec(),
            );
            p.members.insert(self.pid, vec![self.pid]);
            p
        }

        fn record(&self) -> EmbedWorkerRecord {
            EmbedWorkerRecord {
                schema_version: 1,
                pid: self.pid,
                pgid: self.pid,
                started_at: STARTED,
                repo_path: self.repo.clone(),
            }
        }

        fn alive(&self) -> bool {
            !pid_gone(self.pid)
        }
    }

    impl Drop for Orphan {
        fn drop(&mut self) {
            signal_group(self.pid, libc::SIGKILL);
            if let Some(h) = self.reaper.take() {
                let _ = h.join();
            }
        }
    }

    fn orphan_manager(fx: &Fx, proc_: FakeProc) -> EmbedWorkerManager {
        EmbedWorkerManager::with_parts(
            Some(fx.app.clone()),
            Arc::new(proc_),
            quick(),
            EmbedWorker::stopped(),
        )
    }

    fn shared_manager(fx: &Fx, proc_: FakeProc) -> (EmbedWorkerManager, Arc<Mutex<FakeProc>>) {
        let shared = Arc::new(Mutex::new(proc_));
        let mgr = EmbedWorkerManager::with_parts(
            Some(fx.app.clone()),
            Arc::new(SharedProc(Arc::clone(&shared))),
            quick(),
            EmbedWorker::stopped(),
        );
        (mgr, shared)
    }

    #[test]
    fn verified_orphan_is_offered_and_stopped_with_the_calm_stop() {
        let fx = Fx::new();
        let orphan = Orphan::spawn(&fx);
        write_record(&fx.app, &orphan.record()).unwrap();
        let mgr = orphan_manager(&fx, orphan.proc_ok());

        assert_eq!(
            mgr.detect_previous(Some(&orphan.repo), Some(&orphan.uv)),
            DetectOutcome::Orphan
        );
        assert_eq!(mgr.view().state, EmbedWorkerState::OrphanFound);
        assert!(!mgr.is_active(), "orphanFound ainda não é um worker nosso");
        // Com um órfão a resolver, nenhum segundo worker é iniciado.
        assert_eq!(
            mgr.start_gate().unwrap_err().code,
            ErrorCode::OperationInProgress
        );
        assert_eq!(
            mgr.stop(&mut || {}).unwrap_err().code,
            ErrorCode::OperationInProgress
        );

        let view = mgr.stop_previous(&mut || {}).unwrap();
        assert_eq!(view.state, EmbedWorkerState::Stopped);
        assert!(!orphan.alive());
        assert_eq!(read_record(&fx.app), RecordRead::Absent);
    }

    #[test]
    fn kept_orphan_is_adopted_stops_normally_and_blocks_a_second_worker() {
        let fx = Fx::new();
        let orphan = Orphan::spawn(&fx);
        write_record(&fx.app, &orphan.record()).unwrap();
        let mgr = orphan_manager(&fx, orphan.proc_ok());
        mgr.detect_previous(Some(&orphan.repo), Some(&orphan.uv));

        let view = mgr.keep_previous().unwrap();
        assert_eq!(view.state, EmbedWorkerState::Adopted);
        assert!(mgr.is_active());
        assert!(mgr.start_gate().unwrap(), "adotado conta como ativo");
        assert!(mgr.start(fx.params()).unwrap(), "nenhum segundo worker");
        assert_eq!(fx.runs(), 0);

        // `sleep` termina com SIGTERM; o grupo esvazia e o estado volta a `stopped`.
        assert!(!mgr.stop(&mut || {}).unwrap());
        assert_eq!(mgr.view().state, EmbedWorkerState::Stopped);
        assert!(!orphan.alive());
        assert_eq!(read_record(&fx.app), RecordRead::Absent);
    }

    #[test]
    fn an_adopted_worker_that_vanishes_becomes_crashed_unknown() {
        let fx = Fx::new();
        let orphan = Orphan::spawn(&fx);
        write_record(&fx.app, &orphan.record()).unwrap();
        let (mgr, proc_) = shared_manager(&fx, orphan.proc_ok());
        mgr.detect_previous(Some(&orphan.repo), Some(&orphan.uv));
        mgr.keep_previous().unwrap();
        mgr.poll_adopted();
        assert_eq!(mgr.view().state, EmbedWorkerState::Adopted);

        proc_.lock().unwrap().members.insert(orphan.pid, vec![]);
        mgr.poll_adopted();
        let view = mgr.view();
        assert_eq!(view.state, EmbedWorkerState::Crashed);
        assert_eq!(view.exit_reason, Some(EmbedExitReason::Unknown));
        assert!(view.exit_code.is_none());
        assert_eq!(read_record(&fx.app), RecordRead::Absent);
    }

    #[test]
    fn reused_pid_is_discarded_and_the_other_process_is_never_signaled() {
        let fx = Fx::new();
        let orphan = Orphan::spawn(&fx);
        write_record(&fx.app, &orphan.record()).unwrap();
        let mut p = orphan.proc_ok();
        p.start.insert(orphan.pid, STARTED + 500); // outro horário de início: PID reutilizado
        let mgr = orphan_manager(&fx, p);
        assert_eq!(
            mgr.detect_previous(Some(&orphan.repo), Some(&orphan.uv)),
            DetectOutcome::Nothing
        );
        assert_eq!(mgr.view().state, EmbedWorkerState::Stopped);
        assert_eq!(read_record(&fx.app), RecordRead::Absent);
        assert!(orphan.alive());
    }

    #[test]
    fn unconfirmed_orphan_gets_no_signal_and_a_warning() {
        type Tweak = fn(&mut FakeProc, i32);
        let tweaks: [(&str, Tweak); 8] = [
            ("executável diferente", |p, pid| {
                p.exe.insert(pid, PathBuf::from("/bin/sleep"));
            }),
            ("sem argumentos do worker", |p, pid| {
                p.args
                    .insert(pid, vec!["uv".into(), "run".into(), "other-thing".into()]);
            }),
            ("download de modelos, não o worker", |p, pid| {
                p.args.insert(
                    pid,
                    [
                        "uv",
                        "run",
                        "artigo2md",
                        "embed-worker",
                        "--download-models",
                    ]
                    .map(String::from)
                    .to_vec(),
                );
            }),
            ("worker de conversão, não o de embeddings", |p, pid| {
                p.args.insert(
                    pid,
                    ["uv", "run", "--no-sync", "artigo2md", "worker"]
                        .map(String::from)
                        .to_vec(),
                );
            }),
            ("grupo diferente", |p, pid| {
                p.group.insert(pid, pid + 1);
            }),
            ("membro anterior ao registro", |p, pid| {
                p.members.insert(pid, vec![pid, pid + 7]);
                p.start.insert(pid + 7, STARTED - 10);
            }),
            ("sem argumentos legíveis", |p, pid| {
                p.args.remove(&pid);
            }),
            ("PID vivo mas sem hora de início legível", |p, pid| {
                p.start.remove(&pid);
            }),
        ];
        for (name, tweak) in tweaks {
            let fx = Fx::new();
            let orphan = Orphan::spawn(&fx);
            write_record(&fx.app, &orphan.record()).unwrap();
            let mut p = orphan.proc_ok();
            tweak(&mut p, orphan.pid);
            let mgr = orphan_manager(&fx, p);
            assert_eq!(
                mgr.detect_previous(Some(&orphan.repo), Some(&orphan.uv)),
                DetectOutcome::Unverified,
                "{name}"
            );
            let view = mgr.view();
            assert_eq!(view.state, EmbedWorkerState::Stopped, "{name}");
            assert!(
                view.lines.iter().any(|l| l == NOT_VERIFIED_NOTICE),
                "{name}"
            );
            assert_eq!(read_record(&fx.app), RecordRead::Absent, "{name}");
            assert!(orphan.alive(), "{name}: nenhum sinal podia ser enviado");
        }
    }

    #[test]
    fn orphan_is_reverified_right_before_the_signal() {
        let fx = Fx::new();
        let orphan = Orphan::spawn(&fx);
        write_record(&fx.app, &orphan.record()).unwrap();
        let (mgr, proc_) = shared_manager(&fx, orphan.proc_ok());
        mgr.detect_previous(Some(&orphan.repo), Some(&orphan.uv));
        assert_eq!(mgr.view().state, EmbedWorkerState::OrphanFound);

        // Entre a abertura e o clique em "Parar" o PID passou a ser de outro processo.
        proc_.lock().unwrap().start.insert(orphan.pid, STARTED + 99);
        let view = mgr.stop_previous(&mut || {}).unwrap();
        assert_eq!(view.state, EmbedWorkerState::Stopped);
        assert!(
            orphan.alive(),
            "nenhum sinal ao processo que não é mais o worker"
        );
        assert_eq!(read_record(&fx.app), RecordRead::Absent);
    }

    #[test]
    fn orphan_that_stops_matching_is_not_signaled_by_keep_or_by_a_later_stop() {
        let fx = Fx::new();
        let orphan = Orphan::spawn(&fx);
        write_record(&fx.app, &orphan.record()).unwrap();
        let (mgr, proc_) = shared_manager(&fx, orphan.proc_ok());
        mgr.detect_previous(Some(&orphan.repo), Some(&orphan.uv));
        // "Continuar usando" reconfere: o argv virou o do download, então nada é adotado.
        proc_.lock().unwrap().args.insert(
            orphan.pid,
            ["uv", "artigo2md", "embed-worker", "--download-models"]
                .map(String::from)
                .to_vec(),
        );
        let view = mgr.keep_previous().unwrap();
        assert_eq!(view.state, EmbedWorkerState::Stopped);
        assert!(view.lines.iter().any(|l| l == NOT_VERIFIED_NOTICE));
        assert!(orphan.alive());

        // Adotado e, depois, o executável deixa de ser o `uv`: `stop` não sinaliza.
        let fx = Fx::new();
        let orphan = Orphan::spawn(&fx);
        write_record(&fx.app, &orphan.record()).unwrap();
        let (mgr, proc_) = shared_manager(&fx, orphan.proc_ok());
        mgr.detect_previous(Some(&orphan.repo), Some(&orphan.uv));
        mgr.keep_previous().unwrap();
        proc_
            .lock()
            .unwrap()
            .exe
            .insert(orphan.pid, PathBuf::from("/bin/sleep"));
        mgr.stop(&mut || {}).unwrap();
        let view = mgr.view();
        assert_eq!(view.state, EmbedWorkerState::Stopped);
        assert!(view.lines.iter().any(|l| l == NOT_VERIFIED_NOTICE));
        assert!(orphan.alive());
    }

    #[test]
    fn record_for_another_repo_is_discarded_without_touching_the_process() {
        let fx = Fx::new();
        let orphan = Orphan::spawn(&fx);
        write_record(&fx.app, &orphan.record()).unwrap();
        let mgr = orphan_manager(&fx, orphan.proc_ok());
        let outcome = mgr.detect_previous(Some("/outro/repositorio"), Some(&orphan.uv));
        assert_eq!(outcome, DetectOutcome::Unverified);
        assert_eq!(mgr.view().state, EmbedWorkerState::Stopped);
        assert_eq!(read_record(&fx.app), RecordRead::Absent);
        assert!(orphan.alive());
    }

    #[test]
    fn a_worker_started_outside_the_app_is_never_seen_or_touched() {
        let fx = Fx::new();
        let orphan = Orphan::spawn(&fx); // um worker "do usuário": nenhum registro
        let mgr = orphan_manager(&fx, orphan.proc_ok());
        assert_eq!(
            mgr.detect_previous(Some(&orphan.repo), Some(&orphan.uv)),
            DetectOutcome::Nothing
        );
        assert_eq!(mgr.view().state, EmbedWorkerState::Stopped);
        assert!(orphan.alive());
        // O registro do POOL (`worker-pool.json`) também não é lido como o do worker de embeddings.
        managed_process::write_record(&fx.app, "worker-pool.json", &orphan.record()).unwrap();
        assert_eq!(
            mgr.detect_previous(Some(&orphan.repo), Some(&orphan.uv)),
            DetectOutcome::Nothing
        );
        assert!(orphan.alive());
    }

    #[test]
    fn edited_record_is_rejected() {
        let fx = Fx::new();
        let orphan = Orphan::spawn(&fx);
        let mgr = orphan_manager(&fx, orphan.proc_ok());
        let path = fx.app.join(RECORD_FILE);
        fs::create_dir_all(&fx.app).unwrap();

        let good = serde_json::to_string(&orphan.record()).unwrap();
        let cases: [(&str, String, u32); 4] = [
            (
                "campo desconhecido",
                good.replace('}', ",\"extra\":1}"),
                0o600,
            ),
            ("não é JSON", "{".to_string(), 0o600),
            (
                "esquema de outra versão",
                good.replace("\"schemaVersion\":1", "\"schemaVersion\":2"),
                0o600,
            ),
            ("permissão aberta", good, 0o644),
        ];
        for (name, text, mode) in cases {
            fs::write(&path, text).unwrap();
            fs::set_permissions(&path, fs::Permissions::from_mode(mode)).unwrap();
            assert_eq!(
                mgr.detect_previous(Some(&orphan.repo), Some(&orphan.uv)),
                DetectOutcome::Nothing,
                "{name}"
            );
            assert_eq!(
                read_record(&fx.app),
                RecordRead::Absent,
                "{name}: registro descartado"
            );
            assert!(orphan.alive(), "{name}");
        }
    }

    #[test]
    fn resolve_previous_is_valid_only_with_an_orphan() {
        let fx = Fx::new();
        let mgr = fx.manager(quick());
        assert_eq!(
            mgr.keep_previous().unwrap_err().code,
            ErrorCode::OperationInProgress
        );
        assert_eq!(
            mgr.stop_previous(&mut || {}).unwrap_err().code,
            ErrorCode::OperationInProgress
        );
    }
}
