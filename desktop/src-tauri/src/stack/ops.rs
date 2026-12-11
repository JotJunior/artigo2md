//! Operações de ciclo de vida expostas como comandos (tarefas 8.4 e 8.5; contracts/tauri-commands.md;
//! plan.md M2, M16, M21; research Decision 12).
//!
//! Os comandos Tauri (`commands.rs`) só criam o `Confirmer` nativo e chamam estas funções, que ficam
//! testáveis sem janela. Toda operação: reserva a exclusão da instância (`InstanceGate`, uma por vez e
//! só com o `lifecycle.lock`), aparece em `InfraSnapshot.operations` e registra os grupos de
//! processos que inicia (para fechar o app sem deixar nada rodando).

use std::path::Path;
use std::sync::{mpsc, Arc};
use std::thread;
use std::time::{Duration, Instant};

use serde_json::Value;

use crate::error::{AppError, AppResult, ErrorCode};
use crate::sharing::tunnel::{self, TunnelPresence, TunnelTimings};
use crate::sharing::token_file::TokenFileStatus;
use crate::sharing::TunnelConfig;
use crate::stack::config::{self, StackContext};
use crate::stack::data_dir::{self, DataDirCheck};
use crate::stack::embed_worker::{EmbedStartParams, EmbedWorker};
use crate::stack::env_file::{self, KEY_RABBITMQ_PASS, KEY_RABBITMQ_PORT, KEY_RABBITMQ_USER};
use crate::stack::exec;
use crate::stack::first_run::{
    self, Confirmer, DownloadFailure, FirstRunStep, PrepareError, StepState,
};
use crate::stack::health;
use crate::stack::images;
use crate::stack::index_models::{self, IndexModelsEnv};
use crate::stack::instance_lock::OperationKind;
use crate::stack::lifecycle::{self, LifecycleError, LifecycleOutcome, OperationStage, Reporter};
use crate::stack::locate::Located;
use crate::stack::models::{self, ModelsCheck, ModelsEnv};
use crate::stack::pool::{DetectOutcome, StartParams, WorkerPool};
use crate::stack::repo::{self, RepoCheck};
use crate::stack::runtime::{self, DetectEnv, DockerEnv, RuntimeReport};
use crate::stack::secret::{Masked, Secret};
use crate::stack::socket_owner::{self, SocketOwner};
use crate::stack::stack_settings::StackSettings;
use crate::stack::{InfraState, OperationResult};

/// Teto do fechamento do app (SC-005; plan.md M21).
pub const CLOSE_CEILING: Duration = Duration::from_secs(60);
/// Espera de uma operação em andamento pelo `SIGTERM` antes do `SIGKILL` (Decision 12).
pub const OPERATION_TERM_GRACE: Duration = Duration::from_secs(10);

/// `confirmed` chega como `serde_json::Value` e é conferido à mão (FR-031): campo ausente, não
/// booleano ou `false` é `confirmationRequired`. É só UX: o controle real é o diálogo nativo do Rust
/// (`Confirmer`, plan.md M16), que roda MESMO com `confirmed: true`.
pub fn require_confirmed(confirmed: Option<&Value>) -> AppResult<()> {
    match confirmed {
        Some(Value::Bool(true)) => Ok(()),
        _ => Err(AppError::new(
            ErrorCode::ConfirmationRequired,
            "a confirmação da pessoa é necessária",
        )),
    }
}

/// Falha de uma operação: o erro do IPC e o que o retrato mostra além do código.
///
/// O `AppError` fica numa `Box` só para a falha não ser um `Err` grande demais para o
/// `clippy::result_large_err` (sem a `Box` o lint mede pelo menos 136 bytes). O erro entregue ao
/// IPC continua sendo o mesmo `AppError`.
struct OpFailure {
    error: Box<AppError>,
    service: Option<String>,
    port: Option<u16>,
    failure: Option<DownloadFailure>,
    shortfall_bytes: Option<u64>,
}

impl From<AppError> for OpFailure {
    fn from(error: AppError) -> Self {
        Self {
            error: Box::new(error),
            service: None,
            port: None,
            failure: None,
            shortfall_bytes: None,
        }
    }
}

impl From<LifecycleError> for OpFailure {
    fn from(e: LifecycleError) -> Self {
        Self {
            error: Box::new(e.error),
            service: e.service,
            port: e.port,
            failure: None,
            shortfall_bytes: None,
        }
    }
}

impl From<PrepareError> for OpFailure {
    fn from(e: PrepareError) -> Self {
        Self {
            error: Box::new(e.error),
            service: None,
            port: None,
            failure: e.failure,
            shortfall_bytes: e.shortfall_bytes,
        }
    }
}

impl OpFailure {
    fn result(&self) -> OperationResult {
        OperationResult {
            ok: false,
            code: Some(self.error.code),
            service: self.service.clone(),
            port: self.port,
            failure: self.failure,
            shortfall_bytes: self.shortfall_bytes,
            already_in_state: None,
        }
    }
}

/// Executa uma operação: reserva a exclusão, a mostra no retrato, instala o registro de grupos de
/// processos e grava o resultado. `body` devolve o valor e `alreadyInState`.
fn run_op<T>(
    ctx: &StackContext,
    infra: &InfraState,
    kind: OperationKind,
    first_stage: OperationStage,
    body: impl FnOnce(&mut dyn Reporter) -> Result<(T, bool), OpFailure>,
) -> AppResult<T> {
    let _guard = ctx.gate.begin(kind)?;
    infra.begin_operation(kind, first_stage);
    let mut tracker = infra.tracker(kind);
    let outcome = exec::with_registry(&infra.groups, || body(&mut tracker));
    match outcome {
        Ok((value, already)) => {
            infra.finish_operation(kind, OperationResult::ok(already));
            Ok(value)
        }
        Err(failure) => {
            infra.finish_operation(kind, failure.result());
            Err(*failure.error)
        }
    }
}

/// Verificações frescas feitas dentro da operação (não confia no último retrato).
struct Fresh {
    /// Executáveis lidos uma vez no começo: a operação usa estes até o fim, mesmo que uma nova
    /// procura (`StackContext::retry_located`) troque o valor guardado no meio do caminho.
    located: Arc<Located>,
    settings: StackSettings,
    runtime: RuntimeReport,
    repo_check: RepoCheck,
    data_dir: DataDirCheck,
    docker: Option<DockerEnv>,
}

fn fresh(ctx: &StackContext) -> Fresh {
    // `get_stack_settings` também espelha `ARTIGO2MD_DATA_DIR` do `.env` (Decision 5).
    let settings = config::get_stack_settings(ctx)
        .map(|r| r.settings)
        .unwrap_or_else(|_| ctx.settings.load().settings);
    let located = ctx.located();
    let repo_path = settings.repo_path.as_deref().map(Path::new);
    let runtime = runtime::detect(&DetectEnv::from_located(&located, &ctx.home));
    let repo_check = repo::check(repo_path, &located);
    let data_dir = data_dir::check(Path::new(&settings.data_dir), &ctx.home, repo_path, false);
    let docker = match (repo_path, repo_check.is_ok()) {
        (Some(repo), true) => DockerEnv::from_report(&runtime, &located, repo),
        _ => None,
    };
    Fresh {
        located,
        settings,
        runtime,
        repo_check,
        data_dir,
        docker,
    }
}

fn docker_not_ready() -> AppError {
    AppError::new(ErrorCode::DockerNotReady, "o Docker não está pronto")
}

// ---------------------------------------------------------------------------------------------
// Stack e etapas da primeira execução
// ---------------------------------------------------------------------------------------------

/// `start_stack` (contracts/tauri-commands.md).
pub fn start_stack(ctx: &StackContext, infra: &InfraState) -> AppResult<LifecycleOutcome> {
    run_op(
        ctx,
        infra,
        OperationKind::StartStack,
        OperationStage::CheckingRepo,
        |reporter| {
            let f = fresh(ctx);
            lifecycle::check_start_preconditions(&f.runtime, &f.repo_check, &f.data_dir)?;
            let env = f.docker.as_ref().ok_or_else(docker_not_ready)?;
            let outcome = lifecycle::start_stack(env, &f.settings.data_dir, reporter)?;
            Ok((outcome, outcome.already_in_state))
        },
    )
}

/// `stop_stack`.
pub fn stop_stack(ctx: &StackContext, infra: &InfraState) -> AppResult<LifecycleOutcome> {
    run_op(
        ctx,
        infra,
        OperationKind::StopStack,
        OperationStage::CheckingRepo,
        |reporter| {
            let f = fresh(ctx);
            lifecycle::check_stop_preconditions(&f.runtime, &f.repo_check)?;
            let env = f.docker.as_ref().ok_or_else(docker_not_ready)?;
            let outcome = lifecycle::stop_stack(env, reporter)?;
            Ok((outcome, outcome.already_in_state))
        },
    )
}

/// `tunnel_start` (contracts/tauri-commands.md): `privacy_notice_confirmed` precisa ser exatamente
/// `true` (qualquer outro valor é `confirmationRequired` e nada é executado; o aviso é da interface).
/// Operação de ciclo de vida (FR-033): aparece como `starting` no retrato enquanto roda.
pub fn start_tunnel(
    ctx: &StackContext,
    infra: &InfraState,
    privacy_notice_confirmed: Option<&Value>,
) -> AppResult<LifecycleOutcome> {
    require_confirmed(privacy_notice_confirmed)?;
    run_op(
        ctx,
        infra,
        OperationKind::StartTunnel,
        OperationStage::CheckingRepo,
        |reporter| {
            let f = fresh(ctx);
            let tunnel_ctx = tunnel::TunnelContext {
                runtime: &f.runtime,
                repo: &f.repo_check,
                docker: f.docker.as_ref(),
                home: &ctx.home,
            };
            let outcome = tunnel::start_checked(&tunnel_ctx, &TunnelTimings::default(), reporter)?;
            Ok((outcome, outcome.already_in_state))
        },
    )
}

/// Repositório conhecido (pasta guardada nas configurações) e se ele passa na conferência.
fn known_repo(ctx: &StackContext) -> (Option<std::path::PathBuf>, bool) {
    let settings = ctx.settings.load().settings;
    let Some(path) = settings.repo_path else {
        return (None, false);
    };
    let path = std::path::PathBuf::from(path);
    let ok = repo::check(Some(&path), &ctx.located()).is_ok();
    (Some(path), ok)
}

/// `TunnelConfig` atual: o caminho registrado no `.env` do repositório, validado agora. Só lê.
pub fn tunnel_config_now(ctx: &StackContext) -> TunnelConfig {
    let (repo, ok) = known_repo(ctx);
    super::tunnel_config_of(repo.as_deref(), ok, &ctx.home)
}

/// Validação de um caminho candidato (`tunnel_token_file_pick`): não grava nada.
pub fn tunnel_config_for_path(ctx: &StackContext, path: &str) -> TunnelConfig {
    let (repo, _) = known_repo(ctx);
    TunnelConfig::from_registered(Some(path), &ctx.home, repo.as_deref())
}

/// `tunnel_token_file_save` (research D6): revalida o caminho e o registra em `ARTIGO2MD_TUNNEL_TOKEN_FILE`
/// de `<repo>/stack/.env`. Exige o portão livre (`operationInProgress` / `anotherInstance`) e o túnel
/// desligado: com o `cloudflared` em execução, ou ligando, recusa com `tunnelRunning` (trocar o arquivo não
/// tem efeito até religar). Devolve a configuração relida do `.env`; nunca o conteúdo do arquivo.
pub fn save_tunnel_token_file(
    ctx: &StackContext,
    infra: &InfraState,
    path: &str,
) -> AppResult<TunnelConfig> {
    ctx.gate.ensure_idle()?;
    let f = fresh(ctx);
    let repo_path = match (f.settings.repo_path.as_deref(), f.repo_check.is_ok()) {
        (Some(repo), true) => Path::new(repo),
        _ => {
            return Err(AppError::new(
                ErrorCode::RepoInvalid,
                "a pasta do repositório não está pronta",
            ))
        }
    };
    let candidate = TunnelConfig::from_registered(Some(path), &ctx.home, Some(repo_path));
    if candidate.status != TokenFileStatus::Ok {
        return Err(AppError::new(
            ErrorCode::TunnelTokenFileInvalid,
            "o arquivo do token do túnel não passou na validação",
        ));
    }
    // Trocar o arquivo com o túnel ligado (ou ligando) não tem efeito até religar: recusa. Sem runtime
    // pronto nenhum contêiner roda, então não há o que sondar.
    let running = infra.operation_active(OperationKind::StartTunnel)
        || f.docker.as_ref().is_some_and(|env| {
            let status = tunnel::probe(env, tunnel::PROBE_TIMEOUT, TunnelConfig::not_configured());
            tunnel::is_container_running(&status)
        });
    if running {
        return Err(AppError::new(
            ErrorCode::TunnelRunning,
            "o túnel está ligado ou ligando; o arquivo do token não foi trocado",
        ));
    }
    env_file::edit(
        &env_file::env_path(repo_path),
        &env_file::EnvEdits {
            tunnel_token_file: Some(path.to_string()),
            ..env_file::EnvEdits::default()
        },
    )?;
    Ok(tunnel_config_now(ctx))
}

/// `stop_tunnel` (operação de ciclo de vida, FR-033): desliga só o `cloudflared`. Usada pela saída do app
/// (FR-013); recusa com `operationInProgress` se outra operação de ciclo de vida estiver em andamento e com
/// `anotherInstance` na segunda instância. Nunca devolve sucesso com o `cloudflared` ainda em execução.
pub fn stop_tunnel(ctx: &StackContext, infra: &InfraState) -> AppResult<LifecycleOutcome> {
    stop_tunnel_as(ctx, infra, OperationKind::StopTunnel)
}

/// Parte "desligar o túnel" do corte de todo acesso externo (FR-014): o mesmo efeito de `stop_tunnel`, sob a
/// operação `CutAccess` no mesmo gate (FR-033). Nada é religado depois.
pub fn cut_tunnel(ctx: &StackContext, infra: &InfraState) -> AppResult<LifecycleOutcome> {
    stop_tunnel_as(ctx, infra, OperationKind::CutAccess)
}

fn stop_tunnel_as(
    ctx: &StackContext,
    infra: &InfraState,
    kind: OperationKind,
) -> AppResult<LifecycleOutcome> {
    run_op(
        ctx,
        infra,
        kind,
        OperationStage::CheckingRepo,
        |reporter| {
            let f = fresh(ctx);
            lifecycle::check_stop_preconditions(&f.runtime, &f.repo_check)?;
            let env = f.docker.as_ref().ok_or_else(docker_not_ready)?;
            let outcome = tunnel::stop_cloudflared(env, &TunnelTimings::default(), reporter)?;
            Ok((outcome, outcome.already_in_state))
        },
    )
}

/// O que se sabe do `cloudflared` AGORA (sondagem fresca, sem cache), para a saída do app (FR-013). Sem runtime
/// pronto, sem repositório válido ou na segunda instância (somente leitura) a resposta é `Absent` e a saída segue
/// o comportamento existente. Com o runtime pronto e a sondagem falha ou ilegível a resposta é `Unconfirmed`: o
/// app não pode afirmar que o túnel está desligado, então a saída pergunta (dec-054, dec-077).
pub fn tunnel_presence_now(ctx: &StackContext) -> TunnelPresence {
    if ctx.gate.read_only() {
        return TunnelPresence::Absent;
    }
    let f = fresh(ctx);
    match f.docker.as_ref() {
        Some(env) => tunnel::presence(&tunnel::probe(
            env,
            tunnel::PROBE_TIMEOUT,
            TunnelConfig::not_configured(),
        )),
        None => TunnelPresence::Absent,
    }
}

/// Comando manual de desligar (research D5) a partir do repositório e do contexto atuais; só texto.
pub fn tunnel_manual_stop_command(ctx: &StackContext) -> Option<String> {
    let f = fresh(ctx);
    let context = f.docker.as_ref().map(|env| env.context.as_str());
    tunnel::manual_stop_command(f.settings.repo_path.as_deref(), context)
}

/// `prepare_images`: o diálogo nativo (`confirmer`) é o controle real; `confirmed` já foi conferido
/// por `require_confirmed` no comando.
pub fn prepare_images(
    ctx: &StackContext,
    infra: &InfraState,
    confirmer: &dyn Confirmer,
) -> AppResult<FirstRunStep> {
    run_op(
        ctx,
        infra,
        OperationKind::PrepareImages,
        OperationStage::CheckingRepo,
        |reporter| {
            let f = fresh(ctx);
            lifecycle::check_start_preconditions(&f.runtime, &f.repo_check, &f.data_dir)?;
            let env = f.docker.as_ref().ok_or_else(docker_not_ready)?;
            let result = images::prepare_images(
                env,
                &f.settings.data_dir,
                &|| first_run::free_bytes(&ctx.home),
                confirmer,
                reporter,
            );
            finish_step(infra, result)
        },
    )
}

/// `prepare_models`.
pub fn prepare_models(
    ctx: &StackContext,
    infra: &InfraState,
    confirmer: &dyn Confirmer,
) -> AppResult<FirstRunStep> {
    run_op(
        ctx,
        infra,
        OperationKind::PrepareModels,
        OperationStage::CheckingRepo,
        |reporter| {
            let f = fresh(ctx);
            if !f.repo_check.is_ok() {
                return Err(AppError::new(
                    ErrorCode::RepoInvalid,
                    "a pasta do repositório não está pronta",
                )
                .into());
            }
            let repo = f.settings.repo_path.as_deref().map(Path::new);
            let env = repo
                .and_then(|r| ModelsEnv::from_located(&f.located, r))
                .ok_or_else(|| {
                    AppError::new(ErrorCode::RepoInvalid, "uv ou repositório ausente")
                })?;
            // Subcomando ausente ou de outra versão: `modelsUnsupported` (FR-016A) antes do diálogo.
            if models::check_models(&env) == ModelsCheck::Unsupported {
                return Err(AppError::new(
                    ErrorCode::RepoInvalid,
                    "o repositório não oferece o subcomando models esperado (modelsUnsupported)",
                )
                .into());
            }
            let result = models::prepare_models(&env, confirmer, reporter);
            finish_step(infra, result)
        },
    )
}

/// `prepare_index_models` (FR-010 a FR-015; contracts/tauri-commands.md): lê o registro de integridade,
/// mede o espaço livre do cache, mostra o diálogo nativo (`confirmer`, o controle real) e só então
/// lança `embed-worker --download-models` (o único processo da feature que acessa a rede). Roda numa
/// operação própria, com os grupos registrados em `infra.groups` (o fechamento do app os encerra), e
/// NÃO é recusada por haver worker de embeddings ativo: o worker em execução já carregou os modelos.
pub fn prepare_index_models(
    ctx: &StackContext,
    infra: &InfraState,
    confirmer: &dyn Confirmer,
) -> AppResult<FirstRunStep> {
    run_op(
        ctx,
        infra,
        OperationKind::PrepareIndexModels,
        OperationStage::CheckingRepo,
        |reporter| {
            let f = fresh(ctx);
            if !f.repo_check.is_ok() {
                return Err(AppError::new(
                    ErrorCode::RepoInvalid,
                    "a pasta do repositório não está pronta",
                )
                .into());
            }
            let repo = f.settings.repo_path.as_deref().map(Path::new);
            let env = repo
                .and_then(|r| IndexModelsEnv::from_located(&f.located, r))
                .ok_or_else(|| {
                    AppError::new(ErrorCode::RepoInvalid, "uv ou repositório ausente")
                })?;
            let app_dir = infra.embed.record_dir().ok_or_else(|| {
                AppError::new(ErrorCode::Io, "a pasta de dados do app não está disponível")
            })?;
            let result = index_models::prepare(
                &env,
                &app_dir,
                &index_models::cache_dir(&ctx.home),
                &first_run::free_bytes,
                confirmer,
                reporter,
            );
            finish_step(infra, result)
        },
    )
}

/// Guarda a etapa final (ou a etapa com falha) no retrato e converte o erro.
fn finish_step(
    infra: &InfraState,
    result: Result<FirstRunStep, PrepareError>,
) -> Result<(FirstRunStep, bool), OpFailure> {
    match result {
        Ok(step) => {
            infra.set_step(&step);
            Ok((step, false))
        }
        Err(e) => {
            if let Some(step) = &e.step {
                infra.set_step(step);
            }
            Err(e.into())
        }
    }
}

// ---------------------------------------------------------------------------------------------
// Pool de workers
// ---------------------------------------------------------------------------------------------

/// As três conferências de `start_workers` que dependem do mundo externo, como funções: a ordem e a
/// recusa ficam testáveis sem Docker, `uv` nem rede.
pub struct WorkerChecks<'a> {
    /// `compose ps --status running --services` lista `rabbitmq` (M2).
    pub rabbitmq_running: &'a dyn Fn() -> AppResult<bool>,
    /// A sondagem AMQP em `127.0.0.1` passa (M2).
    pub amqp_healthy: &'a dyn Fn() -> bool,
    /// `models status --json`.
    pub models: &'a dyn Fn() -> ModelsCheck,
    /// Dono do socket em escuta na porta do RabbitMQ (M2, tarefa 11.5).
    pub socket_owner: &'a dyn Fn() -> SocketOwner,
}

/// Pré-condições de `start_workers` (FR-018; plan.md M2): stack no ar (listada pelo Compose E
/// sondagem AMQP), modelos prontos e, de novo, a conferência da stack imediatamente antes de iniciar
/// (a checagem de modelos pode demorar).
pub fn check_worker_preconditions(
    checks: &WorkerChecks<'_>,
    reporter: &mut dyn Reporter,
) -> AppResult<()> {
    let stack_up = || -> AppResult<()> {
        let up = (checks.rabbitmq_running)()? && (checks.amqp_healthy)();
        if up {
            Ok(())
        } else {
            Err(AppError::new(
                ErrorCode::StackNotRunning,
                "o RabbitMQ não está em execução e saudável",
            ))
        }
    };
    stack_up()?;
    match (checks.models)() {
        ModelsCheck::Checked(status) if status.all_present() => {}
        ModelsCheck::Unsupported => {
            return Err(AppError::new(
                ErrorCode::RepoInvalid,
                "o repositório não oferece o subcomando models esperado (modelsUnsupported)",
            ))
        }
        _ => {
            return Err(AppError::new(
                ErrorCode::ModelsMissing,
                "os modelos de conversão ainda não foram preparados",
            ))
        }
    }
    stack_up()?;
    // M2: o dono do socket em escuta, por último e imediatamente antes de qualquer credencial sair.
    match (checks.socket_owner)() {
        SocketOwner::Confirmed => reporter.line(Masked::non_secret(
            "dono do socket da porta do RabbitMQ conferido: processo do runtime Docker",
        )),
        SocketOwner::Divergent(command) => {
            return Err(AppError::new(
                ErrorCode::StackNotRunning,
                format!("outro processo ({command}) escuta na porta do RabbitMQ"),
            ))
        }
        SocketOwner::Indeterminate(reason) => reporter.line(Masked::non_secret(&format!(
            "dono do socket da porta do RabbitMQ não pôde ser conferido: {reason}"
        ))),
    }
    Ok(())
}

/// `start_workers`. `alreadyInState` quando o pool já está em execução (FR-021).
pub fn start_workers(ctx: &StackContext, infra: &InfraState) -> AppResult<LifecycleOutcome> {
    run_op(
        ctx,
        infra,
        OperationKind::StartWorkers,
        OperationStage::StartingWorkers,
        |reporter| {
            if infra.pool.is_active() {
                return Ok((
                    LifecycleOutcome {
                        already_in_state: true,
                    },
                    true,
                ));
            }
            let f = fresh(ctx);
            lifecycle::check_stop_preconditions(&f.runtime, &f.repo_check)?;
            if !f.data_dir.is_ok() {
                return Err(AppError::new(
                    ErrorCode::DataDirInvalid,
                    "a pasta de dados não está pronta",
                )
                .into());
            }
            let docker = f.docker.as_ref().ok_or_else(docker_not_ready)?;
            let in_use = f.runtime.in_use;
            let repo = docker.repo.clone();
            let located = &f.located;
            let uv = located
                .uv
                .clone()
                .ok_or_else(|| AppError::new(ErrorCode::RepoInvalid, "uv não encontrado"))?;
            let models_env = ModelsEnv::from_located(located, &repo)
                .ok_or_else(|| AppError::new(ErrorCode::RepoInvalid, "uv não encontrado"))?;

            let env_file = env_file::load(&env_file::env_path(&repo))?.ok_or_else(|| {
                AppError::new(ErrorCode::StackNotRunning, "stack/.env ainda não existe")
            })?;
            let port = env_file.port(KEY_RABBITMQ_PORT).ok_or_else(|| {
                AppError::new(ErrorCode::InvalidParams, KEY_RABBITMQ_PORT.to_string())
            })?;
            let user = env_file
                .plain(KEY_RABBITMQ_USER)
                .filter(|u| !u.is_empty())
                .map(str::to_string)
                .ok_or_else(|| {
                    AppError::new(ErrorCode::InvalidParams, KEY_RABBITMQ_USER.to_string())
                })?;
            let pass = env_file
                .secret(KEY_RABBITMQ_PASS)
                .filter(|p| !p.is_empty())
                .cloned()
                .ok_or_else(|| {
                    AppError::new(ErrorCode::InvalidParams, KEY_RABBITMQ_PASS.to_string())
                })?;

            check_worker_preconditions(
                &WorkerChecks {
                    rabbitmq_running: &|| {
                        lifecycle::running_services(docker)
                            .map(|s| s.iter().any(|name| name == "rabbitmq"))
                    },
                    amqp_healthy: &|| health::probe_rabbitmq(port),
                    models: &|| models::check_models(&models_env),
                    socket_owner: &|| socket_owner::probe(port, in_use),
                },
                reporter,
            )?;

            let already = infra.pool.start(StartParams {
                uv,
                repo,
                path_dirs: located.path_dirs(),
                data_dir: f.settings.data_dir.clone().into(),
                workers: f.settings.workers,
                min_free_memory_mb: f.settings.min_free_memory_mb,
                rabbitmq_port: port,
                rabbitmq_user: user,
                rabbitmq_pass: pass,
            })?;
            Ok((
                LifecycleOutcome {
                    already_in_state: already,
                },
                already,
            ))
        },
    )
}

/// `stop_workers`: parada calma de até 45 s (`SIGTERM` ao `uv`, depois `SIGKILL` ao grupo).
pub fn stop_workers(ctx: &StackContext, infra: &InfraState) -> AppResult<LifecycleOutcome> {
    run_op(
        ctx,
        infra,
        OperationKind::StopWorkers,
        OperationStage::StoppingWorkers,
        |reporter| {
            let already = {
                let mut on_force = || reporter.stage(OperationStage::ForcingStop);
                infra.pool.stop(&mut on_force)?
            };
            Ok((
                LifecycleOutcome {
                    already_in_state: already,
                },
                already,
            ))
        },
    )
}

/// Ação de `resolve_previous_pool`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PreviousPoolAction {
    Stop,
    Keep,
}

impl PreviousPoolAction {
    pub fn parse(text: &str) -> AppResult<Self> {
        match text {
            "stop" => Ok(Self::Stop),
            "keep" => Ok(Self::Keep),
            _ => Err(AppError::new(
                ErrorCode::InvalidParams,
                "ação desconhecida para o pool anterior",
            )),
        }
    }
}

/// `resolve_previous_pool`: válido só com `pool.state == "orphanFound"`; só a instância com o lock
/// chega aqui (a exclusão da operação recusa a segunda instância com `anotherInstance`).
pub fn resolve_previous_pool(
    ctx: &StackContext,
    infra: &InfraState,
    action: PreviousPoolAction,
) -> AppResult<WorkerPool> {
    run_op(
        ctx,
        infra,
        OperationKind::StopWorkers,
        OperationStage::StoppingWorkers,
        |reporter| {
            let pool = match action {
                PreviousPoolAction::Keep => infra.pool.keep_previous()?,
                PreviousPoolAction::Stop => {
                    let mut on_force = || reporter.stage(OperationStage::ForcingStop);
                    infra.pool.stop_previous(&mut on_force)?
                }
            };
            Ok((pool, false))
        },
    )
}

/// Ao abrir o app: procura o pool deixado pela sessão anterior (FR-021). Bloqueia (resolver o `uv`
/// pode levar segundos): chame fora da thread de interface. Só a instância com o lock o faz.
pub fn detect_previous_pool(ctx: &StackContext, infra: &InfraState) -> DetectOutcome {
    if ctx.gate.read_only() {
        return DetectOutcome::Nothing;
    }
    let settings = ctx.settings.load().settings;
    let uv = ctx.located().uv.clone();
    infra
        .pool
        .detect_previous(settings.repo_path.as_deref(), uv.as_deref())
}

// ---------------------------------------------------------------------------------------------
// Worker de embeddings (feature desktop-index, FR-002 a FR-008; contracts/tauri-commands.md)
// ---------------------------------------------------------------------------------------------

/// As conferências de `start_embed_worker`, na ordem do contrato e todas antes de qualquer processo:
/// pasta do repositório → stack com RabbitMQ no ar → modelos de indexação preparados → nenhuma
/// operação de stack ou de download em curso. Como funções, a ordem e a recusa ficam testáveis sem
/// Docker, `uv` nem rede.
pub struct EmbedStartChecks<'a> {
    /// `repo::check` passa (`repoInvalid` se não).
    pub repo: &'a dyn Fn() -> AppResult<()>,
    /// Compose lista `rabbitmq`, a sonda AMQP passa e o dono do socket confere
    /// (`dockerNotReady` / `stackNotRunning`), ver `check_rabbitmq_ready`.
    pub stack: &'a dyn Fn() -> AppResult<()>,
    /// Modelos de indexação preparados (`indexModelsMissing`): registro de download presente e igual
    /// ao registro de integridade atual (research Decision 5), ver `check_index_models_ready`. Nunca
    /// baixa nada.
    pub index_models: &'a dyn Fn() -> AppResult<()>,
    /// Nenhuma operação de stack ou de download em curso (`operationInProgress`).
    pub operation_idle: &'a dyn Fn() -> AppResult<()>,
}

/// Pré-condição de modelos de indexação de `start_embed_worker` (FR-002, FR-013): a etapa só vale se
/// o registro do último download concluído existe, é válido e bate com o registro de integridade
/// atual. Sem registro, registro diferente ou registro de integridade ilegível (não dá para
/// confirmar), `indexModelsMissing`: sem processo e sem baixar nada (FR-014).
pub fn check_index_models_ready(
    app_dir: Option<&Path>,
    env: Option<&IndexModelsEnv>,
) -> AppResult<()> {
    let step = index_models::check(app_dir, env);
    if step.state == StepState::Done {
        return Ok(());
    }
    Err(AppError::new(
        ErrorCode::IndexModelsMissing,
        match step.failure {
            Some(_) => "não foi possível ler o registro de integridade dos modelos de indexação",
            None => "os modelos de indexação ainda não foram preparados",
        },
    ))
}

pub fn check_embed_start_preconditions(checks: &EmbedStartChecks<'_>) -> AppResult<()> {
    (checks.repo)()?;
    (checks.stack)()?;
    (checks.index_models)()?;
    (checks.operation_idle)()
}

/// RabbitMQ no ar: listado pelo Compose E sonda AMQP (M2) e, por último e imediatamente antes de
/// qualquer credencial sair, o dono do socket em escuta (como `check_worker_preconditions`).
pub fn check_rabbitmq_ready(
    rabbitmq_running: &dyn Fn() -> AppResult<bool>,
    amqp_healthy: &dyn Fn() -> bool,
    socket_owner: &dyn Fn() -> SocketOwner,
) -> AppResult<()> {
    if !(rabbitmq_running()? && amqp_healthy()) {
        return Err(AppError::new(
            ErrorCode::StackNotRunning,
            "o RabbitMQ não está em execução e saudável",
        ));
    }
    match socket_owner() {
        SocketOwner::Divergent(command) => Err(AppError::new(
            ErrorCode::StackNotRunning,
            format!("outro processo ({command}) escuta na porta do RabbitMQ"),
        )),
        // Confirmado, ou não verificável (nesse caso o pool também segue): nada a recusar.
        SocketOwner::Confirmed | SocketOwner::Indeterminate(_) => Ok(()),
    }
}

/// Porta do RabbitMQ de `<repo>/stack/.env`.
fn rabbit_port(repo: &Path) -> AppResult<u16> {
    let env_file = env_file::load(&env_file::env_path(repo))?
        .ok_or_else(|| AppError::new(ErrorCode::StackNotRunning, "stack/.env ainda não existe"))?;
    env_file
        .port(KEY_RABBITMQ_PORT)
        .ok_or_else(|| AppError::new(ErrorCode::InvalidParams, KEY_RABBITMQ_PORT.to_string()))
}

/// Usuário e senha do RabbitMQ de `<repo>/stack/.env` (a senha só como `Secret`).
fn rabbit_credentials(repo: &Path) -> AppResult<(String, Secret)> {
    let env_file = env_file::load(&env_file::env_path(repo))?
        .ok_or_else(|| AppError::new(ErrorCode::StackNotRunning, "stack/.env ainda não existe"))?;
    let user = env_file
        .plain(KEY_RABBITMQ_USER)
        .filter(|u| !u.is_empty())
        .map(str::to_string)
        .ok_or_else(|| AppError::new(ErrorCode::InvalidParams, KEY_RABBITMQ_USER.to_string()))?;
    let pass = env_file
        .secret(KEY_RABBITMQ_PASS)
        .filter(|p| !p.is_empty())
        .cloned()
        .ok_or_else(|| AppError::new(ErrorCode::InvalidParams, KEY_RABBITMQ_PASS.to_string()))?;
    Ok((user, pass))
}

/// Só a instância com o `lifecycle.lock` age (`anotherInstance` na outra).
fn ensure_lock_holder(ctx: &StackContext) -> AppResult<()> {
    if ctx.gate.read_only() {
        return Err(AppError::new(
            ErrorCode::AnotherInstance,
            "outra instância detém o lifecycle.lock",
        ));
    }
    Ok(())
}

/// `start_embed_worker`. `alreadyInState` quando o worker já está ativo (FR-002): nenhuma
/// conferência, nenhum segundo processo. Aceito em `stopped` e `crashed` ("Reiniciar", FR-004).
pub fn start_embed_worker(ctx: &StackContext, infra: &InfraState) -> AppResult<LifecycleOutcome> {
    ensure_lock_holder(ctx)?;
    if infra.embed.start_gate()? {
        return Ok(LifecycleOutcome {
            already_in_state: true,
        });
    }
    let f = fresh(ctx);
    let repo = f
        .settings
        .repo_path
        .as_deref()
        .map(std::path::PathBuf::from)
        .filter(|_| f.repo_check.is_ok());
    let docker = f.docker.as_ref();
    let uv = f.located.uv.clone();
    let in_use = f.runtime.in_use;

    check_embed_start_preconditions(&EmbedStartChecks {
        repo: &|| match &repo {
            Some(_) => Ok(()),
            None => Err(AppError::new(
                ErrorCode::RepoInvalid,
                "a pasta do repositório não está pronta",
            )),
        },
        stack: &|| {
            let repo = repo.as_deref().ok_or_else(|| {
                AppError::new(
                    ErrorCode::RepoInvalid,
                    "a pasta do repositório não está pronta",
                )
            })?;
            let docker = docker.ok_or_else(docker_not_ready)?;
            let port = rabbit_port(repo)?;
            check_rabbitmq_ready(
                &|| {
                    lifecycle::running_services(docker)
                        .map(|s| s.iter().any(|name| name == "rabbitmq"))
                },
                &|| health::probe_rabbitmq(port),
                &|| socket_owner::probe(port, in_use),
            )
        },
        index_models: &|| {
            let env = repo
                .as_deref()
                .and_then(|r| IndexModelsEnv::from_located(&f.located, r));
            check_index_models_ready(infra.embed.record_dir().as_deref(), env.as_ref())
        },
        operation_idle: &|| ctx.gate.ensure_idle(),
    })?;

    // As conferências passaram: `repo` e `uv` existem (repositório válido exige o `uv`).
    let (Some(repo), Some(uv)) = (repo, uv) else {
        return Err(AppError::new(ErrorCode::RepoInvalid, "uv não encontrado"));
    };
    let port = rabbit_port(&repo)?;
    let (user, pass) = rabbit_credentials(&repo)?;
    let already = infra.embed.start(EmbedStartParams {
        uv,
        repo,
        path_dirs: f.located.path_dirs(),
        rabbitmq_port: port,
        rabbitmq_user: Secret::new(user),
        rabbitmq_pass: pass,
    })?;
    Ok(LifecycleOutcome {
        already_in_state: already,
    })
}

/// `stop_embed_worker`: `SIGTERM` ao `uv`, até 30 s, depois `SIGKILL` ao grupo conferido, até 5 s;
/// fim confirmado por `killpg(pgid, 0)` = `ESRCH` (FR-003). Aceito em `starting`, `running` e `adopted`.
pub fn stop_embed_worker(ctx: &StackContext, infra: &InfraState) -> AppResult<LifecycleOutcome> {
    ensure_lock_holder(ctx)?;
    let already = infra.embed.stop(&mut || {})?;
    Ok(LifecycleOutcome {
        already_in_state: already,
    })
}

/// Ação de `resolve_previous_embed_worker`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PreviousEmbedAction {
    Stop,
    Keep,
}

impl PreviousEmbedAction {
    pub fn parse(text: &str) -> AppResult<Self> {
        match text {
            "stop" => Ok(Self::Stop),
            "keep" => Ok(Self::Keep),
            _ => Err(AppError::new(
                ErrorCode::InvalidParams,
                "ação desconhecida para o worker de embeddings anterior",
            )),
        }
    }
}

/// `resolve_previous_embed_worker`: válido só com `embedWorker.state == "orphanFound"`
/// (`operationInProgress` fora dele); só a instância com o lock chega aqui.
pub fn resolve_previous_embed_worker(
    ctx: &StackContext,
    infra: &InfraState,
    action: PreviousEmbedAction,
) -> AppResult<EmbedWorker> {
    ensure_lock_holder(ctx)?;
    match action {
        PreviousEmbedAction::Keep => infra.embed.keep_previous(),
        PreviousEmbedAction::Stop => infra.embed.stop_previous(&mut || {}),
    }
}

/// Ao abrir o app: procura o worker de embeddings deixado pela sessão anterior (FR-007). Bloqueia
/// (resolver o `uv` pode levar segundos): chame fora da thread de interface. Só a instância com o
/// lock o faz.
pub fn detect_previous_embed_worker(ctx: &StackContext, infra: &InfraState) -> DetectOutcome {
    if ctx.gate.read_only() {
        return DetectOutcome::Nothing;
    }
    let settings = ctx.settings.load().settings;
    let uv = ctx.located().uv.clone();
    infra
        .embed
        .detect_previous(settings.repo_path.as_deref(), uv.as_deref())
}

// ---------------------------------------------------------------------------------------------
// Fechamento do app (FR-024; plan.md M21)
// ---------------------------------------------------------------------------------------------

/// O fechamento precisa esperar por algo? Há pool ou worker de embeddings nosso, ou operação em
/// andamento. Com a stack no ar e os workers parados, não há nada a fazer e o app sai direto.
pub fn close_work_pending(ctx: &StackContext, infra: &InfraState) -> bool {
    !ctx.gate.read_only()
        && (infra.pool.is_active()
            || infra.embed.is_active()
            || ctx.gate.stack_operation_active()
            || ctx.gate.models_operation_active()
            || !infra.groups.is_empty())
}

/// O que sobrou quando o fechamento terminou.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CloseReport {
    /// O teto estourou antes de tudo terminar.
    pub timed_out: bool,
    /// PIDs (líder de grupo) que continuam vivos ao sair; ficam em `worker-pool.json` e
    /// `embed-worker.json` para a próxima abertura aplicar FR-021 e FR-007.
    pub remaining: Vec<i32>,
}

/// Para o pool e o worker de embeddings com a parada calma (em paralelo) e encerra as operações em
/// andamento (`SIGTERM` no grupo, espera de até `op_grace` e `SIGKILL`), tudo no máximo até
/// `ceiling`. NUNCA derruba a stack.
pub fn shutdown_for_close(
    infra: &InfraState,
    ceiling: Duration,
    op_grace: Duration,
) -> CloseReport {
    let deadline = Instant::now() + ceiling;
    let (tx, rx) = mpsc::channel::<&'static str>();
    let mut waiting = 0;

    if infra.pool.is_active() {
        let pool = infra.pool.clone();
        let tx = tx.clone();
        waiting += 1;
        thread::spawn(move || {
            // Erro (por exemplo, pool ainda iniciando) não impede o fechamento: o registro fica.
            let _ = pool.stop(&mut || {});
            let _ = tx.send("pool");
        });
    }
    if infra.embed.is_active() {
        let embed = infra.embed.clone();
        let tx = tx.clone();
        waiting += 1;
        thread::spawn(move || {
            // Erro (por exemplo, ainda iniciando) não impede o fechamento: o registro fica.
            let _ = embed.stop(&mut || {});
            let _ = tx.send("embed");
        });
    }
    if !infra.groups.is_empty() {
        let groups = std::sync::Arc::clone(&infra.groups);
        let tx = tx.clone();
        waiting += 1;
        thread::spawn(move || {
            groups.terminate_all(op_grace);
            let _ = tx.send("operations");
        });
    }
    drop(tx);

    let mut timed_out = false;
    while waiting > 0 {
        let left = deadline.saturating_duration_since(Instant::now());
        match rx.recv_timeout(left) {
            Ok(_) => waiting -= 1,
            Err(_) => {
                timed_out = true;
                break;
            }
        }
    }

    let mut remaining = Vec::new();
    if timed_out {
        if infra.pool.is_active() {
            if let Some((pid, _)) = infra.pool.live_ids() {
                remaining.push(pid);
            }
        }
        if infra.embed.is_active() {
            if let Some((pid, _)) = infra.embed.live_ids() {
                remaining.push(pid);
            }
        }
        remaining.extend(infra.groups.ids());
    }
    CloseReport {
        timed_out,
        remaining,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::stack::first_run::{StepKind, StepState};
    use crate::stack::instance_lock::{self, InstanceGate, LockOutcome};
    use crate::stack::locate::{FakeTools, Retry, Tool};
    use crate::stack::models::{ModelPresence, ModelsStatus};
    use crate::stack::pool::{PoolTimings, WorkerPoolState};
    use crate::stack::procinfo::SystemProc;
    use std::cell::Cell;
    use std::fs;
    use std::os::unix::fs::PermissionsExt;
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
    use std::sync::Arc;

    struct Fx {
        _tmp: tempfile::TempDir,
        root: PathBuf,
        ctx: StackContext,
        infra: InfraState,
    }

    impl Fx {
        fn new() -> Fx {
            Fx::with_lock(false)
        }

        fn with_lock(busy: bool) -> Fx {
            let tmp = tempfile::tempdir().unwrap();
            let root = fs::canonicalize(tmp.path()).unwrap();
            let outcome = if busy {
                LockOutcome::Busy
            } else {
                instance_lock::acquire(&root.join("appdata")).unwrap()
            };
            // Sem `docker` nem `uv` resolvidos: nenhum teste toca o Docker real do operador.
            let ctx = StackContext::with_located(
                root.join("config"),
                root.join("home"),
                InstanceGate::new(outcome),
                crate::stack::locate::Located::default(),
            );
            Fx {
                _tmp: tmp,
                root,
                ctx,
                infra: InfraState::new(),
            }
        }
    }

    struct Fixed(bool, Cell<u32>);

    impl Confirmer for Fixed {
        fn confirm(&self, _title: &str, _message: &str) -> bool {
            self.1.set(self.1.get() + 1);
            self.0
        }
    }

    // ---- 8.5.4: `confirmed` ----

    #[test]
    fn confirmed_must_be_the_boolean_true() {
        assert!(require_confirmed(Some(&Value::Bool(true))).is_ok());
        let refused: [Option<Value>; 6] = [
            None,
            Some(Value::Null),
            Some(Value::Bool(false)),
            Some(serde_json::json!("true")),
            Some(serde_json::json!(1)),
            Some(serde_json::json!({"confirmed": true})),
        ];
        for value in refused {
            let err = require_confirmed(value.as_ref()).unwrap_err();
            assert_eq!(err.code, ErrorCode::ConfirmationRequired, "{value:?}");
        }
    }

    /// `docker` e `uv` falsos num repositório de teste: o suficiente para chegar ao diálogo.
    fn fx_with_models_repo(models_out: &str) -> (Fx, PathBuf) {
        let mut fx = Fx::new();
        let (bin, repo) = (fx.root.join("bin"), fx.root.join("repo"));
        fs::create_dir_all(&bin).unwrap();
        fs::create_dir_all(repo.join("stack")).unwrap();
        fs::create_dir_all(fx.root.join("home")).unwrap();
        let uv = "#!/bin/sh\nd=$(dirname \"$0\")\necho \"$@\" >> \"$d/uv-calls.log\"\n\
                  case \" $* \" in\n  *\" artigo2md --version \"*) echo artigo2md 0.1; exit 0;;\n  \
                  *\" models status --json \"*) cat \"$d/models.out\"; exit 0;;\nesac\nexit 99\n";
        fs::write(bin.join("uv"), uv).unwrap();
        fs::set_permissions(bin.join("uv"), fs::Permissions::from_mode(0o755)).unwrap();
        fs::write(bin.join("models.out"), models_out).unwrap();
        for file in [
            "stack/compose.yaml",
            "stack/up.sh",
            "stack/down.sh",
            "pyproject.toml",
            "uv.lock",
        ] {
            fs::write(repo.join(file), "").unwrap();
        }
        let located = crate::stack::locate::Located {
            docker: None,
            uv: Some(bin.join("uv")),
            colima: None,
            docker_rejected: None,
            uv_rejected: None,
        };
        let gate = InstanceGate::new(instance_lock::acquire(&fx.root.join("appdata2")).unwrap());
        fx.ctx =
            StackContext::with_located(fx.root.join("config"), fx.root.join("home"), gate, located);
        fx.ctx
            .settings
            .set_repo_path(Some(repo.to_str().unwrap().to_string()))
            .unwrap();
        (fx, bin)
    }

    const MODELS_MISSING: &str = "{\"schema_version\":1,\"event\":\"status\",\"cache_dir\":\"/c\",\"models\":[{\"id\":\"layout\",\"present\":false},{\"id\":\"tableformer\",\"present\":true}]}\n";

    #[test]
    fn forged_confirmed_does_not_skip_the_native_dialog() {
        // `confirmed: true` passou no comando, mas a pessoa recusa o diálogo nativo: nenhum download.
        let (fx, bin) = fx_with_models_repo(MODELS_MISSING);
        assert!(require_confirmed(Some(&Value::Bool(true))).is_ok());
        let decline = Fixed(false, Cell::new(0));
        let err = prepare_models(&fx.ctx, &fx.infra, &decline).unwrap_err();
        assert_eq!(err.code, ErrorCode::ConfirmationRequired);
        assert_eq!(decline.1.get(), 1, "o diálogo nativo sempre é mostrado");
        let calls = fs::read_to_string(bin.join("uv-calls.log")).unwrap();
        assert!(!calls.contains("models download"), "chamadas: {calls}");
        // O resultado da operação ficou no retrato.
        let ops = fx.infra.operation_active(OperationKind::PrepareModels);
        assert!(!ops, "a operação terminou");
    }

    /// Diálogo que, no meio da operação, simula a pessoa corrigindo o `docker` fora do app e uma
    /// nova procura dos executáveis ("Verificar novamente" em outra thread).
    struct RetryDuring<'a> {
        ctx: &'a StackContext,
        tools: &'a FakeTools,
        world: Located,
    }

    impl Confirmer for RetryDuring<'_> {
        fn confirm(&self, _title: &str, _message: &str) -> bool {
            self.tools.set(self.world.clone());
            self.ctx.retry_located(Retry::Full);
            true
        }
    }

    #[test]
    fn a_running_operation_keeps_its_executables_when_a_retry_changes_the_stored_ones() {
        let (mut fx, bin) = fx_with_models_repo(MODELS_MISSING);
        let uv = bin.join("uv");
        // Mesmo repositório de teste, com os executáveis vindos de uma procura falsa: `uv` aceito
        // e `docker` ausente (a preparação dos modelos só precisa do `uv`).
        let tools = FakeTools::new(Located {
            uv: Some(uv.clone()),
            ..Located::default()
        });
        let gate = InstanceGate::new(instance_lock::acquire(&fx.root.join("appdata3")).unwrap());
        fx.ctx = StackContext::with_locator(
            fx.root.join("config"),
            fx.root.join("home"),
            gate,
            tools.locator(),
        );
        let at_start = fx.ctx.located();
        tools.take_asked();

        let during = RetryDuring {
            ctx: &fx.ctx,
            tools: &tools,
            // Lá fora o `docker` apareceu e o `uv` "mudou de lugar".
            world: Located {
                docker: Some(PathBuf::from("/usr/local/bin/docker")),
                uv: Some(PathBuf::from("/outro/uv")),
                ..Located::default()
            },
        };
        // O `uv` falso não baixa nada (sai com 99): a operação termina com erro, mas só depois de
        // chamar o download com o `uv` do começo.
        assert!(prepare_models(&fx.ctx, &fx.infra, &during).is_err());

        // A nova procura só buscou o que faltava; o `uv` aceito não foi procurado nem trocado.
        assert_eq!(tools.take_asked(), [Tool::Docker, Tool::Colima]);
        let now = fx.ctx.located();
        assert!(!Arc::ptr_eq(&at_start, &now));
        assert_eq!(now.docker, Some(PathBuf::from("/usr/local/bin/docker")));
        assert_eq!(now.uv, Some(uv));
        assert_eq!(at_start.docker, None);
        // A operação seguiu até o download, depois da troca, com o mesmo `uv`.
        let calls = fs::read_to_string(bin.join("uv-calls.log")).unwrap();
        assert!(calls.contains("models download"), "chamadas: {calls}");
        assert!(!fx.infra.operation_active(OperationKind::PrepareModels));
    }

    #[test]
    fn unsupported_models_subcommand_is_repo_invalid_before_the_dialog() {
        let (fx, _bin) = fx_with_models_repo("");
        let accept = Fixed(true, Cell::new(0));
        let err = prepare_models(&fx.ctx, &fx.infra, &accept).unwrap_err();
        assert_eq!(err.code, ErrorCode::RepoInvalid);
        assert_eq!(
            accept.1.get(),
            0,
            "sem diálogo quando o repositório não serve"
        );
    }

    // ---- 8.5.4: exclusão de operações ----

    #[test]
    fn concurrent_operation_is_refused_with_operation_in_progress() {
        let fx = Fx::new();
        let held = fx.ctx.gate.begin(OperationKind::StartStack).unwrap();
        let accept = Fixed(true, Cell::new(0));
        assert_eq!(
            start_stack(&fx.ctx, &fx.infra).unwrap_err().code,
            ErrorCode::OperationInProgress
        );
        assert_eq!(
            stop_stack(&fx.ctx, &fx.infra).unwrap_err().code,
            ErrorCode::OperationInProgress
        );
        assert_eq!(
            start_workers(&fx.ctx, &fx.infra).unwrap_err().code,
            ErrorCode::OperationInProgress
        );
        assert_eq!(
            stop_workers(&fx.ctx, &fx.infra).unwrap_err().code,
            ErrorCode::OperationInProgress
        );
        assert_eq!(
            prepare_images(&fx.ctx, &fx.infra, &accept)
                .unwrap_err()
                .code,
            ErrorCode::OperationInProgress
        );
        assert_eq!(accept.1.get(), 0);
        drop(held);
        // Liberada a reserva, a próxima operação chega às conferências (sem Docker: dockerNotReady).
        assert_eq!(
            start_stack(&fx.ctx, &fx.infra).unwrap_err().code,
            ErrorCode::DockerNotReady
        );
    }

    #[test]
    fn stopping_the_tunnel_obeys_the_lifecycle_exclusion_and_never_runs_in_a_second_instance() {
        // FR-033 aplicado à saída do app (FR-013e): outra operação de ciclo de vida em andamento recusa.
        let fx = Fx::new();
        for kind in [
            OperationKind::StartStack,
            OperationKind::StopStack,
            OperationKind::StartTunnel,
            OperationKind::StopTunnel,
        ] {
            let held = fx.ctx.gate.begin(kind).unwrap();
            assert_eq!(
                stop_tunnel(&fx.ctx, &fx.infra).unwrap_err().code,
                ErrorCode::OperationInProgress,
                "{kind:?}"
            );
            drop(held);
        }
        // Livre, chega às conferências (sem Docker no teste: dockerNotReady), nunca a um sucesso.
        assert_eq!(
            stop_tunnel(&fx.ctx, &fx.infra).unwrap_err().code,
            ErrorCode::DockerNotReady
        );
        assert!(!fx.infra.operation_active(OperationKind::StopTunnel));
        let second = Fx::with_lock(true);
        assert_eq!(
            stop_tunnel(&second.ctx, &second.infra).unwrap_err().code,
            ErrorCode::AnotherInstance
        );
    }

    #[test]
    fn cutting_the_tunnel_takes_the_cut_access_slot_of_the_same_gate() {
        // FR-033: o corte é operação de ciclo de vida e usa `CutAccess` no mesmo gate das demais.
        let fx = Fx::new();
        for kind in [
            OperationKind::StartStack,
            OperationKind::StopStack,
            OperationKind::StartTunnel,
            OperationKind::StopTunnel,
            OperationKind::CutAccess,
        ] {
            let held = fx.ctx.gate.begin(kind).unwrap();
            assert_eq!(
                cut_tunnel(&fx.ctx, &fx.infra).unwrap_err().code,
                ErrorCode::OperationInProgress,
                "{kind:?}"
            );
            drop(held);
        }
        // Livre, chega às conferências (sem Docker no teste: dockerNotReady), nunca a um sucesso.
        assert_eq!(
            cut_tunnel(&fx.ctx, &fx.infra).unwrap_err().code,
            ErrorCode::DockerNotReady
        );
        assert!(!fx.infra.operation_active(OperationKind::CutAccess));
        let second = Fx::with_lock(true);
        assert_eq!(
            cut_tunnel(&second.ctx, &second.infra).unwrap_err().code,
            ErrorCode::AnotherInstance
        );
    }

    #[test]
    fn without_a_docker_or_a_repository_the_tunnel_is_not_running_and_there_is_no_manual_command() {
        let fx = Fx::new();
        assert_eq!(tunnel_presence_now(&fx.ctx), TunnelPresence::Absent);
        assert_eq!(tunnel_manual_stop_command(&fx.ctx), None);
        assert_eq!(
            tunnel_presence_now(&Fx::with_lock(true).ctx),
            TunnelPresence::Absent
        );
    }

    #[test]
    fn second_instance_is_read_only_and_refuses_every_operation() {
        let fx = Fx::with_lock(true);
        let accept = Fixed(true, Cell::new(0));
        for code in [
            start_stack(&fx.ctx, &fx.infra).unwrap_err().code,
            stop_workers(&fx.ctx, &fx.infra).unwrap_err().code,
            prepare_models(&fx.ctx, &fx.infra, &accept)
                .unwrap_err()
                .code,
            resolve_previous_pool(&fx.ctx, &fx.infra, PreviousPoolAction::Stop)
                .unwrap_err()
                .code,
        ] {
            assert_eq!(code, ErrorCode::AnotherInstance);
        }
        assert_eq!(
            detect_previous_pool(&fx.ctx, &fx.infra),
            DetectOutcome::Nothing
        );
        assert!(!close_work_pending(&fx.ctx, &fx.infra));
    }

    #[test]
    fn previous_pool_action_is_parsed_strictly() {
        assert_eq!(
            PreviousPoolAction::parse("stop").unwrap(),
            PreviousPoolAction::Stop
        );
        assert_eq!(
            PreviousPoolAction::parse("keep").unwrap(),
            PreviousPoolAction::Keep
        );
        assert!(PreviousPoolAction::parse("Stop").is_err());
        assert!(PreviousPoolAction::parse("").is_err());
        let fx = Fx::new();
        // Sem pool órfão, resolver não vale.
        assert!(resolve_previous_pool(&fx.ctx, &fx.infra, PreviousPoolAction::Keep).is_err());
    }

    // ---- 8.1.2: pré-condições ----

    struct Counters {
        running: AtomicU32,
        amqp: AtomicU32,
        models: AtomicU32,
    }

    fn status(all: bool) -> ModelsCheck {
        ModelsCheck::Checked(ModelsStatus {
            cache_dir: "/c".to_string(),
            models: vec![
                ModelPresence {
                    id: "layout".to_string(),
                    present: true,
                },
                ModelPresence {
                    id: "tableformer".to_string(),
                    present: all,
                },
            ],
        })
    }

    fn run_checks(
        rabbit: bool,
        amqp: bool,
        models: ModelsCheck,
    ) -> (AppResult<()>, Counters, Vec<String>) {
        run_checks_with_owner(
            rabbit,
            amqp,
            models,
            SocketOwner::Indeterminate("teste: sem checagem"),
        )
    }

    fn run_checks_with_owner(
        rabbit: bool,
        amqp: bool,
        models: ModelsCheck,
        owner: SocketOwner,
    ) -> (AppResult<()>, Counters, Vec<String>) {
        struct Lines(Vec<String>);
        impl Reporter for Lines {
            fn stage(&mut self, _stage: OperationStage) {}
            fn line(&mut self, line: Masked) {
                self.0.push(line.into_string());
            }
        }
        let counters = Counters {
            running: AtomicU32::new(0),
            amqp: AtomicU32::new(0),
            models: AtomicU32::new(0),
        };
        let mut lines = Lines(Vec::new());
        let result = check_worker_preconditions(
            &WorkerChecks {
                rabbitmq_running: &|| {
                    counters.running.fetch_add(1, Ordering::SeqCst);
                    Ok(rabbit)
                },
                amqp_healthy: &|| {
                    counters.amqp.fetch_add(1, Ordering::SeqCst);
                    amqp
                },
                models: &|| {
                    counters.models.fetch_add(1, Ordering::SeqCst);
                    models.clone()
                },
                socket_owner: &|| owner.clone(),
            },
            &mut lines,
        );
        (result, counters, lines.0)
    }

    #[test]
    fn worker_preconditions_refuse_without_the_stack_and_never_look_at_models() {
        let (r, c, _) = run_checks(false, true, status(true));
        assert_eq!(r.unwrap_err().code, ErrorCode::StackNotRunning);
        assert_eq!(c.models.load(Ordering::SeqCst), 0);

        // RabbitMQ listado, mas a sondagem AMQP falha: continua recusado (M2 exige as duas).
        let (r, c, _) = run_checks(true, false, status(true));
        assert_eq!(r.unwrap_err().code, ErrorCode::StackNotRunning);
        assert_eq!(c.amqp.load(Ordering::SeqCst), 1);
        assert_eq!(c.models.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn worker_preconditions_require_the_models_step_done() {
        let (r, _, _) = run_checks(true, true, status(false));
        assert_eq!(r.unwrap_err().code, ErrorCode::ModelsMissing);
        for check in [ModelsCheck::Failed, ModelsCheck::PlatformUnsupported] {
            let (r, _, _) = run_checks(true, true, check);
            assert_eq!(r.unwrap_err().code, ErrorCode::ModelsMissing);
        }
        let (r, _, _) = run_checks(true, true, ModelsCheck::Unsupported);
        assert_eq!(r.unwrap_err().code, ErrorCode::RepoInvalid);
    }

    #[test]
    fn worker_preconditions_recheck_the_stack_right_before_starting() {
        let (r, c, lines) = run_checks(true, true, status(true));
        r.unwrap();
        assert_eq!(c.running.load(Ordering::SeqCst), 2);
        assert_eq!(c.amqp.load(Ordering::SeqCst), 2);
        assert_eq!(c.models.load(Ordering::SeqCst), 1);
        assert!(
            lines.iter().any(|l| l.contains("não pôde ser conferido")),
            "{lines:?}"
        );
    }

    #[test]
    fn a_foreign_listener_on_the_rabbitmq_port_refuses_the_start_without_credentials() {
        let (r, _, lines) = run_checks_with_owner(
            true,
            true,
            status(true),
            SocketOwner::Divergent("python3".to_string()),
        );
        let err = r.unwrap_err();
        assert_eq!(err.code, ErrorCode::StackNotRunning);
        assert!(err.to_string().contains("python3"));
        assert!(lines.iter().all(|l| !l.contains("conferido:")), "{lines:?}");
    }

    #[test]
    fn a_confirmed_socket_owner_is_logged_and_start_proceeds() {
        let (r, _, lines) = run_checks_with_owner(true, true, status(true), SocketOwner::Confirmed);
        r.unwrap();
        assert!(
            lines
                .iter()
                .any(|l| l.contains("conferido: processo do runtime")),
            "{lines:?}"
        );
    }

    #[test]
    fn start_workers_on_a_running_pool_is_already_in_state_without_any_check() {
        let fx = Fx::new();
        let mut pool = WorkerPool::stopped(4, 4822);
        pool.state = WorkerPoolState::Running;
        fx.infra.set_pool(pool);
        let outcome = start_workers(&fx.ctx, &fx.infra).unwrap();
        assert!(outcome.already_in_state);
    }

    #[test]
    fn start_workers_without_a_ready_runtime_is_refused() {
        let fx = Fx::new();
        assert_eq!(
            start_workers(&fx.ctx, &fx.infra).unwrap_err().code,
            ErrorCode::DockerNotReady
        );
        assert_eq!(fx.infra.pool.view().state, WorkerPoolState::Stopped);
    }

    #[test]
    fn stop_workers_on_a_stopped_pool_is_already_in_state() {
        let fx = Fx::new();
        assert!(stop_workers(&fx.ctx, &fx.infra).unwrap().already_in_state);
    }

    #[test]
    fn failed_preparation_step_is_kept_in_the_snapshot() {
        let fx = Fx::new();
        let mut step = FirstRunStep::new(StepKind::Models);
        step.finish_failed(DownloadFailure::NoNetwork);
        let err: Result<FirstRunStep, PrepareError> = Err(PrepareError {
            error: AppError::new(ErrorCode::DownloadFailed, "sem rede"),
            failure: Some(DownloadFailure::NoNetwork),
            shortfall_bytes: None,
            step: Some(Box::new(step)),
        });
        // A primeira rodada do temporizador verifica as etapas; a falha chega depois dela.
        crate::stack::tick(&fx.ctx, &fx.infra).unwrap();
        let failure = finish_step(&fx.infra, err).unwrap_err();
        assert_eq!(failure.result().failure, Some(DownloadFailure::NoNetwork));
        assert_eq!(failure.result().code, Some(ErrorCode::DownloadFailed));
        let snap = crate::stack::tick(&fx.ctx, &fx.infra).unwrap();
        let models = snap
            .first_run
            .iter()
            .find(|s| s.step == StepKind::Models)
            .unwrap();
        assert_eq!(models.state, StepState::Failed);
    }

    // ---- 8.4.4: fechamento ----

    const FAKE_WORKER: &str = "#!/bin/sh\nd=$(dirname \"$0\")\necho run >> \"$d/runs.txt\"\n\
                               mode=$(cat \"$d/mode\")\ncase \"$mode\" in\n  \
                               calm) trap 'exit 0' TERM; while :; do sleep 0.1; done;;\n  \
                               stubborn) trap '' TERM; while :; do sleep 1; done;;\nesac\n";

    struct Closing {
        _tmp: tempfile::TempDir,
        bin: PathBuf,
        app: PathBuf,
        infra: InfraState,
        params: Box<dyn Fn() -> StartParams>,
    }

    fn closing(mode: &str, term_wait: Duration) -> Closing {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let (bin, repo, data, app) = (
            root.join("bin"),
            root.join("repo"),
            root.join("dados"),
            root.join("app"),
        );
        for d in [&bin, &repo, &data] {
            fs::create_dir_all(d).unwrap();
        }
        fs::write(bin.join("uv"), FAKE_WORKER).unwrap();
        fs::set_permissions(bin.join("uv"), fs::Permissions::from_mode(0o755)).unwrap();
        fs::write(bin.join("mode"), mode).unwrap();
        let pool = crate::stack::pool::PoolManager::with_parts(
            Some(app.clone()),
            Arc::new(SystemProc),
            PoolTimings {
                term_wait,
                kill_wait: Duration::from_secs(5),
            },
            WorkerPool::stopped(2, 100),
        );
        let params = {
            let (uv, bin, repo, data) = (bin.join("uv"), bin.clone(), repo, data);
            Box::new(move || StartParams {
                uv: uv.clone(),
                repo: repo.clone(),
                path_dirs: vec![bin.clone()],
                data_dir: data.clone(),
                workers: 2,
                min_free_memory_mb: 100,
                rabbitmq_port: 5999,
                rabbitmq_user: "u".to_string(),
                rabbitmq_pass: crate::stack::secret::Secret::new("senha-de-teste-123"),
            }) as Box<dyn Fn() -> StartParams>
        };
        Closing {
            _tmp: tmp,
            bin,
            app,
            infra: InfraState::with_pool(pool),
            params,
        }
    }

    fn wait_runs(c: &Closing) {
        let deadline = Instant::now() + Duration::from_secs(10);
        while Instant::now() < deadline {
            if fs::read_to_string(c.bin.join("runs.txt")).is_ok_and(|t| t.lines().count() == 1) {
                // Dá tempo ao `sh` de instalar o `trap`.
                thread::sleep(Duration::from_millis(300));
                return;
            }
            thread::sleep(Duration::from_millis(20));
        }
        panic!("o worker falso não iniciou");
    }

    #[test]
    fn closing_stops_the_pool_before_exit_and_never_touches_the_stack() {
        let c = closing("calm", Duration::from_secs(10));
        c.infra.pool.start((c.params)()).unwrap();
        wait_runs(&c);
        let (_, pgid) = c.infra.pool.live_ids().unwrap();
        let fx = Fx::new();
        assert!(close_work_pending(&fx.ctx, &c.infra));

        let report = shutdown_for_close(&c.infra, Duration::from_secs(30), Duration::from_secs(5));
        assert!(!report.timed_out);
        assert!(report.remaining.is_empty());
        // Grupo vazio antes da saída.
        // SAFETY: só testa a existência do grupo.
        let rc = unsafe { libc::killpg(pgid, 0) };
        assert_eq!(rc, -1);
        assert_eq!(c.infra.pool.view().state, WorkerPoolState::Stopped);
        assert!(!c.app.join(crate::stack::pool::RECORD_FILE).exists());
        // O fechamento só mexe em processos do app: nenhuma chamada ao Docker nem aos scripts.
        assert!(!c.bin.join("docker-calls.log").exists());
    }

    #[test]
    fn closing_with_the_stack_up_and_the_pool_stopped_does_nothing() {
        let c = closing("calm", Duration::from_secs(10));
        let fx = Fx::new();
        assert!(!close_work_pending(&fx.ctx, &c.infra));
        let started = Instant::now();
        let report = shutdown_for_close(&c.infra, Duration::from_secs(30), Duration::from_secs(5));
        assert!(!report.timed_out && report.remaining.is_empty());
        assert!(started.elapsed() < Duration::from_secs(2));
        assert_eq!(c.infra.pool.view().state, WorkerPoolState::Stopped);
    }

    #[test]
    fn closing_respects_the_ceiling_and_reports_the_remaining_pids() {
        // O worker ignora SIGTERM e a espera calma (30 s) é maior que o teto do teste (1 s).
        let c = closing("stubborn", Duration::from_secs(30));
        c.infra.pool.start((c.params)()).unwrap();
        wait_runs(&c);
        let (pid, pgid) = c.infra.pool.live_ids().unwrap();

        let started = Instant::now();
        let report = shutdown_for_close(&c.infra, Duration::from_secs(1), Duration::from_secs(1));
        assert!(
            started.elapsed() < Duration::from_secs(5),
            "o teto foi respeitado"
        );
        assert!(report.timed_out);
        assert_eq!(report.remaining, vec![pid]);
        // O registro continua: a próxima abertura aplica FR-021.
        assert!(c.app.join(crate::stack::pool::RECORD_FILE).exists());

        // Limpeza do teste.
        // SAFETY: sinal ao grupo criado por este teste.
        unsafe {
            libc::killpg(pgid, libc::SIGKILL);
        }
        let deadline = Instant::now() + Duration::from_secs(10);
        while c.infra.pool.is_active() && Instant::now() < deadline {
            thread::sleep(Duration::from_millis(50));
        }
    }

    #[test]
    fn closing_terminates_running_operations_then_kills_after_the_grace() {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let script = root.join("op.sh");
        fs::write(
            &script,
            "#!/bin/sh\ntrap '' TERM\necho pronto\nwhile :; do sleep 1; done\n",
        )
        .unwrap();
        fs::set_permissions(&script, fs::Permissions::from_mode(0o755)).unwrap();

        let infra = Arc::new(InfraState::new());
        let ready = Arc::new(AtomicBool::new(false));
        let runner = {
            let (infra, ready, script) = (Arc::clone(&infra), Arc::clone(&ready), script.clone());
            thread::spawn(move || {
                exec::with_registry(&infra.groups, || {
                    let spec =
                        exec::ExecSpec::new("/bin/sh", Duration::from_secs(120)).arg(&script);
                    exec::run(spec, &crate::stack::secret::Masker::new(), |line| {
                        if line.text.as_str() == "pronto" {
                            ready.store(true, Ordering::SeqCst);
                        }
                    })
                })
            })
        };
        let deadline = Instant::now() + Duration::from_secs(10);
        while !ready.load(Ordering::SeqCst) && Instant::now() < deadline {
            thread::sleep(Duration::from_millis(20));
        }
        assert!(ready.load(Ordering::SeqCst));
        thread::sleep(Duration::from_millis(200));
        assert_eq!(infra.groups.ids().len(), 1);

        let started = Instant::now();
        let report =
            shutdown_for_close(&infra, Duration::from_secs(30), Duration::from_millis(500));
        assert!(!report.timed_out);
        assert!(started.elapsed() < Duration::from_secs(10));
        let outcome = runner.join().unwrap().unwrap();
        assert!(
            outcome.signal.is_some(),
            "a operação terminou por sinal: {outcome:?}"
        );
        assert!(infra.groups.is_empty());
    }

    // ---- desktop-index 3.4: pré-condições e comandos do worker de embeddings ----

    use crate::stack::embed_worker::{
        self, EmbedTimings, EmbedWorker, EmbedWorkerManager, EmbedWorkerState,
    };
    use crate::stack::procinfo::ProcInspector;
    use std::cell::RefCell;

    /// Registra a ordem das conferências de `start_embed_worker`; cada uma pode ser feita falhar.
    struct EmbedProbe {
        calls: RefCell<Vec<&'static str>>,
        fail_at: Option<(&'static str, ErrorCode)>,
    }

    impl EmbedProbe {
        fn new(fail_at: Option<(&'static str, ErrorCode)>) -> Self {
            Self {
                calls: RefCell::new(Vec::new()),
                fail_at,
            }
        }

        fn step(&self, name: &'static str) -> AppResult<()> {
            self.calls.borrow_mut().push(name);
            match self.fail_at {
                Some((at, code)) if at == name => Err(AppError::new(code, name)),
                _ => Ok(()),
            }
        }

        fn run(&self) -> AppResult<()> {
            check_embed_start_preconditions(&EmbedStartChecks {
                repo: &|| self.step("repo"),
                stack: &|| self.step("stack"),
                index_models: &|| self.step("models"),
                operation_idle: &|| self.step("operation"),
            })
        }
    }

    #[test]
    fn embed_start_checks_run_in_the_contract_order_and_stop_at_the_first_refusal() {
        let probe = EmbedProbe::new(None);
        probe.run().unwrap();
        assert_eq!(
            *probe.calls.borrow(),
            ["repo", "stack", "models", "operation"]
        );

        let refusals = [
            ("repo", ErrorCode::RepoInvalid, vec!["repo"]),
            ("stack", ErrorCode::StackNotRunning, vec!["repo", "stack"]),
            (
                "models",
                ErrorCode::IndexModelsMissing,
                vec!["repo", "stack", "models"],
            ),
            (
                "operation",
                ErrorCode::OperationInProgress,
                vec!["repo", "stack", "models", "operation"],
            ),
        ];
        for (at, code, calls) in refusals {
            let probe = EmbedProbe::new(Some((at, code)));
            assert_eq!(probe.run().unwrap_err().code, code, "{at}");
            assert_eq!(*probe.calls.borrow(), calls, "{at}");
        }
    }

    #[test]
    fn rabbitmq_down_or_foreign_is_refused_as_stack_not_running() {
        let cases: [(AppResult<bool>, bool, SocketOwner, Option<ErrorCode>); 6] = [
            // RabbitMQ não listado pelo Compose.
            (
                Ok(false),
                true,
                SocketOwner::Confirmed,
                Some(ErrorCode::StackNotRunning),
            ),
            // Listado, mas a sondagem AMQP falha.
            (
                Ok(true),
                false,
                SocketOwner::Confirmed,
                Some(ErrorCode::StackNotRunning),
            ),
            // Outro processo escuta na porta.
            (
                Ok(true),
                true,
                SocketOwner::Divergent("python3".to_string()),
                Some(ErrorCode::StackNotRunning),
            ),
            // O Compose falha: o erro dele é repassado.
            (
                Err(AppError::new(ErrorCode::DockerUnavailable, "compose ps")),
                true,
                SocketOwner::Confirmed,
                Some(ErrorCode::DockerUnavailable),
            ),
            (Ok(true), true, SocketOwner::Confirmed, None),
            (Ok(true), true, SocketOwner::Indeterminate("teste"), None),
        ];
        for (running, amqp, owner, expected) in cases {
            let result = check_rabbitmq_ready(&|| running.clone(), &|| amqp, &|| owner.clone());
            assert_eq!(result.err().map(|e| e.code), expected);
        }
        // A sonda AMQP e o dono do socket não são consultados com o Compose sem RabbitMQ.
        let (amqp_calls, owner_calls) = (Cell::new(0), Cell::new(0));
        let _ = check_rabbitmq_ready(
            &|| Ok(false),
            &|| {
                amqp_calls.set(amqp_calls.get() + 1);
                true
            },
            &|| {
                owner_calls.set(owner_calls.get() + 1);
                SocketOwner::Confirmed
            },
        );
        assert_eq!((amqp_calls.get(), owner_calls.get()), (0, 0));
    }

    #[test]
    fn embed_start_without_a_valid_repository_is_refused_and_starts_nothing() {
        let fx = Fx::new();
        let err = start_embed_worker(&fx.ctx, &fx.infra).unwrap_err();
        assert_eq!(err.code, ErrorCode::RepoInvalid);
        assert_eq!(fx.infra.embed.view().state, EmbedWorkerState::Stopped);
        assert!(fx.infra.embed.live_ids().is_none());
    }

    #[test]
    fn embed_start_with_a_valid_repository_but_no_docker_is_refused_before_any_process() {
        let (fx, bin) = fx_with_models_repo(MODELS_MISSING);
        let err = start_embed_worker(&fx.ctx, &fx.infra).unwrap_err();
        assert_eq!(err.code, ErrorCode::DockerNotReady);
        assert_eq!(fx.infra.embed.view().state, EmbedWorkerState::Stopped);
        assert!(fx.infra.embed.live_ids().is_none());
        // O `uv` falso só foi chamado pelas conferências do repositório: nunca com `embed-worker`.
        let calls = fs::read_to_string(bin.join("uv-calls.log")).unwrap_or_default();
        assert!(!calls.contains("embed-worker"), "chamadas: {calls}");
        assert!(!fx
            .root
            .join("appdata2")
            .join(embed_worker::RECORD_FILE)
            .exists());
    }

    #[test]
    fn embed_start_on_an_active_worker_is_already_in_state_without_any_check() {
        let fx = Fx::new();
        for state in [
            EmbedWorkerState::Starting,
            EmbedWorkerState::Running,
            EmbedWorkerState::Adopted,
        ] {
            let mut view = EmbedWorker::stopped();
            view.state = state;
            fx.infra.embed.set_view(view);
            // Sem repositório nenhum: se alguma conferência rodasse, a recusa seria `repoInvalid`.
            assert!(
                start_embed_worker(&fx.ctx, &fx.infra)
                    .unwrap()
                    .already_in_state,
                "{state:?}"
            );
        }
    }

    #[test]
    fn embed_start_is_refused_while_stopping_or_with_an_orphan_to_resolve() {
        let fx = Fx::new();
        for state in [EmbedWorkerState::Stopping, EmbedWorkerState::OrphanFound] {
            let mut view = EmbedWorker::stopped();
            view.state = state;
            fx.infra.embed.set_view(view);
            assert_eq!(
                start_embed_worker(&fx.ctx, &fx.infra).unwrap_err().code,
                ErrorCode::OperationInProgress,
                "{state:?}"
            );
        }
    }

    #[test]
    fn embed_commands_in_the_other_instance_are_another_instance() {
        let fx = Fx::with_lock(true);
        assert_eq!(
            start_embed_worker(&fx.ctx, &fx.infra).unwrap_err().code,
            ErrorCode::AnotherInstance
        );
        assert_eq!(
            stop_embed_worker(&fx.ctx, &fx.infra).unwrap_err().code,
            ErrorCode::AnotherInstance
        );
        assert_eq!(
            resolve_previous_embed_worker(&fx.ctx, &fx.infra, PreviousEmbedAction::Keep)
                .unwrap_err()
                .code,
            ErrorCode::AnotherInstance
        );
        assert_eq!(
            detect_previous_embed_worker(&fx.ctx, &fx.infra),
            DetectOutcome::Nothing
        );
    }

    #[test]
    fn embed_stop_is_accepted_in_the_documented_states_only() {
        let fx = Fx::new();
        // Parado ou com falha: já está no estado pedido.
        for state in [EmbedWorkerState::Stopped, EmbedWorkerState::Crashed] {
            let mut view = EmbedWorker::stopped();
            view.state = state;
            fx.infra.embed.set_view(view);
            assert!(
                stop_embed_worker(&fx.ctx, &fx.infra)
                    .unwrap()
                    .already_in_state,
                "{state:?}"
            );
        }
        for state in [EmbedWorkerState::Stopping, EmbedWorkerState::OrphanFound] {
            let mut view = EmbedWorker::stopped();
            view.state = state;
            fx.infra.embed.set_view(view);
            assert_eq!(
                stop_embed_worker(&fx.ctx, &fx.infra).unwrap_err().code,
                ErrorCode::OperationInProgress,
                "{state:?}"
            );
        }
    }

    #[test]
    fn previous_embed_action_is_parsed_strictly_and_resolve_needs_an_orphan() {
        assert_eq!(
            PreviousEmbedAction::parse("stop").unwrap(),
            PreviousEmbedAction::Stop
        );
        assert_eq!(
            PreviousEmbedAction::parse("keep").unwrap(),
            PreviousEmbedAction::Keep
        );
        for bad in ["Stop", "", "kill", "keep "] {
            assert_eq!(
                PreviousEmbedAction::parse(bad).unwrap_err().code,
                ErrorCode::InvalidParams,
                "{bad:?}"
            );
        }
        let fx = Fx::new();
        for action in [PreviousEmbedAction::Keep, PreviousEmbedAction::Stop] {
            assert_eq!(
                resolve_previous_embed_worker(&fx.ctx, &fx.infra, action)
                    .unwrap_err()
                    .code,
                ErrorCode::OperationInProgress
            );
        }
    }

    /// `ProcInspector` que descreve um único processo real (`sleep`) como o `embed-worker` do `uv`.
    struct DescribesEmbedWorker {
        pid: i32,
        uv: PathBuf,
    }

    const FAKE_STARTED: u64 = 1_700_000_000;

    impl ProcInspector for DescribesEmbedWorker {
        fn group_members(&self, pgid: i32) -> Option<Vec<i32>> {
            (pgid == self.pid).then(|| vec![self.pid])
        }
        fn start_time(&self, pid: i32) -> Option<u64> {
            (pid == self.pid).then_some(FAKE_STARTED)
        }
        fn group_of(&self, pid: i32) -> Option<i32> {
            (pid == self.pid).then_some(self.pid)
        }
        fn exe_path(&self, pid: i32) -> Option<PathBuf> {
            (pid == self.pid).then(|| self.uv.clone())
        }
        fn args(&self, pid: i32) -> Option<Vec<String>> {
            (pid == self.pid).then(|| {
                ["uv", "run", "--no-sync", "artigo2md", "embed-worker"]
                    .map(String::from)
                    .to_vec()
            })
        }
    }

    // 3.4.4: o worker da sessão anterior aparece no retrato como `orphanFound`.
    #[test]
    fn a_previous_embed_worker_found_on_open_is_reflected_in_the_snapshot() {
        use std::os::unix::process::CommandExt;
        let (fx, bin) = fx_with_models_repo(MODELS_MISSING);
        let repo = fx.root.join("repo");
        let app = fx.root.join("appdata-embed");
        let mut child = std::process::Command::new("/bin/sleep")
            .arg("60")
            .stdin(std::process::Stdio::null())
            .process_group(0)
            .spawn()
            .unwrap();
        let pid = child.id() as i32;
        // Colhe o `sleep` assim que sair (um zumbi manteria o grupo "vivo").
        let reaper = thread::spawn(move || {
            let _ = child.wait();
        });
        embed_worker::write_record(
            &app,
            &embed_worker::EmbedWorkerRecord {
                schema_version: 1,
                pid,
                pgid: pid,
                started_at: FAKE_STARTED,
                repo_path: repo.to_string_lossy().into_owned(),
            },
        )
        .unwrap();
        let infra = InfraState::with_managers(
            crate::stack::pool::PoolManager::default(),
            EmbedWorkerManager::with_parts(
                Some(app.clone()),
                Arc::new(DescribesEmbedWorker {
                    pid,
                    uv: bin.join("uv"),
                }),
                EmbedTimings::default(),
                EmbedWorker::stopped(),
            ),
        );

        assert_eq!(
            detect_previous_embed_worker(&fx.ctx, &infra),
            DetectOutcome::Orphan
        );
        let snap = crate::stack::tick(&fx.ctx, &infra).unwrap();
        assert_eq!(snap.embed_worker.state, EmbedWorkerState::OrphanFound);
        // Só a pessoa resolve: o fechamento não conta com ele e nenhum sinal saiu ainda.
        assert!(!close_work_pending(&fx.ctx, &infra));
        // SAFETY: só testa a existência do processo criado por este teste.
        assert_eq!(unsafe { libc::kill(pid, 0) }, 0);

        // "Parar": o órfão confirmado recebe o fim calmo (`sleep` sai com `SIGTERM`).
        let view =
            resolve_previous_embed_worker(&fx.ctx, &infra, PreviousEmbedAction::Stop).unwrap();
        assert_eq!(view.state, EmbedWorkerState::Stopped);
        reaper.join().unwrap();
        assert_eq!(
            embed_worker::read_record(&app),
            embed_worker::RecordRead::Absent
        );
    }

    // ---- desktop-index 3.5: fechamento com o worker de embeddings ----

    /// `uv` falso que, ao receber `SIGTERM`, demora `delay` para sair: só terminam dentro do teto,
    /// juntos, se forem parados em paralelo.
    fn slow_term_uv(delay: &str) -> String {
        format!(
            "#!/bin/sh\nd=$(dirname \"$0\")\necho run >> \"$d/runs.txt\"\n\
             echo \"artigo2md 0.0.0 — worker de embeddings em cpu; RabbitMQ em 127.0.0.1:5999\" >&2\n\
             mode=$(cat \"$d/mode\")\ncase \"$mode\" in\n  \
             slow) trap 'sleep {delay}; exit 0' TERM; while :; do sleep 0.1; done;;\n  \
             stubborn) trap '' TERM; while :; do sleep 1; done;;\nesac\n"
        )
    }

    struct BothClosing {
        _tmp: tempfile::TempDir,
        bin: PathBuf,
        app: PathBuf,
        infra: InfraState,
        repo: PathBuf,
        data: PathBuf,
    }

    impl BothClosing {
        fn pool_params(&self) -> StartParams {
            StartParams {
                uv: self.bin.join("uv"),
                repo: self.repo.clone(),
                path_dirs: vec![self.bin.clone()],
                data_dir: self.data.clone(),
                workers: 2,
                min_free_memory_mb: 100,
                rabbitmq_port: 5999,
                rabbitmq_user: "u".to_string(),
                rabbitmq_pass: crate::stack::secret::Secret::new("senha-de-teste-123"),
            }
        }

        fn embed_params(&self) -> EmbedStartParams {
            EmbedStartParams {
                uv: self.bin.join("uv"),
                repo: self.repo.clone(),
                path_dirs: vec![self.bin.clone()],
                rabbitmq_port: 5999,
                rabbitmq_user: crate::stack::secret::Secret::new("usuario-de-teste"),
                rabbitmq_pass: crate::stack::secret::Secret::new("senha-de-teste-123"),
            }
        }
    }

    fn both_closing(
        mode: &str,
        delay: &str,
        pool_term: Duration,
        embed_term: Duration,
    ) -> BothClosing {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let (bin, repo, data, app) = (
            root.join("bin"),
            root.join("repo"),
            root.join("dados"),
            root.join("app"),
        );
        for d in [&bin, &repo, &data] {
            fs::create_dir_all(d).unwrap();
        }
        fs::write(bin.join("uv"), slow_term_uv(delay)).unwrap();
        fs::set_permissions(bin.join("uv"), fs::Permissions::from_mode(0o755)).unwrap();
        fs::write(bin.join("mode"), mode).unwrap();
        let pool = crate::stack::pool::PoolManager::with_parts(
            Some(app.clone()),
            Arc::new(SystemProc),
            PoolTimings {
                term_wait: pool_term,
                kill_wait: Duration::from_secs(5),
            },
            WorkerPool::stopped(2, 100),
        );
        let embed = EmbedWorkerManager::with_parts(
            Some(app.clone()),
            Arc::new(SystemProc),
            EmbedTimings {
                term_wait: embed_term,
                kill_wait: Duration::from_secs(5),
            },
            EmbedWorker::stopped(),
        );
        BothClosing {
            infra: InfraState::with_managers(pool, embed),
            _tmp: tmp,
            bin,
            app,
            repo,
            data,
        }
    }

    fn wait_both_started(c: &BothClosing) {
        let deadline = Instant::now() + Duration::from_secs(10);
        while Instant::now() < deadline {
            if fs::read_to_string(c.bin.join("runs.txt")).is_ok_and(|t| t.lines().count() == 2) {
                // Dá tempo ao `sh` de instalar o `trap`.
                thread::sleep(Duration::from_millis(400));
                return;
            }
            thread::sleep(Duration::from_millis(20));
        }
        panic!("os workers falsos não iniciaram");
    }

    fn group_is_gone(pgid: i32) -> bool {
        // SAFETY: só testa a existência do grupo.
        let rc = unsafe { libc::killpg(pgid, 0) };
        rc == -1
    }

    #[test]
    fn closing_stops_the_pool_and_the_embed_worker_in_parallel_within_the_ceiling() {
        let c = both_closing(
            "slow",
            "1.5",
            Duration::from_secs(10),
            Duration::from_secs(10),
        );
        c.infra.pool.start(c.pool_params()).unwrap();
        c.infra.embed.start(c.embed_params()).unwrap();
        wait_both_started(&c);
        let (_, pool_pgid) = c.infra.pool.live_ids().unwrap();
        let (_, embed_pgid) = c.infra.embed.live_ids().unwrap();
        let fx = Fx::new();
        assert!(close_work_pending(&fx.ctx, &c.infra));

        let started = Instant::now();
        let report = shutdown_for_close(&c.infra, Duration::from_secs(30), Duration::from_secs(5));
        let elapsed = started.elapsed();
        assert!(!report.timed_out && report.remaining.is_empty());
        // Cada parada leva ~1,6 s: em série seriam ~3,2 s; em paralelo, ~1,6 s.
        assert!(
            elapsed < Duration::from_millis(2800),
            "as paradas não foram paralelas: {elapsed:?}"
        );
        // Nenhum processo sobra e os dois registros foram apagados; a stack não foi tocada.
        assert!(group_is_gone(pool_pgid) && group_is_gone(embed_pgid));
        assert_eq!(c.infra.pool.view().state, WorkerPoolState::Stopped);
        assert_eq!(c.infra.embed.view().state, EmbedWorkerState::Stopped);
        assert!(!c.app.join(crate::stack::pool::RECORD_FILE).exists());
        assert!(!c.app.join(embed_worker::RECORD_FILE).exists());
        assert!(!c.bin.join("docker-calls.log").exists());
    }

    #[test]
    fn closing_with_only_the_embed_worker_active_still_waits_for_it() {
        let c = both_closing(
            "slow",
            "0",
            Duration::from_secs(10),
            Duration::from_secs(10),
        );
        c.infra.embed.start(c.embed_params()).unwrap();
        let deadline = Instant::now() + Duration::from_secs(10);
        while !c.bin.join("runs.txt").exists() && Instant::now() < deadline {
            thread::sleep(Duration::from_millis(20));
        }
        thread::sleep(Duration::from_millis(400));
        let fx = Fx::new();
        assert!(close_work_pending(&fx.ctx, &c.infra));
        let report = shutdown_for_close(&c.infra, Duration::from_secs(30), Duration::from_secs(5));
        assert!(!report.timed_out && report.remaining.is_empty());
        assert_eq!(c.infra.embed.view().state, EmbedWorkerState::Stopped);
        // Parado, sem nada ativo, o fechamento não tem o que esperar.
        assert!(!close_work_pending(&fx.ctx, &c.infra));
    }

    #[test]
    fn closing_respects_the_ceiling_for_a_stubborn_embed_worker_and_keeps_its_record() {
        let c = both_closing(
            "stubborn",
            "0",
            Duration::from_secs(30),
            Duration::from_secs(30),
        );
        c.infra.embed.start(c.embed_params()).unwrap();
        let (pid, pgid) = c.infra.embed.live_ids().unwrap();
        thread::sleep(Duration::from_millis(500));

        let started = Instant::now();
        let report = shutdown_for_close(&c.infra, Duration::from_secs(1), Duration::from_secs(1));
        assert!(started.elapsed() < Duration::from_secs(5));
        assert!(report.timed_out);
        assert_eq!(report.remaining, vec![pid]);
        // O registro continua: a próxima abertura oferece parar ou continuar (FR-007).
        assert!(c.app.join(embed_worker::RECORD_FILE).exists());

        // Limpeza do teste.
        // SAFETY: sinal ao grupo criado por este teste.
        unsafe {
            libc::killpg(pgid, libc::SIGKILL);
        }
        let deadline = Instant::now() + Duration::from_secs(10);
        while c.infra.embed.is_active() && Instant::now() < deadline {
            thread::sleep(Duration::from_millis(50));
        }
    }

    // ---- desktop-index 4.4 e 4.5: modelos de indexação ----

    const IDX_PROBE: &str = "{\"models\":[{\"repo_id\":\"org/embedder\",\"revision\":\"aaaaaaaaaaaaaaaa\",\"bytes\":600},{\"repo_id\":\"org/reranker\",\"revision\":\"bbbbbbbbbbbbbbbb\",\"bytes\":400}],\"total_bytes\":1000}\n";
    const IDX_DOWNLOAD: &str = "Baixando org/embedder (revisão aaaaaaaaaaaa); só os arquivos registrados serão transferidos.\n\
        org/embedder: 3 arquivos conferidos contra o registro de integridade.\n\
        Baixando org/reranker (revisão bbbbbbbbbbbb); só os arquivos registrados serão transferidos.\n\
        org/reranker: 2 arquivos conferidos contra o registro de integridade.\n\
        Os modelos de embeddings estão no cache local e conferidos.\n";

    /// Repositório de teste com um `uv` falso que responde ao programa fixo e ao download.
    fn fx_with_index_repo() -> (Fx, PathBuf, PathBuf) {
        let (mut fx, bin) = fx_with_models_repo(MODELS_MISSING);
        let uv = "#!/bin/sh\nd=$(dirname \"$0\")\necho \"$1 $2 $3 $4 $5 $6 $7\" >> \"$d/uv-calls.log\"\n\
                  case \" $* \" in\n  *\" artigo2md --version \"*) echo artigo2md 0.1; exit 0;;\n  \
                  *\" models status --json \"*) cat \"$d/models.out\"; exit 0;;\n  \
                  *\" python -I -c \"*) cat \"$d/probe.out\"; exit 0;;\n  \
                  *\" embed-worker --download-models \"*)\n    \
                  if [ -e \"$d/hang\" ]; then echo \"Baixando org/embedder (revisão aaaaaaaaaaaa); só os arquivos registrados serão transferidos.\"; \
                  while :; do sleep 0.1; done; fi\n    \
                  cat \"$d/download.out\"; exit $(cat \"$d/download.code\" 2>/dev/null || echo 0);;\nesac\nexit 99\n";
        fs::write(bin.join("uv"), uv).unwrap();
        fs::write(bin.join("probe.out"), IDX_PROBE).unwrap();
        fs::write(bin.join("download.out"), IDX_DOWNLOAD).unwrap();
        let app = fx.root.join("appdata-index");
        fx.infra = InfraState::with_record_dir(app.clone());
        (fx, bin, app)
    }

    fn download_calls(bin: &Path) -> usize {
        fs::read_to_string(bin.join("uv-calls.log"))
            .unwrap_or_default()
            .lines()
            .filter(|l| l.ends_with("--download-models"))
            .count()
    }

    #[test]
    fn pending_index_models_refuse_the_start_before_the_operation_check_and_launch_nothing() {
        let (fx, bin, app) = fx_with_index_repo();
        let repo = fx.root.join("repo");
        let located = fx.ctx.located();
        let env = IndexModelsEnv::from_located(&located, &repo);
        let operation_checked = Cell::new(false);
        let err = check_embed_start_preconditions(&EmbedStartChecks {
            repo: &|| Ok(()),
            stack: &|| Ok(()),
            index_models: &|| check_index_models_ready(Some(&app), env.as_ref()),
            operation_idle: &|| {
                operation_checked.set(true);
                Ok(())
            },
        })
        .unwrap_err();
        assert_eq!(err.code, ErrorCode::IndexModelsMissing);
        assert!(!operation_checked.get(), "a de operação em curso vem depois");
        // Nenhum worker, nenhum download: o `uv` só leu o registro de integridade.
        assert_eq!(fx.infra.embed.view().state, EmbedWorkerState::Stopped);
        assert!(fx.infra.embed.live_ids().is_none());
        let calls = fs::read_to_string(bin.join("uv-calls.log")).unwrap_or_default();
        assert!(!calls.contains("embed-worker"), "chamadas: {calls}");
        assert_eq!(download_calls(&bin), 0);
        assert!(!app.join(index_models::RECORD_FILE).exists());
    }

    #[test]
    fn index_models_ready_needs_a_matching_record_and_never_downloads() {
        let (fx, bin, app) = fx_with_index_repo();
        let repo = fx.root.join("repo");
        let located = fx.ctx.located();
        let env = IndexModelsEnv::from_located(&located, &repo).unwrap();
        // Sem repositório, sem pasta de dados ou sem registro: ausente.
        for (dir, env) in [(None, Some(&env)), (Some(app.as_path()), None), (Some(app.as_path()), Some(&env))] {
            assert_eq!(
                check_index_models_ready(dir, env).unwrap_err().code,
                ErrorCode::IndexModelsMissing
            );
        }
        // Registro igual ao registro de integridade atual: pronto.
        let pin = |repo_id: &str, revision: &str| index_models::ModelPin {
            repo_id: repo_id.to_string(),
            revision: revision.to_string(),
        };
        let record = |rev_b: &str| index_models::IndexModelsRecord {
            schema_version: 1,
            completed_at: "2026-12-10T10:00:00Z".to_string(),
            repo_path: repo.to_string_lossy().into_owned(),
            models: vec![pin("org/embedder", "aaaaaaaaaaaaaaaa"), pin("org/reranker", rev_b)],
        };
        index_models::write_record(&app, &record("bbbbbbbbbbbbbbbb")).unwrap();
        assert!(check_index_models_ready(Some(&app), Some(&env)).is_ok());
        // Revisão diferente: ausente de novo.
        index_models::write_record(&app, &record("cccccccccccccccc")).unwrap();
        assert_eq!(
            check_index_models_ready(Some(&app), Some(&env)).unwrap_err().code,
            ErrorCode::IndexModelsMissing
        );
        // Registro de integridade ilegível: não dá para confirmar, recusa.
        index_models::write_record(&app, &record("bbbbbbbbbbbbbbbb")).unwrap();
        fs::write(bin.join("probe.out"), "lixo\n").unwrap();
        assert_eq!(
            check_index_models_ready(Some(&app), Some(&env)).unwrap_err().code,
            ErrorCode::IndexModelsMissing
        );
        assert_eq!(download_calls(&bin), 0);
    }

    #[test]
    fn prepare_index_models_downloads_once_records_and_reopening_asks_nothing() {
        let (fx, bin, app) = fx_with_index_repo();
        let accept = Fixed(true, Cell::new(0));
        let step = prepare_index_models(&fx.ctx, &fx.infra, &accept).unwrap();
        assert_eq!(step.step, StepKind::IndexModels);
        assert_eq!(step.state, StepState::Done);
        assert_eq!(accept.1.get(), 1, "um diálogo nativo");
        assert_eq!(download_calls(&bin), 1);
        // O retrato guarda a etapa pronta e a operação terminou com sucesso.
        assert_eq!(fx.infra.index_models_step().state, StepState::Done);
        assert!(!fx.infra.operation_active(OperationKind::PrepareIndexModels));
        // Reabertura: recalcula pelo registro, sem baixar de novo, e o worker pode iniciar.
        let env = IndexModelsEnv::from_located(&fx.ctx.located(), &fx.root.join("repo")).unwrap();
        assert!(check_index_models_ready(Some(&app), Some(&env)).is_ok());
        assert_eq!(download_calls(&bin), 1);
    }

    #[test]
    fn prepare_index_models_without_the_dialog_confirmation_launches_nothing() {
        let (fx, bin, app) = fx_with_index_repo();
        let decline = Fixed(false, Cell::new(0));
        let err = prepare_index_models(&fx.ctx, &fx.infra, &decline).unwrap_err();
        assert_eq!(err.code, ErrorCode::ConfirmationRequired);
        assert_eq!(download_calls(&bin), 0);
        assert!(!app.join(index_models::RECORD_FILE).exists());
        assert!(!fx.infra.operation_active(OperationKind::PrepareIndexModels));
    }

    #[test]
    fn prepare_index_models_is_not_refused_by_an_active_embed_worker() {
        let (fx, bin, _app) = fx_with_index_repo();
        let mut view = EmbedWorker::stopped();
        view.state = EmbedWorkerState::Running;
        fx.infra.embed.set_view(view);
        let step = prepare_index_models(&fx.ctx, &fx.infra, &Fixed(true, Cell::new(0))).unwrap();
        assert_eq!(step.state, StepState::Done);
        assert_eq!(download_calls(&bin), 1);
        // O worker em execução continua como estava.
        assert_eq!(fx.infra.embed.view().state, EmbedWorkerState::Running);
    }

    #[test]
    fn prepare_index_models_is_refused_during_another_download_or_in_the_other_instance() {
        let (fx, bin, _app) = fx_with_index_repo();
        let held = fx.ctx.gate.begin(OperationKind::PrepareModels).unwrap();
        assert_eq!(
            prepare_index_models(&fx.ctx, &fx.infra, &Fixed(true, Cell::new(0)))
                .unwrap_err()
                .code,
            ErrorCode::OperationInProgress
        );
        drop(held);
        assert_eq!(download_calls(&bin), 0);
        let other = Fx::with_lock(true);
        assert_eq!(
            prepare_index_models(&other.ctx, &other.infra, &Fixed(true, Cell::new(0)))
                .unwrap_err()
                .code,
            ErrorCode::AnotherInstance
        );
    }

    #[test]
    fn prepare_index_models_with_an_invalid_repository_is_refused_before_any_process() {
        let fx = Fx::new();
        let accept = Fixed(true, Cell::new(0));
        let err = prepare_index_models(&fx.ctx, &fx.infra, &accept).unwrap_err();
        assert_eq!(err.code, ErrorCode::RepoInvalid);
        assert_eq!(accept.1.get(), 0);
    }

    #[test]
    fn a_failed_download_shows_failed_in_the_snapshot_step_and_never_records() {
        let (fx, bin, app) = fx_with_index_repo();
        fs::write(bin.join("download.out"), "").unwrap();
        fs::write(bin.join("download.code"), "130").unwrap();
        let err = prepare_index_models(&fx.ctx, &fx.infra, &Fixed(true, Cell::new(0))).unwrap_err();
        assert_eq!(err.code, ErrorCode::DownloadFailed);
        let step = fx.infra.index_models_step();
        assert_eq!(step.state, StepState::Failed);
        assert_eq!(step.failure, Some(DownloadFailure::Interrupted));
        assert!(!app.join(index_models::RECORD_FILE).exists());
        let result = fx
            .infra
            .snapshot()
            .map(|s| s.operations)
            .unwrap_or_default();
        assert!(result.iter().all(|o| o.kind != OperationKind::PrepareIndexModels || o.result.is_some()));
    }

    #[test]
    fn closing_the_app_during_the_download_ends_the_group_and_records_nothing() {
        let (fx, bin, app) = fx_with_index_repo();
        fs::write(bin.join("hang"), "").unwrap();
        let fx = Arc::new(fx);
        let runner = {
            let fx = Arc::clone(&fx);
            thread::spawn(move || {
                prepare_index_models(&fx.ctx, &fx.infra, &Fixed(true, Cell::new(0)))
            })
        };
        let deadline = Instant::now() + Duration::from_secs(15);
        // O grupo do programa fixo (que termina sozinho) não conta: espera o do download.
        while (download_calls(&bin) == 0 || fx.infra.groups.is_empty()) && Instant::now() < deadline
        {
            thread::sleep(Duration::from_millis(25));
        }
        assert_eq!(fx.infra.groups.ids().len(), 1, "o grupo do download está registrado");
        fx.infra.groups.terminate_all(Duration::from_secs(5));
        let err = runner.join().unwrap().unwrap_err();
        assert_eq!(err.code, ErrorCode::DownloadFailed);
        assert!(fx.infra.groups.is_empty());
        assert!(!app.join(index_models::RECORD_FILE).exists());
        assert_eq!(fx.infra.index_models_step().state, StepState::Failed);
    }
}
