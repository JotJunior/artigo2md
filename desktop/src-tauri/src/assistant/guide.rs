//! Guia embutido de instalação do Ollama (spec FR-021, US6-6, SC-007; research D9, fonte S13).
//!
//! Conteúdo versionado no app, em português para pessoas não técnicas, sem rede: cada passo cita a página
//! oficial de onde saiu (`source_url`) e traz endereços e comandos em `copyable` (texto para copiar; o app
//! não abre navegador, não baixa e não executa nada). O guia nunca orienta a abrir o Ollama a outras
//! interfaces de rede, não recomenda modelo próprio e não afirma suporte a ferramentas de nenhum modelo.

use serde::Serialize;

use crate::assistant::ollama::OllamaState;

/// Páginas oficiais do Ollama lidas em 2026-12-02 (research S11 e S13).
const SRC_MACOS: &str = "https://docs.ollama.com/macos";
const SRC_DOWNLOAD: &str = "https://ollama.com/download/mac";
const SRC_QUICKSTART: &str = "https://docs.ollama.com/quickstart";
const SRC_FAQ: &str = "https://docs.ollama.com/faq";

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct GuideStep {
    pub id: &'static str,
    pub title: &'static str,
    pub body: &'static str,
    /// Endereços e comandos para copiar.
    pub copyable: &'static [&'static str],
    pub source_url: &'static str,
}

pub const STEP_REQUIREMENT: &str = "requirement";
pub const STEP_INSTALL: &str = "install";
pub const STEP_START: &str = "start";
pub const STEP_CHECK_PORT: &str = "check_port";
pub const STEP_GET_MODEL: &str = "get_model";
pub const STEP_UNREACHABLE: &str = "unreachable";
pub const STEP_RUNTIME_UNREACHABLE: &str = "runtime_unreachable";

/// Todos os passos, na ordem em que a pessoa os percorre.
pub const STEPS: [GuideStep; 7] = [
    GuideStep {
        id: STEP_REQUIREMENT,
        title: "Conferir se o seu Mac atende ao requisito",
        body: "O Ollama pede macOS Sonoma (versão 14) ou mais novo, em um Mac com chip Apple da série M \
               (processador e placa de vídeo) ou em um Mac com processador x86 (Intel), que usa só o processador.",
        copyable: &[],
        source_url: SRC_MACOS,
    },
    GuideStep {
        id: STEP_INSTALL,
        title: "Instalar o Ollama",
        body: "Baixe o instalador no endereço oficial abaixo (copie e cole no navegador), abra o arquivo baixado \
               e arraste o aplicativo Ollama para a pasta Aplicativos. O artigo2md não baixa nem instala nada \
               por você.",
        copyable: &["https://ollama.com/download/Ollama.dmg"],
        source_url: SRC_DOWNLOAD,
    },
    GuideStep {
        id: STEP_START,
        title: "Iniciar o Ollama",
        body: "Abra o aplicativo Ollama. Quando ele estiver em execução, volte a esta tela e use \"Verificar de \
               novo\". O artigo2md não inicia o Ollama sozinho.",
        copyable: &[],
        source_url: SRC_QUICKSTART,
    },
    GuideStep {
        id: STEP_CHECK_PORT,
        title: "Conferir a porta do Ollama",
        body: "O artigo2md só consulta a porta configurada em Configurações > Assistente local (a padrão é \
               11434) e não procura o Ollama em outras portas. Se o aplicativo Ollama já está aberto, confira \
               se ele atende nessa mesma porta; se for outra, informe a porta certa no campo \"Porta do \
               Ollama\" e use \"Verificar de novo\".",
        copyable: &[],
        source_url: SRC_FAQ,
    },
    GuideStep {
        id: STEP_GET_MODEL,
        title: "Obter um modelo",
        body: "Com o Ollama em execução, abra o Terminal e baixe um modelo com o comando abaixo, trocando \
               <modelo> pelo nome do modelo escolhido. A documentação oficial usa o segundo comando como \
               exemplo e avisa que esse download tem cerca de 7,2 GB; a escolha do modelo é sua. O artigo2md \
               não baixa modelos por você.",
        copyable: &["ollama pull <modelo>", "ollama pull gemma4:e2b"],
        source_url: SRC_QUICKSTART,
    },
    GuideStep {
        id: STEP_UNREACHABLE,
        title: "O Ollama não respondeu como esperado",
        body: "A porta consultada (mostrada acima) respondeu de um jeito inesperado ou não respondeu a tempo. \
               Confira se o aplicativo Ollama está aberto, se a porta em Configurações é a dele e se nenhum \
               outro programa usa essa porta, e use \"Verificar de novo\". Por padrão, o Ollama atende só \
               neste computador, na porta 11434.",
        copyable: &[],
        source_url: SRC_FAQ,
    },
    GuideStep {
        id: STEP_RUNTIME_UNREACHABLE,
        title: "Indisponível neste runtime",
        body: "O modo local está indisponível neste runtime: o container da API do artigo2md não alcança o \
               Ollama que roda no seu Mac. O app não altera a configuração do Ollama nem da rede para mudar \
               isso. Você pode usar o assistente remoto ou trocar o runtime de containers.",
        copyable: &[],
        source_url: SRC_FAQ,
    },
];

/// Todos os passos (conteúdo embutido, sem rede).
pub fn all_steps() -> &'static [GuideStep] {
    &STEPS
}

fn step(id: &str) -> &'static GuideStep {
    STEPS
        .iter()
        .find(|s| s.id == id)
        .expect("passo do guia existe")
}

/// Passos que correspondem à situação diagnosticada. Com o Ollama local funcionando mas a sonda do
/// container sem alcance (`container_reachable == Some(false)`), acrescenta "indisponível neste runtime".
pub fn steps_for(state: OllamaState, container_reachable: Option<bool>) -> Vec<&'static GuideStep> {
    let ids: &[&str] = match state {
        OllamaState::NotInstalled => &[STEP_REQUIREMENT, STEP_INSTALL, STEP_START, STEP_GET_MODEL],
        OllamaState::InstalledStopped => &[STEP_START, STEP_CHECK_PORT, STEP_GET_MODEL],
        OllamaState::RunningNoModels => &[STEP_GET_MODEL],
        OllamaState::Ready => &[],
        OllamaState::Unreachable => &[STEP_UNREACHABLE],
    };
    let mut steps: Vec<&'static GuideStep> = ids.iter().map(|id| step(id)).collect();
    let local_works = matches!(state, OllamaState::RunningNoModels | OllamaState::Ready);
    if local_works && container_reachable == Some(false) {
        steps.push(step(STEP_RUNTIME_UNREACHABLE));
    }
    steps
}

#[cfg(test)]
mod tests {
    use super::*;

    const STATES: [OllamaState; 5] = [
        OllamaState::NotInstalled,
        OllamaState::InstalledStopped,
        OllamaState::RunningNoModels,
        OllamaState::Ready,
        OllamaState::Unreachable,
    ];

    fn all_text(step: &GuideStep) -> String {
        format!(
            "{} {} {} {}",
            step.title,
            step.body,
            step.copyable.join(" "),
            step.source_url
        )
    }

    #[test]
    fn every_step_has_an_official_source_and_complete_fields() {
        let official = ["https://docs.ollama.com/", "https://ollama.com/"];
        for s in all_steps() {
            assert!(!s.id.is_empty() && !s.title.is_empty() && !s.body.is_empty());
            assert!(
                official
                    .iter()
                    .any(|prefix| s.source_url.starts_with(prefix)),
                "passo {} sem fonte oficial: {}",
                s.id,
                s.source_url
            );
        }
        let mut ids: Vec<&str> = all_steps().iter().map(|s| s.id).collect();
        ids.sort_unstable();
        ids.dedup();
        assert_eq!(ids.len(), all_steps().len(), "ids repetidos");
    }

    #[test]
    fn the_guide_builds_no_http_client_and_runs_nothing() {
        // O guia é dado: nenhum cliente HTTP, nenhum processo, nenhum navegador (FR-021). O texto de
        // produção é o arquivo até o módulo de testes.
        let source = include_str!("guide.rs");
        let production = source.split("#[cfg(test)]").next().unwrap();
        for forbidden in [
            "reqwest",
            "Client::",
            "Command::",
            "std::process",
            "open::",
            "exec::",
        ] {
            assert!(!production.contains(forbidden), "guide.rs usa {forbidden}");
        }
    }

    #[test]
    fn content_is_embedded_and_serializes_without_any_network() {
        // O conteúdo é constante do binário: serializar não depende de rede nem de arquivo.
        let json = serde_json::to_value(all_steps()).unwrap();
        let list = json.as_array().unwrap();
        assert_eq!(list.len(), all_steps().len());
        for item in list {
            for field in ["id", "title", "body", "copyable", "source_url"] {
                assert!(item.get(field).is_some(), "falta {field}");
            }
        }
    }

    #[test]
    fn addresses_and_commands_are_copyable() {
        let install = step(STEP_INSTALL);
        assert_eq!(install.copyable, ["https://ollama.com/download/Ollama.dmg"]);
        let model = step(STEP_GET_MODEL);
        assert!(model.copyable.contains(&"ollama pull <modelo>"));
        assert!(model.copyable.contains(&"ollama pull gemma4:e2b"));
        // O texto não repete o endereço fora de `copyable` como link: o app não abre navegador.
        assert!(!install.body.contains("http"));
        // O endereço consultado depende da porta configurada: a interface o mostra a partir do diagnóstico,
        // então o guia (conteúdo fixo) não traz endereço com porta própria.
        assert!(step(STEP_UNREACHABLE).copyable.is_empty());
        assert!(step(STEP_CHECK_PORT).copyable.is_empty());
    }

    #[test]
    fn no_step_exposes_ollama_beyond_loopback_or_claims_tool_support() {
        for s in all_steps() {
            let text = all_text(s);
            assert!(!text.contains("0.0.0.0"), "{}", s.id);
            assert!(!text.to_uppercase().contains("OLLAMA_HOST"), "{}", s.id);
            let lower = text.to_lowercase();
            assert!(
                !lower.contains("tools") && !lower.contains("ferramenta"),
                "{}",
                s.id
            );
            assert!(!lower.contains("recomend"), "{}", s.id);
        }
    }

    #[test]
    fn steps_follow_the_diagnosed_state() {
        let ids = |state, container| -> Vec<&'static str> {
            steps_for(state, container).iter().map(|s| s.id).collect()
        };
        assert_eq!(
            ids(OllamaState::NotInstalled, None),
            [STEP_REQUIREMENT, STEP_INSTALL, STEP_START, STEP_GET_MODEL]
        );
        assert_eq!(
            ids(OllamaState::InstalledStopped, None),
            [STEP_START, STEP_CHECK_PORT, STEP_GET_MODEL]
        );
        assert_eq!(
            ids(OllamaState::RunningNoModels, Some(true)),
            [STEP_GET_MODEL]
        );
        assert!(ids(OllamaState::Ready, Some(true)).is_empty());
        assert!(ids(OllamaState::Ready, None).is_empty());
        assert_eq!(ids(OllamaState::Unreachable, None), [STEP_UNREACHABLE]);
    }

    #[test]
    fn the_port_hint_is_only_for_installed_and_stopped_and_points_to_the_settings() {
        for state in STATES {
            let has_hint = steps_for(state, None).iter().any(|s| s.id == STEP_CHECK_PORT);
            assert_eq!(has_hint, state == OllamaState::InstalledStopped, "{state:?}");
        }
        let hint = step(STEP_CHECK_PORT);
        assert!(hint.body.contains("Configurações"));
        assert!(hint.body.contains("porta"));
        assert!(hint.body.contains("11434"));
        // Sem busca: o texto não promete procurar o Ollama em outras portas nem inspecionar processos.
        assert!(hint.body.contains("não procura"));
    }

    #[test]
    fn unreachable_from_the_container_says_unavailable_in_this_runtime_without_workarounds() {
        let steps = steps_for(OllamaState::Ready, Some(false));
        let last = steps.last().unwrap();
        assert_eq!(last.id, STEP_RUNTIME_UNREACHABLE);
        assert!(last.title.contains("Indisponível neste runtime"));
        assert!(last.copyable.is_empty(), "sem comando de contorno");
        let lower = last.body.to_lowercase();
        assert!(lower.contains("não altera a configuração"));
        // Só com o Ollama local funcionando: parado ou não instalado não mostra esta mensagem.
        for state in [
            OllamaState::NotInstalled,
            OllamaState::InstalledStopped,
            OllamaState::Unreachable,
        ] {
            assert!(steps_for(state, Some(false))
                .iter()
                .all(|s| s.id != STEP_RUNTIME_UNREACHABLE));
        }
        assert_eq!(
            steps_for(OllamaState::RunningNoModels, Some(false)).len(),
            2
        );
    }

    #[test]
    fn every_state_has_only_known_steps() {
        for state in STATES {
            for s in steps_for(state, Some(false)) {
                assert!(all_steps().iter().any(|a| a.id == s.id));
            }
        }
    }
}
