//! Ligar e desligar o túnel (feature `desktop-sharing`, FR-002 a FR-005; research D4).
//!
//! Só aqui o app fala do perfil `tunnel` do Compose: nenhum outro módulo o nomeia, então nenhum outro
//! caminho (abrir o app, iniciar a infraestrutura, reabrir) consegue subir o `cloudflared` (FR-003; teste
//! `only_this_module_names_the_tunnel_profile_so_nothing_else_can_start_it`). Ligar exige a confirmação
//! explícita do aviso de privacidade (FR-002), recebida do chamador e conferida antes de qualquer outra
//! coisa; as demais pré-condições vêm na ordem do contrato e nenhuma executa o `up` em falha.
//!
//! Nenhum comando recebe o token do túnel, nem o caminho do arquivo dele, por argumento ou variável de
//! ambiente (FR-009): o Compose monta o arquivo indicado em `ARTIGO2MD_TUNNEL_TOKEN_FILE` do `stack/.env`.
//! Este módulo só relê esse caminho do `.env` para revalidá-lo a cada ligação e nunca abre o conteúdo.
//!
//! Estas funções são o núcleo da operação (testado com `docker` falso); o comando Tauri que as chama, o
//! retrato com o estado `starting` e a mensagem para a interface vêm nas tarefas 3.3 e 3.7.

use std::path::Path;
use std::thread;
use std::time::{Duration, Instant};

use crate::error::{AppError, AppResult, ErrorCode};
use crate::sharing::token_file::TokenFileStatus;
use crate::sharing::{
    evaluate, ProbeOutcome, TunnelConfig, TunnelReason, TunnelState, TunnelStatus,
};
use crate::stack::clock;
use crate::stack::env_file::{self, KEY_TUNNEL_TOKEN_FILE};
use crate::stack::exec::{self, ExecOutcome, Stream};
use crate::stack::instance_lock::{InstanceGate, OperationKind};
use crate::stack::lifecycle::{self, LifecycleOutcome, Reporter};
use crate::stack::repo::RepoCheck;
use crate::stack::runtime::{DockerEnv, RuntimeReport};
use crate::stack::secret::Masker;

/// Tempo máximo da sondagem (`contracts/external-processes.md`, como `health.rs`).
pub const PROBE_TIMEOUT: Duration = Duration::from_secs(3);
/// Tempo máximo do `up` `[PROPOSTA]`: o mesmo teto do `--wait-timeout` de `stack/up.sh`.
pub const UP_TIMEOUT: Duration = Duration::from_secs(120);
/// Tempo máximo do `stop` `[PROPOSTA]` (tarefa 3.1.3).
pub const STOP_TIMEOUT: Duration = Duration::from_secs(30);
/// Espera pelo `cloudflared` em `running` depois do `up` `[PROPOSTA]` (research D4).
pub const WAIT_RUNNING: Duration = Duration::from_secs(15);
/// Intervalo entre as sondagens dessa espera.
pub const POLL_INTERVAL: Duration = Duration::from_millis(500);

/// Tempos da operação; o teste usa valores curtos.
#[derive(Debug, Clone, Copy)]
pub struct TunnelTimings {
    pub probe: Duration,
    pub up: Duration,
    pub stop: Duration,
    pub wait_running: Duration,
    pub poll_interval: Duration,
}

impl Default for TunnelTimings {
    fn default() -> Self {
        Self {
            probe: PROBE_TIMEOUT,
            up: UP_TIMEOUT,
            stop: STOP_TIMEOUT,
            wait_running: WAIT_RUNNING,
            poll_interval: POLL_INTERVAL,
        }
    }
}

/// Verificações frescas que o chamador faz antes (as mesmas de `stack::ops`): diagnóstico do runtime, do
/// repositório e o ambiente do Docker (`None` se não foi possível montá-lo).
pub struct TunnelContext<'a> {
    pub runtime: &'a RuntimeReport,
    pub repo: &'a RepoCheck,
    pub docker: Option<&'a DockerEnv>,
    pub home: &'a Path,
}

/// Sondagem do estado (`--profile tunnel ps --all --format json`, research D2). Sempre devolve um
/// estado: falha do comando, tempo esgotado ou saída ilegível viram `problem`/`probeFailed`, nunca `on`.
pub fn probe(env: &DockerEnv, timeout: Duration, config: TunnelConfig) -> TunnelStatus {
    let spec =
        env.compose_spec(timeout)
            .args(["--profile", "tunnel", "ps", "--all", "--format", "json"]);
    let text = match exec::run_collect(spec, &Masker::new()) {
        Ok((outcome, lines)) if outcome.success() => Some(
            lines
                .iter()
                .filter(|l| l.stream == Stream::Stdout)
                .map(|l| l.text.as_str())
                .collect::<Vec<_>>()
                .join("\n"),
        ),
        _ => None,
    };
    let outcome = match &text {
        Some(t) => ProbeOutcome::Output(t),
        None => ProbeOutcome::Failed,
    };
    evaluate(true, outcome, config, Some(clock::now_iso8601()))
}

/// O `cloudflared` está `running` na sondagem.
pub fn is_container_running(status: &TunnelStatus) -> bool {
    status
        .container_state
        .as_deref()
        .is_some_and(|s| s.eq_ignore_ascii_case("running"))
}

/// O que a sondagem da saída do app sabe do `cloudflared` (FR-013; dec-054, resposta do operador em dec-077).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TunnelPresence {
    /// `cloudflared` em execução.
    Running,
    /// Confirmado que não há nada ligado a perguntar (parado, pausado, sem contêiner), ou não há como sondar
    /// (sem runtime pronto, sem repositório válido, segunda instância).
    Absent,
    /// A sondagem rodou com o runtime pronto mas falhou ou veio ilegível: o túnel pode estar ligado.
    Unconfirmed,
}

/// Classifica uma sondagem para a saída do app: só uma falha de sondagem (`probeFailed`) é `Unconfirmed`.
pub fn presence(status: &TunnelStatus) -> TunnelPresence {
    if is_container_running(status) {
        TunnelPresence::Running
    } else if status.reason == Some(TunnelReason::ProbeFailed) {
        TunnelPresence::Unconfirmed
    } else {
        TunnelPresence::Absent
    }
}

/// O contêiner terminou (não vai passar a `running` sozinho).
fn is_container_finished(status: &TunnelStatus) -> bool {
    status
        .container_state
        .as_deref()
        .is_some_and(|s| s.eq_ignore_ascii_case("exited") || s.eq_ignore_ascii_case("dead"))
}

fn describe(outcome: &ExecOutcome, what: &str) -> String {
    if outcome.timed_out {
        format!("{what} excedeu o tempo máximo")
    } else if let Some(signal) = outcome.signal {
        format!("{what} terminou pelo sinal {signal}")
    } else {
        format!("{what} saiu com código {}", outcome.code.unwrap_or(-1))
    }
}

/// Máscara dos segredos do `.env` (senhas da stack) para as linhas que o Docker devolve; ilegível = vazia.
fn masker_for(env: &DockerEnv) -> Masker {
    let mut masker = Masker::new();
    if let Ok(Some(parsed)) = env_file::load(&env_file::env_path(&env.repo)) {
        parsed.register_secrets(&mut masker);
    }
    masker
}

/// Roda um subcomando do Compose com o perfil do túnel, repassando as linhas (já mascaradas) ao
/// `reporter`. Falha ao iniciar o processo, tempo esgotado ou código diferente de zero viram `code`.
fn run_profile_command(
    env: &DockerEnv,
    timeout: Duration,
    args: &[&str],
    what: &str,
    code: ErrorCode,
    masker: &Masker,
    reporter: &mut dyn Reporter,
) -> AppResult<()> {
    let spec = env
        .compose_spec(timeout)
        .arg("--profile")
        .arg("tunnel")
        .args(args);
    let outcome = exec::run(spec, masker, |line| reporter.line(line.text)).map_err(|e| {
        AppError::new(
            code,
            format!("{what} não pôde ser executado ({:?})", e.code),
        )
    })?;
    if outcome.success() {
        Ok(())
    } else {
        Err(AppError::new(code, describe(&outcome, what)))
    }
}

/// Liga o túnel (`tunnel_start`, contracts/tauri-commands.md). Ordem das pré-condições, nada executado se
/// uma falhar: confirmação do aviso; gate livre; runtime `ready`; repositório ok; arquivo do token
/// revalidado agora; gateway `running`+`healthy` (sondagem). Já ligado devolve `alreadyInState` sem `up`.
pub fn start_tunnel(
    gate: &InstanceGate,
    privacy_notice_confirmed: bool,
    ctx: &TunnelContext<'_>,
    timings: &TunnelTimings,
    reporter: &mut dyn Reporter,
) -> AppResult<LifecycleOutcome> {
    if !privacy_notice_confirmed {
        return Err(AppError::new(
            ErrorCode::ConfirmationRequired,
            "o aviso de privacidade do túnel não foi confirmado",
        ));
    }
    let _guard = gate.begin(OperationKind::StartTunnel)?;
    start_checked(ctx, timings, reporter)
}

/// Núcleo do ligar, sem gate nem confirmação (quem chama já os cumpriu): é o que `stack::ops::start_tunnel`
/// executa dentro da própria operação registrada no retrato (`starting`, FR-001).
pub fn start_checked(
    ctx: &TunnelContext<'_>,
    timings: &TunnelTimings,
    reporter: &mut dyn Reporter,
) -> AppResult<LifecycleOutcome> {
    lifecycle::check_stop_preconditions(ctx.runtime, ctx.repo)?;
    let env = ctx
        .docker
        .ok_or_else(|| AppError::new(ErrorCode::DockerNotReady, "o Docker não está pronto"))?;

    // O caminho validado é o mesmo que o Compose vai ler: vem da linha do próprio `.env`.
    let env_text = env_file::load(&env_file::env_path(&env.repo))?;
    // FR-043 / R7: com `COMPOSE_PROFILES` no `.env` o `cloudflared` subiria por outro caminho, sem o aviso.
    if env_text
        .as_ref()
        .is_some_and(|e| e.has(env_file::KEY_COMPOSE_PROFILES))
    {
        return Err(AppError::new(
            ErrorCode::ComposeProfilesSet,
            "stack/.env tem COMPOSE_PROFILES; o túnel não foi ligado",
        ));
    }
    let registered = env_text
        .as_ref()
        .and_then(|e| e.plain(KEY_TUNNEL_TOKEN_FILE))
        .map(str::to_string);
    let config = TunnelConfig::from_registered(registered.as_deref(), ctx.home, Some(&env.repo));
    match config.status {
        TokenFileStatus::Ok => {}
        TokenFileStatus::NotConfigured => {
            return Err(AppError::new(
                ErrorCode::TunnelNotConfigured,
                "o arquivo do token do túnel não está configurado",
            ))
        }
        _ => {
            return Err(AppError::new(
                ErrorCode::TunnelTokenFileInvalid,
                "o arquivo do token do túnel não passou na validação",
            ))
        }
    }

    let before = probe(env, timings.probe, config);
    if before.state == TunnelState::On {
        return Ok(LifecycleOutcome {
            already_in_state: true,
        });
    }
    if before.reason == Some(TunnelReason::ProbeFailed) {
        return Err(AppError::new(
            ErrorCode::DockerUnavailable,
            "a sondagem do estado do túnel falhou",
        ));
    }
    if before.gateway_healthy != Some(true) {
        return Err(AppError::new(
            ErrorCode::GatewayUnhealthy,
            "o gateway não está em execução e saudável",
        ));
    }

    run_profile_command(
        env,
        timings.up,
        &["up", "--detach", "cloudflared"],
        "docker compose up do túnel",
        ErrorCode::TunnelStartFailed,
        &masker_for(env),
        reporter,
    )?;
    wait_until_running(env, timings, &before.config)?;
    Ok(LifecycleOutcome {
        already_in_state: false,
    })
}

/// Espera o `cloudflared` em `running`; falha se ele terminar antes ou se o prazo esgotar. Uma sondagem
/// que falha no meio da espera não decide nada: segue até o prazo (nunca se afirma "ligado" sem `running`).
fn wait_until_running(
    env: &DockerEnv,
    timings: &TunnelTimings,
    config: &TunnelConfig,
) -> AppResult<()> {
    let deadline = Instant::now() + timings.wait_running;
    loop {
        let status = probe(env, timings.probe, config.clone());
        if is_container_running(&status) {
            return Ok(());
        }
        if is_container_finished(&status) {
            return Err(AppError::new(
                ErrorCode::TunnelStartFailed,
                "o cloudflared terminou antes de ficar em execução",
            ));
        }
        if Instant::now() >= deadline {
            return Err(AppError::new(
                ErrorCode::TunnelStartFailed,
                "o cloudflared não ficou em execução a tempo",
            ));
        }
        thread::sleep(timings.poll_interval);
    }
}

/// Desliga o túnel (`tunnel_stop`). Exige o gate livre, o runtime `ready` e o repositório ok; **não** exige
/// a API, o gateway nem o arquivo do token (FR-004). Já desligado devolve `alreadyInState` sem `stop`;
/// uma sondagem que falha não impede a tentativa de desligar. Depois do `stop`, um `cloudflared` ainda em
/// execução é falha (nunca sucesso silencioso).
pub fn stop_tunnel(
    gate: &InstanceGate,
    ctx: &TunnelContext<'_>,
    timings: &TunnelTimings,
    reporter: &mut dyn Reporter,
) -> AppResult<LifecycleOutcome> {
    let _guard = gate.begin(OperationKind::StopTunnel)?;
    lifecycle::check_stop_preconditions(ctx.runtime, ctx.repo)?;
    let env = ctx
        .docker
        .ok_or_else(|| AppError::new(ErrorCode::DockerNotReady, "o Docker não está pronto"))?;
    stop_cloudflared(env, timings, reporter)
}

/// Núcleo do desligar, sem gate nem pré-condições (quem chama já as cumpriu): é o que "Parar
/// infraestrutura" executa antes do `down.sh`, dentro da própria operação (FR-006, research D10). Já
/// desligado devolve `alreadyInState` sem `stop`; sondagem ilegível não impede a tentativa; depois do
/// `stop`, `cloudflared` ainda em execução é `tunnelStopFailed`.
pub fn stop_cloudflared(
    env: &DockerEnv,
    timings: &TunnelTimings,
    reporter: &mut dyn Reporter,
) -> AppResult<LifecycleOutcome> {
    let before = probe(env, timings.probe, TunnelConfig::not_configured());
    let probe_failed = before.reason == Some(TunnelReason::ProbeFailed);
    let already_off =
        !probe_failed && (before.container_state.is_none() || is_container_finished(&before));
    if already_off {
        return Ok(LifecycleOutcome {
            already_in_state: true,
        });
    }

    run_profile_command(
        env,
        timings.stop,
        &["stop", "cloudflared"],
        "docker compose stop do túnel",
        ErrorCode::TunnelStopFailed,
        &masker_for(env),
        reporter,
    )?;
    let after = probe(env, timings.probe, TunnelConfig::not_configured());
    if is_container_running(&after) {
        return Err(AppError::new(
            ErrorCode::TunnelStopFailed,
            "o cloudflared continua em execução depois do stop",
        ));
    }
    Ok(LifecycleOutcome {
        already_in_state: false,
    })
}

/// Entre aspas simples POSIX; um `'` interno vira `'\''`.
fn shell_quote(value: &str) -> String {
    format!("'{}'", value.replace('\'', "'\\''"))
}

/// Texto do comando manual de desligar (research D5, `tunnel_manual_stop_command`): derivado de
/// `StackSettings.repo_path` e de `DockerEnv.context`, com caminhos absolutos entre aspas simples POSIX,
/// para funcionar de qualquer pasta do terminal. Sem contexto conhecido (`None` ou vazio) o trecho
/// `--context` é omitido. Sem repositório conhecido e absoluto não há comando (`None`). Só devolve
/// texto: o app nunca o executa.
pub fn manual_stop_command(repo_path: Option<&str>, context: Option<&str>) -> Option<String> {
    let repo = repo_path.filter(|r| !r.is_empty() && Path::new(r).is_absolute())?;
    let repo = repo.trim_end_matches('/');
    let stack = format!("{repo}/stack");
    let context = context
        .filter(|c| !c.is_empty())
        .map(|c| format!(" --context {}", shell_quote(c)))
        .unwrap_or_default();
    Some(format!(
        "docker{context} compose --project-directory {} --env-file {} -f {} --profile tunnel stop cloudflared",
        shell_quote(&stack),
        shell_quote(&format!("{stack}/.env")),
        shell_quote(&format!("{stack}/compose.yaml")),
    ))
}

#[cfg(test)]
mod tests {
    //! `docker` falso em script: cada chamada é registrada em `calls.log` (argumentos) e `env.log`
    //! (variáveis de ambiente); a sondagem `ps` devolve `ps.out` (ou o próximo arquivo de `queue/`) e
    //! `up`/`stop` trocam a saída da sondagem pelo que o teste preparou. Nada aqui toca o Docker real.
    use super::*;
    use crate::error::ErrorCode;
    use crate::stack::instance_lock::{self, LockOutcome, OperationKind};
    use crate::stack::repo::RepoStatus;
    use crate::stack::runtime::{RuntimeEntry, RuntimeKind, RuntimeOverall, RuntimeState};
    use crate::stack::secret::Masked;
    use std::fs;
    use std::os::unix::fs::PermissionsExt;
    use std::path::PathBuf;
    use std::time::Instant;

    const FAKE_DOCKER: &str = r#"#!/bin/sh
d=$(dirname "$0")
{ for a in "$@"; do printf '[%s]' "$a"; done; echo; } >> "$d/calls.log"
env >> "$d/env.log"
sub=""
for a in "$@"; do case "$a" in ps|up|stop) sub="$a";; esac; done
case "$sub" in
  ps)
    if [ -e "$d/ps.fail" ]; then echo "falha da sondagem" >&2; exit 1; fi
    q=$(ls "$d/queue" 2>/dev/null | sort | head -n 1)
    if [ -n "$q" ]; then cat "$d/queue/$q"; rm -f "$d/queue/$q"; else cat "$d/ps.out" 2>/dev/null; fi
    exit 0;;
  up)
    if [ -e "$d/up.fail" ]; then echo "erro ao subir" >&2; exit 1; fi
    [ -e "$d/after-up.out" ] && cp "$d/after-up.out" "$d/ps.out"
    if [ -d "$d/queue-after-up" ]; then rm -rf "$d/queue"; mv "$d/queue-after-up" "$d/queue"; fi
    echo "Container started"; exit 0;;
  stop)
    [ -e "$d/stop.sleep" ] && sleep 30
    if [ -e "$d/stop.fail" ]; then echo "erro ao parar" >&2; exit 1; fi
    [ -e "$d/after-stop.out" ] && cp "$d/after-stop.out" "$d/ps.out"
    echo "Container stopped"; exit 0;;
esac
exit 99
"#;

    const TOKEN_MARKER: &str = "MARCADOR-SECRETO-DO-TOKEN-DO-TUNEL-0123456789";

    #[derive(Default)]
    struct Rec {
        lines: Vec<String>,
    }

    impl Reporter for Rec {
        fn stage(&mut self, _stage: crate::stack::lifecycle::OperationStage) {}
        fn line(&mut self, line: Masked) {
            self.lines.push(line.as_str().to_string());
        }
    }

    struct Fx {
        _tmp: tempfile::TempDir,
        home: PathBuf,
        bin: PathBuf,
        token: PathBuf,
        docker: DockerEnv,
        gate: InstanceGate,
        runtime: RuntimeReport,
        repo_check: RepoCheck,
    }

    fn timings() -> TunnelTimings {
        TunnelTimings {
            probe: Duration::from_secs(5),
            up: Duration::from_secs(5),
            stop: Duration::from_secs(5),
            wait_running: Duration::from_millis(600),
            poll_interval: Duration::from_millis(10),
        }
    }

    fn script(path: &Path, body: &str) {
        fs::write(path, body).unwrap();
        fs::set_permissions(path, fs::Permissions::from_mode(0o755)).unwrap();
    }

    fn report(overall: RuntimeOverall) -> RuntimeReport {
        let ready = overall == RuntimeOverall::Ready;
        RuntimeReport {
            runtimes: RuntimeKind::ALL
                .iter()
                .map(|k| RuntimeEntry {
                    kind: *k,
                    state: if ready && *k == RuntimeKind::Orbstack {
                        RuntimeState::Running
                    } else {
                        RuntimeState::NotInstalled
                    },
                    context: (*k == RuntimeKind::Orbstack).then(|| "orbstack".to_string()),
                })
                .collect(),
            in_use: Some(RuntimeKind::Orbstack),
            overall,
            docker_path: None,
            checked_at: "2026-01-01T00:00:00Z".to_string(),
        }
    }

    fn repo_check(status: RepoStatus) -> RepoCheck {
        RepoCheck {
            status,
            uv_path: None,
            missing: Vec::new(),
        }
    }

    fn line(service: &str, state: &str, health: &str) -> String {
        format!(r#"{{"Service":"{service}","State":"{state}","Health":"{health}"}}"#)
    }

    /// Saída de `ps` com o gateway saudável e, opcionalmente, o `cloudflared` no estado dado.
    fn ps(cloudflared: Option<&str>) -> String {
        let mut out = line("gateway", "running", "healthy");
        if let Some(state) = cloudflared {
            out.push('\n');
            out.push_str(&line("cloudflared", state, ""));
        }
        out.push('\n');
        out
    }

    impl Fx {
        fn new() -> Fx {
            let tmp = tempfile::tempdir().unwrap();
            let root = fs::canonicalize(tmp.path()).unwrap();
            let home = root.join("home");
            // Pasta com espaço: os argumentos têm de chegar intactos.
            let repo = home.join("repo com espaço");
            let stack = repo.join("stack");
            let bin = root.join("bin");
            let secrets = home.join("segredos");
            for d in [&stack, &bin, &secrets] {
                fs::create_dir_all(d).unwrap();
            }
            script(&bin.join("docker"), FAKE_DOCKER);
            let token = secrets.join("token");
            fs::write(&token, TOKEN_MARKER).unwrap();
            fs::set_permissions(&token, fs::Permissions::from_mode(0o600)).unwrap();
            let lock = instance_lock::acquire(&root.join("appdata")).unwrap();
            let fx = Fx {
                docker: DockerEnv {
                    docker: bin.join("docker"),
                    context: "desktop-linux".to_string(),
                    path_dirs: vec![bin.clone()],
                    repo,
                },
                gate: InstanceGate::new(lock),
                runtime: report(RuntimeOverall::Ready),
                repo_check: repo_check(RepoStatus::Ok),
                _tmp: tmp,
                home,
                bin,
                token,
            };
            fx.write_env(Some(&fx.token));
            fx.set("ps.out", &ps(None));
            fx
        }

        fn write_env(&self, token_file: Option<&Path>) {
            let mut text = String::from("ARTIGO2MD_API_PORT=8778\nPOSTGRES_USER=artigo2md\n");
            if let Some(path) = token_file {
                text.push_str(&format!("ARTIGO2MD_TUNNEL_TOKEN_FILE={}\n", path.display()));
            }
            let path = self.docker.repo.join("stack/.env");
            fs::write(&path, text).unwrap();
            fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
        }

        fn set(&self, name: &str, text: &str) {
            fs::write(self.bin.join(name), text).unwrap();
        }

        fn flag(&self, name: &str) {
            fs::write(self.bin.join(name), "").unwrap();
        }

        fn queue(&self, dir: &str, items: &[String]) {
            let d = self.bin.join(dir);
            fs::create_dir_all(&d).unwrap();
            for (i, item) in items.iter().enumerate() {
                fs::write(d.join(format!("{}", i + 1)), item).unwrap();
            }
        }

        fn calls(&self) -> Vec<String> {
            fs::read_to_string(self.bin.join("calls.log"))
                .unwrap_or_default()
                .lines()
                .map(str::to_string)
                .collect()
        }

        fn calls_of(&self, sub: &str) -> Vec<String> {
            self.calls()
                .into_iter()
                .filter(|c| c.contains(&format!("[{sub}]")))
                .collect()
        }

        fn ctx(&self) -> TunnelContext<'_> {
            TunnelContext {
                runtime: &self.runtime,
                repo: &self.repo_check,
                docker: Some(&self.docker),
                home: &self.home,
            }
        }

        fn start(&self) -> AppResult<LifecycleOutcome> {
            self.start_with(true)
        }

        fn start_with(&self, confirmed: bool) -> AppResult<LifecycleOutcome> {
            start_tunnel(
                &self.gate,
                confirmed,
                &self.ctx(),
                &timings(),
                &mut Rec::default(),
            )
        }

        fn stop(&self) -> AppResult<LifecycleOutcome> {
            stop_tunnel(&self.gate, &self.ctx(), &timings(), &mut Rec::default())
        }
    }

    fn code<T: std::fmt::Debug>(r: AppResult<T>) -> ErrorCode {
        r.unwrap_err().code
    }

    // ── ligar: pré-condições, na ordem, sem executar nada em falha ────────────────────────────

    #[test]
    fn start_without_explicit_confirmation_is_refused_with_zero_calls() {
        let fx = Fx::new();
        assert_eq!(code(fx.start_with(false)), ErrorCode::ConfirmationRequired);
        assert!(fx.calls().is_empty());
        // Nada ficou reservado: uma operação seguinte começa normalmente.
        assert!(fx.gate.begin(OperationKind::StartTunnel).is_ok());
    }

    #[test]
    fn confirmation_comes_before_every_other_precondition() {
        let mut fx = Fx::new();
        fx.runtime = report(RuntimeOverall::Stopped);
        fx.repo_check = repo_check(RepoStatus::NotSet);
        fx.write_env(None);
        assert_eq!(code(fx.start_with(false)), ErrorCode::ConfirmationRequired);
        assert!(fx.calls().is_empty());
    }

    #[test]
    fn start_is_refused_while_the_env_has_a_compose_profiles_line_with_zero_calls() {
        // FR-043 / R7: nenhuma chamada ao Docker; o aviso de privacidade continua sendo a única porta.
        for line in ["COMPOSE_PROFILES=tunnel", "export COMPOSE_PROFILES=tunnel"] {
            let fx = Fx::new();
            let env = fx.docker.repo.join("stack/.env");
            let mut text = fs::read_to_string(&env).unwrap();
            text.push_str(&format!("{line}\n"));
            fs::write(&env, text).unwrap();
            assert_eq!(code(fx.start()), ErrorCode::ComposeProfilesSet, "{line}");
            assert!(fx.calls().is_empty(), "{line}");
        }
    }

    #[test]
    fn start_is_refused_while_another_lifecycle_operation_runs() {
        let fx = Fx::new();
        let _busy = fx.gate.begin(OperationKind::StartStack).unwrap();
        assert_eq!(code(fx.start()), ErrorCode::OperationInProgress);
        assert!(fx.calls().is_empty());
    }

    #[test]
    fn start_in_a_read_only_instance_is_another_instance() {
        let tmp = tempfile::tempdir().unwrap();
        let first = instance_lock::acquire(tmp.path()).unwrap();
        assert!(matches!(first, LockOutcome::Acquired(_)));
        let second = instance_lock::acquire(tmp.path()).unwrap();
        assert!(matches!(second, LockOutcome::Busy));
        let fx = Fx::new();
        let gate = InstanceGate::new(second);
        let r = start_tunnel(&gate, true, &fx.ctx(), &timings(), &mut Rec::default());
        assert_eq!(code(r), ErrorCode::AnotherInstance);
        assert!(fx.calls().is_empty());
    }

    #[test]
    fn gate_is_checked_before_runtime_repo_token_and_gateway() {
        let mut fx = Fx::new();
        fx.runtime = report(RuntimeOverall::Stopped);
        fx.repo_check = repo_check(RepoStatus::NotSet);
        let _busy = fx.gate.begin(OperationKind::StopStack).unwrap();
        assert_eq!(code(fx.start()), ErrorCode::OperationInProgress);
        assert!(fx.calls().is_empty());
    }

    #[test]
    fn runtime_is_checked_before_repo_token_and_gateway() {
        let mut fx = Fx::new();
        fx.runtime = report(RuntimeOverall::Stopped);
        fx.repo_check = repo_check(RepoStatus::NotSet);
        fx.write_env(None);
        assert_eq!(code(fx.start()), ErrorCode::DockerNotReady);
        assert!(fx.calls().is_empty());
        fx.runtime = report(RuntimeOverall::DockerUntrusted);
        assert_eq!(code(fx.start()), ErrorCode::DockerNotReady);
        assert!(fx.calls().is_empty());
    }

    #[test]
    fn repo_is_checked_before_token_and_gateway() {
        let mut fx = Fx::new();
        fx.repo_check = repo_check(RepoStatus::MissingStackFiles);
        fx.write_env(None);
        assert_eq!(code(fx.start()), ErrorCode::RepoInvalid);
        assert!(fx.calls().is_empty());
    }

    #[test]
    fn missing_docker_env_is_docker_not_ready_without_calls() {
        let fx = Fx::new();
        let ctx = TunnelContext {
            docker: None,
            ..fx.ctx()
        };
        let r = start_tunnel(&fx.gate, true, &ctx, &timings(), &mut Rec::default());
        assert_eq!(code(r), ErrorCode::DockerNotReady);
        assert!(fx.calls().is_empty());
    }

    #[test]
    fn token_not_configured_is_refused_before_any_docker_call() {
        let fx = Fx::new();
        fx.write_env(None);
        assert_eq!(code(fx.start()), ErrorCode::TunnelNotConfigured);
        assert!(fx.calls().is_empty());
        // Sem `.env` nenhum, também.
        fs::remove_file(fx.docker.repo.join("stack/.env")).unwrap();
        assert_eq!(code(fx.start()), ErrorCode::TunnelNotConfigured);
        assert!(fx.calls().is_empty());
    }

    #[test]
    fn token_file_is_revalidated_on_every_start() {
        let fx = Fx::new();
        fx.set("after-up.out", &ps(Some("running")));
        assert!(fx.start().is_ok());
        // O arquivo some depois de registrado: a próxima ligação recusa sem tocar no Docker.
        fs::remove_file(&fx.token).unwrap();
        let before = fx.calls().len();
        assert_eq!(code(fx.start()), ErrorCode::TunnelTokenFileInvalid);
        assert_eq!(fx.calls().len(), before);
        // Vazio, link simbólico e dentro do repositório também.
        fs::write(&fx.token, "").unwrap();
        assert_eq!(code(fx.start()), ErrorCode::TunnelTokenFileInvalid);
        fs::remove_file(&fx.token).unwrap();
        std::os::unix::fs::symlink(fx.home.join("segredos"), &fx.token).unwrap();
        assert_eq!(code(fx.start()), ErrorCode::TunnelTokenFileInvalid);
        let inside = fx.docker.repo.join("token-dentro");
        fs::write(&inside, TOKEN_MARKER).unwrap();
        fx.write_env(Some(&inside));
        assert_eq!(code(fx.start()), ErrorCode::TunnelTokenFileInvalid);
        assert_eq!(fx.calls().len(), before);
    }

    #[test]
    fn unhealthy_gateway_is_refused_after_only_the_probe() {
        for gateway in [
            line("gateway", "running", "starting"),
            line("gateway", "running", ""),
            line("gateway", "exited", ""),
            String::new(),
        ] {
            let fx = Fx::new();
            fx.set("ps.out", &format!("{gateway}\n"));
            assert_eq!(code(fx.start()), ErrorCode::GatewayUnhealthy, "{gateway}");
            assert!(fx.calls_of("up").is_empty(), "{gateway}");
            assert!(fx.calls_of("stop").is_empty(), "{gateway}");
        }
    }

    #[test]
    fn probe_failure_never_lets_the_tunnel_start() {
        let fx = Fx::new();
        fx.flag("ps.fail");
        assert_eq!(code(fx.start()), ErrorCode::DockerUnavailable);
        assert!(fx.calls_of("up").is_empty());
        let fx = Fx::new();
        fx.set("ps.out", "isto não é JSON\n");
        assert_eq!(code(fx.start()), ErrorCode::DockerUnavailable);
        assert!(fx.calls_of("up").is_empty());
    }

    // ── ligar: efeito ─────────────────────────────────────────────────────────────────────

    #[test]
    fn start_runs_up_detached_for_cloudflared_only_with_the_tunnel_profile() {
        let fx = Fx::new();
        fx.set("after-up.out", &ps(Some("running")));
        let out = fx.start().unwrap();
        assert!(!out.already_in_state);
        let ups = fx.calls_of("up");
        assert_eq!(ups.len(), 1);
        assert!(
            ups[0].ends_with("[--profile][tunnel][up][--detach][cloudflared]"),
            "{}",
            ups[0]
        );
        // Prefixo do app: contexto, projeto e arquivos do repositório (caminho com espaço intacto).
        assert!(ups[0].starts_with("[--context=desktop-linux][compose][--project-directory]"));
        assert!(ups[0].contains("[--env-file]"));
        assert!(ups[0].contains("repo com espaço/stack/compose.yaml]"));
        // Sem `--wait` nem `--no-deps` (research D4).
        for flag in [
            "--wait",
            "--no-deps",
            "--force-recreate",
            "--remove-orphans",
            "--build",
        ] {
            assert!(!ups[0].contains(flag), "{flag}");
        }
    }

    #[test]
    fn start_waits_until_cloudflared_is_running() {
        let fx = Fx::new();
        fx.set("after-up.out", &ps(Some("running")));
        // Depois do `up`: duas sondagens com o contêiner ainda sendo criado, depois em execução.
        fx.queue(
            "queue-after-up",
            &[
                ps(Some("created")),
                ps(Some("restarting")),
                ps(Some("running")),
            ],
        );
        assert!(!fx.start().unwrap().already_in_state);
        assert!(fx.calls_of("ps").len() >= 4);
    }

    #[test]
    fn start_fails_when_the_container_exits_before_running_without_waiting_the_full_time() {
        let fx = Fx::new();
        fx.set("after-up.out", &ps(Some("exited")));
        let started = Instant::now();
        let t = TunnelTimings {
            wait_running: Duration::from_secs(10),
            ..timings()
        };
        let r = start_tunnel(&fx.gate, true, &fx.ctx(), &t, &mut Rec::default());
        assert_eq!(code(r), ErrorCode::TunnelStartFailed);
        assert!(started.elapsed() < Duration::from_secs(5));
    }

    #[test]
    fn start_fails_when_the_container_never_runs_within_the_wait() {
        let fx = Fx::new();
        fx.set("after-up.out", &ps(Some("created")));
        assert_eq!(code(fx.start()), ErrorCode::TunnelStartFailed);
    }

    #[test]
    fn start_fails_when_the_probe_breaks_while_waiting() {
        let fx = Fx::new();
        fx.set("after-up.out", "isto não é JSON\n");
        assert_eq!(code(fx.start()), ErrorCode::TunnelStartFailed);
    }

    #[test]
    fn up_failure_is_start_failed_and_the_docker_text_only_goes_to_the_reporter() {
        let fx = Fx::new();
        fx.flag("up.fail");
        let mut rec = Rec::default();
        let err = start_tunnel(&fx.gate, true, &fx.ctx(), &timings(), &mut rec).unwrap_err();
        assert_eq!(err.code, ErrorCode::TunnelStartFailed);
        let json = serde_json::to_string(&err).unwrap();
        assert!(!json.contains("erro ao subir"), "{json}");
        assert!(rec.lines.iter().any(|l| l.contains("erro ao subir")));
    }

    #[test]
    fn start_when_already_on_does_not_run_up() {
        let fx = Fx::new();
        fx.set("ps.out", &ps(Some("running")));
        assert!(fx.start().unwrap().already_in_state);
        assert!(fx.calls_of("up").is_empty());
        assert!(fx.calls_of("stop").is_empty());
    }

    #[test]
    fn the_operation_slot_is_released_after_each_attempt() {
        let fx = Fx::new();
        fx.flag("up.fail");
        assert_eq!(code(fx.start()), ErrorCode::TunnelStartFailed);
        assert!(fx.gate.begin(OperationKind::StopTunnel).is_ok());
    }

    // ── o token do túnel nunca vai por argumento nem por variável de ambiente (FR-009) ─────────

    #[test]
    fn no_argument_or_environment_variable_carries_the_tunnel_token() {
        let fx = Fx::new();
        fx.set("after-up.out", &ps(Some("running")));
        fx.start().unwrap();
        fx.set("ps.out", &ps(Some("running")));
        fx.set("after-stop.out", &ps(None));
        fx.stop().unwrap();
        let calls = fx.calls().join("\n");
        let env = fs::read_to_string(fx.bin.join("env.log")).unwrap();
        assert!(!calls.is_empty() && !env.is_empty());
        let path = fx.token.to_str().unwrap();
        for haystack in [&calls, &env] {
            assert!(!haystack.contains(TOKEN_MARKER));
            // Nem o próprio caminho do arquivo: quem o lê é o Compose, pelo `.env`.
            assert!(!haystack.contains(path));
            assert!(!haystack.contains("TUNNEL_TOKEN"));
        }
    }

    #[test]
    fn the_token_file_content_never_reaches_the_reporter() {
        let fx = Fx::new();
        fx.set("after-up.out", &ps(Some("running")));
        let mut rec = Rec::default();
        start_tunnel(&fx.gate, true, &fx.ctx(), &timings(), &mut rec).unwrap();
        assert!(rec.lines.iter().all(|l| !l.contains(TOKEN_MARKER)));
    }

    // ── o app nunca liga o túnel sozinho (FR-003) ──────────────────────────────────────────────

    #[test]
    fn only_this_module_names_the_tunnel_profile_so_nothing_else_can_start_it() {
        fn walk(dir: &Path, out: &mut Vec<PathBuf>) {
            for entry in fs::read_dir(dir).unwrap() {
                let path = entry.unwrap().path();
                if path.is_dir() {
                    walk(&path, out);
                } else if path.extension().is_some_and(|e| e == "rs") {
                    out.push(path);
                }
            }
        }
        let src = Path::new(env!("CARGO_MANIFEST_DIR")).join("src");
        let mut files = Vec::new();
        walk(&src, &mut files);
        assert!(files.len() > 20);
        let this = src.join("sharing/tunnel.rs");
        for file in files.into_iter().filter(|f| f != &this) {
            let text = fs::read_to_string(&file).unwrap();
            assert!(
                !text.contains("\"--profile\"") && !text.contains("COMPOSE_PROFILES="),
                "{} fala do perfil do túnel fora de sharing/tunnel.rs",
                file.display()
            );
        }
        // E aqui dentro o `up` só existe depois da confirmação explícita (testado acima).
        let own = fs::read_to_string(&this).unwrap();
        let production = own.split("#[cfg(test)]").next().unwrap();
        assert_eq!(production.matches("\"up\"").count(), 1);
    }

    // ── desligar ───────────────────────────────────────────────────────────────────────────

    #[test]
    fn stop_runs_stop_for_cloudflared_with_the_tunnel_profile() {
        let fx = Fx::new();
        fx.set("ps.out", &ps(Some("running")));
        fx.set("after-stop.out", &ps(Some("exited")));
        let out = fx.stop().unwrap();
        assert!(!out.already_in_state);
        let stops = fx.calls_of("stop");
        assert_eq!(stops.len(), 1);
        assert!(
            stops[0].ends_with("[--profile][tunnel][stop][cloudflared]"),
            "{}",
            stops[0]
        );
        for flag in ["down", "rm", "--remove-orphans", "--volumes", "-v"] {
            assert!(!stops[0].contains(&format!("[{flag}]")), "{flag}");
        }
    }

    #[test]
    fn stop_does_not_need_the_api_the_gateway_or_the_token_file() {
        // Só o `cloudflared` aparece (o gateway já caiu); sem arquivo de token e sem `.env`.
        let fx = Fx::new();
        fs::remove_file(&fx.token).unwrap();
        fs::remove_file(fx.docker.repo.join("stack/.env")).unwrap();
        fx.set(
            "ps.out",
            &format!("{}\n", line("cloudflared", "running", "")),
        );
        fx.set(
            "after-stop.out",
            &format!("{}\n", line("cloudflared", "exited", "")),
        );
        assert!(!fx.stop().unwrap().already_in_state);
        assert_eq!(fx.calls_of("stop").len(), 1);
    }

    #[test]
    fn stop_when_already_off_does_not_run_docker_stop() {
        for out in [String::new(), ps(None), ps(Some("exited"))] {
            let fx = Fx::new();
            fx.set("ps.out", &out);
            assert!(fx.stop().unwrap().already_in_state, "{out}");
            assert!(fx.calls_of("stop").is_empty(), "{out}");
        }
    }

    #[test]
    fn stop_with_a_container_in_a_strange_state_still_stops_it() {
        let fx = Fx::new();
        fx.set("ps.out", &ps(Some("paused")));
        fx.set("after-stop.out", &ps(Some("exited")));
        assert!(!fx.stop().unwrap().already_in_state);
        assert_eq!(fx.calls_of("stop").len(), 1);
    }

    #[test]
    fn stop_with_a_failing_probe_still_tries_to_stop() {
        let fx = Fx::new();
        fx.flag("ps.fail");
        // O `stop` não depende da sondagem para tentar; ao final a sondagem ainda falha e o código de
        // saída 0 do `stop` é a única evidência: vale como desligado.
        assert!(!fx.stop().unwrap().already_in_state);
        assert_eq!(fx.calls_of("stop").len(), 1);
    }

    #[test]
    fn stop_failure_is_stop_failed_with_the_docker_text_only_in_the_reporter() {
        let fx = Fx::new();
        fx.set("ps.out", &ps(Some("running")));
        fx.flag("stop.fail");
        let mut rec = Rec::default();
        let err = stop_tunnel(&fx.gate, &fx.ctx(), &timings(), &mut rec).unwrap_err();
        assert_eq!(err.code, ErrorCode::TunnelStopFailed);
        assert!(!serde_json::to_string(&err)
            .unwrap()
            .contains("erro ao parar"));
        assert!(rec.lines.iter().any(|l| l.contains("erro ao parar")));
    }

    #[test]
    fn stop_timeout_is_stop_failed() {
        let fx = Fx::new();
        fx.set("ps.out", &ps(Some("running")));
        fx.flag("stop.sleep");
        let t = TunnelTimings {
            stop: Duration::from_millis(500),
            ..timings()
        };
        let r = stop_tunnel(&fx.gate, &fx.ctx(), &t, &mut Rec::default());
        assert_eq!(code(r), ErrorCode::TunnelStopFailed);
    }

    #[test]
    fn stop_that_leaves_cloudflared_running_is_a_failure_never_a_silent_success() {
        let fx = Fx::new();
        fx.set("ps.out", &ps(Some("running")));
        // `stop` sai com 0 mas a sondagem seguinte ainda vê o contêiner em execução.
        assert_eq!(code(fx.stop()), ErrorCode::TunnelStopFailed);
    }

    #[test]
    fn stop_preconditions_gate_runtime_and_repo_without_calls() {
        let mut fx = Fx::new();
        let busy = fx.gate.begin(OperationKind::CutAccess).unwrap();
        assert_eq!(code(fx.stop()), ErrorCode::OperationInProgress);
        drop(busy);
        fx.runtime = report(RuntimeOverall::Stopped);
        assert_eq!(code(fx.stop()), ErrorCode::DockerNotReady);
        fx.runtime = report(RuntimeOverall::Ready);
        fx.repo_check = repo_check(RepoStatus::NotSet);
        assert_eq!(code(fx.stop()), ErrorCode::RepoInvalid);
        assert!(fx.calls().is_empty());
        assert!(fx.gate.begin(OperationKind::StopTunnel).is_ok());
    }

    // ── comando manual de desligar (research D5) ───────────────────────────────────────────

    #[test]
    fn manual_command_quotes_absolute_paths_and_names_the_context() {
        let text =
            manual_stop_command(Some("/Users/ana/artigo2md"), Some("desktop-linux")).unwrap();
        assert_eq!(
            text,
            "docker --context 'desktop-linux' compose --project-directory '/Users/ana/artigo2md/stack' \
             --env-file '/Users/ana/artigo2md/stack/.env' -f '/Users/ana/artigo2md/stack/compose.yaml' \
             --profile tunnel stop cloudflared"
        );
        assert!(!text.contains('\n'));
    }

    #[test]
    fn manual_command_omits_the_context_when_unknown() {
        let text = manual_stop_command(Some("/Users/ana/artigo2md"), None).unwrap();
        assert!(
            text.starts_with("docker compose --project-directory '/Users/ana/artigo2md/stack' ")
        );
        assert!(!text.contains("--context"));
        assert!(text.ends_with(" --profile tunnel stop cloudflared"));
        assert_eq!(
            manual_stop_command(Some("/x"), Some("")),
            manual_stop_command(Some("/x"), None)
        );
    }

    #[test]
    fn manual_command_survives_a_repo_path_with_a_space_and_with_a_single_quote() {
        let spaced = manual_stop_command(Some("/Users/ana/meu repo"), Some("orbstack")).unwrap();
        assert!(spaced.contains("--project-directory '/Users/ana/meu repo/stack'"));
        assert!(spaced.contains("-f '/Users/ana/meu repo/stack/compose.yaml'"));
        let quoted = manual_stop_command(Some("/Users/ana/o'brien"), Some("orbstack")).unwrap();
        assert!(
            quoted.contains(r"--project-directory '/Users/ana/o'\''brien/stack'"),
            "{quoted}"
        );
        assert!(
            quoted.contains(r"--env-file '/Users/ana/o'\''brien/stack/.env'"),
            "{quoted}"
        );
        assert!(
            quoted.contains(r"-f '/Users/ana/o'\''brien/stack/compose.yaml'"),
            "{quoted}"
        );
        // Um `$`, crase ou `;` no caminho ficam inertes entre aspas simples.
        let nasty = manual_stop_command(Some("/Users/ana/$(rm -rf x);`y`"), None).unwrap();
        assert!(
            nasty.contains("'/Users/ana/$(rm -rf x);`y`/stack'"),
            "{nasty}"
        );
    }

    #[test]
    fn manual_command_with_a_hostile_context_quotes_it_too() {
        let text = manual_stop_command(Some("/r"), Some("a'b")).unwrap();
        assert!(
            text.starts_with(r"docker --context 'a'\''b' compose "),
            "{text}"
        );
    }

    #[test]
    fn manual_command_needs_a_known_absolute_repo() {
        assert_eq!(manual_stop_command(None, Some("orbstack")), None);
        assert_eq!(manual_stop_command(Some(""), Some("orbstack")), None);
        assert_eq!(
            manual_stop_command(Some("relativo/repo"), Some("orbstack")),
            None
        );
    }

    #[test]
    fn manual_command_is_only_text_and_runs_nothing() {
        let fx = Fx::new();
        let text = manual_stop_command(fx.docker.repo.to_str(), Some(&fx.docker.context)).unwrap();
        assert!(text.contains("--profile tunnel stop cloudflared"));
        assert!(fx.calls().is_empty());
    }
}
