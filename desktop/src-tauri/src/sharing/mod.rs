//! Compartilhamento externo do app desktop (feature `desktop-sharing`): túnel com aviso, tokens do
//! gateway, registro de acessos, corte de todo acesso externo e política de saída.
//! Só o núcleo Rust fala com o Docker e com a API; a interface nunca recebe o token do app nem o
//! conteúdo do arquivo do token do túnel.
//!
//! Este arquivo traz os tipos do estado do túnel (`TunnelStatus`, `TunnelConfig`) e a regra que o
//! deduz da saída de `docker compose ps --all --format json` (research D2). A regra é pura: não executa
//! nada, só interpreta o texto recebido.

pub mod commands;
pub mod cut;
pub mod exit;
pub mod settings;
pub mod token_file;
pub mod tunnel;

use std::path::Path;

use serde::Serialize;
use serde_json::Value;

use crate::sharing::token_file::{validate, TokenFileStatus};

/// Estado mostrado ao usuário (data-model `TunnelStatus.state`). `Starting` não vem do Compose: é a
/// operação "Ligar túnel" do próprio app em andamento (acrescentado por quem monta o retrato).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum TunnelState {
    Off,
    Starting,
    On,
    Problem,
}

/// Por que o estado é `problem` (ou `off` por runtime indisponível).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum TunnelReason {
    ProbeFailed,
    GatewayUnhealthy,
    ContainerState,
    RuntimeUnavailable,
}

/// `TunnelConfig` (data-model): o caminho registrado, nunca o conteúdo.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TunnelConfig {
    pub token_file: Option<String>,
    pub status: TokenFileStatus,
    pub wide_mode: bool,
}

impl TunnelConfig {
    /// Configuração a partir do caminho registrado em `ARTIGO2MD_TUNNEL_TOKEN_FILE` (`None` ou vazio =
    /// `notConfigured`), validado de novo a cada chamada (US6 cenário 4).
    pub fn from_registered(registered: Option<&str>, home: &Path, repo: Option<&Path>) -> Self {
        match registered.filter(|p| !p.is_empty()) {
            None => Self::not_configured(),
            Some(path) => {
                let check = validate(path, home, repo);
                Self {
                    token_file: Some(path.to_string()),
                    status: check.status,
                    wide_mode: check.wide_mode,
                }
            }
        }
    }

    pub fn not_configured() -> Self {
        Self {
            token_file: None,
            status: TokenFileStatus::NotConfigured,
            wide_mode: false,
        }
    }
}

/// `TunnelStatus` (data-model), campo `tunnel` do `InfraSnapshot`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TunnelStatus {
    pub state: TunnelState,
    pub reason: Option<TunnelReason>,
    /// `State` do `cloudflared` como o Compose devolveu (valor original, mesmo se desconhecido).
    pub container_state: Option<String>,
    /// `gateway` `running` + `healthy`; `None` sem sondagem.
    pub gateway_healthy: Option<bool>,
    /// Horário da última sondagem (ISO 8601); `None` sem sondagem.
    pub checked_at: Option<String>,
    pub config: TunnelConfig,
}

/// Resultado de executar a sondagem (`--profile tunnel ps --all --format json`), já reduzido pelo chamador:
/// saída padrão quando o comando terminou com código 0, ou falha (código diferente de zero, tempo esgotado,
/// processo que não iniciou).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ProbeOutcome<'a> {
    Output(&'a str),
    Failed,
}

/// Linha de serviço lida da sondagem: só as chaves usadas; as demais são ignoradas.
#[derive(Debug, Clone, PartialEq, Eq)]
struct ServiceLine {
    service: String,
    state: String,
    health: String,
}

/// Lê a saída em JSON Lines. Saída vazia (ou só espaço) = nenhum contêiner. Linha que não seja JSON válido,
/// que não seja objeto, ou objeto sem `Service` ou sem `State` (texto) torna a sondagem inteira uma falha.
/// `Health` ausente vale vazio. Chaves desconhecidas são ignoradas.
fn parse_ps(output: &str) -> Result<Vec<ServiceLine>, ()> {
    let mut lines = Vec::new();
    for raw in output.lines() {
        if raw.trim().is_empty() {
            continue;
        }
        let value: Value = serde_json::from_str(raw).map_err(|_| ())?;
        let object = value.as_object().ok_or(())?;
        let text = |key: &str| object.get(key).and_then(Value::as_str);
        lines.push(ServiceLine {
            service: text("Service").ok_or(())?.to_string(),
            state: text("State").ok_or(())?.to_string(),
            health: text("Health").unwrap_or("").to_string(),
        });
    }
    Ok(lines)
}

const SERVICE_CLOUDFLARED: &str = "cloudflared";
const SERVICE_GATEWAY: &str = "gateway";

/// Estados do Docker que, para o `cloudflared`, são "com problema" (research D2): qualquer valor que não
/// seja `running` nem `exited` também cai aqui, inclusive um valor desconhecido (nunca vira `on`).
fn is_exited(state: &str) -> bool {
    state.eq_ignore_ascii_case("exited")
}

fn is_running(state: &str) -> bool {
    state.eq_ignore_ascii_case("running")
}

/// Deduz o estado do túnel (research D2, tabela de estados). `runtime_ready` é o runtime do Docker em
/// `ready`; fora disso nenhum contêiner roda (`off` com `runtimeUnavailable`, sem consultar a sondagem).
/// "Ligado" só é afirmado com o `cloudflared` em `running` e o `gateway` em `running` + `healthy` na MESMA
/// sondagem (SC-006).
pub fn evaluate(
    runtime_ready: bool,
    probe: ProbeOutcome<'_>,
    config: TunnelConfig,
    checked_at: Option<String>,
) -> TunnelStatus {
    let status = |state, reason, container_state, gateway_healthy, checked_at| TunnelStatus {
        state,
        reason,
        container_state,
        gateway_healthy,
        checked_at,
        config: config.clone(),
    };
    if !runtime_ready {
        return status(
            TunnelState::Off,
            Some(TunnelReason::RuntimeUnavailable),
            None,
            None,
            None,
        );
    }
    let lines = match probe {
        ProbeOutcome::Output(text) => parse_ps(text),
        ProbeOutcome::Failed => Err(()),
    };
    let Ok(lines) = lines else {
        return status(
            TunnelState::Problem,
            Some(TunnelReason::ProbeFailed),
            None,
            None,
            checked_at,
        );
    };

    let gateway_healthy = lines
        .iter()
        .any(|l| l.service == SERVICE_GATEWAY && is_running(&l.state) && l.health.eq_ignore_ascii_case("healthy"));
    let tunnel: Vec<&ServiceLine> = lines.iter().filter(|l| l.service == SERVICE_CLOUDFLARED).collect();
    // Mais de um contêiner do serviço (réplicas): vale o pior caso, na ordem problema > em execução > parado.
    let worst = tunnel
        .iter()
        .find(|l| !is_running(&l.state) && !is_exited(&l.state))
        .or_else(|| tunnel.iter().find(|l| is_running(&l.state)))
        .or_else(|| tunnel.first());
    let Some(worst) = worst else {
        return status(TunnelState::Off, None, None, Some(gateway_healthy), checked_at);
    };
    let container_state = Some(worst.state.clone());
    if is_exited(&worst.state) {
        return status(TunnelState::Off, None, container_state, Some(gateway_healthy), checked_at);
    }
    if !is_running(&worst.state) {
        return status(
            TunnelState::Problem,
            Some(TunnelReason::ContainerState),
            container_state,
            Some(gateway_healthy),
            checked_at,
        );
    }
    if !gateway_healthy {
        return status(
            TunnelState::Problem,
            Some(TunnelReason::GatewayUnhealthy),
            container_state,
            Some(false),
            checked_at,
        );
    }
    status(TunnelState::On, None, container_state, Some(true), checked_at)
}

#[cfg(test)]
mod tests {
    //! Fixtures de `fixtures/*.jsonl` (requisito R1 de `contracts/external-processes.md`).
    //!
    //! - Comando: `docker compose -p artigo2md-it-<hex> -f <compose de teste> --project-directory <pasta> --profile tunnel ps --all --format json`
    //!   (e, para `compose-ps-gateway-only`, o mesmo comando; ver a Decisão da tarefa 2.5).
    //! - Versão: Docker Compose v5.8.1 (Docker 29.10.1, Docker Desktop, contexto `desktop-linux`).
    //! - Data da captura: 2026-12-10.
    //! - Projeto Compose isolado e descartável (`artigo2md-it-<hex>`, nada da stack do usuário, perfil `tunnel` do
    //!   repositório nunca subido): dois serviços de teste com os nomes `gateway` (com `healthcheck`) e
    //!   `cloudflared` (perfil `tunnel`, sem `healthcheck`, como no `stack/compose.yaml`), numa imagem local
    //!   qualquer. Só os NOMES dos serviços e o formato da saída do Compose importam; imagem e comando das
    //!   linhas são os do serviço de teste.
    //! - Única alteração nas linhas: a pasta temporária da captura nos rótulos virou `/tmp/compose-ps-capture`.
    use super::*;

    const BOTH_RUNNING: &str = include_str!("fixtures/compose-ps.jsonl");
    const GATEWAY_ONLY: &str = include_str!("fixtures/compose-ps-gateway-only.jsonl");
    const CLOUDFLARED_EXITED: &str = include_str!("fixtures/compose-ps-cloudflared-exited.jsonl");
    const CLOUDFLARED_PAUSED: &str = include_str!("fixtures/compose-ps-cloudflared-paused.jsonl");
    const GATEWAY_EXITED: &str = include_str!("fixtures/compose-ps-gateway-exited.jsonl");

    fn run(output: &str) -> TunnelStatus {
        evaluate(
            true,
            ProbeOutcome::Output(output),
            TunnelConfig::not_configured(),
            Some("2026-12-10T00:00:00Z".into()),
        )
    }

    fn line(service: &str, state: &str, health: Option<&str>) -> String {
        match health {
            Some(h) => format!(r#"{{"Service":"{service}","State":"{state}","Health":"{h}"}}"#),
            None => format!(r#"{{"Service":"{service}","State":"{state}"}}"#),
        }
    }

    #[test]
    fn fixture_both_running_with_a_healthy_gateway_is_on() {
        let s = run(BOTH_RUNNING);
        assert_eq!(s.state, TunnelState::On);
        assert_eq!(s.reason, None);
        assert_eq!(s.container_state.as_deref(), Some("running"));
        assert_eq!(s.gateway_healthy, Some(true));
        assert_eq!(s.checked_at.as_deref(), Some("2026-12-10T00:00:00Z"));
    }

    #[test]
    fn fixture_without_a_cloudflared_container_is_off() {
        let s = run(GATEWAY_ONLY);
        assert_eq!(s.state, TunnelState::Off);
        assert_eq!(s.reason, None);
        assert_eq!(s.container_state, None);
        assert_eq!(s.gateway_healthy, Some(true));
    }

    #[test]
    fn fixture_with_a_stopped_cloudflared_is_off_and_keeps_the_original_state_text() {
        let s = run(CLOUDFLARED_EXITED);
        assert_eq!(s.state, TunnelState::Off);
        assert_eq!(s.reason, None);
        assert_eq!(s.container_state.as_deref(), Some("exited"));
    }

    #[test]
    fn fixture_with_a_paused_cloudflared_is_a_problem_with_the_container_state() {
        let s = run(CLOUDFLARED_PAUSED);
        assert_eq!(s.state, TunnelState::Problem);
        assert_eq!(s.reason, Some(TunnelReason::ContainerState));
        assert_eq!(s.container_state.as_deref(), Some("paused"));
    }

    #[test]
    fn fixture_with_cloudflared_running_and_the_gateway_down_is_a_problem() {
        let s = run(GATEWAY_EXITED);
        assert_eq!(s.state, TunnelState::Problem);
        assert_eq!(s.reason, Some(TunnelReason::GatewayUnhealthy));
        assert_eq!(s.container_state.as_deref(), Some("running"));
        assert_eq!(s.gateway_healthy, Some(false));
    }

    #[test]
    fn the_real_capture_has_the_documented_keys_and_no_dependence_on_line_order() {
        // A captura real lista `cloudflared` antes de `gateway` (não é ordem alfabética nem de dependência).
        let lines: Vec<&str> = BOTH_RUNNING.lines().collect();
        assert_eq!(lines.len(), 2);
        for raw in &lines {
            let v: Value = serde_json::from_str(raw).unwrap();
            for key in ["Service", "State", "Health"] {
                assert!(v.get(key).is_some(), "{key}");
            }
        }
        let reversed = format!("{}\n{}\n", lines[1], lines[0]);
        assert_eq!(run(&reversed), run(BOTH_RUNNING));
    }

    #[test]
    fn empty_output_means_no_container_and_is_off() {
        for empty in ["", "\n", "  \n\n"] {
            let s = run(empty);
            assert_eq!(s.state, TunnelState::Off, "{empty:?}");
            assert_eq!(s.reason, None);
        }
    }

    #[test]
    fn an_unreadable_line_among_valid_ones_makes_the_whole_probe_a_failure() {
        let ok = line("gateway", "running", Some("healthy"));
        let running = line("cloudflared", "running", Some(""));
        for bad in [
            "isto nao e json",
            "[1,2,3]",
            "\"texto\"",
            "42",
            "null",
            "{\"Service\":\"cloudflared\"}",
            "{\"State\":\"running\"}",
            "{\"Service\":\"cloudflared\",\"State\":7}",
            "{\"Service\":5,\"State\":\"running\"}",
            "{\"Service\":\"cloudflared\",\"State\":null}",
            "{",
        ] {
            let text = format!("{running}\n{bad}\n{ok}\n");
            let s = run(&text);
            assert_eq!(s.state, TunnelState::Problem, "{bad:?}");
            assert_eq!(s.reason, Some(TunnelReason::ProbeFailed), "{bad:?}");
            assert_eq!(s.container_state, None);
            assert_eq!(s.gateway_healthy, None);
            // Mesmo que as linhas boas pareçam "ligado", a falha vence.
            assert_ne!(s.state, TunnelState::On);
        }
    }

    #[test]
    fn a_failed_probe_is_a_problem_never_on_or_off() {
        let s = evaluate(true, ProbeOutcome::Failed, TunnelConfig::not_configured(), Some("t".into()));
        assert_eq!(s.state, TunnelState::Problem);
        assert_eq!(s.reason, Some(TunnelReason::ProbeFailed));
        assert_eq!(s.checked_at.as_deref(), Some("t"));
    }

    #[test]
    fn unknown_keys_are_ignored_and_a_missing_health_key_is_tolerated() {
        let text = format!(
            "{}\n{}\n",
            r#"{"Service":"cloudflared","State":"running","Chave":"nova","Aninhada":{"a":[1,2]}}"#,
            r#"{"Service":"gateway","State":"running","Health":"healthy","Outra":1}"#,
        );
        assert_eq!(run(&text).state, TunnelState::On);
        // Sem `Health` o gateway não está saudável: nunca `on`.
        let no_health = format!(
            "{}\n{}\n",
            line("cloudflared", "running", None),
            line("gateway", "running", None)
        );
        let s = run(&no_health);
        assert_eq!(s.state, TunnelState::Problem);
        assert_eq!(s.reason, Some(TunnelReason::GatewayUnhealthy));
        // Linhas de outros serviços não influenciam.
        let others = format!(
            "{}\n{}\n{}\n",
            line("api", "exited", Some("")),
            line("cloudflared", "exited", Some("")),
            line("gateway", "running", Some("healthy"))
        );
        assert_eq!(run(&others).state, TunnelState::Off);
    }

    /// SC-006: "ligado" só com `cloudflared` `running` e `gateway` `running` + `healthy` na mesma sondagem.
    #[test]
    fn on_is_only_ever_reported_when_both_conditions_hold_in_the_same_probe() {
        let tunnel_states: [Option<&str>; 9] = [
            Some("running"),
            Some("exited"),
            Some("paused"),
            Some("restarting"),
            Some("dead"),
            Some("created"),
            Some("removing"),
            Some("estado-novo-que-nao-existe"),
            None,
        ];
        let gateways: [Option<(&str, &str)>; 8] = [
            Some(("running", "healthy")),
            Some(("running", "")),
            Some(("running", "unhealthy")),
            Some(("running", "starting")),
            Some(("exited", "")),
            Some(("restarting", "")),
            Some(("paused", "healthy")),
            None,
        ];
        let mut on_count = 0;
        for t in tunnel_states {
            for g in gateways {
                let mut text = String::new();
                if let Some(t) = t {
                    text.push_str(&line("cloudflared", t, Some("")));
                    text.push('\n');
                }
                if let Some((state, health)) = g {
                    text.push_str(&line("gateway", state, Some(health)));
                    text.push('\n');
                }
                let s = run(&text);
                let expected_on = t == Some("running") && g == Some(("running", "healthy"));
                assert_eq!(s.state == TunnelState::On, expected_on, "{t:?} x {g:?}");
                if s.state == TunnelState::On {
                    on_count += 1;
                    assert_eq!(s.gateway_healthy, Some(true));
                    assert_eq!(s.container_state.as_deref(), Some("running"));
                }
            }
        }
        assert_eq!(on_count, 1);
    }

    #[test]
    fn every_non_running_non_exited_cloudflared_state_is_a_container_problem() {
        let gateway = line("gateway", "running", Some("healthy"));
        for state in ["paused", "restarting", "dead", "created", "removing", "desconhecido"] {
            let s = run(&format!("{}\n{gateway}\n", line("cloudflared", state, Some(""))));
            assert_eq!(s.state, TunnelState::Problem, "{state}");
            assert_eq!(s.reason, Some(TunnelReason::ContainerState), "{state}");
            assert_eq!(s.container_state.as_deref(), Some(state));
        }
    }

    #[test]
    fn with_several_cloudflared_containers_the_worst_case_wins() {
        let gateway = line("gateway", "running", Some("healthy"));
        let text = format!(
            "{}\n{}\n{gateway}\n",
            line("cloudflared", "running", Some("")),
            line("cloudflared", "restarting", Some(""))
        );
        let s = run(&text);
        assert_eq!(s.state, TunnelState::Problem);
        assert_eq!(s.container_state.as_deref(), Some("restarting"));
        let text = format!(
            "{}\n{}\n{gateway}\n",
            line("cloudflared", "exited", Some("")),
            line("cloudflared", "running", Some(""))
        );
        assert_eq!(run(&text).state, TunnelState::On);
    }

    #[test]
    fn a_runtime_that_is_not_ready_is_off_with_runtime_unavailable_whatever_the_probe_says() {
        for probe in [
            ProbeOutcome::Output(BOTH_RUNNING),
            ProbeOutcome::Output("lixo"),
            ProbeOutcome::Failed,
        ] {
            let s = evaluate(false, probe, TunnelConfig::not_configured(), Some("t".into()));
            assert_eq!(s.state, TunnelState::Off);
            assert_eq!(s.reason, Some(TunnelReason::RuntimeUnavailable));
            assert_eq!(s.container_state, None);
            assert_eq!(s.gateway_healthy, None);
            assert_eq!(s.checked_at, None);
        }
    }

    #[test]
    fn the_status_serializes_in_camel_case_with_the_data_model_keys() {
        let json = serde_json::to_value(run(BOTH_RUNNING)).unwrap();
        let mut keys: Vec<&str> = json.as_object().unwrap().keys().map(String::as_str).collect();
        keys.sort_unstable();
        assert_eq!(
            keys,
            ["checkedAt", "config", "containerState", "gatewayHealthy", "reason", "state"]
        );
        assert_eq!(json["state"], "on");
        assert_eq!(json["reason"], Value::Null);
        let mut cfg: Vec<&str> = json["config"].as_object().unwrap().keys().map(String::as_str).collect();
        cfg.sort_unstable();
        assert_eq!(cfg, ["status", "tokenFile", "wideMode"]);
        assert_eq!(json["config"]["status"], "notConfigured");
        let problem = serde_json::to_value(run("lixo")).unwrap();
        assert_eq!(problem["state"], "problem");
        assert_eq!(problem["reason"], "probeFailed");
        for (reason, name) in [
            (TunnelReason::GatewayUnhealthy, "gatewayUnhealthy"),
            (TunnelReason::ContainerState, "containerState"),
            (TunnelReason::RuntimeUnavailable, "runtimeUnavailable"),
        ] {
            assert_eq!(serde_json::to_value(reason).unwrap(), name);
        }
        assert_eq!(serde_json::to_value(TunnelState::Starting).unwrap(), "starting");
    }

    #[test]
    fn config_is_read_fresh_and_never_carries_the_file_content() {
        use std::fs;
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let home = root.join("home");
        let repo = home.join("repo");
        fs::create_dir_all(&repo).unwrap();
        let token = home.join("token");
        fs::write(&token, "MARCADOR-SECRETO").unwrap();
        let cfg = TunnelConfig::from_registered(token.to_str(), &home, Some(&repo));
        assert_eq!(cfg.status, TokenFileStatus::Ok);
        assert_eq!(cfg.token_file.as_deref(), token.to_str());
        assert!(!serde_json::to_string(&cfg).unwrap().contains("MARCADOR"));
        assert_eq!(
            TunnelConfig::from_registered(None, &home, Some(&repo)),
            TunnelConfig::not_configured()
        );
        assert_eq!(
            TunnelConfig::from_registered(Some(""), &home, Some(&repo)).status,
            TokenFileStatus::NotConfigured
        );
        // Arquivo removido por fora: a próxima leitura percebe (US6 cenário 4).
        fs::remove_file(&token).unwrap();
        let again = TunnelConfig::from_registered(token.to_str(), &home, Some(&repo));
        assert_eq!(again.status, TokenFileStatus::Missing);
        assert_eq!(again.token_file.as_deref(), token.to_str());
    }
}
