//! Verificação "tudo local e sem credencial" da feature desktop-index (tarefa 9.2; FR-032, FR-036, SC-004, SC-007;
//! Constitution I). Varre o código de PRODUÇÃO dos arquivos desta feature (a parte antes de `#[cfg(test)]`) e reprova se:
//! algum destino de rede for diferente de `127.0.0.1`; um cliente HTTP próprio for criado fora do `ApiClient` (cuja
//! base é sempre `http://127.0.0.1:<porta>`); o worker de embeddings sair do modo offline; o único caminho que acessa a
//! rede (`--download-models`) aparecer fora de `stack/index_models.rs`; ou qualquer credencial do broker chegar ao
//! download dos modelos. A senha sentinela no ambiente dos fakes (linhas do worker, IPC, argumentos e `ps`) é coberta
//! pelos testes `stack::embed_worker::tests` (`the_injected_password_never_reaches_the_lines_or_the_wire` e os de
//! argumentos/`ps`) e o registro do app recebe só `code` e status (`index_commands::tests`, caminho hostil).

use std::fs;
use std::path::PathBuf;

/// Arquivos de código desta feature no núcleo Rust (relativos a `src/`).
const FEATURE_FILES: [&str; 5] = [
    "api_client/index.rs",
    "index_commands.rs",
    "index_types.rs",
    "stack/embed_worker.rs",
    "stack/index_models.rs",
];

fn production(rel: &str) -> String {
    let path: PathBuf = [env!("CARGO_MANIFEST_DIR"), "src", rel].iter().collect();
    let source =
        fs::read_to_string(&path).unwrap_or_else(|e| panic!("ler {}: {e}", path.display()));
    source.split("#[cfg(test)]").next().unwrap().to_string()
}

/// Linhas de código (sem comentários `//`, que podem citar endereços de exemplo da documentação).
fn code_lines(rel: &str) -> Vec<(usize, String)> {
    production(rel)
        .lines()
        .enumerate()
        .filter(|(_, line)| !line.trim_start().starts_with("//"))
        .map(|(i, line)| (i + 1, line.to_string()))
        .collect()
}

#[test]
fn feature_code_has_no_network_destination_other_than_loopback() {
    for rel in FEATURE_FILES {
        for (n, line) in code_lines(rel) {
            for scheme in [
                "http://",
                "https://",
                "ws://",
                "wss://",
                "amqp://",
                "postgres://",
            ] {
                let mut rest = line.as_str();
                while let Some(pos) = rest.find(scheme) {
                    let after = &rest[pos + scheme.len()..];
                    assert!(
                        after.starts_with("127.0.0.1"),
                        "{rel}:{n}: destino de rede fora de 127.0.0.1: {line}"
                    );
                    rest = after;
                }
            }
            for forbidden in [
                "0.0.0.0",
                "TcpStream::connect",
                "UdpSocket",
                "ToSocketAddrs",
            ] {
                assert!(
                    !line.contains(forbidden),
                    "{rel}:{n}: {forbidden} fora do contrato: {line}"
                );
            }
        }
    }
}

#[test]
fn feature_code_never_builds_its_own_http_client() {
    // Toda chamada à API do índice passa pelo `ApiClient`, cuja base é sempre `http://127.0.0.1:<porta>`
    // (`api_client::tests::base_is_always_loopback_with_the_given_port_only`).
    for rel in FEATURE_FILES {
        let code = production(rel);
        for forbidden in [
            "reqwest::Client",
            "Client::builder",
            "Client::new",
            "hyper::",
            "ureq::",
            "curl",
        ] {
            assert!(
                !code.contains(forbidden),
                "{rel}: cliente HTTP próprio ({forbidden})"
            );
        }
    }
}

#[test]
fn embed_worker_stays_offline_and_never_names_the_download_path() {
    let worker = production("stack/embed_worker.rs");
    assert!(
        worker.contains(r#".env("HF_HUB_OFFLINE", "1")"#),
        "o worker de embeddings deve rodar com HF_HUB_OFFLINE=1"
    );
    for forbidden in ["HF_ENDPOINT", "huggingface.co"] {
        assert!(
            !worker.contains(forbidden),
            "stack/embed_worker.rs não pode citar {forbidden}"
        );
    }
    // O worker só CONHECE a opção para recusar adotar um processo de download (`DOWNLOAD_FLAG`); nunca a passa.
    for (n, line) in code_lines("stack/embed_worker.rs") {
        if line.contains("download-models") {
            assert!(
                line.contains("const DOWNLOAD_FLAG"),
                "stack/embed_worker.rs:{n}: --download-models fora da constante de recusa: {line}"
            );
        }
        if line.contains("DOWNLOAD_FLAG") {
            assert!(
                !line.contains(".arg"),
                "stack/embed_worker.rs:{n}: o worker não pode passar a opção de download: {line}"
            );
        }
    }
}

#[test]
fn only_the_models_download_may_reach_the_network() {
    // `--download-models` é o único processo com acesso à rede (FR-032) e vive só em `stack/index_models.rs`.
    for rel in ["api_client/index.rs", "index_commands.rs", "index_types.rs"] {
        assert!(
            !production(rel).contains("download-models"),
            "{rel}: download de modelos fora de stack/index_models.rs"
        );
    }
    assert!(production("stack/index_models.rs").contains("--download-models"));
}

#[test]
fn models_download_never_receives_broker_or_database_credentials() {
    let code = production("stack/index_models.rs");
    for forbidden in [
        "rabbitmq_pass",
        "RABBITMQ",
        "POSTGRES_PASSWORD",
        "ARTIGO2MD_DATABASE",
        "Secret::new",
    ] {
        assert!(
            !code.contains(forbidden),
            "stack/index_models.rs: credencial no download dos modelos ({forbidden})"
        );
    }
}
