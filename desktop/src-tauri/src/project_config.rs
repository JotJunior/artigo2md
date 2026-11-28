//! Configuração que a área "Projetos" usa: a pasta de dados e a porta da API (FR-021).
//!
//! Não há configuração própria: os dois valores vêm da configuração da infraestrutura
//! (desktop-stack-control). A pasta é o espelho `dataDir` de `stack-settings.json` (corrigido a
//! partir de `ARTIGO2MD_DATA_DIR` do `stack/.env` quando ele existe) e a porta é
//! `ARTIGO2MD_API_PORT` do `stack/.env`. Sem `.env`, a porta é o padrão `8778` (mesmo valor com
//! que o app cria o `.env`, `stack/env_file.rs`: `DEFAULT_API_PORT`). A leitura é a de
//! `stack::config::get_stack_settings`, sem lógica própria de leitura do `.env`.

use crate::api_client::ApiClient;
use crate::error::AppResult;
use crate::stack::config::{get_stack_settings, StackContext};
use crate::stack::env_file::DEFAULT_API_PORT;

/// Pasta de dados (lado host) e porta da API vistas pela área "Projetos".
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProjectConfig {
    pub data_dir: String,
    pub api_port: u16,
}

/// Lê a configuração unificada. Um `.env` inválido devolve o erro da infraestrutura
/// (`invalidParams`, que nomeia só a variável), sem inventar substituto.
pub fn load(stack: &StackContext) -> AppResult<ProjectConfig> {
    let response = get_stack_settings(stack)?;
    Ok(ProjectConfig {
        data_dir: response.settings.data_dir,
        api_port: response.ports.map_or(DEFAULT_API_PORT, |p| p.api),
    })
}

/// Cliente da API na porta configurada (sempre 127.0.0.1).
pub fn client_for(stack: &StackContext) -> AppResult<ApiClient> {
    ApiClient::new(load(stack)?.api_port)
}

#[cfg(test)]
pub mod tests {
    use super::*;
    use crate::error::ErrorCode;
    use crate::stack::instance_lock::{InstanceGate, LockOutcome};
    use std::fs;
    use std::path::{Path, PathBuf};

    pub struct Fx {
        _tmp: tempfile::TempDir,
        pub home: PathBuf,
        pub repo: PathBuf,
        pub ctx: StackContext,
    }

    /// Contexto de infraestrutura isolado: nenhuma pasta real do usuário é tocada.
    pub fn fixture() -> Fx {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let home = root.join("home");
        let repo = home.join("repo");
        fs::create_dir_all(repo.join("stack")).unwrap();
        let ctx = StackContext::new(
            root.join("config"),
            home.clone(),
            InstanceGate::new(LockOutcome::Busy),
        );
        Fx {
            _tmp: tmp,
            home,
            repo,
            ctx,
        }
    }

    /// Grava um `stack/.env` com as três portas e a pasta de dados e aponta o repositório para ele.
    pub fn write_env(f: &Fx, data: &Path, api_port: &str) {
        let text = format!(
            "ARTIGO2MD_DATA_DIR={}\nARTIGO2MD_POSTGRES_PORT=5432\nARTIGO2MD_RABBITMQ_PORT=5672\n\
             ARTIGO2MD_RABBITMQ_MANAGEMENT_PORT=15672\nARTIGO2MD_API_PORT={api_port}\n",
            data.display()
        );
        fs::write(f.repo.join("stack/.env"), text).unwrap();
        f.ctx
            .settings
            .set_repo_path(Some(f.repo.to_str().unwrap().to_string()))
            .unwrap();
    }

    #[test]
    fn without_env_uses_the_stack_default_dir_and_the_default_port() {
        let f = fixture();
        let cfg = load(&f.ctx).unwrap();
        assert_eq!(cfg.api_port, 8778);
        assert_eq!(
            cfg.data_dir,
            f.home.join("artigo2md-dados").to_str().unwrap()
        );
    }

    #[test]
    fn env_gives_the_data_dir_and_the_api_port() {
        let f = fixture();
        let data = f.home.join("dados");
        fs::create_dir(&data).unwrap();
        write_env(&f, &data, "9001");
        let cfg = load(&f.ctx).unwrap();
        assert_eq!(cfg.api_port, 9001);
        assert_eq!(cfg.data_dir, data.to_str().unwrap());
        // O espelho de `stack-settings.json` passa a refletir o `.env`.
        assert_eq!(
            f.ctx.settings.load().settings.data_dir,
            data.to_str().unwrap()
        );
        assert_eq!(
            client_for(&f.ctx).unwrap().base_url(),
            "http://127.0.0.1:9001"
        );
    }

    #[test]
    fn invalid_api_port_in_env_is_the_infrastructure_error() {
        let f = fixture();
        let data = f.home.join("dados");
        fs::create_dir(&data).unwrap();
        write_env(&f, &data, "0");
        let err = load(&f.ctx).unwrap_err();
        assert_eq!(err.code, ErrorCode::InvalidParams);
        assert!(err.detail().contains("ARTIGO2MD_API_PORT"));
    }
}
