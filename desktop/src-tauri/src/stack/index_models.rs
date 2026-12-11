//! Etapa "modelos de indexação" da primeira execução (feature `desktop-index`, spec FR-010 a FR-015;
//! research Decisions 5, 6 e 7; contracts/external-processes.md §2 e §3; contracts/tauri-commands.md,
//! `prepare_index_models`).
//!
//! Três peças:
//! 1. **Leitura do registro de integridade** (`read_registry`): o programa fixo
//!    `embed_registry_probe.py`, embutido no binário, roda com `python -I -c` no ambiente `uv` do
//!    repositório e devolve os modelos, as revisões e o tamanho. Nada vem da pessoa e nada é digitado
//!    aqui: o tamanho mostrado sempre sai desta leitura (FR-010).
//! 2. **Registro do último download concluído** (`embedding-models.json` em `app_data_dir`): mesmas
//!    garantias de arquivo do `worker-pool.json` (atômico, `0600`, `O_NOFOLLOW`, dono conferido). A
//!    etapa só é "preparados" se o registro existe, é válido e o caminho do repositório e as revisões
//!    batem com a leitura atual. O app NUNCA confere o cache nem afirma integridade (FR-013).
//! 3. **Download** (`prepare`): `embed-worker --download-models` como processo próprio, o único desta
//!    feature que acessa a rede (FR-032), só depois de espaço livre conferido e do diálogo nativo
//!    (FR-014, FR-015). O progresso vem só das três linhas fixas de `stdout` do comando; nenhuma outra
//!    linha gera progresso e nenhum percentual é inventado (FR-012).

use std::path::{Path, PathBuf};
use std::time::Duration;

use serde::{Deserialize, Serialize};

use crate::error::{AppError, ErrorCode};
use crate::stack::clock;
use crate::stack::exec::{self, ExecOutcome, ExecSpec, Stream};
use crate::stack::first_run::{
    Confirmer, DownloadFailure, FirstRunStep, PrepareError, StepKind, StepState,
    INDEX_MODELS_LOCATION,
};
use crate::stack::lifecycle::{OperationStage, Reporter};
use crate::stack::locate::Located;
use crate::stack::managed_process::{self, JsonRead};
use crate::stack::secret::Masker;

/// Arquivo do registro do último download concluído, em `app_data_dir`.
pub const RECORD_FILE: &str = "embedding-models.json";
/// Versão do esquema do registro (`schemaVersion`).
pub const RECORD_SCHEMA: u32 = 1;
/// Programa fixo de leitura do registro de integridade (contracts/external-processes.md §3).
pub const PROBE_PROGRAM: &str = include_str!("embed_registry_probe.py");
/// Prazo da leitura do registro de integridade `[PROPOSTA]` (Decision 5).
pub const PROBE_TIMEOUT: Duration = Duration::from_secs(30);
/// Prazo do download: o mesmo `DOWNLOAD_TIMEOUT` de 4 h da etapa de modelos de conversão.
pub const DOWNLOAD_TIMEOUT: Duration = crate::stack::models::DOWNLOAD_TIMEOUT;

// Linhas fixas de `stdout` de `src/artigo2md/embedding/download.py` (`MSG_STARTING`, `MSG_VERIFIED`,
// `MSG_DONE`), conferidas na fonte.
const STARTING_PREFIX: &str = "Baixando ";
const STARTING_SUFFIX: &str = "; só os arquivos registrados serão transferidos.";
const REVISION_MARK: &str = " (revisão ";
const VERIFIED_SUFFIX: &str = " arquivos conferidos contra o registro de integridade.";
const DONE_LINE: &str = "Os modelos de embeddings estão no cache local e conferidos.";

// Prefixos fixos de `stderr` (`MSG_FAILURES`, `MSG_INTEGRITY`, `MSG_ENDPOINT`, `MSG_OFFLINE` de
// `download.py`), conferidos na fonte.
const STDERR_NO_NETWORK: &str = "Sem acesso à internet:";
const STDERR_DISK_FULL: &str = "Espaço em disco insuficiente para baixar os modelos de embeddings.";
const STDERR_INTEGRITY: &str = "Os arquivos baixados de ";
const STDERR_ENDPOINT: &str = "HF_ENDPOINT aponta para um endereço diferente do padrão";
const STDERR_OFFLINE: &str = "O modo offline do Hugging Face";

/// Saída 130 do comando: interrompido (`modelcache.EXIT_INTERRUPTED`).
const EXIT_INTERRUPTED: i32 = 130;
/// Saída 2: recusa de uso (`download.EXIT_USAGE`).
const EXIT_USAGE: i32 = 2;
/// Saída 3: dependências do extra `embeddings` ausentes (`cli.cmd_embed_worker`).
const EXIT_EXTRA_MISSING: i32 = 3;
/// Saída 1: falha (`download.EXIT_FAILURE`).
const EXIT_FAILURE: i32 = 1;

/// Máximo de linhas de `stderr` guardadas para classificar a falha.
const MAX_STDERR_LINES: usize = 200;

// ---------------------------------------------------------------------------------------------
// Ambiente e comandos
// ---------------------------------------------------------------------------------------------

/// Ambiente para chamar o `uv` do repositório configurado.
#[derive(Debug, Clone)]
pub struct IndexModelsEnv {
    pub uv: PathBuf,
    pub repo: PathBuf,
    pub path_dirs: Vec<PathBuf>,
}

impl IndexModelsEnv {
    /// `None` se o `uv` não foi resolvido.
    pub fn from_located(located: &Located, repo: &Path) -> Option<Self> {
        Some(Self {
            uv: located.uv.clone()?,
            repo: repo.to_path_buf(),
            path_dirs: located.path_dirs(),
        })
    }

    /// `<uv> run --no-sync --project <repo> python -I -c <programa embutido>`: sem credenciais, sem
    /// rede, sem nenhum valor vindo da pessoa.
    fn probe_spec(&self) -> ExecSpec {
        ExecSpec::new(&self.uv, PROBE_TIMEOUT)
            .for_uv()
            .args(["run", "--no-sync", "--project"])
            .arg(&self.repo)
            .args(["python", "-I", "-c", PROBE_PROGRAM])
            .current_dir(&self.repo)
            .path_dirs(self.path_dirs.clone())
    }

    /// `<uv> run --no-sync --project <repo> artigo2md embed-worker --download-models`, sem
    /// `HF_HUB_OFFLINE` e sem credenciais (o comando não lê credenciais).
    fn download_spec(&self) -> ExecSpec {
        ExecSpec::new(&self.uv, DOWNLOAD_TIMEOUT)
            .for_uv()
            .args(["run", "--no-sync", "--project"])
            .arg(&self.repo)
            .args(["artigo2md", "embed-worker", "--download-models"])
            .current_dir(&self.repo)
            .path_dirs(self.path_dirs.clone())
    }
}

/// Local do cache dos modelos para os processos lançados pelo app: como só `HOME` é repassado
/// (`exec.rs`), é o cache padrão do `huggingface_hub` (Decision 7).
pub fn cache_dir(home: &Path) -> PathBuf {
    home.join(".cache").join("huggingface").join("hub")
}

// ---------------------------------------------------------------------------------------------
// Registro de integridade (EmbedRegistryInfo)
// ---------------------------------------------------------------------------------------------

/// Um modelo do registro de integridade (`repo_id`, `revision`, soma de `size` dos arquivos).
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RegistryModel {
    pub repo_id: String,
    pub revision: String,
    pub bytes: u64,
}

/// Saída do programa fixo (data-model.md, `EmbedRegistryInfo`).
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EmbedRegistryInfo {
    pub models: Vec<RegistryModel>,
    pub total_bytes: u64,
}

fn clean_token(text: &str) -> bool {
    !text.is_empty() && !text.chars().any(char::is_whitespace)
}

/// Interpreta as linhas de `stdout` do programa fixo: exatamente uma linha JSON, no formato do
/// contrato, com modelos identificados e o total igual à soma. Qualquer outra coisa é `None`.
pub fn parse_registry(stdout_lines: &[String]) -> Option<EmbedRegistryInfo> {
    let mut lines = stdout_lines.iter().filter(|l| !l.trim().is_empty());
    let line = lines.next()?;
    if lines.next().is_some() {
        return None;
    }
    let info: EmbedRegistryInfo = serde_json::from_str(line.trim()).ok()?;
    if info.models.is_empty()
        || !info
            .models
            .iter()
            .all(|m| clean_token(&m.repo_id) && clean_token(&m.revision))
    {
        return None;
    }
    let sum = info
        .models
        .iter()
        .try_fold(0u64, |acc, m| acc.checked_add(m.bytes))?;
    (sum == info.total_bytes).then_some(info)
}

/// Lê o registro de integridade do repositório. Saída ≠ 0, sinal, prazo estourado, falha ao lançar ou
/// JSON fora do contrato: `None` (= `registryUnavailable`, sem tamanho inventado).
pub fn read_registry(env: &IndexModelsEnv) -> Option<EmbedRegistryInfo> {
    let (outcome, lines) = exec::run_collect(env.probe_spec(), &Masker::new()).ok()?;
    if outcome.timed_out || outcome.signal.is_some() || outcome.code != Some(0) {
        return None;
    }
    let stdout: Vec<String> = lines
        .iter()
        .filter(|l| l.stream == Stream::Stdout)
        .map(|l| l.text.as_str().to_string())
        .collect();
    parse_registry(&stdout)
}

/// Tamanho para a pessoa, a partir dos bytes do registro (decimal, como o `README`): "cerca de 1,3 GB".
pub fn approx_size_text(bytes: u64) -> String {
    if bytes >= 1_000_000_000 {
        let tenths = (bytes as f64 / 1e8).round() as u64;
        format!("cerca de {},{} GB", tenths / 10, tenths % 10)
    } else if bytes >= 1_000_000 {
        format!("cerca de {} MB", (bytes as f64 / 1e6).round() as u64)
    } else {
        "menos de 1 MB".to_string()
    }
}

// ---------------------------------------------------------------------------------------------
// Registro do último download concluído (IndexModelsRecord)
// ---------------------------------------------------------------------------------------------

/// Par modelo/revisão guardado no registro (nunca tamanhos nem hashes: o app não confere o cache).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ModelPin {
    pub repo_id: String,
    pub revision: String,
}

/// `embedding-models.json` (data-model.md, `IndexModelsRecord`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct IndexModelsRecord {
    pub schema_version: u32,
    pub completed_at: String,
    pub repo_path: String,
    pub models: Vec<ModelPin>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RecordState {
    Absent,
    Valid(IndexModelsRecord),
    /// Ilegível, de outro dono, com permissão aberta ou fora do esquema.
    Invalid,
}

/// Lê o registro. Falha fechada: qualquer dúvida vira `Invalid`.
pub fn read_record(dir: &Path) -> RecordState {
    match managed_process::read_private_json::<IndexModelsRecord>(dir, RECORD_FILE) {
        JsonRead::Absent => RecordState::Absent,
        JsonRead::Valid(r)
            if r.schema_version == RECORD_SCHEMA
                && !r.completed_at.is_empty()
                && !r.repo_path.is_empty()
                && !r.models.is_empty() =>
        {
            RecordState::Valid(r)
        }
        _ => RecordState::Invalid,
    }
}

pub fn write_record(dir: &Path, record: &IndexModelsRecord) -> crate::error::AppResult<()> {
    managed_process::write_private_json(dir, RECORD_FILE, record)
}

pub fn remove_record(dir: &Path) {
    managed_process::remove_record(dir, RECORD_FILE);
}

fn sorted_pins(pins: impl Iterator<Item = (String, String)>) -> Vec<(String, String)> {
    let mut list: Vec<(String, String)> = pins.collect();
    list.sort();
    list
}

/// O registro corresponde à leitura atual? Caminho do repositório e revisões iguais (a ordem não
/// importa).
pub fn record_matches(record: &IndexModelsRecord, repo: &Path, info: &EmbedRegistryInfo) -> bool {
    record.repo_path == repo.to_string_lossy()
        && sorted_pins(
            record
                .models
                .iter()
                .map(|m| (m.repo_id.clone(), m.revision.clone())),
        ) == sorted_pins(
            info.models
                .iter()
                .map(|m| (m.repo_id.clone(), m.revision.clone())),
        )
}

/// Etapa `indexModels` recalculada a cada abertura e antes de iniciar o worker (FR-013): `done` só
/// com registro válido que bate com a leitura atual; sem repositório pronto ou sem registro,
/// `pending`; registro adulterado é descartado; leitura do registro de integridade falha → `failed`
/// com `registryUnavailable`. Nunca confere o cache.
pub fn check(app_dir: Option<&Path>, env: Option<&IndexModelsEnv>) -> FirstRunStep {
    let mut step = FirstRunStep::new(StepKind::IndexModels);
    let Some(env) = env else {
        return step;
    };
    let Some(info) = read_registry(env) else {
        step.finish_failed(DownloadFailure::RegistryUnavailable);
        return step;
    };
    step.approx_size = approx_size_text(info.total_bytes);
    step.items_total = info.models.len() as u32;
    let Some(dir) = app_dir else {
        return step;
    };
    match read_record(dir) {
        RecordState::Valid(record) if record_matches(&record, &env.repo, &info) => {
            step.items_done = step.items_total;
            step.verified_models = info.models.iter().map(|m| m.repo_id.clone()).collect();
            step.finish_ok();
        }
        // Registro de outro repositório ou de outras revisões: a etapa volta a pendente.
        RecordState::Valid(_) | RecordState::Absent => {}
        RecordState::Invalid => remove_record(dir),
    }
    step
}

// ---------------------------------------------------------------------------------------------
// Reconhecimento das linhas do download (FR-012)
// ---------------------------------------------------------------------------------------------

/// Linha de `stdout` de `--download-models` reconhecida.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum DownloadLine {
    /// `Baixando {repo} (revisão {12 caracteres}); só os arquivos registrados serão transferidos.`
    Starting { repo: String },
    /// `{repo}: {n} arquivos conferidos contra o registro de integridade.`
    Verified { repo: String, files: u32 },
    /// `Os modelos de embeddings estão no cache local e conferidos.`
    Done,
}

/// Reconhece uma das três linhas fixas; qualquer outra coisa é `None` (nunca gera progresso).
pub fn parse_download_line(line: &str) -> Option<DownloadLine> {
    let text = line.trim_end();
    if text == DONE_LINE {
        return Some(DownloadLine::Done);
    }
    if let Some(rest) = text
        .strip_prefix(STARTING_PREFIX)
        .and_then(|r| r.strip_suffix(STARTING_SUFFIX))
    {
        let (repo, revision) = rest.rsplit_once(REVISION_MARK)?;
        let revision = revision.strip_suffix(')')?;
        return (clean_token(repo) && clean_token(revision)).then(|| DownloadLine::Starting {
            repo: repo.to_string(),
        });
    }
    if let Some(rest) = text.strip_suffix(VERIFIED_SUFFIX) {
        let (repo, count) = rest.rsplit_once(": ")?;
        let files = count.parse::<u32>().ok()?;
        return clean_token(repo).then(|| DownloadLine::Verified {
            repo: repo.to_string(),
            files,
        });
    }
    None
}

/// Falha reconhecida pela mensagem fixa de `stderr` (só o prefixo; o texto bruto nunca é usado).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum StderrSignal {
    NoNetwork,
    DiskFull,
    Integrity,
    Endpoint,
    Offline,
}

fn stderr_signal(line: &str) -> Option<StderrSignal> {
    let text = line.trim_start();
    if text.starts_with(STDERR_NO_NETWORK) {
        Some(StderrSignal::NoNetwork)
    } else if text.starts_with(STDERR_DISK_FULL) {
        Some(StderrSignal::DiskFull)
    } else if text.starts_with(STDERR_INTEGRITY) {
        Some(StderrSignal::Integrity)
    } else if text.starts_with(STDERR_ENDPOINT) {
        Some(StderrSignal::Endpoint)
    } else if text.starts_with(STDERR_OFFLINE) {
        Some(StderrSignal::Offline)
    } else {
        None
    }
}

/// Traduz o fim sem sucesso do download para `DownloadFailure` (research Decision 6): saída e
/// mensagem fixa de `stderr`. 130, sinal ou prazo estourado = interrompido; 3 = extra ausente; 2 e 1
/// dependem da mensagem; o resto é `other`.
pub fn translate_download_failure(outcome: &ExecOutcome, stderr: &[String]) -> DownloadFailure {
    if outcome.timed_out || outcome.signal.is_some() {
        return DownloadFailure::Interrupted;
    }
    let signal = stderr.iter().find_map(|l| stderr_signal(l));
    match outcome.code {
        Some(EXIT_INTERRUPTED) => DownloadFailure::Interrupted,
        Some(EXIT_EXTRA_MISSING) => DownloadFailure::EmbeddingsExtraMissing,
        Some(EXIT_USAGE) => match signal {
            Some(StderrSignal::Endpoint) => DownloadFailure::EndpointRefused,
            Some(StderrSignal::Offline) => DownloadFailure::OfflineRefused,
            _ => DownloadFailure::Other,
        },
        Some(EXIT_FAILURE) => match signal {
            Some(StderrSignal::NoNetwork) => DownloadFailure::NoNetwork,
            Some(StderrSignal::DiskFull) => DownloadFailure::DiskFull,
            Some(StderrSignal::Integrity) => DownloadFailure::Integrity,
            _ => DownloadFailure::Other,
        },
        _ => DownloadFailure::Other,
    }
}

// ---------------------------------------------------------------------------------------------
// prepare_index_models
// ---------------------------------------------------------------------------------------------

/// Texto do diálogo nativo (FR-010, FR-013, FR-014): internet só nesta etapa, tamanho do registro,
/// local e o que "preparados" significa.
pub fn confirmation_text(total_bytes: u64) -> (&'static str, String) {
    (
        "Baixar os modelos de indexação",
        format!(
            "Serão baixados os modelos de indexação ({}). A internet é usada só nesta etapa e os \
             arquivos ficam em {}. \"Preparados\" é o estado do último download concluído pelo app: \
             o app não confere os arquivos no cache. Deseja continuar?",
            approx_size_text(total_bytes),
            INDEX_MODELS_LOCATION
        ),
    )
}

/// Ancestral existente mais próximo de `path` (o cache pode ainda não existir).
fn nearest_existing(path: &Path) -> Option<PathBuf> {
    let mut current = Some(path);
    while let Some(candidate) = current {
        if candidate.exists() {
            return Some(candidate.to_path_buf());
        }
        current = candidate.parent();
    }
    None
}

fn failed(
    mut step: FirstRunStep,
    code: ErrorCode,
    failure: DownloadFailure,
    detail: String,
    shortfall: Option<u64>,
) -> PrepareError {
    step.current_model = None;
    step.finish_failed(failure);
    PrepareError {
        error: AppError::new(code, detail),
        failure: Some(failure),
        shortfall_bytes: shortfall,
        step: Some(Box::new(step)),
    }
}

/// Acompanhamento do download: só as três linhas fixas mexem na etapa.
struct Tracker {
    step: FirstRunStep,
    expected: Vec<String>,
    done_line_seen: bool,
    stderr: Vec<String>,
}

impl Tracker {
    fn on_stdout(&mut self, text: &str, reporter: &mut dyn Reporter) {
        let Some(line) = parse_download_line(text) else {
            return;
        };
        match line {
            DownloadLine::Starting { repo } if self.expected.contains(&repo) => {
                self.step.current_model = Some(repo);
            }
            DownloadLine::Verified { repo, .. }
                if self.expected.contains(&repo) && !self.step.verified_models.contains(&repo) =>
            {
                if self.step.current_model.as_deref() == Some(repo.as_str()) {
                    self.step.current_model = None;
                }
                self.step.verified_models.push(repo);
                self.step.items_done = self.step.verified_models.len() as u32;
            }
            DownloadLine::Done => {
                self.done_line_seen = true;
                self.step.current_model = None;
            }
            // Repositório fora do registro lido ou conferência repetida: nada muda.
            _ => return,
        }
        self.step.touch();
        reporter.step(&self.step);
    }

    fn on_stderr(&mut self, text: &str) {
        if self.stderr.len() == MAX_STDERR_LINES {
            self.stderr.remove(0);
        }
        self.stderr.push(text.to_string());
    }
}

/// `prepare_index_models` (contracts/tauri-commands.md): lê o registro de integridade → mede o
/// espaço livre → diálogo nativo → apaga `embedding-models.json` → lança o download. O registro só é
/// gravado com saída 0 e a linha de conclusão lida; falha, interrupção ou fechamento do app nunca
/// gravam.
///
/// `free_bytes` mede o espaço do volume que contém o caminho dado (o ancestral existente mais próximo
/// do cache).
pub fn prepare(
    env: &IndexModelsEnv,
    app_dir: &Path,
    cache: &Path,
    free_bytes: &dyn Fn(&Path) -> Option<u64>,
    confirmer: &dyn Confirmer,
    reporter: &mut dyn Reporter,
) -> Result<FirstRunStep, PrepareError> {
    // 1. Registro de integridade: sem ele nenhum tamanho é afirmado e o download não é oferecido.
    let Some(info) = read_registry(env) else {
        return Err(failed(
            FirstRunStep::new(StepKind::IndexModels),
            ErrorCode::RepoInvalid,
            DownloadFailure::RegistryUnavailable,
            "não foi possível ler o registro de integridade dos modelos de indexação".to_string(),
            None,
        ));
    };
    let mut step = FirstRunStep::new(StepKind::IndexModels);
    step.approx_size = approx_size_text(info.total_bytes);
    step.items_total = info.models.len() as u32;

    // 2. Espaço livre no volume do cache (FR-015): faltando, nenhum processo e nenhum diálogo.
    reporter.stage(OperationStage::CheckingDisk);
    let free = nearest_existing(cache)
        .and_then(|anchor| free_bytes(&anchor))
        .ok_or_else(|| {
            AppError::new(
                ErrorCode::Io,
                "não foi possível ler o espaço livre do disco do cache dos modelos",
            )
        })?;
    if free < info.total_bytes {
        return Err(failed(
            step,
            ErrorCode::InsufficientDisk,
            DownloadFailure::DiskFull,
            format!(
                "espaço livre {free} B, necessário {} B para os modelos de indexação",
                info.total_bytes
            ),
            Some(info.total_bytes - free),
        ));
    }

    // 3. Diálogo nativo: o controle real do download (plan.md M16); `confirmed` da interface é só UX.
    let (title, message) = confirmation_text(info.total_bytes);
    if !confirmer.confirm(title, &message) {
        return Err(AppError::new(
            ErrorCode::ConfirmationRequired,
            "a pessoa não confirmou o download dos modelos de indexação",
        )
        .into());
    }

    // 4. O registro anterior sai antes de lançar: um download interrompido nunca deixa "preparados".
    remove_record(app_dir);
    // `updatedAt` só muda a partir das três linhas reconhecidas (FR-012): marcá-lo aqui diria
    // "última mensagem" antes de o processo ter escrito qualquer coisa.
    step.state = StepState::Downloading;
    reporter.step(&step);
    reporter.stage(OperationStage::DownloadingModels);

    let mut tracker = Tracker {
        step,
        expected: info.models.iter().map(|m| m.repo_id.clone()).collect(),
        done_line_seen: false,
        stderr: Vec::new(),
    };
    let outcome = exec::run(env.download_spec(), &Masker::new(), |line| {
        let text = line.text;
        match line.stream {
            Stream::Stdout => tracker.on_stdout(text.as_str(), reporter),
            Stream::Stderr => tracker.on_stderr(text.as_str()),
        }
        reporter.line(text);
    })?;

    if outcome.success() && tracker.done_line_seen {
        // 5. Só agora o registro é gravado, com as revisões lidas antes do download.
        let record = IndexModelsRecord {
            schema_version: RECORD_SCHEMA,
            completed_at: clock::now_iso8601(),
            repo_path: env.repo.to_string_lossy().into_owned(),
            models: info
                .models
                .iter()
                .map(|m| ModelPin {
                    repo_id: m.repo_id.clone(),
                    revision: m.revision.clone(),
                })
                .collect(),
        };
        if write_record(app_dir, &record).is_err() {
            return Err(failed(
                tracker.step,
                ErrorCode::Io,
                DownloadFailure::Other,
                "não foi possível gravar o registro dos modelos de indexação".to_string(),
                None,
            ));
        }
        let mut step = tracker.step;
        step.verified_models = info.models.iter().map(|m| m.repo_id.clone()).collect();
        step.items_done = step.items_total;
        step.current_model = None;
        step.finish_ok();
        reporter.step(&step);
        return Ok(step);
    }

    let failure = if outcome.success() {
        // Saída 0 sem a linha de conclusão: anômala, nunca vira registro.
        DownloadFailure::Other
    } else {
        translate_download_failure(&outcome, &tracker.stderr)
    };
    let detail = format!(
        "embed-worker --download-models terminou (código {:?}, sinal {:?}, prazo estourado: {})",
        outcome.code, outcome.signal, outcome.timed_out
    );
    Err(failed(
        tracker.step,
        ErrorCode::DownloadFailed,
        failure,
        detail,
        None,
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::stack::secret::Masked;
    use std::cell::{Cell, RefCell};
    use std::fs;
    use std::os::unix::fs::PermissionsExt;

    const REPO_A: &str = "org/embedder";
    const REPO_B: &str = "org/reranker";
    const REV_A: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
    const REV_B: &str = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
    const REV_B2: &str = "cccccccccccccccccccccccccccccccccccccccc";

    fn probe_json(rev_b: &str) -> String {
        format!(
            "{{\"models\":[{{\"repo_id\":\"{REPO_A}\",\"revision\":\"{REV_A}\",\"bytes\":600}},{{\"repo_id\":\"{REPO_B}\",\"revision\":\"{rev_b}\",\"bytes\":400}}],\"total_bytes\":1000}}\n"
        )
    }

    fn start_line(repo: &str, rev: &str) -> String {
        format!(
            "Baixando {repo} (revisão {}); só os arquivos registrados serão transferidos.",
            &rev[..12]
        )
    }

    fn verified_line(repo: &str) -> String {
        format!("{repo}: 3 arquivos conferidos contra o registro de integridade.")
    }

    fn full_download() -> String {
        [
            start_line(REPO_A, REV_A),
            verified_line(REPO_A),
            start_line(REPO_B, REV_B),
            verified_line(REPO_B),
            DONE_LINE.to_string(),
        ]
        .join("\n")
            + "\n"
    }

    /// `uv` falso: o programa fixo (`python -I -c`) e o download (`embed-worker --download-models`)
    /// respondem com o que os arquivos ao lado dele mandarem.
    const FAKE_UV: &str = r#"#!/bin/sh
d=$(dirname "$0")
echo "$1 $2 $3 $4 $5 $6 $7" >> "$d/calls.log"
case " $* " in
  *" python -I -c "*)
    printf '%s' "$8" > "$d/program.txt"
    cat "$d/probe.out" 2>/dev/null
    exit $(cat "$d/probe.code" 2>/dev/null || echo 0);;
  *" embed-worker --download-models "*)
    env > "$d/download-env.txt"
    cat "$d/download.out" 2>/dev/null
    cat "$d/download.err" >&2 2>/dev/null
    [ "$(cat "$d/mode" 2>/dev/null)" = kill ] && kill -9 $$
    exit $(cat "$d/download.code" 2>/dev/null || echo 0);;
esac
exit 99
"#;

    #[derive(Default)]
    struct Rec {
        stages: Vec<OperationStage>,
        lines: Vec<String>,
        steps: Vec<FirstRunStep>,
    }

    impl Reporter for Rec {
        fn stage(&mut self, stage: OperationStage) {
            self.stages.push(stage);
        }
        fn line(&mut self, line: Masked) {
            self.lines.push(line.as_str().to_string());
        }
        fn step(&mut self, step: &FirstRunStep) {
            self.steps.push(step.clone());
        }
    }

    struct Fixed(bool, Cell<u32>);
    impl Confirmer for Fixed {
        fn confirm(&self, _t: &str, _m: &str) -> bool {
            self.1.set(self.1.get() + 1);
            self.0
        }
    }

    struct Fx {
        _tmp: tempfile::TempDir,
        bin: PathBuf,
        app: PathBuf,
        cache: PathBuf,
        env: IndexModelsEnv,
    }

    impl Fx {
        fn new() -> Fx {
            let tmp = tempfile::tempdir().unwrap();
            let root = fs::canonicalize(tmp.path()).unwrap();
            let (bin, repo, app) = (
                root.join("bin"),
                root.join("repo com espaço"),
                root.join("app"),
            );
            let home = root.join("home");
            for d in [&bin, &repo, &home] {
                fs::create_dir_all(d).unwrap();
            }
            let uv = bin.join("uv");
            fs::write(&uv, FAKE_UV).unwrap();
            fs::set_permissions(&uv, fs::Permissions::from_mode(0o755)).unwrap();
            let fx = Fx {
                env: IndexModelsEnv {
                    uv,
                    repo,
                    path_dirs: vec![bin.clone()],
                },
                cache: cache_dir(&home),
                _tmp: tmp,
                bin,
                app,
            };
            fx.set("probe.out", &probe_json(REV_B));
            fx
        }

        fn set(&self, name: &str, text: &str) {
            fs::write(self.bin.join(name), text).unwrap();
        }

        fn calls(&self) -> String {
            fs::read_to_string(self.bin.join("calls.log")).unwrap_or_default()
        }

        fn downloads(&self) -> usize {
            self.calls()
                .lines()
                .filter(|l| l.ends_with("--download-models"))
                .count()
        }

        fn prepare(
            &self,
            confirm: bool,
            free: u64,
            rec: &mut Rec,
        ) -> Result<FirstRunStep, PrepareError> {
            prepare(
                &self.env,
                &self.app,
                &self.cache,
                &|_| Some(free),
                &Fixed(confirm, Cell::new(0)),
                rec,
            )
        }

        fn record(&self) -> RecordState {
            read_record(&self.app)
        }
    }

    // ---- 4.2: leitura do registro de integridade ----

    #[test]
    fn probe_runs_the_fixed_program_through_uv_with_isolated_python_and_no_sync() {
        let fx = Fx::new();
        let info = read_registry(&fx.env).unwrap();
        assert_eq!(info.total_bytes, 1000);
        assert_eq!(
            info.models,
            vec![
                RegistryModel {
                    repo_id: REPO_A.to_string(),
                    revision: REV_A.to_string(),
                    bytes: 600
                },
                RegistryModel {
                    repo_id: REPO_B.to_string(),
                    revision: REV_B.to_string(),
                    bytes: 400
                },
            ]
        );
        assert_eq!(
            fx.calls(),
            format!(
                "run --no-sync --project {} python -I -c\n",
                fx.env.repo.display()
            )
        );
        // O programa passado é exatamente o arquivo embutido, sem nenhum valor da pessoa.
        assert_eq!(
            fs::read_to_string(fx.bin.join("program.txt")).unwrap(),
            PROBE_PROGRAM
        );
    }

    #[test]
    fn registry_unavailable_cases_never_produce_a_size() {
        let cases: [(&str, &str, &str); 8] = [
            ("saída ≠ 0", &probe_json(REV_B), "5"),
            ("sem saída", "", "0"),
            ("JSON inválido", "não é json\n", "0"),
            ("campo desconhecido", r#"{"models":[],"total_bytes":0,"extra":1}"#, "0"),
            ("sem modelos", r#"{"models":[],"total_bytes":0}"#, "0"),
            (
                "total diferente da soma",
                r#"{"models":[{"repo_id":"a/b","revision":"r1","bytes":10}],"total_bytes":11}"#,
                "0",
            ),
            (
                "campo de modelo desconhecido",
                r#"{"models":[{"repo_id":"a/b","revision":"r1","bytes":10,"x":1}],"total_bytes":10}"#,
                "0",
            ),
            (
                "duas linhas",
                "{\"models\":[{\"repo_id\":\"a/b\",\"revision\":\"r1\",\"bytes\":10}],\"total_bytes\":10}\n{\"models\":[{\"repo_id\":\"a/b\",\"revision\":\"r1\",\"bytes\":10}],\"total_bytes\":10}\n",
                "0",
            ),
        ];
        for (name, out, code) in cases {
            let fx = Fx::new();
            fx.set("probe.out", out);
            fx.set("probe.code", code);
            assert_eq!(read_registry(&fx.env), None, "{name}");
            let step = check(Some(&fx.app), Some(&fx.env));
            assert_eq!(step.state, StepState::Failed, "{name}");
            assert_eq!(
                step.failure,
                Some(DownloadFailure::RegistryUnavailable),
                "{name}"
            );
            assert!(
                step.approx_size.is_empty(),
                "{name}: nenhum tamanho inventado"
            );
        }
    }

    #[test]
    fn registry_timeout_is_unavailable() {
        // O prazo (30 s) é uma constante da proposta; aqui só se confere que o spec o usa.
        assert_eq!(PROBE_TIMEOUT, Duration::from_secs(30));
        let fx = Fx::new();
        fx.set("probe.code", "1");
        assert!(read_registry(&fx.env).is_none());
        let missing = IndexModelsEnv {
            uv: fx.bin.join("nao-existe"),
            ..fx.env.clone()
        };
        assert!(read_registry(&missing).is_none(), "falha ao lançar");
    }

    #[test]
    fn size_text_comes_from_the_registry_total() {
        assert_eq!(approx_size_text(1_256_860_304), "cerca de 1,3 GB");
        assert_eq!(approx_size_text(2_000_000_000), "cerca de 2,0 GB");
        assert_eq!(approx_size_text(1000), "menos de 1 MB");
        assert_eq!(approx_size_text(450_000_000), "cerca de 450 MB");
        let fx = Fx::new();
        let step = check(Some(&fx.app), Some(&fx.env));
        assert_eq!(step.approx_size, "menos de 1 MB");
        assert_eq!(step.location, "~/.cache/huggingface/hub");
        assert_eq!((step.items_done, step.items_total), (0, 2));
    }

    fn valid_record(fx: &Fx, rev_b: &str) -> IndexModelsRecord {
        IndexModelsRecord {
            schema_version: RECORD_SCHEMA,
            completed_at: "2026-12-10T10:00:00Z".to_string(),
            repo_path: fx.env.repo.to_string_lossy().into_owned(),
            models: vec![
                ModelPin {
                    repo_id: REPO_B.to_string(),
                    revision: rev_b.to_string(),
                },
                ModelPin {
                    repo_id: REPO_A.to_string(),
                    revision: REV_A.to_string(),
                },
            ],
        }
    }

    #[test]
    fn valid_record_that_matches_makes_the_step_done() {
        let fx = Fx::new();
        write_record(&fx.app, &valid_record(&fx, REV_B)).unwrap();
        let step = check(Some(&fx.app), Some(&fx.env));
        assert_eq!(step.state, StepState::Done);
        assert_eq!((step.items_done, step.items_total), (2, 2));
        assert!(step.failure.is_none() && step.updated_at.is_some());
        // Nenhum download foi lançado só por checar.
        assert_eq!(fx.downloads(), 0);
    }

    #[test]
    fn a_different_revision_makes_the_step_pending() {
        let fx = Fx::new();
        write_record(&fx.app, &valid_record(&fx, REV_B2)).unwrap();
        let step = check(Some(&fx.app), Some(&fx.env));
        assert_eq!(step.state, StepState::Pending);
        assert_eq!(step.items_done, 0);
        // Registro válido de outro estado: não é apagado por uma simples leitura.
        assert!(matches!(fx.record(), RecordState::Valid(_)));
    }

    #[test]
    fn a_different_repository_makes_the_step_pending() {
        let fx = Fx::new();
        let mut record = valid_record(&fx, REV_B);
        record.repo_path = "/outro/repositorio".to_string();
        write_record(&fx.app, &record).unwrap();
        assert_eq!(
            check(Some(&fx.app), Some(&fx.env)).state,
            StepState::Pending
        );
    }

    #[test]
    fn no_record_no_repository_or_no_app_dir_is_pending() {
        let fx = Fx::new();
        assert_eq!(
            check(Some(&fx.app), Some(&fx.env)).state,
            StepState::Pending
        );
        let none = check(Some(&fx.app), None);
        assert_eq!(none.state, StepState::Pending);
        assert!(none.approx_size.is_empty());
        assert_eq!(check(None, Some(&fx.env)).state, StepState::Pending);
    }

    #[test]
    fn a_tampered_record_is_discarded() {
        type Edit = Box<dyn Fn(&Path)>;
        let tamper: [(&str, Edit); 5] = [
            (
                "lixo",
                Box::new(|p| fs::write(p, "{ isto não é json").unwrap()),
            ),
            (
                "campo desconhecido",
                Box::new(|p| {
                    let mut value: serde_json::Value =
                        serde_json::from_slice(&fs::read(p).unwrap()).unwrap();
                    value["extra"] = serde_json::json!(true);
                    fs::write(p, value.to_string()).unwrap();
                }),
            ),
            (
                "esquema desconhecido",
                Box::new(|p| {
                    let mut value: serde_json::Value =
                        serde_json::from_slice(&fs::read(p).unwrap()).unwrap();
                    value["schemaVersion"] = serde_json::json!(2);
                    fs::write(p, value.to_string()).unwrap();
                }),
            ),
            (
                "sem modelos",
                Box::new(|p| {
                    let mut value: serde_json::Value =
                        serde_json::from_slice(&fs::read(p).unwrap()).unwrap();
                    value["models"] = serde_json::json!([]);
                    fs::write(p, value.to_string()).unwrap();
                }),
            ),
            (
                "permissão aberta",
                Box::new(|p| fs::set_permissions(p, fs::Permissions::from_mode(0o644)).unwrap()),
            ),
        ];
        for (name, edit) in tamper {
            let fx = Fx::new();
            write_record(&fx.app, &valid_record(&fx, REV_B)).unwrap();
            edit(&fx.app.join(RECORD_FILE));
            let step = check(Some(&fx.app), Some(&fx.env));
            assert_eq!(step.state, StepState::Pending, "{name}");
            assert_eq!(fx.record(), RecordState::Absent, "{name}: descartado");
        }
    }

    #[test]
    fn record_is_written_0600_without_following_symlinks() {
        use std::os::unix::fs::{symlink, MetadataExt};
        let fx = Fx::new();
        write_record(&fx.app, &valid_record(&fx, REV_B)).unwrap();
        let path = fx.app.join(RECORD_FILE);
        assert_eq!(fs::metadata(&path).unwrap().mode() & 0o777, 0o600);
        let json: serde_json::Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
        let mut keys: Vec<_> = json.as_object().unwrap().keys().cloned().collect();
        keys.sort();
        assert_eq!(keys, ["completedAt", "models", "repoPath", "schemaVersion"]);
        assert_eq!(json["models"][0]["repoId"], REPO_B);
        // Um link simbólico no lugar do arquivo nunca é seguido.
        let target = fx.app.join("alvo.json");
        fs::copy(&path, &target).unwrap();
        fs::remove_file(&path).unwrap();
        symlink(&target, &path).unwrap();
        assert_eq!(read_record(&fx.app), RecordState::Invalid);
    }

    // ---- 4.3: linhas do download e falhas ----

    #[test]
    fn download_lines_are_recognized_exactly() {
        let table: [(&str, Option<DownloadLine>); 12] = [
            (
                "Baixando org/embedder (revisão aaaaaaaaaaaa); só os arquivos registrados serão transferidos.",
                Some(DownloadLine::Starting {
                    repo: REPO_A.to_string(),
                }),
            ),
            (
                "org/embedder: 3 arquivos conferidos contra o registro de integridade.",
                Some(DownloadLine::Verified {
                    repo: REPO_A.to_string(),
                    files: 3,
                }),
            ),
            (
                "Os modelos de embeddings estão no cache local e conferidos.",
                Some(DownloadLine::Done),
            ),
            (
                "Os modelos de embeddings estão no cache local e conferidos.\r",
                Some(DownloadLine::Done),
            ),
            // Variações que NÃO são as linhas fixas.
            ("Baixando org/embedder", None),
            (
                "Baixando org/embedder (revisão ); só os arquivos registrados serão transferidos.",
                None,
            ),
            (
                "Baixando org/embedder (revisão aaaaaaaaaaaa) só os arquivos registrados serão transferidos.",
                None,
            ),
            ("org/embedder: x arquivos conferidos contra o registro de integridade.", None),
            ("org/embedder 3 arquivos conferidos contra o registro de integridade.", None),
            ("Os modelos de embeddings estão no cache local.", None),
            ("", None),
            ("Fetching 3 files: 100%|██████████| 3/3", None),
        ];
        for (line, expected) in table {
            assert_eq!(parse_download_line(line), expected, "{line:?}");
        }
    }

    #[test]
    fn exit_and_fixed_message_map_to_each_failure() {
        let exit = |code: Option<i32>, signal: Option<i32>, timed_out: bool| ExecOutcome {
            code,
            signal,
            timed_out,
        };
        let s = |t: &str| vec![t.to_string()];
        let no_net = s("Sem acesso à internet: não foi possível baixar os modelos de embeddings. Conecte-se e tente de novo.");
        let disk = s("Espaço em disco insuficiente para baixar os modelos de embeddings. Libere espaço e tente de novo.");
        let integrity = s("Os arquivos baixados de org/embedder não conferem com o registro de integridade: tamanho");
        let endpoint = s("HF_ENDPOINT aponta para um endereço diferente do padrão (https://huggingface.co); por segurança o download dos modelos só aceita o endereço padrão. Remova a variável HF_ENDPOINT e tente de novo.");
        let offline = s("O modo offline do Hugging Face (HF_HUB_OFFLINE/TRANSFORMERS_OFFLINE) está ativo. Desative-o para baixar os modelos de embeddings.");
        let other = s("Não foi possível baixar os modelos de embeddings. Tente de novo.");
        let extra = s("O worker de embeddings precisa das dependências de indexação. Instale com: uv sync --extra embeddings");
        use DownloadFailure as F;
        let cases: Vec<(&str, ExecOutcome, Vec<String>, F)> = vec![
            (
                "1 sem rede",
                exit(Some(1), None, false),
                no_net.clone(),
                F::NoNetwork,
            ),
            ("1 disco", exit(Some(1), None, false), disk, F::DiskFull),
            (
                "1 integridade",
                exit(Some(1), None, false),
                integrity,
                F::Integrity,
            ),
            (
                "1 outra",
                exit(Some(1), None, false),
                other.clone(),
                F::Other,
            ),
            (
                "1 sem mensagem",
                exit(Some(1), None, false),
                vec![],
                F::Other,
            ),
            ("130", exit(Some(130), None, false), vec![], F::Interrupted),
            ("sinal", exit(None, Some(15), false), vec![], F::Interrupted),
            ("prazo", exit(None, None, true), vec![], F::Interrupted),
            (
                "2 endereço",
                exit(Some(2), None, false),
                endpoint.clone(),
                F::EndpointRefused,
            ),
            (
                "2 offline",
                exit(Some(2), None, false),
                offline.clone(),
                F::OfflineRefused,
            ),
            (
                "2 sem mensagem",
                exit(Some(2), None, false),
                vec![],
                F::Other,
            ),
            (
                "3",
                exit(Some(3), None, false),
                extra,
                F::EmbeddingsExtraMissing,
            ),
            (
                "código ao acaso",
                exit(Some(9), None, false),
                no_net.clone(),
                F::Other,
            ),
            // A mensagem de sem rede com saída 2 não é "sem rede".
            (
                "2 com mensagem de rede",
                exit(Some(2), None, false),
                no_net.clone(),
                F::Other,
            ),
            // Endereço recusado só vale com a saída 2.
            (
                "1 com mensagem de endereço",
                exit(Some(1), None, false),
                endpoint,
                F::Other,
            ),
            (
                "1 com mensagem de offline",
                exit(Some(1), None, false),
                offline,
                F::Other,
            ),
        ];
        for (name, outcome, stderr, expected) in cases {
            assert_eq!(
                translate_download_failure(&outcome, &stderr),
                expected,
                "{name}"
            );
        }
        // A mensagem pode vir depois de outras linhas de `stderr`.
        let mixed = vec!["aviso do uv".to_string(), no_net[0].clone()];
        assert_eq!(
            translate_download_failure(&exit(Some(1), None, false), &mixed),
            F::NoNetwork
        );
    }

    #[test]
    fn new_failures_serialize_in_camel_case_and_old_ones_are_preserved() {
        let names: [(DownloadFailure, &str); 9] = [
            (DownloadFailure::NoNetwork, "noNetwork"),
            (DownloadFailure::DiskFull, "diskFull"),
            (DownloadFailure::Interrupted, "interrupted"),
            (DownloadFailure::Other, "other"),
            (DownloadFailure::Integrity, "integrity"),
            (DownloadFailure::EndpointRefused, "endpointRefused"),
            (DownloadFailure::OfflineRefused, "offlineRefused"),
            (
                DownloadFailure::EmbeddingsExtraMissing,
                "embeddingsExtraMissing",
            ),
            (DownloadFailure::RegistryUnavailable, "registryUnavailable"),
        ];
        for (failure, text) in names {
            assert_eq!(serde_json::to_value(failure).unwrap(), text);
        }
        let step = FirstRunStep::new(StepKind::IndexModels);
        let json = serde_json::to_value(&step).unwrap();
        assert_eq!(json["step"], "indexModels");
        assert!(json["downloadedBytes"].is_null() && json["totalBytes"].is_null());
        assert!(json.get("currentModel").is_none() && json.get("verifiedModels").is_none());
        // As etapas existentes não ganham campos.
        let images = serde_json::to_value(FirstRunStep::new(StepKind::Images)).unwrap();
        assert!(images.get("currentModel").is_none() && images.get("verifiedModels").is_none());
    }

    #[test]
    fn progress_comes_only_from_the_three_lines_and_never_from_bytes() {
        let fx = Fx::new();
        fx.set(
            "download.out",
            &format!(
                "ruído antes\n{}\nFetching 3 files: 50%|█████     | 1/3\n{}\n{}\n{}\n{}\nlinha qualquer\n",
                start_line(REPO_A, REV_A),
                verified_line(REPO_A),
                start_line(REPO_B, REV_B),
                verified_line(REPO_B),
                DONE_LINE
            ),
        );
        let mut rec = Rec::default();
        let step = fx.prepare(true, 5000, &mut rec).unwrap();
        assert_eq!(step.state, StepState::Done);
        assert_eq!((step.items_done, step.items_total), (2, 2));
        assert_eq!(step.verified_models, [REPO_A, REPO_B]);
        assert!(step.current_model.is_none());
        assert!(rec
            .steps
            .iter()
            .all(|s| s.downloaded_bytes.is_none() && s.total_bytes.is_none()));
        // Sequência observada: baixando, A em download, A conferido, B em download, B conferido, conclusão.
        let seen: Vec<(Option<String>, Vec<String>)> = rec
            .steps
            .iter()
            .map(|s| (s.current_model.clone(), s.verified_models.clone()))
            .collect();
        assert_eq!(seen[0], (None, vec![]), "estado inicial baixando");
        assert_eq!(rec.steps[0].state, StepState::Downloading);
        assert_eq!(seen[1], (Some(REPO_A.to_string()), vec![]));
        assert_eq!(seen[2], (None, vec![REPO_A.to_string()]));
        assert_eq!(
            seen[3],
            (Some(REPO_B.to_string()), vec![REPO_A.to_string()])
        );
        assert_eq!(
            seen[4],
            (None, vec![REPO_A.to_string(), REPO_B.to_string()])
        );
        // Uma atualização por linha reconhecida (+ a inicial + a final): as outras não geram nada.
        assert_eq!(rec.steps.len(), 1 + 5 + 1);
        assert!(
            rec.steps[0].updated_at.is_none(),
            "nenhuma linha lida ainda"
        );
        assert!(rec.steps[1..].iter().all(|s| s.updated_at.is_some()));
        assert!(
            rec.lines.iter().any(|l| l == "ruído antes"),
            "linhas vão ao registro técnico"
        );
    }

    #[test]
    fn unknown_lines_and_foreign_repositories_never_generate_progress() {
        let fx = Fx::new();
        fx.set(
            "download.out",
            &format!(
                "{}\n{}\nlinha desconhecida\n{}\n",
                start_line("outro/modelo", REV_A),
                verified_line("outro/modelo"),
                verified_line(REPO_A),
            ),
        );
        fx.set("download.code", "1");
        let mut rec = Rec::default();
        let err = fx.prepare(true, 5000, &mut rec).unwrap_err();
        let step = err.step.unwrap();
        // Só a conferência de `REPO_A` (do registro) conta; o repositório de fora é ignorado.
        assert_eq!(step.verified_models, [REPO_A]);
        assert_eq!(step.items_done, 1);
        assert!(step.current_model.is_none());
        assert_eq!(rec.steps.len(), 1 + 1, "inicial e uma conferência");
        // Uma conferência repetida não conta duas vezes.
        let fx = Fx::new();
        fx.set(
            "download.out",
            &format!("{}\n{}\n", verified_line(REPO_A), verified_line(REPO_A)),
        );
        fx.set("download.code", "1");
        let step = fx
            .prepare(true, 5000, &mut Rec::default())
            .unwrap_err()
            .step
            .unwrap();
        assert_eq!(step.items_done, 1);
    }

    #[test]
    fn updated_at_stays_null_until_the_first_recognized_line() {
        // (saída do processo, quantas atualizações esperadas além da inicial)
        let cases: [(&str, String, usize); 3] = [
            (
                "só ruído e linha de outro repositório",
                format!("ruído\n{}\n", start_line("outro/modelo", REV_A)),
                0,
            ),
            (
                "começo de um modelo",
                format!("{}\n", start_line(REPO_A, REV_A)),
                1,
            ),
            (
                "conferência de um modelo",
                format!("{}\n", verified_line(REPO_A)),
                1,
            ),
        ];
        for (name, out, extra) in cases {
            let fx = Fx::new();
            fx.set("download.out", &out);
            fx.set("download.code", "1");
            let mut rec = Rec::default();
            let _ = fx.prepare(true, 5000, &mut rec).unwrap_err();
            assert_eq!(rec.steps.len(), 1 + extra, "{name}");
            assert_eq!(rec.steps[0].state, StepState::Downloading, "{name}");
            assert!(
                rec.steps[0].updated_at.is_none(),
                "{name}: inicial sem hora"
            );
            assert!(
                rec.steps[1..].iter().all(|s| s.updated_at.is_some()),
                "{name}: a primeira linha reconhecida marca a hora"
            );
        }
    }

    // ---- 4.4: prepare ----

    #[test]
    fn without_confirmation_nothing_is_downloaded_and_the_record_stays() {
        let fx = Fx::new();
        write_record(&fx.app, &valid_record(&fx, REV_B)).unwrap();
        let confirmer = Fixed(false, Cell::new(0));
        let mut rec = Rec::default();
        let err = prepare(
            &fx.env,
            &fx.app,
            &fx.cache,
            &|_| Some(5000),
            &confirmer,
            &mut rec,
        )
        .unwrap_err();
        assert_eq!(err.error.code, ErrorCode::ConfirmationRequired);
        assert_eq!(confirmer.1.get(), 1, "o diálogo foi mostrado");
        assert_eq!(fx.downloads(), 0);
        assert!(
            matches!(fx.record(), RecordState::Valid(_)),
            "nada foi apagado"
        );
        assert!(!rec.stages.contains(&OperationStage::DownloadingModels));
    }

    #[test]
    fn index_models_refuses_when_free_space_is_short() {
        let fx = Fx::new();
        write_record(&fx.app, &valid_record(&fx, REV_B)).unwrap();
        let confirmer = Fixed(true, Cell::new(0));
        let asked = RefCell::new(Vec::new());
        let err = prepare(
            &fx.env,
            &fx.app,
            &fx.cache,
            &|p| {
                asked.borrow_mut().push(p.to_path_buf());
                Some(999)
            },
            &confirmer,
            &mut Rec::default(),
        )
        .unwrap_err();
        assert_eq!(err.error.code, ErrorCode::InsufficientDisk);
        assert_eq!(err.failure, Some(DownloadFailure::DiskFull));
        assert_eq!(err.shortfall_bytes, Some(1));
        assert!(err.error.detail().contains("999") && err.error.detail().contains("1000"));
        let step = err.step.unwrap();
        assert_eq!(step.state, StepState::Failed);
        // Sem diálogo, sem processo de download e sem apagar nada.
        assert_eq!(confirmer.1.get(), 0);
        assert_eq!(fx.downloads(), 0);
        assert!(matches!(fx.record(), RecordState::Valid(_)));
        // O cache ainda não existe: o espaço é medido no ancestral existente mais próximo (`home`).
        assert_eq!(
            *asked.borrow(),
            [fx.cache
                .parent()
                .unwrap()
                .parent()
                .unwrap()
                .parent()
                .unwrap()]
        );
    }

    #[test]
    fn exactly_enough_free_space_is_accepted() {
        let fx = Fx::new();
        fx.set("download.out", &full_download());
        assert_eq!(
            fx.prepare(true, 1000, &mut Rec::default()).unwrap().state,
            StepState::Done
        );
    }

    #[test]
    fn registry_unavailable_does_not_offer_the_download() {
        let fx = Fx::new();
        fx.set("probe.code", "1");
        let confirmer = Fixed(true, Cell::new(0));
        let err = prepare(
            &fx.env,
            &fx.app,
            &fx.cache,
            &|_| Some(u64::MAX),
            &confirmer,
            &mut Rec::default(),
        )
        .unwrap_err();
        assert_eq!(err.error.code, ErrorCode::RepoInvalid);
        assert_eq!(err.failure, Some(DownloadFailure::RegistryUnavailable));
        assert!(err.shortfall_bytes.is_none());
        assert_eq!(confirmer.1.get(), 0, "sem diálogo");
        assert_eq!(fx.downloads(), 0, "sem download");
    }

    #[test]
    fn unreadable_free_space_fails_closed_without_a_process() {
        let fx = Fx::new();
        let err = prepare(
            &fx.env,
            &fx.app,
            &fx.cache,
            &|_| None,
            &Fixed(true, Cell::new(0)),
            &mut Rec::default(),
        )
        .unwrap_err();
        assert_eq!(err.error.code, ErrorCode::Io);
        assert_eq!(fx.downloads(), 0);
    }

    #[test]
    fn the_dialog_states_internet_size_location_and_what_prepared_means() {
        let (title, message) = confirmation_text(1_256_860_304);
        assert!(title.contains("modelos de indexação"));
        for part in [
            "A internet é usada só nesta etapa",
            "cerca de 1,3 GB",
            "~/.cache/huggingface/hub",
            "último download concluído pelo app",
        ] {
            assert!(message.contains(part), "falta {part:?}");
        }
    }

    #[test]
    fn download_runs_the_exact_command_without_offline_flag_or_credentials() {
        let fx = Fx::new();
        fx.set("download.out", &full_download());
        fx.prepare(true, 5000, &mut Rec::default()).unwrap();
        assert!(fx.calls().lines().any(|l| l
            == format!(
                "run --no-sync --project {} artigo2md embed-worker --download-models",
                fx.env.repo.display()
            )));
        let env = fs::read_to_string(fx.bin.join("download-env.txt")).unwrap();
        for forbidden in [
            "HF_HUB_OFFLINE",
            "RABBITMQ",
            "TRANSFORMERS_OFFLINE",
            "HF_ENDPOINT",
            "HF_TOKEN",
        ] {
            assert!(
                !env.contains(forbidden),
                "{forbidden} no ambiente do download"
            );
        }
        for wanted in ["UV_OFFLINE=1", "HF_HUB_DISABLE_TELEMETRY=1"] {
            assert!(env.lines().any(|l| l == wanted), "falta {wanted}");
        }
    }

    #[test]
    fn success_writes_the_record_with_both_revisions_and_reopening_asks_nothing() {
        let fx = Fx::new();
        fx.set("download.out", &full_download());
        assert_eq!(
            check(Some(&fx.app), Some(&fx.env)).state,
            StepState::Pending
        );
        let mut rec = Rec::default();
        let step = fx.prepare(true, 5000, &mut rec).unwrap();
        assert_eq!(step.state, StepState::Done);
        assert_eq!(fx.downloads(), 1);
        let RecordState::Valid(record) = fx.record() else {
            panic!("registro ausente");
        };
        assert_eq!(record.schema_version, 1);
        assert_eq!(record.repo_path, fx.env.repo.to_string_lossy());
        assert_eq!(
            record.models,
            vec![
                ModelPin {
                    repo_id: REPO_A.to_string(),
                    revision: REV_A.to_string()
                },
                ModelPin {
                    repo_id: REPO_B.to_string(),
                    revision: REV_B.to_string()
                },
            ]
        );
        assert!(record.completed_at.ends_with('Z'));
        assert!(rec.stages.contains(&OperationStage::DownloadingModels));
        // Reabertura: a etapa já é "preparados" e nada é baixado de novo.
        let reopened = check(Some(&fx.app), Some(&fx.env));
        assert_eq!(reopened.state, StepState::Done);
        assert_eq!(fx.downloads(), 1);
    }

    #[test]
    fn starting_a_download_erases_the_previous_record_and_a_failure_leaves_none() {
        let fx = Fx::new();
        write_record(&fx.app, &valid_record(&fx, REV_B)).unwrap();
        fx.set("download.out", &format!("{}\n", start_line(REPO_A, REV_A)));
        fx.set("download.code", "1");
        fx.set(
            "download.err",
            "Sem acesso à internet: não foi possível baixar os modelos de embeddings. Conecte-se e tente de novo.\n",
        );
        let err = fx.prepare(true, 5000, &mut Rec::default()).unwrap_err();
        assert_eq!(err.error.code, ErrorCode::DownloadFailed);
        assert_eq!(err.failure, Some(DownloadFailure::NoNetwork));
        assert_eq!(fx.record(), RecordState::Absent);
        let step = err.step.unwrap();
        assert_eq!(step.state, StepState::Failed);
        assert!(step.current_model.is_none());
        assert_eq!(
            check(Some(&fx.app), Some(&fx.env)).state,
            StepState::Pending
        );
    }

    #[test]
    fn interrupted_download_fails_as_interrupted_without_a_record() {
        // `FAKE_UV` em modo interrupt: saída 130 depois do começo.
        let fx = Fx::new();
        fx.set("download.out", &format!("{}\n", start_line(REPO_A, REV_A)));
        fx.set("download.code", "130");
        let err = fx.prepare(true, 5000, &mut Rec::default()).unwrap_err();
        assert_eq!(err.failure, Some(DownloadFailure::Interrupted));
        let step = err.step.unwrap();
        assert_eq!(step.state, StepState::Failed);
        assert_eq!(step.failure, Some(DownloadFailure::Interrupted));
        assert_eq!(fx.record(), RecordState::Absent);
    }

    #[test]
    fn the_process_killed_by_a_signal_is_interrupted_without_a_record() {
        // O fechamento do app encerra o grupo do download por sinal: nenhum registro.
        let fx = Fx::new();
        fx.set("download.out", &format!("{}\n", start_line(REPO_A, REV_A)));
        fx.set("mode", "kill");
        let err = fx.prepare(true, 5000, &mut Rec::default()).unwrap_err();
        assert_eq!(err.failure, Some(DownloadFailure::Interrupted));
        assert_eq!(fx.record(), RecordState::Absent);
    }

    #[test]
    fn exit_0_without_the_completion_line_never_writes_a_record() {
        let fx = Fx::new();
        fx.set(
            "download.out",
            &format!("{}\n{}\n", start_line(REPO_A, REV_A), verified_line(REPO_A)),
        );
        let err = fx.prepare(true, 5000, &mut Rec::default()).unwrap_err();
        assert_eq!(err.failure, Some(DownloadFailure::Other));
        assert_eq!(fx.record(), RecordState::Absent);
    }

    #[test]
    fn each_refusal_of_the_command_is_shown_and_never_records() {
        let cases: [(&str, &str, &str, DownloadFailure); 6] = [
            ("1", "Os arquivos baixados de org/embedder não conferem com o registro de integridade: tamanho\n", "", DownloadFailure::Integrity),
            ("1", "Espaço em disco insuficiente para baixar os modelos de embeddings. Libere espaço e tente de novo.\n", "", DownloadFailure::DiskFull),
            ("2", "HF_ENDPOINT aponta para um endereço diferente do padrão (https://huggingface.co); por segurança o download dos modelos só aceita o endereço padrão. Remova a variável HF_ENDPOINT e tente de novo.\n", "", DownloadFailure::EndpointRefused),
            ("2", "O modo offline do Hugging Face (HF_HUB_OFFLINE/TRANSFORMERS_OFFLINE) está ativo. Desative-o para baixar os modelos de embeddings.\n", "", DownloadFailure::OfflineRefused),
            ("3", "O worker de embeddings precisa das dependências de indexação. Instale com: uv sync --extra embeddings\n", "", DownloadFailure::EmbeddingsExtraMissing),
            ("1", "Não foi possível baixar os modelos de embeddings. Tente de novo.\n", "", DownloadFailure::Other),
        ];
        for (code, stderr, out, expected) in cases {
            let fx = Fx::new();
            fx.set("download.code", code);
            fx.set("download.err", stderr);
            fx.set("download.out", out);
            let err = fx.prepare(true, 5000, &mut Rec::default()).unwrap_err();
            assert_eq!(err.failure, Some(expected), "{stderr}");
            assert_eq!(err.step.unwrap().failure, Some(expected));
            assert_eq!(fx.record(), RecordState::Absent);
        }
    }
}
