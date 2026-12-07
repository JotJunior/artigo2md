//! Teste ponta a ponta do app desktop (feature desktop-release, FR-001 a FR-008; research R13).
//!
//! Opt-in: `#[ignore]` + `ARTIGO2MD_STACK=1`. Rode, em `desktop/src-tauri`:
//! `ARTIGO2MD_STACK=1 "$HOME/.cargo/bin/cargo" test --test e2e_flow -- --ignored --nocapture`.
//!
//! Seis etapas, todas pelo mesmo núcleo que o app usa (`lifecycle`, `PoolManager`, `ApiClient`,
//! `read_project_markdown_with`): 1 subir a stack e os workers; 2 criar o projeto; 3 adicionar a pasta;
//! 4 processar em paralelo; 5 conferir o histórico no banco; 6 abrir o Markdown. Cada falha sai como
//! "Etapa N (<nome>) falhou: <motivo>. Confira: <o que conferir>", sem senha nem URL de conexão (S-3).
//!
//! Isolamento (FR-006, S-1): a stack do teste é uma CÓPIA de `stack/` (+ código da API) numa pasta temporária,
//! com `name:` do `compose.yaml` trocado por `artigo2md-e2e-<aleatório>` e um `.env` próprio (portas livres,
//! credenciais aleatórias, pasta de dados temporária). Nada do projeto real `artigo2md` é tocado: a limpeza só
//! roda `down --volumes` com o projeto explícito e depois de a guarda de nome conferir o projeto. Sem rede
//! (SC-008): sem pull de imagem nem download de modelo; pré-condições falham cedo em português.
//!
//! Sem `ARTIGO2MD_STACK=1` o teste termina na hora, sem tocar Docker nem rede. As funções puras (guarda de
//! nome, formato de falha, contagem de simultaneidade, comparações) têm testes unitários que rodam sempre.

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::future::Future;
use std::net::TcpListener;
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use artigo2md_desktop_lib::api_client::ApiClient;
use artigo2md_desktop_lib::live_stream::FrameParser;
use artigo2md_desktop_lib::processing_types::{LiveEvent, LiveJobState};
use artigo2md_desktop_lib::project_commands::read_project_markdown_with;
use artigo2md_desktop_lib::stack::env_file::{self, EnvFile};
use artigo2md_desktop_lib::stack::exec::{self, ExecSpec};
use artigo2md_desktop_lib::stack::images;
use artigo2md_desktop_lib::stack::lifecycle::{self, OperationStage, Reporter};
use artigo2md_desktop_lib::stack::locate::Locator;
use artigo2md_desktop_lib::stack::models::{check_models, ModelsCheck, ModelsEnv};
use artigo2md_desktop_lib::stack::pool::{PoolManager, StartParams};
use artigo2md_desktop_lib::stack::runtime::{detect, DetectEnv, DockerEnv};
use artigo2md_desktop_lib::stack::secret::{random_hex, Masked, Masker, Secret};
use artigo2md_desktop_lib::stack::stack_settings::{
    StackSettingsStore, DEFAULT_MIN_FREE_MEMORY_MB,
};

/// Opt-in do teste (mesma variável dos demais testes com stack).
const OPT_IN: &str = "ARTIGO2MD_STACK";
/// Sobrescreve `--min-free-memory` do worker (H-17); sem ela vale o padrão do app.
const MIN_FREE_MEMORY_VAR: &str = "ARTIGO2MD_E2E_MIN_FREE_MEMORY_MB";
/// Prefixo do nome do projeto Compose do teste; o real é só `artigo2md`.
const PROJECT_PREFIX: &str = "artigo2md-e2e-";
const REAL_PROJECT: &str = "artigo2md";
const LABEL_PROJECT: &str = "com.docker.compose.project";
/// Mesmo número de workers de `tests/make_e2e_pdfs.py` (`E2E_WORKERS`).
const WORKERS: u32 = 2;
/// PDFs válidos gerados por `tests/make_e2e_pdfs.py` (`VALID_PDF_COUNT`) e o inválido de propósito.
const VALID_PDF_COUNT: usize = 4;
const INVALID_FILE_NAME: &str = "invalido.pdf";
/// Tempo máximo de espera da etapa 4 (documentado em quickstart 1.1): 15 minutos para todos os jobs.
const PROCESSING_TIMEOUT: Duration = Duration::from_secs(15 * 60);
const CONSUMER_TIMEOUT: Duration = Duration::from_secs(120);
const DOCKER_CMD_TIMEOUT: Duration = Duration::from_secs(120);
const DB_USER: &str = "e2e_user";
const DB_NAME: &str = "e2e_db";

// ---------------------------------------------------------------------------------------------
// Funções puras (testadas sem Docker)
// ---------------------------------------------------------------------------------------------

/// "Etapa N (<nome>) falhou: <motivo>. Confira: <o que conferir>", com os segredos conhecidos mascarados.
fn format_failure(n: u8, name: &str, reason: &str, check: &str, masker: &Masker) -> String {
    let text = format!("Etapa {n} ({name}) falhou: {reason}. Confira: {check}");
    masker.mask(&text).into_string()
}

/// Nome do projeto gerado pelo teste: `artigo2md-e2e-` + 12 hexadecimais minúsculos.
fn generate_project_name() -> String {
    let suffix = random_hex(6).expect("ler /dev/urandom para o nome do projeto do teste");
    format!("{PROJECT_PREFIX}{suffix}")
}

/// O nome tem o formato gerado pelo teste (e nunca é o do projeto real).
fn matches_generated_pattern(name: &str) -> bool {
    match name.strip_prefix(PROJECT_PREFIX) {
        Some(rest) => {
            rest.len() == 12
                && rest
                    .bytes()
                    .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
        }
        None => false,
    }
}

/// Guarda do nome do projeto (método único de 2.5): o nome precisa casar com o padrão gerado e, quando se
/// conhece o nome desta execução, ser exatamente ele. Recusa `artigo2md`.
fn project_guard(name: &str, generated: Option<&str>) -> Result<(), String> {
    if name == REAL_PROJECT {
        return Err(format!(
            "recusado: `{REAL_PROJECT}` é o projeto real do app e nunca é apagado pelo teste"
        ));
    }
    if !matches_generated_pattern(name) {
        return Err(format!(
            "recusado: `{name}` não tem o formato gerado pelo teste ({PROJECT_PREFIX}<12 hexadecimais>)"
        ));
    }
    if let Some(expected) = generated {
        if name != expected {
            return Err(format!("recusado: `{name}` não é o projeto desta execução"));
        }
    }
    Ok(())
}

/// Conferência pelos rótulos `com.docker.compose.project` dos recursos: `labels` é `None` quando a consulta
/// falhou (nome não conferível → recusa); todo rótulo precisa ser exatamente o nome gerado.
fn guard_by_labels(
    name: &str,
    generated: Option<&str>,
    labels: Option<&[String]>,
) -> Result<(), String> {
    project_guard(name, generated)?;
    let Some(labels) = labels else {
        return Err(
            "recusado: não foi possível conferir o projeto pelos rótulos do Docker".to_string(),
        );
    };
    match labels.iter().find(|l| l.as_str() != name) {
        Some(other) => Err(format!(
            "recusado: há recurso de outro projeto (`{other}`) na consulta"
        )),
        None => Ok(()),
    }
}

/// Troca a linha `name: artigo2md` do compose copiado pelo nome do teste; exige exatamente uma ocorrência.
fn rewrite_compose_name(text: &str, project: &str) -> Result<String, String> {
    let wanted = format!("name: {REAL_PROJECT}");
    let count = text.lines().filter(|l| l.trim_end() == wanted).count();
    if count != 1 {
        return Err(format!(
            "esperava exatamente uma linha `{wanted}` em stack/compose.yaml e achei {count}"
        ));
    }
    let mut out = String::with_capacity(text.len() + 16);
    for line in text.split_inclusive('\n') {
        if line.trim_end() == wanted {
            out.push_str(&format!("name: {project}"));
            if line.ends_with('\n') {
                out.push('\n');
            }
        } else {
            out.push_str(line);
        }
    }
    Ok(out)
}

struct Ports {
    postgres: u16,
    rabbitmq: u16,
    management: u16,
    api: u16,
}

/// Conteúdo do `stack/.env` da cópia: portas, credenciais aleatórias e a pasta de dados temporária.
fn env_text(ports: &Ports, password: &Secret, data_dir: &Path) -> String {
    let pass = password.expose();
    format!(
        "ARTIGO2MD_POSTGRES_PORT={}\nARTIGO2MD_RABBITMQ_PORT={}\nARTIGO2MD_RABBITMQ_MANAGEMENT_PORT={}\n\
         ARTIGO2MD_API_PORT={}\nPOSTGRES_USER={DB_USER}\nPOSTGRES_PASSWORD={pass}\nPOSTGRES_DB={DB_NAME}\n\
         RABBITMQ_DEFAULT_USER={DB_USER}\nRABBITMQ_DEFAULT_PASS={pass}\nARTIGO2MD_DATA_DIR={}\n",
        ports.postgres,
        ports.rabbitmq,
        ports.management,
        ports.api,
        data_dir.display()
    )
}

/// Máximo de jobs em `running` ao mesmo tempo, a partir dos eventos `job_state` na ordem de chegada.
fn max_concurrent_running(events: &[(i64, String)]) -> usize {
    let mut running: BTreeSet<i64> = BTreeSet::new();
    let mut max = 0;
    for (job_id, status) in events {
        match status.as_str() {
            "running" => {
                running.insert(*job_id);
                max = max.max(running.len());
            }
            "succeeded" | "failed" | "cancelled" => {
                running.remove(job_id);
            }
            _ => {}
        }
    }
    max
}

/// Algum par de intervalos `(início, fim)` (em segundos) se sobrepõe no tempo.
fn any_overlap(intervals: &[(f64, f64)]) -> bool {
    for (i, a) in intervals.iter().enumerate() {
        for b in intervals.iter().skip(i + 1) {
            if a.0 < b.1 && b.0 < a.1 {
                return true;
            }
        }
    }
    false
}

/// Linhas do `psql --tuples-only --no-align -F '|'` em colunas.
fn parse_psql_rows(out: &str) -> Vec<Vec<String>> {
    out.lines()
        .map(str::trim)
        .filter(|l| !l.is_empty())
        .map(|l| l.split('|').map(|c| c.trim().to_string()).collect())
        .collect()
}

/// Tentativas do banco `(job_id, position, engine)` contra as da API; conjuntos iguais.
fn compare_attempts(db: &[(i64, i64, String)], api: &[(i64, i64, String)]) -> Result<(), String> {
    let a: BTreeSet<_> = db.iter().cloned().collect();
    let b: BTreeSet<_> = api.iter().cloned().collect();
    if a == b && db.len() == api.len() {
        Ok(())
    } else {
        Err(format!(
            "tentativas do banco {a:?} diferem das da API {b:?}"
        ))
    }
}

/// Resultado `(job_id, engine, markdown_path)` do banco contra o da API, por documento.
fn compare_results(
    db: &BTreeMap<i64, (i64, String, String)>,
    api: &BTreeMap<i64, (i64, String, String)>,
) -> Result<(), String> {
    if db == api {
        Ok(())
    } else {
        Err(format!(
            "resultados do banco {db:?} diferem dos da API {api:?}"
        ))
    }
}

/// Eventos de histórico por documento (tipos ordenados) do banco contra os da API.
fn compare_history(
    db: &BTreeMap<i64, Vec<String>>,
    api: &BTreeMap<i64, Vec<String>>,
) -> Result<(), String> {
    let sorted = |m: &BTreeMap<i64, Vec<String>>| {
        m.iter()
            .map(|(k, v)| {
                let mut v = v.clone();
                v.sort();
                (*k, v)
            })
            .collect::<BTreeMap<_, _>>()
    };
    let (a, b) = (sorted(db), sorted(api));
    if a == b {
        Ok(())
    } else {
        Err(format!("histórico do banco {a:?} difere do da API {b:?}"))
    }
}

/// Documento com falha propositada tem `job_failed` e nenhum `job_succeeded`; os válidos terminam em
/// `job_succeeded` e nunca em `job_failed`.
fn check_terminal_events(events: &[String], must_fail: bool) -> Result<(), String> {
    let failed = events.iter().any(|e| e == "job_failed");
    let succeeded = events.iter().any(|e| e == "job_succeeded");
    match (must_fail, failed, succeeded) {
        (true, true, false) | (false, false, true) => Ok(()),
        _ => Err(format!(
            "esperava {} no histórico e achei {events:?}",
            if must_fail {
                "job_failed"
            } else {
                "job_succeeded"
            }
        )),
    }
}

/// O que o teste não pode alterar do ambiente real da pessoa (2.4).
#[derive(Debug, Clone, PartialEq, Eq)]
struct RealSnapshot {
    containers: Vec<String>,
    volumes: Vec<String>,
    git_status: String,
    data_listing: Option<Vec<String>>,
}

fn compare_snapshots(before: &RealSnapshot, after: &RealSnapshot) -> Result<(), String> {
    if before.containers != after.containers {
        return Err("os containers do projeto real mudaram".to_string());
    }
    if before.volumes != after.volumes {
        return Err("os volumes do projeto real mudaram".to_string());
    }
    if before.git_status != after.git_status {
        return Err("o `git status --porcelain` do checkout mudou (H-16)".to_string());
    }
    if before.data_listing != after.data_listing {
        return Err("a pasta de dados real mudou".to_string());
    }
    Ok(())
}

// ---------------------------------------------------------------------------------------------
// Apoio ao ambiente (só roda com o opt-in)
// ---------------------------------------------------------------------------------------------

/// Reporter do `start_stack`/`stop_stack`: guarda as últimas linhas (já mascaradas) para a mensagem de falha.
#[derive(Default)]
struct TailReporter {
    lines: Vec<String>,
}

impl Reporter for TailReporter {
    fn stage(&mut self, _stage: OperationStage) {}
    fn line(&mut self, line: Masked) {
        self.lines.push(line.into_string());
        if self.lines.len() > 20 {
            self.lines.remove(0);
        }
    }
}

fn checkout_root() -> PathBuf {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    fs::canonicalize(root).expect("caminho do checkout")
}

fn free_port() -> u16 {
    let listener = TcpListener::bind("127.0.0.1:0").expect("achar porta livre em 127.0.0.1");
    listener.local_addr().expect("endereço local").port()
}

fn distinct_ports() -> Ports {
    let mut seen = BTreeSet::new();
    let mut next = || loop {
        let p = free_port();
        if seen.insert(p) {
            return p;
        }
    };
    Ports {
        postgres: next(),
        rabbitmq: next(),
        management: next(),
        api: next(),
    }
}

fn copy_tree(from: &Path, to: &Path, skip: &[&str]) -> std::io::Result<()> {
    fs::create_dir_all(to)?;
    for entry in fs::read_dir(from)? {
        let entry = entry?;
        let name = entry.file_name();
        if skip.iter().any(|s| name == *s) {
            continue;
        }
        let target = to.join(&name);
        if entry.file_type()?.is_dir() {
            copy_tree(&entry.path(), &target, skip)?;
        } else {
            fs::copy(entry.path(), &target)?;
        }
    }
    Ok(())
}

fn write_private(path: &Path, text: &str) -> std::io::Result<()> {
    use std::io::Write;
    let mut file = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(path)?;
    file.write_all(text.as_bytes())
}

/// Cópia isolada: `<root>/repo` (stack + código da API), `<root>/data` e `<root>/pdfs`.
struct Sandbox {
    root: PathBuf,
    repo: PathBuf,
    data_dir: PathBuf,
    pdf_dir: PathBuf,
    ports: Ports,
    password: Secret,
}

fn build_sandbox(checkout: &Path, project: &str) -> Result<Sandbox, String> {
    let root = std::env::temp_dir().join(project);
    fs::create_dir_all(&root).map_err(|e| format!("criar a pasta temporária: {e}"))?;
    let root = fs::canonicalize(&root).map_err(|e| format!("resolver a pasta temporária: {e}"))?;
    let repo = root.join("repo");
    let data_dir = root.join("data");
    let pdf_dir = root.join("pdfs");
    for dir in [&repo, &data_dir, &pdf_dir] {
        fs::create_dir_all(dir).map_err(|e| format!("criar {}: {e}", dir.display()))?;
    }
    let io = |what: &str, e: std::io::Error| format!("copiar {what}: {e}");
    copy_tree(&checkout.join("stack"), &repo.join("stack"), &[".env"])
        .map_err(|e| io("stack/", e))?;
    for name in ["pyproject.toml", "uv.lock", ".dockerignore"] {
        fs::copy(checkout.join(name), repo.join(name)).map_err(|e| io(name, e))?;
    }
    copy_tree(
        &checkout.join("src/artigo2md"),
        &repo.join("src/artigo2md"),
        &["__pycache__"],
    )
    .map_err(|e| io("src/artigo2md", e))?;
    let compose = repo.join("stack/compose.yaml");
    let text = fs::read_to_string(&compose).map_err(|e| io("compose.yaml", e))?;
    fs::write(&compose, rewrite_compose_name(&text, project)?)
        .map_err(|e| io("compose.yaml", e))?;
    let ports = distinct_ports();
    let password = Secret::new(random_hex(16).map_err(|e| format!("gerar a senha: {e}"))?);
    write_private(
        &repo.join("stack/.env"),
        &env_text(&ports, &password, &data_dir),
    )
    .map_err(|e| format!("gravar stack/.env da cópia: {e}"))?;
    Ok(Sandbox {
        root,
        repo,
        data_dir,
        pdf_dir,
        ports,
        password,
    })
}

fn docker_lines(
    env: &DockerEnv,
    spec_args: &[&str],
    masker: &Masker,
) -> Result<Vec<String>, String> {
    let mut spec = env.docker_spec(DOCKER_CMD_TIMEOUT);
    for a in spec_args {
        spec = spec.arg(a);
    }
    let (outcome, lines) = exec::run_collect(spec, masker).map_err(|e| e.to_string())?;
    if !outcome.success() {
        return Err(format!(
            "docker {} saiu com {:?}",
            spec_args.first().unwrap_or(&""),
            outcome.code
        ));
    }
    Ok(lines
        .into_iter()
        .filter(|l| l.stream == exec::Stream::Stdout)
        .map(|l| l.text.into_string())
        .filter(|l| !l.trim().is_empty())
        .collect())
}

fn project_labels(env: &DockerEnv, project: &str, masker: &Masker) -> Result<Vec<String>, String> {
    let filter = format!("label={LABEL_PROJECT}={project}");
    let fmt = format!("{{{{.Label \"{LABEL_PROJECT}\"}}}}");
    let mut labels = docker_lines(
        env,
        &["ps", "--all", "--filter", &filter, "--format", &fmt],
        masker,
    )?;
    labels.extend(docker_lines(
        env,
        &["volume", "ls", "--filter", &filter, "--format", &fmt],
        masker,
    )?);
    Ok(labels)
}

fn real_snapshot(
    env: &DockerEnv,
    checkout: &Path,
    masker: &Masker,
) -> Result<RealSnapshot, String> {
    let filter = format!("label={LABEL_PROJECT}={REAL_PROJECT}");
    let mut containers = docker_lines(
        env,
        &[
            "ps",
            "--all",
            "--filter",
            &filter,
            "--format",
            "{{.ID}} {{.Names}} {{.Status}}",
        ],
        masker,
    )?;
    containers.sort();
    let mut volumes = docker_lines(
        env,
        &["volume", "ls", "--quiet", "--filter", &filter],
        masker,
    )?;
    volumes.sort();
    let git = Command::new("git")
        .args(["status", "--porcelain"])
        .current_dir(checkout)
        .output()
        .map_err(|e| format!("git status: {e}"))?;
    let git_status = String::from_utf8_lossy(&git.stdout).into_owned();
    Ok(RealSnapshot {
        containers,
        volumes,
        git_status,
        data_listing: real_data_listing(),
    })
}

/// Pasta de dados real, lida da configuração do app (nunca suposta); `None` se o app nunca foi configurado.
fn real_data_listing() -> Option<Vec<String>> {
    let home = PathBuf::from(std::env::var_os("HOME")?);
    let dir = home.join("Library/Application Support/br.com.artigo2md.desktop");
    if !dir.join("stack-settings.json").is_file() {
        return None;
    }
    let settings = StackSettingsStore::new(dir, home).load().settings;
    let mut names: Vec<String> = fs::read_dir(&settings.data_dir)
        .ok()?
        .filter_map(|e| e.ok())
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .collect();
    names.sort();
    Some(names)
}

fn psql(env: &DockerEnv, project: &str, sql: &str, masker: &Masker) -> Result<String, String> {
    let spec = env
        .compose_spec(DOCKER_CMD_TIMEOUT)
        .args([
            "-p", project, "exec", "-T", "postgres", "psql", "-U", DB_USER, "-d", DB_NAME,
        ])
        .args([
            "-v",
            "ON_ERROR_STOP=1",
            "--tuples-only",
            "--no-align",
            "-F",
            "|",
            "-c",
            sql,
        ]);
    let (outcome, lines) = exec::run_collect(spec, masker).map_err(|e| e.to_string())?;
    if !outcome.success() {
        return Err(format!("psql saiu com {:?}", outcome.code));
    }
    Ok(lines
        .into_iter()
        .filter(|l| l.stream == exec::Stream::Stdout)
        .map(|l| l.text.into_string())
        .collect::<Vec<_>>()
        .join("\n"))
}

/// Remove um projeto do teste: guarda de nome + conferência pelos rótulos, só então `down --volumes`.
fn remove_project(
    env: &DockerEnv,
    name: &str,
    generated: Option<&str>,
    masker: &Masker,
) -> Result<(), String> {
    let labels = project_labels(env, name, masker).ok();
    guard_by_labels(name, generated, labels.as_deref())?;
    let spec = env.compose_spec(Duration::from_secs(300)).args([
        "-p",
        name,
        "down",
        "--volumes",
        "--remove-orphans",
    ]);
    let (outcome, _) = exec::run_collect(spec, masker).map_err(|e| e.to_string())?;
    if !outcome.success() {
        return Err(format!(
            "down do projeto `{name}` saiu com {:?}",
            outcome.code
        ));
    }
    Ok(())
}

/// Resíduos de execução anterior interrompida: projetos `artigo2md-e2e-*` (e suas pastas temporárias).
fn remove_residues(env: &DockerEnv, masker: &Masker) -> Result<Vec<String>, String> {
    let fmt = format!("{{{{.Label \"{LABEL_PROJECT}\"}}}}");
    let mut names = docker_lines(env, &["ps", "--all", "--format", &fmt], masker)?;
    names.extend(docker_lines(
        env,
        &["volume", "ls", "--format", &fmt],
        masker,
    )?);
    let found: BTreeSet<String> = names
        .into_iter()
        .filter(|n| matches_generated_pattern(n))
        .collect();
    let mut removed = Vec::new();
    for name in found {
        remove_project(env, &name, Some(&name), masker)?;
        removed.push(name);
    }
    if let Ok(entries) = fs::read_dir(std::env::temp_dir()) {
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().into_owned();
            if matches_generated_pattern(&name) && entry.path().is_dir() {
                let _ = fs::remove_dir_all(entry.path());
                removed.push(name);
            }
        }
    }
    Ok(removed)
}

/// Guarda de limpeza: roda no fim e também em pânico (`Drop`).
struct Cleanup {
    env: DockerEnv,
    pool: Arc<PoolManager>,
    project: String,
    root: PathBuf,
    masker: Masker,
    done: bool,
}

impl Cleanup {
    fn run(&mut self) -> Result<(), String> {
        if self.done {
            return Ok(());
        }
        self.done = true;
        let mut problems: Vec<String> = Vec::new();
        if let Err(e) = self.pool.stop(&mut || {}) {
            problems.push(format!("parar os workers: {e}"));
        }
        let mut reporter = TailReporter::default();
        if let Err(e) = lifecycle::stop_stack(&self.env, &mut reporter) {
            problems.push(format!("stop_stack: {}", e.error));
        }
        if let Err(e) = remove_project(&self.env, &self.project, Some(&self.project), &self.masker)
        {
            problems.push(e);
        }
        match project_labels(&self.env, &self.project, &self.masker) {
            Ok(left) if left.is_empty() => {}
            Ok(left) => problems.push(format!(
                "sobraram {} recursos do projeto do teste",
                left.len()
            )),
            Err(e) => problems.push(format!("conferir sobras: {e}")),
        }
        if self.pool.is_active() {
            problems.push("o pool de workers do teste ainda está ativo".to_string());
        }
        if let Err(e) = fs::remove_dir_all(&self.root) {
            problems.push(format!("remover a pasta temporária: {e}"));
        }
        if self.root.exists() {
            problems.push("a pasta temporária do teste ainda existe".to_string());
        }
        if problems.is_empty() {
            Ok(())
        } else {
            Err(self.masker.mask(&problems.join("; ")).into_string())
        }
    }
}

impl Drop for Cleanup {
    fn drop(&mut self) {
        if let Err(msg) = self.run() {
            if std::thread::panicking() {
                eprintln!("limpeza do teste com pendências: {msg}");
            } else {
                panic!("limpeza do teste com pendências: {msg}");
            }
        }
    }
}

/// Executa uma etapa; ao falhar, entra em pânico com a mensagem no formato do FR-007 (o `Drop` limpa).
async fn step<T, F>(n: u8, name: &str, check: &str, masker: &Masker, fut: F) -> T
where
    F: Future<Output = Result<T, String>>,
{
    eprintln!("[e2e] Etapa {n} ({name})...");
    match fut.await {
        Ok(v) => {
            eprintln!("[e2e] Etapa {n} ({name}): ok");
            v
        }
        Err(reason) => panic!("{}", format_failure(n, name, &reason, check, masker)),
    }
}

fn fmt_err(e: impl std::fmt::Display) -> String {
    e.to_string()
}

// ---------------------------------------------------------------------------------------------
// O teste
// ---------------------------------------------------------------------------------------------

#[test]
#[ignore = "usa Docker e a stack: rode com ARTIGO2MD_STACK=1 cargo test --test e2e_flow -- --ignored"]
fn full_flow_from_stack_to_markdown() {
    if std::env::var(OPT_IN).as_deref() != Ok("1") {
        eprintln!(
            "e2e_flow pulado: defina ARTIGO2MD_STACK=1 (usa Docker; veja o cabeçalho do arquivo)"
        );
        return;
    }
    tauri::async_runtime::block_on(run_flow());
}

async fn run_flow() {
    let checkout = checkout_root();
    let home = PathBuf::from(std::env::var_os("HOME").expect("HOME"));
    let mut masker = Masker::new();

    // Pré-condições sem rede (cenários 1.4 e 1.5): Docker pronto, `uv`, modelos presentes.
    let located = Locator::system(home.clone()).located();
    let report = detect(&DetectEnv::from_located(&located, &home));
    let probe_env = DockerEnv::from_report(&report, &located, &checkout).unwrap_or_else(|| {
        panic!(
            "{}",
            format_failure(
                1,
                "subir a stack",
                "o Docker não está pronto neste computador",
                "abra o Docker Desktop (ou OrbStack/Colima), espere ficar pronto e rode de novo",
                &masker
            )
        )
    });
    if located.uv.is_none() {
        panic!(
            "{}",
            format_failure(
                1,
                "subir a stack",
                "o `uv` não foi encontrado",
                "instale o `uv` (https://docs.astral.sh/uv/)",
                &masker
            )
        );
    }
    let models_env = ModelsEnv::from_located(&located, &checkout).expect("ModelsEnv");
    match check_models(&models_env) {
        ModelsCheck::Checked(status) if status.all_present() => {}
        _ => panic!(
            "{}",
            format_failure(
                1,
                "subir a stack",
                "os modelos de conversão não estão todos presentes (o teste não baixa modelos)",
                "no app, rode o passo \"Preparar modelos\" ou `uv run artigo2md models status --json`",
                &masker
            )
        ),
    }

    // Dados reais antes (2.4) e resíduos de execução anterior (2.3).
    let before = real_snapshot(&probe_env, &checkout, &masker).unwrap_or_else(|e| {
        panic!(
            "{}",
            format_failure(
                1,
                "subir a stack",
                &e,
                "o Docker responde a `docker ps`?",
                &masker
            )
        )
    });
    match remove_residues(&probe_env, &masker) {
        Ok(removed) if !removed.is_empty() => {
            eprintln!("[e2e] resíduos de execução anterior removidos: {removed:?}")
        }
        Ok(_) => {}
        Err(e) => panic!(
            "{}",
            format_failure(
                1,
                "subir a stack",
                &e,
                "a limpeza de resíduos recusou ou falhou",
                &masker
            )
        ),
    }

    // Cópia isolada (FR-006) e guarda de limpeza (também em pânico).
    let project = generate_project_name();
    project_guard(&project, Some(&project)).expect("nome gerado passa na guarda");
    let sandbox = build_sandbox(&checkout, &project).unwrap_or_else(|e| {
        panic!(
            "{}",
            format_failure(
                1,
                "subir a stack",
                &e,
                "permissões da pasta temporária e arquivos de stack/",
                &masker
            )
        )
    });
    masker.register(&sandbox.password);
    let env = DockerEnv {
        repo: sandbox.repo.clone(),
        ..probe_env.clone()
    };
    let pool = Arc::new(PoolManager::new(None));
    let mut cleanup = Cleanup {
        env: env.clone(),
        pool: pool.clone(),
        project: project.clone(),
        root: sandbox.root.clone(),
        masker: masker.clone(),
        done: false,
    };

    // Etapa 1: stack + workers.
    step(1, "subir a stack", "Docker pronto, imagens da stack presentes (`docker compose pull`/`stack/up.sh`) e modelos preparados", &masker, async {
        if !images::check(&env).map_err(fmt_err)?.all_present() {
            return Err("há imagens da stack ausentes (o teste não baixa imagens)".to_string());
        }
        let mut reporter = TailReporter::default();
        let data_dir = sandbox.data_dir.to_string_lossy().into_owned();
        lifecycle::start_stack(&env, &data_dir, &mut reporter)
            .map_err(|e| format!("{} ({})", e.error, reporter.lines.join(" | ")))?;
        let min_free = std::env::var(MIN_FREE_MEMORY_VAR)
            .ok()
            .and_then(|v| v.parse::<u32>().ok())
            .unwrap_or(DEFAULT_MIN_FREE_MEMORY_MB);
        pool.start(StartParams {
            uv: located.uv.clone().ok_or("`uv` ausente")?,
            repo: checkout.clone(),
            path_dirs: located.path_dirs(),
            data_dir: sandbox.data_dir.clone(),
            workers: WORKERS,
            min_free_memory_mb: min_free,
            rabbitmq_port: sandbox.ports.rabbitmq,
            rabbitmq_user: DB_USER.to_string(),
            rabbitmq_pass: sandbox.password.clone(),
        })
        .map_err(fmt_err)?;
        Ok(())
    })
    .await;

    let client = ApiClient::new(sandbox.ports.api).expect("ApiClient");
    step(
        1,
        "subir a stack (API e consumidor)",
        &format!("a proteção de RAM pode ter recusado os workers: tente {MIN_FREE_MEMORY_VAR}=0"),
        &masker,
        async {
            let start = Instant::now();
            client.health().await.map_err(fmt_err)?;
            loop {
                if client
                    .consumer_status()
                    .await
                    .map(|s| s.consumer.connected)
                    .unwrap_or(false)
                {
                    return Ok(());
                }
                if start.elapsed() > CONSUMER_TIMEOUT {
                    return Err("nenhum worker conectou à fila a tempo".to_string());
                }
                tokio_sleep(Duration::from_secs(2)).await;
            }
        },
    )
    .await;

    // Etapa 2: projeto.
    let project_id = step(
        2,
        "criar o projeto",
        "a API respondeu 201 em POST /v1/projects?",
        &masker,
        async {
            let created = client
                .create_project("e2e-desktop-release")
                .await
                .map_err(fmt_err)?;
            u64::try_from(created.id).map_err(fmt_err)
        },
    )
    .await;

    // Etapa 3: PDFs + fonte.
    let pdfs = step(3, "adicionar a pasta", "o gerador `tests/make_e2e_pdfs.py` roda com `uv run --no-sync --project <repo>` (grupo dev instalado)?", &masker, async {
        let spec = ExecSpec::new(located.uv.clone().ok_or("`uv` ausente")?, Duration::from_secs(120))
            .for_uv()
            .args(["run", "--no-sync", "--project"])
            .arg(&checkout)
            .args(["python", "tests/make_e2e_pdfs.py"])
            .arg(&sandbox.pdf_dir)
            .current_dir(&checkout)
            .path_dirs(located.path_dirs());
        let (outcome, lines) = exec::run_collect(spec, &masker).map_err(fmt_err)?;
        if !outcome.success() {
            return Err(format!("o gerador saiu com {:?}", outcome.code));
        }
        let paths: Vec<String> = lines
            .into_iter()
            .filter(|l| l.stream == exec::Stream::Stdout)
            .map(|l| l.text.into_string())
            .filter(|l| !l.trim().is_empty())
            .collect();
        if paths.len() != VALID_PDF_COUNT + 1 {
            return Err(format!("esperava {} arquivos e o gerador imprimiu {}", VALID_PDF_COUNT + 1, paths.len()));
        }
        let folder = sandbox.pdf_dir.to_string_lossy().into_owned();
        let added = client.add_source(project_id, "folder", "in_place", &folder, &paths).await.map_err(fmt_err)?;
        if added.documents.created.len() != paths.len() || !added.documents.rejected.is_empty() {
            return Err(format!(
                "a API cadastrou {} de {} documentos e rejeitou {}",
                added.documents.created.len(),
                paths.len(),
                added.documents.rejected.len()
            ));
        }
        Ok(paths)
    })
    .await;

    // Etapa 4: processamento em paralelo.
    let sink: Arc<Mutex<Vec<(i64, String)>>> = Arc::new(Mutex::new(Vec::new()));
    let jobs = step(4, "processar em paralelo", "o fluxo de eventos, os workers e o tempo máximo de 15 minutos; PDFs curtos demais podem não se sobrepor (aumente o conteúdo em tests/make_e2e_pdfs.py)", &masker, async {
        let mut resp = client.open_events(project_id).await.map_err(fmt_err)?;
        let events = sink.clone();
        tauri::async_runtime::spawn(async move {
            let mut parser = FrameParser::new();
            while let Ok(Some(chunk)) = resp.chunk().await {
                let Ok(batch) = parser.feed(&chunk) else { break };
                for event in batch {
                    if let LiveEvent::JobState(LiveJobState { job_id, status, .. }) = event {
                        events.lock().expect("sink").push((job_id, status));
                    }
                }
            }
        });
        let batch = client.enqueue_project(project_id).await.map_err(fmt_err)?;
        if batch.enqueued.len() != pdfs.len() || !batch.failed.is_empty() {
            return Err(format!("a API enfileirou {} de {} jobs ({} com falha ao enfileirar)", batch.enqueued.len(), pdfs.len(), batch.failed.len()));
        }
        let ids: Vec<u64> = batch.enqueued.iter().map(|j| j.id as u64).collect();
        let start = Instant::now();
        loop {
            let mut finished = Vec::new();
            for id in &ids {
                finished.push(client.get_job(*id).await.map_err(fmt_err)?);
            }
            if finished.iter().all(|j| matches!(j.status.as_str(), "succeeded" | "failed" | "cancelled")) {
                break Ok(finished);
            }
            if start.elapsed() > PROCESSING_TIMEOUT {
                return Err("os jobs não terminaram dentro de 15 minutos".to_string());
            }
            tokio_sleep(Duration::from_secs(3)).await;
        }
    })
    .await;
    let docs = client
        .list_documents(project_id)
        .await
        .expect("lista de documentos");
    let invalid_ids: Vec<i64> = docs
        .documents
        .iter()
        .filter(|d| d.path.ends_with(INVALID_FILE_NAME))
        .map(|d| d.document_id)
        .collect();
    step(4, "processar em paralelo (veredito)", "quais jobs falharam e por quê (`GET /v1/jobs/{id}`)", &masker, async {
        let seen = sink.lock().expect("sink").clone();
        let peak = max_concurrent_running(&seen);
        if peak < 2 {
            return Err(format!("o fluxo mostrou no máximo {peak} job(s) em `running` ao mesmo tempo (esperava mais de um)"));
        }
        for job in &jobs {
            let must_fail = invalid_ids.contains(&job.document_id);
            let ok = if must_fail { job.status == "failed" } else { job.status == "succeeded" };
            if !ok {
                return Err(format!("o job {} do documento {} terminou em `{}`", job.id, job.document_id, job.status));
            }
        }
        let rows = psql(&env, &project, &format!("select id, extract(epoch from started_at), extract(epoch from finished_at) from jobs where project_id = {project_id}"), &masker)?;
        let intervals: Vec<(f64, f64)> = parse_psql_rows(&rows)
            .iter()
            .filter_map(|r| Some((r.get(1)?.parse().ok()?, r.get(2)?.parse().ok()?)))
            .collect();
        if !any_overlap(&intervals) {
            return Err("os intervalos started_at/finished_at da tabela `jobs` não se sobrepõem".to_string());
        }
        Ok(())
    })
    .await;

    // Etapa 5: histórico no banco contra a API.
    let valid_docs: Vec<i64> = docs
        .documents
        .iter()
        .filter(|d| !invalid_ids.contains(&d.document_id))
        .map(|d| d.document_id)
        .collect();
    step(5, "conferir o histórico", "tabelas job_attempts, job_results e history_events do Postgres do teste contra a API", &masker, async {
        let rows = parse_psql_rows(&psql(&env, &project, &format!("select a.job_id, a.position, a.engine from job_attempts a join jobs j on j.id = a.job_id where j.project_id = {project_id}"), &masker)?);
        let db_attempts: Vec<(i64, i64, String)> = rows.iter().filter_map(|r| Some((r.first()?.parse().ok()?, r.get(1)?.parse().ok()?, r.get(2)?.clone()))).collect();
        let rows = parse_psql_rows(&psql(&env, &project, &format!("select j.document_id, r.job_id, r.engine, r.markdown_path from job_results r join jobs j on j.id = r.job_id where j.project_id = {project_id}"), &masker)?);
        let db_results: BTreeMap<i64, (i64, String, String)> = rows.iter().filter_map(|r| Some((r.first()?.parse().ok()?, (r.get(1)?.parse().ok()?, r.get(2)?.clone(), r.get(3)?.clone())))).collect();
        let rows = parse_psql_rows(&psql(&env, &project, &format!("select document_id, event_type from history_events where project_id = {project_id} and document_id is not null"), &masker)?);
        let mut db_history: BTreeMap<i64, Vec<String>> = BTreeMap::new();
        for r in &rows {
            if let (Some(Ok(doc)), Some(kind)) = (r.first().map(|v| v.parse::<i64>()), r.get(1)) {
                db_history.entry(doc).or_default().push(kind.clone());
            }
        }
        let mut api_attempts = Vec::new();
        let mut api_results = BTreeMap::new();
        let mut api_history: BTreeMap<i64, Vec<String>> = BTreeMap::new();
        for doc in docs.documents.iter().map(|d| d.document_id) {
            let mut offset = 0;
            loop {
                let page = client.document_history(doc as u64, offset).await.map_err(fmt_err)?;
                if page.events.is_empty() {
                    break;
                }
                offset += page.events.len() as u64;
                api_history.entry(doc).or_default().extend(page.events.into_iter().map(|e| e.event_type));
            }
            if valid_docs.contains(&doc) {
                let result = client.document_result(doc as u64).await.map_err(fmt_err)?;
                api_attempts.extend(result.attempts.iter().map(|a| (a.job_id, a.position, a.engine.clone())));
                api_results.insert(doc, (result.result.job_id, result.result.engine.clone(), result.result.markdown_path.clone()));
            } else if let Some(job_id) = docs.documents.iter().find(|d| d.document_id == doc).and_then(|d| d.latest_job_id) {
                let attempts = client.job_attempts(job_id as u64).await.map_err(fmt_err)?;
                api_attempts.extend(attempts.iter().map(|a| (a.job_id, a.position, a.engine.clone())));
            }
        }
        compare_attempts(&db_attempts, &api_attempts)?;
        compare_results(&db_results, &api_results)?;
        compare_history(&db_history, &api_history)?;
        // Motor escolhido por `engine: "auto"` em cada documento válido, lido do banco do teste
        // (hipótese H-18, tarefa 7.12.2): o motor do resultado e as tentativas na ordem em que rodaram.
        for (doc, (job_id, engine, _)) in &db_results {
            let mut tried: Vec<&(i64, i64, String)> = db_attempts.iter().filter(|a| a.0 == *job_id).collect();
            tried.sort_by_key(|a| a.1);
            let order: Vec<&str> = tried.iter().map(|a| a.2.as_str()).collect();
            eprintln!("[e2e] documento {doc}: motor do resultado {engine}; tentativas em ordem: {}", order.join(", "));
        }
        for (doc, events) in &api_history {
            check_terminal_events(events, invalid_ids.contains(doc))?;
        }
        Ok(())
    })
    .await;

    // Etapa 6: Markdown pelo mesmo caminho do visualizador.
    step(
        6,
        "abrir o Markdown",
        "GET /v1/documents/{id}/markdown e o arquivo em <pasta de dados>/<markdown_path>",
        &masker,
        async {
            for doc in &valid_docs {
                let viewed = read_project_markdown_with(&client, *doc as u64)
                    .await
                    .map_err(fmt_err)?;
                if viewed.content.trim().is_empty() {
                    return Err(format!("o Markdown do documento {doc} veio vazio"));
                }
                let result = client.document_result(*doc as u64).await.map_err(fmt_err)?;
                let on_disk = fs::read(sandbox.data_dir.join(&result.result.markdown_path))
                    .map_err(|e| format!("ler o arquivo do documento {doc}: {e}"))?;
                if on_disk != viewed.content.as_bytes() {
                    return Err(format!(
                        "o Markdown do documento {doc} difere, byte a byte, do arquivo em disco"
                    ));
                }
            }
            Ok(())
        },
    )
    .await;

    // Limpeza (conferência final) e dados reais intactos.
    if let Err(msg) = cleanup.run() {
        panic!("limpeza do teste com pendências: {msg}");
    }
    let after = real_snapshot(&probe_env, &checkout, &masker).expect("snapshot depois");
    if let Err(msg) = compare_snapshots(&before, &after) {
        panic!(
            "{}",
            format_failure(
                6,
                "abrir o Markdown",
                &format!("dados reais alterados: {msg}"),
                "projeto `artigo2md`, `git status` e pasta de dados reais",
                &masker
            )
        );
    }
    eprintln!("[e2e] fluxo completo: seis etapas ok; limpeza e dados reais conferidos");
}

async fn tokio_sleep(d: Duration) {
    // O runtime do Tauri é o mesmo dos demais testes; dormir numa thread de bloqueio evita depender de `tokio` direto.
    let _ = tauri::async_runtime::spawn_blocking(move || std::thread::sleep(d)).await;
}

// ---------------------------------------------------------------------------------------------
// Testes unitários (rodam sempre, sem Docker nem rede)
// ---------------------------------------------------------------------------------------------

#[cfg(test)]
mod unit {
    use super::*;

    fn s(v: &[&str]) -> Vec<String> {
        v.iter().map(|x| x.to_string()).collect()
    }

    #[test]
    fn failure_message_has_the_documented_shape() {
        let msg = format_failure(
            4,
            "processar em paralelo",
            "tempo esgotado",
            "os workers",
            &Masker::new(),
        );
        assert_eq!(
            msg,
            "Etapa 4 (processar em paralelo) falhou: tempo esgotado. Confira: os workers"
        );
    }

    #[test]
    fn failure_message_never_contains_the_injected_password() {
        let password = Secret::new("senha-injetada-12345");
        let mut masker = Masker::new();
        masker.register(&password);
        let reason = format!(
            "postgres://{DB_USER}:{}@127.0.0.1:5432/{DB_NAME} recusou",
            password.expose()
        );
        let msg = format_failure(
            1,
            "subir a stack",
            &reason,
            "a senha senha-injetada-12345 não aparece",
            &masker,
        );
        assert!(!msg.contains("senha-injetada-12345"), "{msg}");
        assert!(msg.contains("***"));
    }

    #[test]
    fn guard_refuses_the_real_project() {
        assert!(project_guard("artigo2md", None).is_err());
        assert!(project_guard("artigo2md", Some("artigo2md")).is_err());
    }

    #[test]
    fn guard_refuses_names_it_cannot_confirm() {
        let name = generate_project_name();
        assert!(project_guard("artigo2md-e2e-xyz", None).is_err());
        assert!(project_guard("outro", None).is_err());
        assert!(
            guard_by_labels(&name, Some(&name), None).is_err(),
            "consulta falhou"
        );
        assert!(guard_by_labels(&name, Some(&name), Some(&s(&[&name, "artigo2md"]))).is_err());
        assert!(
            project_guard("artigo2md-e2e-0123456789ab", Some(&name)).is_err(),
            "não é o desta execução"
        );
    }

    #[test]
    fn guard_accepts_the_generated_pattern() {
        let name = generate_project_name();
        assert!(matches_generated_pattern(&name));
        assert!(project_guard(&name, Some(&name)).is_ok());
        assert!(guard_by_labels(&name, Some(&name), Some(&s(&[&name, &name]))).is_ok());
        assert!(guard_by_labels(&name, Some(&name), Some(&[])).is_ok());
    }

    #[test]
    fn compose_name_is_rewritten_only_on_the_copy_and_exactly_once() {
        let text = "# c\nname: artigo2md\n\nservices:\n  a: {}\n";
        let out = rewrite_compose_name(text, "artigo2md-e2e-0123456789ab").unwrap();
        assert!(out.contains("name: artigo2md-e2e-0123456789ab\n"));
        assert!(!out.contains("name: artigo2md\n"));
        assert!(rewrite_compose_name("services: {}\n", "x").is_err());
        assert!(rewrite_compose_name("name: artigo2md\nname: artigo2md\n", "x").is_err());
    }

    #[test]
    fn generated_env_is_valid_private_and_has_random_credentials() {
        let ports = Ports {
            postgres: 41001,
            rabbitmq: 41002,
            management: 41003,
            api: 41004,
        };
        let password = Secret::new(random_hex(16).unwrap());
        let dir = fs::canonicalize(std::env::temp_dir()).unwrap();
        let text = env_text(&ports, &password, &dir);
        let parsed = EnvFile::parse(&text).expect("o .env gerado é analisável");
        parsed
            .validate()
            .expect("o .env gerado passa na validação do app");
        assert!(text.contains(&format!("ARTIGO2MD_API_PORT={}", ports.api)));
        assert_eq!(password.expose().len(), 32);
        let tmp = tempfile::tempdir().unwrap();
        let path = tmp.path().join(".env");
        write_private(&path, &text).unwrap();
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(
            fs::metadata(&path).unwrap().permissions().mode() & 0o777,
            0o600
        );
        let _ = env_file::env_path(tmp.path());
    }

    #[test]
    fn ports_are_distinct() {
        let p = distinct_ports();
        let all: BTreeSet<u16> = [p.postgres, p.rabbitmq, p.management, p.api]
            .into_iter()
            .collect();
        assert_eq!(all.len(), 4);
    }

    #[test]
    fn concurrency_counts_overlapping_running_jobs() {
        let ev = |j: i64, st: &str| (j, st.to_string());
        let seq = vec![
            ev(1, "running"),
            ev(2, "running"),
            ev(1, "succeeded"),
            ev(3, "running"),
            ev(2, "failed"),
            ev(3, "succeeded"),
        ];
        assert_eq!(max_concurrent_running(&seq), 2);
        let serial = vec![
            ev(1, "running"),
            ev(1, "succeeded"),
            ev(2, "running"),
            ev(2, "succeeded"),
        ];
        assert_eq!(max_concurrent_running(&serial), 1);
        assert_eq!(max_concurrent_running(&[]), 0);
    }

    #[test]
    fn interval_overlap_is_detected() {
        assert!(any_overlap(&[(0.0, 10.0), (5.0, 15.0)]));
        assert!(!any_overlap(&[(0.0, 5.0), (5.0, 10.0)]));
        assert!(!any_overlap(&[(0.0, 5.0)]));
    }

    #[test]
    fn psql_output_is_split_into_columns() {
        let rows = parse_psql_rows("1|1|docling\n\n2|1|markitdown\n");
        assert_eq!(
            rows,
            vec![s(&["1", "1", "docling"]), s(&["2", "1", "markitdown"])]
        );
    }

    #[test]
    fn history_comparisons_use_synthetic_data() {
        let a = vec![(1, 1, "docling".to_string())];
        assert!(compare_attempts(&a, &a).is_ok());
        assert!(compare_attempts(&a, &[(1, 1, "markitdown".to_string())]).is_err());
        let mut db = BTreeMap::new();
        db.insert(7, (1, "docling".to_string(), "m/a.md".to_string()));
        let mut api = db.clone();
        assert!(compare_results(&db, &api).is_ok());
        api.insert(7, (1, "docling".to_string(), "m/b.md".to_string()));
        assert!(compare_results(&db, &api).is_err());
        let h = |v: &[&str]| s(v);
        let mut dbh = BTreeMap::new();
        dbh.insert(7, h(&["job_succeeded", "job_created"]));
        let mut apih = BTreeMap::new();
        apih.insert(7, h(&["job_created", "job_succeeded"]));
        assert!(compare_history(&dbh, &apih).is_ok());
        apih.insert(7, h(&["job_created"]));
        assert!(compare_history(&dbh, &apih).is_err());
        assert!(check_terminal_events(&h(&["job_created", "job_failed"]), true).is_ok());
        assert!(check_terminal_events(&h(&["job_created", "job_succeeded"]), true).is_err());
        assert!(check_terminal_events(&h(&["job_created", "job_succeeded"]), false).is_ok());
        assert!(check_terminal_events(&h(&["job_failed"]), false).is_err());
    }

    #[test]
    fn real_data_snapshots_flag_any_change() {
        let base = RealSnapshot {
            containers: s(&["a"]),
            volumes: s(&["v"]),
            git_status: String::new(),
            data_listing: Some(s(&["x"])),
        };
        assert!(compare_snapshots(&base, &base.clone()).is_ok());
        for mutate in [
            |s: &mut RealSnapshot| s.containers.push("b".into()),
            |s: &mut RealSnapshot| s.volumes.clear(),
            |s: &mut RealSnapshot| s.git_status = "?? x\n".into(),
            |s: &mut RealSnapshot| s.data_listing = None,
        ] {
            let mut changed = base.clone();
            mutate(&mut changed);
            assert!(compare_snapshots(&base, &changed).is_err());
        }
    }

    #[test]
    fn without_the_opt_in_variable_the_flow_returns_at_once() {
        // Garante o cenário 1.3: sem `ARTIGO2MD_STACK=1` nada é tocado (a função só confere a variável).
        if std::env::var(OPT_IN).as_deref() != Ok("1") {
            full_flow_from_stack_to_markdown();
        }
    }
}
