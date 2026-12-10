//! Política de saída com o túnel ligado (FR-013, research D9, data-model `ExitPrompt`).
//!
//! `ExitCoordinator` é a máquina de estados do fechamento suspenso: decide, a partir de uma sondagem fresca
//! e da preferência `exitPolicy`, se o app sai direto, desliga o túnel antes ou pergunta; guarda o canal
//! `ExitPrompt` registrado pela interface (`sharing_exit_watch`) e aplica a resposta (`sharing_exit_decide`).
//! Tudo o que toca o mundo (sondagem, desligar, diálogo nativo, retomar o fechamento) passa pelo trait
//! `ExitEnv`, para a regra ser testada sem Docker, sem janela e sem rede.
//!
//! Garantias (FR-013, FR-042): nunca se encerra em silêncio depois de uma falha ao desligar; "Cancelar" (e
//! fechar o diálogo sem escolher) libera o fechamento suspenso sem encerrar e sem mexer no túnel; uma
//! resposta que não combina com a pergunta aberta é ignorada, nunca executada.

use std::sync::{Arc, Mutex, MutexGuard};

use serde::{Deserialize, Serialize};
use tauri::ipc::Channel;
use tauri_plugin_dialog::MessageDialogResult;

use crate::sharing::settings::ExitPolicy;
use crate::sharing::tunnel::TunnelPresence;

/// Tipo da pergunta (`ExitPrompt.kind`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum ExitPromptKind {
    /// Pergunta inicial: "Desligar e sair" / "Sair sem desligar" / "Cancelar".
    Ask,
    /// Mesma pergunta e mesmos botões, mas a sondagem não conseguiu confirmar se o túnel está ligado
    /// (`compose ps` falhou ou veio ilegível): o texto diz que o estado não foi confirmado.
    AskUnconfirmed,
    /// O desligamento falhou: "Tentar de novo" / "Sair assim mesmo" / "Cancelar".
    StopFailed,
}

/// `ExitPrompt` (data-model): núcleo → interface.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ExitPrompt {
    pub kind: ExitPromptKind,
    /// Só em `stopFailed`, e só se o texto pôde ser montado (repositório conhecido).
    pub manual_command: Option<String>,
}

/// `ExitChoice` (data-model): interface → núcleo.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "camelCase")]
pub enum ExitChoice {
    StopAndExit,
    ExitWithoutStopping,
    Cancel,
    Retry,
    ExitAnyway,
}

impl ExitChoice {
    /// A escolha responde a esta pergunta? `cancel` responde às duas.
    fn answers(self, kind: ExitPromptKind) -> bool {
        matches!(
            (kind, self),
            (_, ExitChoice::Cancel)
                | (
                    ExitPromptKind::Ask | ExitPromptKind::AskUnconfirmed,
                    ExitChoice::StopAndExit | ExitChoice::ExitWithoutStopping
                )
                | (
                    ExitPromptKind::StopFailed,
                    ExitChoice::Retry | ExitChoice::ExitAnyway
                )
        )
    }
}

/// Falha ao desligar o túnel na saída. Não carrega o motivo técnico: a interface mostra o aviso em português
/// e o comando manual (o motivo vai para o registro de operações do app, não para a pergunta).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StopFailure {
    pub manual_command: Option<String>,
}

/// Destino das perguntas (o canal registrado pela interface). `false` = o canal não entrega mais.
pub trait PromptSink: Send + Sync {
    fn send(&self, prompt: &ExitPrompt) -> bool;
}

impl PromptSink for Channel<ExitPrompt> {
    fn send(&self, prompt: &ExitPrompt) -> bool {
        Channel::send(self, prompt.clone()).is_ok()
    }
}

/// Tudo o que o coordenador pede ao mundo.
pub trait ExitEnv: Send + Sync {
    /// Sondagem FRESCA: o `cloudflared` está em execução agora? `Unconfirmed` quando a sondagem falhou ou veio
    /// ilegível: o app não pode afirmar que o túnel está desligado (dec-054, dec-077).
    fn tunnel_presence(&self) -> TunnelPresence;
    /// Preferência de saída vigente (`ask` se nada guardado).
    fn policy(&self) -> ExitPolicy;
    /// Desliga o túnel como operação de ciclo de vida (FR-033). `Ok` só com o túnel realmente desligado.
    fn stop_tunnel(&self) -> Result<(), StopFailure>;
    /// Diálogo nativo (bloqueante; só roda fora da thread principal) quando não há canal registrado.
    fn native_choose(&self, prompt: &ExitPrompt) -> ExitChoice;
    /// Retoma o fechamento existente (pool, operações em andamento, saída).
    fn resume(&self);
    /// Roda `job` fora da thread atual (desligar e diálogo nativo demoram).
    fn spawn(&self, job: Box<dyn FnOnce() + Send>) {
        std::thread::spawn(job);
    }
}

#[derive(Default)]
struct Inner {
    sink: Option<Arc<dyn PromptSink>>,
    /// Pergunta aberta, à espera da resposta.
    pending: Option<ExitPromptKind>,
    /// Sondando ou desligando: nenhuma resposta é aceita nem outra pergunta aberta.
    busy: bool,
    /// A decisão de sair já foi tomada; os próximos pedidos de saída passam direto.
    proceeded: bool,
}

#[derive(Clone)]
pub struct ExitCoordinator {
    env: Arc<dyn ExitEnv>,
    inner: Arc<Mutex<Inner>>,
}

impl ExitCoordinator {
    pub fn new(env: Arc<dyn ExitEnv>) -> Self {
        Self {
            env,
            inner: Arc::new(Mutex::new(Inner::default())),
        }
    }

    fn lock(&self) -> MutexGuard<'_, Inner> {
        self.inner.lock().unwrap_or_else(|p| p.into_inner())
    }

    /// `sharing_exit_watch`: registra (ou substitui) o canal das perguntas.
    pub fn watch(&self, sink: Arc<dyn PromptSink>) {
        self.lock().sink = Some(sink);
    }

    /// Pedido de saída. `true` = o fechamento ficou suspenso (a pergunta, o desligamento ou a espera da
    /// resposta cuidam do resto); `false` = nada a fazer aqui, o fechamento existente segue.
    pub fn begin_close(&self) -> bool {
        {
            let mut state = self.lock();
            if state.proceeded {
                return false;
            }
            if state.busy || state.pending.is_some() {
                // Já há uma pergunta aberta ou um desligamento em curso: este pedido não faz nada.
                return true;
            }
            state.busy = true;
        }
        // Sondagem fresca, fora do `Mutex` (pode levar segundos).
        // Só `Absent` segue direto; sondagem que não confirma nada vale como "possivelmente ligado".
        let presence = self.env.tunnel_presence();
        if presence == TunnelPresence::Absent {
            self.lock().busy = false;
            return false;
        }
        match self.env.policy() {
            ExitPolicy::ExitWithoutStopping => {
                self.lock().busy = false;
                false
            }
            ExitPolicy::StopAndExit => {
                self.spawn_stop();
                true
            }
            ExitPolicy::Ask => {
                let kind = if presence == TunnelPresence::Unconfirmed {
                    ExitPromptKind::AskUnconfirmed
                } else {
                    ExitPromptKind::Ask
                };
                self.present(kind, None);
                true
            }
        }
    }

    /// `sharing_exit_decide`. Resposta que não combina com a pergunta aberta (ou sem pergunta aberta, ou
    /// com um desligamento em curso) é ignorada: nada é executado.
    pub fn decide(&self, choice: ExitChoice) {
        enum Action {
            Ignore,
            Release,
            Resume,
            Stop,
        }
        let action = {
            let mut state = self.lock();
            match state.pending {
                Some(kind) if !state.busy && choice.answers(kind) => {
                    state.pending = None;
                    match choice {
                        ExitChoice::Cancel => Action::Release,
                        ExitChoice::ExitWithoutStopping | ExitChoice::ExitAnyway => {
                            state.proceeded = true;
                            Action::Resume
                        }
                        ExitChoice::StopAndExit | ExitChoice::Retry => {
                            state.busy = true;
                            Action::Stop
                        }
                    }
                }
                _ => Action::Ignore,
            }
        };
        match action {
            Action::Ignore | Action::Release => {}
            Action::Resume => self.env.resume(),
            Action::Stop => self.spawn_stop(),
        }
    }

    fn spawn_stop(&self) {
        let me = self.clone();
        self.env.spawn(Box::new(move || me.run_stop()));
    }

    /// Desliga o túnel (`busy` já está marcado). Sucesso retoma o fechamento; falha NUNCA encerra: abre a
    /// pergunta de falha com o comando manual.
    fn run_stop(&self) {
        match self.env.stop_tunnel() {
            Ok(()) => {
                {
                    let mut state = self.lock();
                    state.busy = false;
                    state.proceeded = true;
                }
                self.env.resume();
            }
            Err(failure) => self.present(ExitPromptKind::StopFailed, failure.manual_command),
        }
    }

    /// Abre a pergunta: pelo canal da interface; sem canal (ou com o canal que não entrega mais) pelo
    /// diálogo nativo, fora da thread atual.
    fn present(&self, kind: ExitPromptKind, manual_command: Option<String>) {
        let prompt = ExitPrompt {
            kind,
            manual_command,
        };
        let sink = {
            let mut state = self.lock();
            state.pending = Some(kind);
            state.busy = false;
            state.sink.clone()
        };
        if let Some(sink) = sink {
            if sink.send(&prompt) {
                return;
            }
            // Canal morto (a interface foi recarregada ou fechada): esquece-o, a menos que já tenha sido trocado.
            let mut state = self.lock();
            if state.sink.as_ref().is_some_and(|s| Arc::ptr_eq(s, &sink)) {
                state.sink = None;
            }
        }
        let me = self.clone();
        self.env.spawn(Box::new(move || {
            let choice = me.env.native_choose(&prompt);
            me.decide(choice);
        }));
    }
}

/// Botões do diálogo nativo (Sim / Não / Cancelar), por tipo de pergunta.
pub fn native_labels(kind: ExitPromptKind) -> (&'static str, &'static str, &'static str) {
    match kind {
        ExitPromptKind::Ask | ExitPromptKind::AskUnconfirmed => {
            ("Desligar e sair", "Sair sem desligar", "Cancelar")
        }
        ExitPromptKind::StopFailed => ("Tentar de novo", "Sair assim mesmo", "Cancelar"),
    }
}

/// Título do diálogo nativo.
pub fn native_title(kind: ExitPromptKind) -> &'static str {
    match kind {
        ExitPromptKind::Ask => "Túnel externo ligado",
        ExitPromptKind::AskUnconfirmed => "Túnel externo possivelmente ligado",
        ExitPromptKind::StopFailed => "Não foi possível desligar o túnel",
    }
}

/// Texto do diálogo nativo (português).
pub fn native_message(prompt: &ExitPrompt) -> String {
    match prompt.kind {
        ExitPromptKind::Ask => "O túnel de acesso externo está ligado. Saindo sem desligar, o acesso \
            externo continua ligado sem o app aberto. Deseja desligar o túnel antes de sair?"
            .to_string(),
        ExitPromptKind::AskUnconfirmed => "Não foi possível confirmar se o túnel de acesso externo está ligado: \
            o estado dele não pôde ser lido agora. Ele pode estar ligado, e saindo sem desligar o acesso externo \
            continua ligado sem o app aberto. Deseja tentar desligar o túnel antes de sair?"
            .to_string(),
        ExitPromptKind::StopFailed => match prompt.manual_command.as_deref() {
            Some(command) => format!(
                "Não foi possível desligar o túnel. O acesso externo continua ligado. Para desligar à mão, \
                 rode no terminal:\n\n{command}"
            ),
            None => "Não foi possível desligar o túnel. O acesso externo continua ligado. Tente desligar \
                o serviço cloudflared pelo Docker."
                .to_string(),
        },
    }
}

/// Traduz o botão do diálogo nativo em escolha. Fechar o diálogo, ou qualquer resultado desconhecido, é
/// `cancel` (FR-042).
pub fn native_choice(kind: ExitPromptKind, result: &MessageDialogResult) -> ExitChoice {
    let (yes_label, no_label, _) = native_labels(kind);
    let (yes, no) = match kind {
        ExitPromptKind::Ask | ExitPromptKind::AskUnconfirmed => {
            (ExitChoice::StopAndExit, ExitChoice::ExitWithoutStopping)
        }
        ExitPromptKind::StopFailed => (ExitChoice::Retry, ExitChoice::ExitAnyway),
    };
    match result {
        MessageDialogResult::Yes => yes,
        MessageDialogResult::No => no,
        MessageDialogResult::Custom(label) if label == yes_label => yes,
        MessageDialogResult::Custom(label) if label == no_label => no,
        _ => ExitChoice::Cancel,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::error::ErrorCode;
    use std::collections::VecDeque;
    use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};

    const MANUAL: &str = "docker compose --profile tunnel stop cloudflared";

    struct FakeSink {
        prompts: Mutex<Vec<ExitPrompt>>,
        delivers: AtomicBool,
    }

    impl FakeSink {
        fn new() -> Arc<Self> {
            Arc::new(Self {
                prompts: Mutex::new(Vec::new()),
                delivers: AtomicBool::new(true),
            })
        }
        fn kinds(&self) -> Vec<ExitPromptKind> {
            self.prompts
                .lock()
                .unwrap()
                .iter()
                .map(|p| p.kind)
                .collect()
        }
        fn last(&self) -> ExitPrompt {
            self.prompts.lock().unwrap().last().cloned().unwrap()
        }
    }

    impl PromptSink for FakeSink {
        fn send(&self, prompt: &ExitPrompt) -> bool {
            self.prompts.lock().unwrap().push(prompt.clone());
            self.delivers.load(Ordering::SeqCst)
        }
    }

    struct FakeEnv {
        running: AtomicBool,
        /// A sondagem não conseguiu confirmar nada (`compose ps` falhou ou veio ilegível).
        unconfirmed: AtomicBool,
        policy: Mutex<ExitPolicy>,
        stops: Mutex<VecDeque<Result<(), StopFailure>>>,
        natives: Mutex<VecDeque<ExitChoice>>,
        native_prompts: Mutex<Vec<ExitPrompt>>,
        probes: AtomicUsize,
        stop_calls: AtomicUsize,
        resumes: AtomicUsize,
    }

    impl FakeEnv {
        fn new(running: bool, policy: ExitPolicy) -> Arc<Self> {
            Arc::new(Self {
                running: AtomicBool::new(running),
                unconfirmed: AtomicBool::new(false),
                policy: Mutex::new(policy),
                stops: Mutex::new(VecDeque::new()),
                natives: Mutex::new(VecDeque::new()),
                native_prompts: Mutex::new(Vec::new()),
                probes: AtomicUsize::new(0),
                stop_calls: AtomicUsize::new(0),
                resumes: AtomicUsize::new(0),
            })
        }
        fn unreadable(policy: ExitPolicy) -> Arc<Self> {
            let env = Self::new(false, policy);
            env.unconfirmed.store(true, Ordering::SeqCst);
            env
        }
        fn script_stops(&self, results: Vec<Result<(), StopFailure>>) {
            *self.stops.lock().unwrap() = results.into();
        }
        fn script_natives(&self, choices: Vec<ExitChoice>) {
            *self.natives.lock().unwrap() = choices.into();
        }
        fn stops(&self) -> usize {
            self.stop_calls.load(Ordering::SeqCst)
        }
        fn resumes(&self) -> usize {
            self.resumes.load(Ordering::SeqCst)
        }
    }

    impl ExitEnv for FakeEnv {
        fn tunnel_presence(&self) -> TunnelPresence {
            self.probes.fetch_add(1, Ordering::SeqCst);
            if self.unconfirmed.load(Ordering::SeqCst) {
                TunnelPresence::Unconfirmed
            } else if self.running.load(Ordering::SeqCst) {
                TunnelPresence::Running
            } else {
                TunnelPresence::Absent
            }
        }
        fn policy(&self) -> ExitPolicy {
            *self.policy.lock().unwrap()
        }
        fn stop_tunnel(&self) -> Result<(), StopFailure> {
            self.stop_calls.fetch_add(1, Ordering::SeqCst);
            self.stops
                .lock()
                .unwrap()
                .pop_front()
                .expect("desligar não previsto")
        }
        fn native_choose(&self, prompt: &ExitPrompt) -> ExitChoice {
            self.native_prompts.lock().unwrap().push(prompt.clone());
            self.natives
                .lock()
                .unwrap()
                .pop_front()
                .expect("diálogo nativo não previsto")
        }
        fn resume(&self) {
            self.resumes.fetch_add(1, Ordering::SeqCst);
        }
        /// Os testes rodam o trabalho na própria thread: o resultado já está visível na linha seguinte.
        fn spawn(&self, job: Box<dyn FnOnce() + Send>) {
            job();
        }
    }

    fn fail() -> Result<(), StopFailure> {
        Err(StopFailure {
            manual_command: Some(MANUAL.to_string()),
        })
    }

    fn asking(running: bool) -> (Arc<FakeEnv>, Arc<FakeSink>, ExitCoordinator) {
        let env = FakeEnv::new(running, ExitPolicy::Ask);
        let sink = FakeSink::new();
        let coordinator = ExitCoordinator::new(env.clone());
        coordinator.watch(sink.clone());
        (env, sink, coordinator)
    }

    // ---- contrato de entrada e saída -------------------------------------------------------------

    #[test]
    fn the_prompt_serializes_with_the_data_model_keys() {
        let ask = ExitPrompt {
            kind: ExitPromptKind::Ask,
            manual_command: None,
        };
        assert_eq!(
            serde_json::to_value(&ask).unwrap(),
            serde_json::json!({"kind": "ask", "manualCommand": null})
        );
        let failed = ExitPrompt {
            kind: ExitPromptKind::StopFailed,
            manual_command: Some(MANUAL.to_string()),
        };
        assert_eq!(
            serde_json::to_value(&failed).unwrap(),
            serde_json::json!({"kind": "stopFailed", "manualCommand": MANUAL})
        );
    }

    #[test]
    fn the_five_choices_parse_and_nothing_else_does() {
        for (text, choice) in [
            ("stopAndExit", ExitChoice::StopAndExit),
            ("exitWithoutStopping", ExitChoice::ExitWithoutStopping),
            ("cancel", ExitChoice::Cancel),
            ("retry", ExitChoice::Retry),
            ("exitAnyway", ExitChoice::ExitAnyway),
        ] {
            assert_eq!(
                serde_json::from_value::<ExitChoice>(serde_json::json!(text)).unwrap(),
                choice
            );
        }
        for bad in ["", "exit", "StopAndExit", "stop_and_exit", "sair"] {
            assert!(
                serde_json::from_value::<ExitChoice>(serde_json::json!(bad)).is_err(),
                "{bad}"
            );
        }
    }

    // ---- sem túnel ligado (FR-013d) --------------------------------------------------------------

    #[test]
    fn without_a_running_tunnel_the_exit_follows_the_existing_behaviour_without_asking() {
        for policy in [
            ExitPolicy::Ask,
            ExitPolicy::StopAndExit,
            ExitPolicy::ExitWithoutStopping,
        ] {
            let env = FakeEnv::new(false, policy);
            let sink = FakeSink::new();
            let coordinator = ExitCoordinator::new(env.clone());
            coordinator.watch(sink.clone());
            assert!(!coordinator.begin_close(), "{policy:?}");
            assert!(sink.kinds().is_empty());
            assert_eq!(env.stops(), 0);
            assert_eq!(
                env.resumes(),
                0,
                "quem retoma é o fechamento existente, não o coordenador"
            );
            assert_eq!(
                env.probes.load(Ordering::SeqCst),
                1,
                "uma sondagem fresca por pedido"
            );
            // Sem túnel, cada novo pedido sonda de novo (nunca guarda a resposta anterior).
            assert!(!coordinator.begin_close());
            assert_eq!(env.probes.load(Ordering::SeqCst), 2);
        }
    }

    // ---- exitPolicy = ask ------------------------------------------------------------------------

    #[test]
    fn with_ask_the_close_is_suspended_and_the_interface_gets_the_ask_prompt() {
        let (env, sink, coordinator) = asking(true);
        assert!(coordinator.begin_close());
        assert_eq!(
            sink.prompts.lock().unwrap().as_slice(),
            [ExitPrompt {
                kind: ExitPromptKind::Ask,
                manual_command: None
            }]
        );
        assert_eq!(env.stops(), 0);
        assert_eq!(env.resumes(), 0);
    }

    #[test]
    fn stop_and_exit_stops_the_tunnel_and_then_resumes_the_close() {
        let (env, _sink, coordinator) = asking(true);
        env.script_stops(vec![Ok(())]);
        assert!(coordinator.begin_close());
        coordinator.decide(ExitChoice::StopAndExit);
        assert_eq!(env.stops(), 1);
        assert_eq!(env.resumes(), 1);
    }

    #[test]
    fn exit_without_stopping_resumes_without_touching_the_tunnel() {
        let (env, _sink, coordinator) = asking(true);
        assert!(coordinator.begin_close());
        coordinator.decide(ExitChoice::ExitWithoutStopping);
        assert_eq!(env.stops(), 0);
        assert_eq!(env.resumes(), 1);
    }

    #[test]
    fn cancel_releases_the_suspended_close_without_exiting_or_touching_the_tunnel() {
        let (env, sink, coordinator) = asking(true);
        assert!(coordinator.begin_close());
        coordinator.decide(ExitChoice::Cancel);
        assert_eq!(env.stops(), 0);
        assert_eq!(env.resumes(), 0);
        // Liberado: o próximo pedido de saída pergunta de novo.
        assert!(coordinator.begin_close());
        assert_eq!(sink.kinds(), [ExitPromptKind::Ask, ExitPromptKind::Ask]);
    }

    #[test]
    fn a_second_exit_request_while_the_prompt_is_open_does_not_open_another() {
        let (env, sink, coordinator) = asking(true);
        assert!(coordinator.begin_close());
        assert!(coordinator.begin_close());
        assert_eq!(sink.kinds(), [ExitPromptKind::Ask]);
        assert_eq!(env.probes.load(Ordering::SeqCst), 1);
    }

    // ---- falha ao desligar (FR-013c) -------------------------------------------------------------

    #[test]
    fn a_failed_stop_never_exits_silently_and_shows_the_manual_command() {
        let (env, sink, coordinator) = asking(true);
        env.script_stops(vec![fail()]);
        assert!(coordinator.begin_close());
        coordinator.decide(ExitChoice::StopAndExit);
        assert_eq!(env.resumes(), 0);
        assert_eq!(
            sink.last(),
            ExitPrompt {
                kind: ExitPromptKind::StopFailed,
                manual_command: Some(MANUAL.to_string())
            }
        );
        // O fechamento continua suspenso: outro pedido de saída não retoma nada.
        assert!(coordinator.begin_close());
        assert_eq!(env.resumes(), 0);
    }

    #[test]
    fn retry_stops_again_and_exit_anyway_leaves_without_stopping() {
        let (env, sink, coordinator) = asking(true);
        env.script_stops(vec![fail(), fail(), Ok(())]);
        assert!(coordinator.begin_close());
        coordinator.decide(ExitChoice::StopAndExit);
        coordinator.decide(ExitChoice::Retry);
        assert_eq!(env.stops(), 2);
        assert_eq!(env.resumes(), 0);
        assert_eq!(
            sink.kinds(),
            [
                ExitPromptKind::Ask,
                ExitPromptKind::StopFailed,
                ExitPromptKind::StopFailed
            ]
        );
        coordinator.decide(ExitChoice::Retry);
        assert_eq!(env.stops(), 3);
        assert_eq!(env.resumes(), 1);

        let (env, _sink, coordinator) = asking(true);
        env.script_stops(vec![fail()]);
        assert!(coordinator.begin_close());
        coordinator.decide(ExitChoice::StopAndExit);
        coordinator.decide(ExitChoice::ExitAnyway);
        assert_eq!(
            env.stops(),
            1,
            "\"Sair assim mesmo\" não tenta desligar de novo"
        );
        assert_eq!(env.resumes(), 1);
    }

    #[test]
    fn cancel_after_a_failed_stop_releases_the_close_and_keeps_the_tunnel_as_it_is() {
        let (env, sink, coordinator) = asking(true);
        env.script_stops(vec![fail()]);
        assert!(coordinator.begin_close());
        coordinator.decide(ExitChoice::StopAndExit);
        coordinator.decide(ExitChoice::Cancel);
        assert_eq!(env.stops(), 1);
        assert_eq!(env.resumes(), 0);
        assert!(coordinator.begin_close());
        assert_eq!(sink.last().kind, ExitPromptKind::Ask);
    }

    #[test]
    fn a_stop_refused_by_another_lifecycle_operation_is_a_failure_not_a_silent_exit() {
        // FR-033: o desligar da saída passa pelo portão de operações; a recusa (`operationInProgress`)
        // chega aqui como falha do desligar. O mapeamento real está em `AppExitEnv`; aqui, o efeito.
        let (env, sink, coordinator) = asking(true);
        env.script_stops(vec![Err(StopFailure {
            manual_command: None,
        })]);
        assert!(coordinator.begin_close());
        coordinator.decide(ExitChoice::StopAndExit);
        assert_eq!(env.resumes(), 0);
        assert_eq!(
            sink.last(),
            ExitPrompt {
                kind: ExitPromptKind::StopFailed,
                manual_command: None
            }
        );
        assert_eq!(
            ErrorCode::OperationInProgress.as_str(),
            "operationInProgress"
        );
    }

    // ---- preferências guardadas (FR-013b) --------------------------------------------------------

    #[test]
    fn stored_stop_and_exit_stops_without_asking_and_then_resumes() {
        let env = FakeEnv::new(true, ExitPolicy::StopAndExit);
        let sink = FakeSink::new();
        let coordinator = ExitCoordinator::new(env.clone());
        coordinator.watch(sink.clone());
        env.script_stops(vec![Ok(())]);
        assert!(coordinator.begin_close());
        assert!(sink.kinds().is_empty());
        assert_eq!(env.stops(), 1);
        assert_eq!(env.resumes(), 1);
        // Decidido: pedidos seguintes passam direto.
        assert!(!coordinator.begin_close());
    }

    #[test]
    fn stored_stop_and_exit_with_a_failure_asks_with_the_failure_prompt() {
        let env = FakeEnv::new(true, ExitPolicy::StopAndExit);
        let sink = FakeSink::new();
        let coordinator = ExitCoordinator::new(env.clone());
        coordinator.watch(sink.clone());
        env.script_stops(vec![fail()]);
        assert!(coordinator.begin_close());
        assert_eq!(env.resumes(), 0);
        assert_eq!(sink.kinds(), [ExitPromptKind::StopFailed]);
        coordinator.decide(ExitChoice::ExitAnyway);
        assert_eq!(env.resumes(), 1);
    }

    #[test]
    fn stored_exit_without_stopping_follows_the_existing_close_without_asking_or_stopping() {
        let env = FakeEnv::new(true, ExitPolicy::ExitWithoutStopping);
        let sink = FakeSink::new();
        let coordinator = ExitCoordinator::new(env.clone());
        coordinator.watch(sink.clone());
        assert!(!coordinator.begin_close());
        assert!(sink.kinds().is_empty());
        assert_eq!(env.stops(), 0);
        assert_eq!(env.resumes(), 0);
    }

    // ---- respostas que não combinam -------------------------------------------------------------

    #[test]
    fn an_answer_that_does_not_match_the_open_prompt_is_ignored_and_executes_nothing() {
        let (env, sink, coordinator) = asking(true);
        // Sem pergunta aberta.
        for choice in [
            ExitChoice::StopAndExit,
            ExitChoice::ExitWithoutStopping,
            ExitChoice::Retry,
            ExitChoice::ExitAnyway,
            ExitChoice::Cancel,
        ] {
            coordinator.decide(choice);
        }
        assert_eq!((env.stops(), env.resumes()), (0, 0));
        // Pergunta `ask` aberta: respostas da falha não valem.
        assert!(coordinator.begin_close());
        coordinator.decide(ExitChoice::Retry);
        coordinator.decide(ExitChoice::ExitAnyway);
        assert_eq!((env.stops(), env.resumes()), (0, 0));
        // Falha aberta: respostas da pergunta inicial não valem.
        env.script_stops(vec![fail()]);
        coordinator.decide(ExitChoice::StopAndExit);
        assert_eq!(env.stops(), 1);
        coordinator.decide(ExitChoice::StopAndExit);
        coordinator.decide(ExitChoice::ExitWithoutStopping);
        assert_eq!((env.stops(), env.resumes()), (1, 0));
        assert_eq!(sink.last().kind, ExitPromptKind::StopFailed);
        // A resposta certa ainda vale depois das erradas.
        coordinator.decide(ExitChoice::ExitAnyway);
        assert_eq!(env.resumes(), 1);
    }

    #[test]
    fn a_decision_is_applied_once() {
        let (env, _sink, coordinator) = asking(true);
        env.script_stops(vec![Ok(())]);
        assert!(coordinator.begin_close());
        coordinator.decide(ExitChoice::StopAndExit);
        coordinator.decide(ExitChoice::StopAndExit);
        coordinator.decide(ExitChoice::ExitWithoutStopping);
        assert_eq!((env.stops(), env.resumes()), (1, 1));
    }

    // ---- sem canal registrado: diálogo nativo ----------------------------------------------------

    #[test]
    fn without_a_registered_channel_the_native_dialog_asks_and_its_answer_is_applied() {
        let env = FakeEnv::new(true, ExitPolicy::Ask);
        let coordinator = ExitCoordinator::new(env.clone());
        env.script_natives(vec![ExitChoice::StopAndExit]);
        env.script_stops(vec![Ok(())]);
        assert!(coordinator.begin_close());
        assert_eq!(
            env.native_prompts.lock().unwrap().as_slice(),
            [ExitPrompt {
                kind: ExitPromptKind::Ask,
                manual_command: None
            }]
        );
        assert_eq!((env.stops(), env.resumes()), (1, 1));
    }

    #[test]
    fn the_native_dialog_also_covers_a_failed_stop_and_cancel_releases() {
        let env = FakeEnv::new(true, ExitPolicy::Ask);
        let coordinator = ExitCoordinator::new(env.clone());
        env.script_natives(vec![
            ExitChoice::StopAndExit,
            ExitChoice::Retry,
            ExitChoice::Cancel,
        ]);
        env.script_stops(vec![fail(), fail()]);
        assert!(coordinator.begin_close());
        let prompts = env.native_prompts.lock().unwrap().clone();
        assert_eq!(
            prompts.iter().map(|p| p.kind).collect::<Vec<_>>(),
            [
                ExitPromptKind::Ask,
                ExitPromptKind::StopFailed,
                ExitPromptKind::StopFailed
            ]
        );
        assert_eq!(prompts[1].manual_command.as_deref(), Some(MANUAL));
        assert_eq!((env.stops(), env.resumes()), (2, 0));
        // Cancelado: o fechamento foi liberado.
        env.script_natives(vec![ExitChoice::Cancel]);
        assert!(coordinator.begin_close());
        assert_eq!(env.native_prompts.lock().unwrap().len(), 4);
    }

    #[test]
    fn a_channel_that_stopped_delivering_falls_back_to_the_native_dialog() {
        let env = FakeEnv::new(true, ExitPolicy::Ask);
        let sink = FakeSink::new();
        sink.delivers.store(false, Ordering::SeqCst);
        let coordinator = ExitCoordinator::new(env.clone());
        coordinator.watch(sink.clone());
        env.script_natives(vec![ExitChoice::ExitWithoutStopping]);
        assert!(coordinator.begin_close());
        assert_eq!(
            sink.kinds(),
            [ExitPromptKind::Ask],
            "tentou o canal primeiro"
        );
        assert_eq!(env.native_prompts.lock().unwrap().len(), 1);
        assert_eq!((env.stops(), env.resumes()), (0, 1));
    }

    #[test]
    fn registering_a_new_channel_replaces_the_previous_one() {
        let env = FakeEnv::new(true, ExitPolicy::Ask);
        let (first, second) = (FakeSink::new(), FakeSink::new());
        let coordinator = ExitCoordinator::new(env.clone());
        coordinator.watch(first.clone());
        coordinator.watch(second.clone());
        assert!(coordinator.begin_close());
        assert!(first.kinds().is_empty());
        assert_eq!(second.kinds(), [ExitPromptKind::Ask]);
    }

    // ---- sondagem que não confirma nada (dec-054, resposta do operador em dec-077) ---------------

    #[test]
    fn the_unconfirmed_prompt_serializes_with_its_own_kind() {
        let prompt = ExitPrompt {
            kind: ExitPromptKind::AskUnconfirmed,
            manual_command: None,
        };
        assert_eq!(
            serde_json::to_value(&prompt).unwrap(),
            serde_json::json!({"kind": "askUnconfirmed", "manualCommand": null})
        );
    }

    #[test]
    fn with_ask_an_unreadable_probe_never_exits_without_asking() {
        let env = FakeEnv::unreadable(ExitPolicy::Ask);
        let sink = FakeSink::new();
        let coordinator = ExitCoordinator::new(env.clone());
        coordinator.watch(sink.clone());
        assert!(coordinator.begin_close(), "o fechamento fica suspenso");
        assert_eq!(sink.kinds(), [ExitPromptKind::AskUnconfirmed]);
        assert_eq!((env.stops(), env.resumes()), (0, 0));
        // As mesmas três respostas da pergunta inicial valem; as da falha, não.
        coordinator.decide(ExitChoice::Retry);
        coordinator.decide(ExitChoice::ExitAnyway);
        assert_eq!((env.stops(), env.resumes()), (0, 0));
        env.script_stops(vec![Ok(())]);
        coordinator.decide(ExitChoice::StopAndExit);
        assert_eq!((env.stops(), env.resumes()), (1, 1));
    }

    #[test]
    fn an_unreadable_probe_follows_exit_without_stopping_and_cancel_like_the_ask_prompt() {
        let env = FakeEnv::unreadable(ExitPolicy::Ask);
        let sink = FakeSink::new();
        let coordinator = ExitCoordinator::new(env.clone());
        coordinator.watch(sink.clone());
        assert!(coordinator.begin_close());
        coordinator.decide(ExitChoice::Cancel);
        assert_eq!((env.stops(), env.resumes()), (0, 0));
        assert!(coordinator.begin_close(), "liberado: pergunta de novo");
        coordinator.decide(ExitChoice::ExitWithoutStopping);
        assert_eq!((env.stops(), env.resumes()), (0, 1));
        assert_eq!(
            sink.kinds(),
            [
                ExitPromptKind::AskUnconfirmed,
                ExitPromptKind::AskUnconfirmed
            ]
        );
    }

    #[test]
    fn with_stop_and_exit_an_unreadable_probe_tries_to_stop_and_a_failure_still_asks() {
        let env = FakeEnv::unreadable(ExitPolicy::StopAndExit);
        let sink = FakeSink::new();
        let coordinator = ExitCoordinator::new(env.clone());
        coordinator.watch(sink.clone());
        env.script_stops(vec![fail()]);
        assert!(coordinator.begin_close());
        assert_eq!(env.stops(), 1);
        assert_eq!(sink.kinds(), [ExitPromptKind::StopFailed]);
        assert_eq!(env.resumes(), 0);

        let env = FakeEnv::unreadable(ExitPolicy::StopAndExit);
        let coordinator = ExitCoordinator::new(env.clone());
        env.script_stops(vec![Ok(())]);
        assert!(coordinator.begin_close());
        assert_eq!((env.stops(), env.resumes()), (1, 1));
    }

    #[test]
    fn with_exit_without_stopping_an_unreadable_probe_exits_without_asking() {
        let env = FakeEnv::unreadable(ExitPolicy::ExitWithoutStopping);
        let sink = FakeSink::new();
        let coordinator = ExitCoordinator::new(env.clone());
        coordinator.watch(sink.clone());
        assert!(!coordinator.begin_close());
        assert!(sink.kinds().is_empty());
        assert_eq!((env.stops(), env.resumes()), (0, 0));
    }

    #[test]
    fn the_native_dialog_covers_the_unconfirmed_prompt_with_the_ask_buttons() {
        let env = FakeEnv::unreadable(ExitPolicy::Ask);
        let coordinator = ExitCoordinator::new(env.clone());
        env.script_natives(vec![ExitChoice::ExitWithoutStopping]);
        assert!(coordinator.begin_close());
        assert_eq!(
            env.native_prompts.lock().unwrap().as_slice(),
            [ExitPrompt {
                kind: ExitPromptKind::AskUnconfirmed,
                manual_command: None
            }]
        );
        assert_eq!((env.stops(), env.resumes()), (0, 1));
        assert_eq!(
            native_labels(ExitPromptKind::AskUnconfirmed),
            native_labels(ExitPromptKind::Ask)
        );
        use MessageDialogResult as R;
        assert_eq!(
            native_choice(ExitPromptKind::AskUnconfirmed, &R::Yes),
            ExitChoice::StopAndExit
        );
        assert_eq!(
            native_choice(ExitPromptKind::AskUnconfirmed, &R::No),
            ExitChoice::ExitWithoutStopping
        );
        assert_eq!(
            native_choice(ExitPromptKind::AskUnconfirmed, &R::Ok),
            ExitChoice::Cancel
        );
    }

    #[test]
    fn the_unconfirmed_text_is_honest_that_the_state_could_not_be_confirmed() {
        let prompt = ExitPrompt {
            kind: ExitPromptKind::AskUnconfirmed,
            manual_command: None,
        };
        let text = native_message(&prompt);
        assert!(text.contains("Não foi possível confirmar"), "{text}");
        assert!(text.contains("pode estar ligado"), "{text}");
        assert!(text.contains("continua ligado"), "{text}");
        assert!(
            !text.contains("está ligado."),
            "não afirma o que não confirmou: {text}"
        );
        assert_ne!(native_title(ExitPromptKind::AskUnconfirmed), "");
        assert_ne!(
            native_title(ExitPromptKind::AskUnconfirmed),
            native_title(ExitPromptKind::Ask)
        );
    }

    // ---- diálogo nativo: textos e botões ---------------------------------------------------------

    #[test]
    fn native_texts_are_in_portuguese_and_say_that_external_access_stays_on() {
        let ask = ExitPrompt {
            kind: ExitPromptKind::Ask,
            manual_command: None,
        };
        let text = native_message(&ask);
        assert!(text.contains("acesso externo continua ligado"), "{text}");
        assert!(text.contains("sem o app aberto"), "{text}");
        assert_eq!(
            native_labels(ExitPromptKind::Ask),
            ("Desligar e sair", "Sair sem desligar", "Cancelar")
        );
        assert_eq!(
            native_labels(ExitPromptKind::StopFailed),
            ("Tentar de novo", "Sair assim mesmo", "Cancelar")
        );
        let failed = ExitPrompt {
            kind: ExitPromptKind::StopFailed,
            manual_command: Some(MANUAL.to_string()),
        };
        let text = native_message(&failed);
        assert!(text.contains("Não foi possível desligar o túnel"), "{text}");
        assert!(text.contains(MANUAL), "{text}");
        let no_command = native_message(&ExitPrompt {
            kind: ExitPromptKind::StopFailed,
            manual_command: None,
        });
        assert!(no_command.contains("Não foi possível desligar o túnel"));
        assert!(!no_command.contains("docker"));
        assert_ne!(native_title(ExitPromptKind::Ask), "");
        assert_ne!(native_title(ExitPromptKind::StopFailed), "");
    }

    #[test]
    fn native_buttons_map_to_choices_and_closing_the_dialog_is_cancel() {
        use ExitChoice::*;
        use MessageDialogResult as R;
        for (kind, yes, no) in [
            (ExitPromptKind::Ask, StopAndExit, ExitWithoutStopping),
            (ExitPromptKind::StopFailed, Retry, ExitAnyway),
        ] {
            let (yes_label, no_label, cancel_label) = native_labels(kind);
            assert_eq!(native_choice(kind, &R::Yes), yes);
            assert_eq!(native_choice(kind, &R::No), no);
            assert_eq!(native_choice(kind, &R::Custom(yes_label.to_string())), yes);
            assert_eq!(native_choice(kind, &R::Custom(no_label.to_string())), no);
            assert_eq!(
                native_choice(kind, &R::Custom(cancel_label.to_string())),
                Cancel
            );
            assert_eq!(native_choice(kind, &R::Cancel), Cancel);
            // Resultado desconhecido nunca vira "sair": é cancelar.
            assert_eq!(native_choice(kind, &R::Ok), Cancel);
            assert_eq!(native_choice(kind, &R::Custom("outro".to_string())), Cancel);
        }
    }
}
