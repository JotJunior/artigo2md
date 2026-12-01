//! Resolução de `docker`, `uv` e `colima` num app aberto pelo Finder (research Decision 3;
//! plan.md M6, M7).
//!
//! Ordem: (1) `/bin/zsh -l -c 'whence -p <nome>'` (nome fixo no código, stdin nulo, 5 s, só a
//! última linha da saída); (2) lista fixa de candidatos. Um caminho só é aceito se for absoluto,
//! arquivo regular executável, do uid corrente ou de root e sem escrita para grupo/outros.
//! Nenhum valor do usuário entra nos comandos desta camada.
//!
//! O resultado fica guardado no `Locator`. O que já foi aceito nunca é procurado de novo; o que
//! ficou sem executável aceito (ausente ou recusado) pode ser procurado de novo na mesma execução
//! do app (spec US1 cenário 6, FR-003): em "Verificar novamente" e, para `docker` e `colima`, a
//! cada diagnóstico do runtime enquanto o guia de instalação está aberto.

use std::ffi::CString;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::MetadataExt;
use std::path::{Component, Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

use crate::stack::exec::{self, ExecSpec, Stream};
use crate::stack::secret::Masker;

/// Tempo máximo do shell de login (M7).
pub const SHELL_TIMEOUT: Duration = Duration::from_secs(5);

/// Shell de login usado para resolver o `PATH` do usuário (Decision 3).
const LOGIN_SHELL: &str = "/bin/zsh";

/// Executáveis que o app procura. Os nomes são fixos no código.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Tool {
    Docker,
    Uv,
    Colima,
}

impl Tool {
    pub const ALL: [Tool; 3] = [Tool::Docker, Tool::Uv, Tool::Colima];

    pub fn name(self) -> &'static str {
        match self {
            Tool::Docker => "docker",
            Tool::Uv => "uv",
            Tool::Colima => "colima",
        }
    }
}

/// Lista fixa de candidatos da Decision 3, na ordem de preferência.
pub fn candidate_paths(tool: Tool, home: &Path) -> Vec<PathBuf> {
    match tool {
        Tool::Docker => vec![
            home.join(".docker/bin/docker"),
            PathBuf::from("/usr/local/bin/docker"),
            home.join(".orbstack/bin/docker"),
            PathBuf::from("/opt/homebrew/bin/docker"),
        ],
        Tool::Uv => vec![PathBuf::from("/opt/homebrew/bin/uv")],
        Tool::Colima => vec![
            PathBuf::from("/usr/local/bin/colima"),
            PathBuf::from("/opt/homebrew/bin/colima"),
        ],
    }
}

pub fn current_uid() -> u32 {
    // SAFETY: `geteuid` não tem argumentos nem efeitos colaterais.
    unsafe { libc::geteuid() }
}

fn is_executable_by_current_user(path: &Path) -> bool {
    match CString::new(path.as_os_str().as_bytes()) {
        // SAFETY: `c_path` é uma string C válida e termina em NUL.
        Ok(c_path) => unsafe { libc::access(c_path.as_ptr(), libc::X_OK) == 0 },
        Err(_) => false,
    }
}

/// Aceita o caminho só se for absoluto, sem `..`, arquivo regular executável (seguindo links, o
/// alvo é que conta), do `uid` informado ou de root, sem escrita para grupo/outros (M6).
pub fn is_trusted_executable(path: &Path, uid: u32) -> bool {
    if !path.is_absolute() || path.components().any(|c| c == Component::ParentDir) {
        return false;
    }
    let Ok(meta) = std::fs::metadata(path) else {
        return false;
    };
    meta.is_file()
        && (meta.uid() == uid || meta.uid() == 0)
        && meta.mode() & 0o022 == 0
        && is_executable_by_current_user(path)
}

/// Última linha não vazia da saída padrão do shell, como caminho.
fn last_stdout_line(lines: &[exec::ExecLine]) -> Option<PathBuf> {
    lines
        .iter()
        .rev()
        .filter(|l| l.stream == Stream::Stdout)
        .map(|l| l.text.as_str().trim())
        .find(|t| !t.is_empty())
        .map(PathBuf::from)
}

/// Executável que existe e o usuário consegue executar, mas que a regra de dono e permissão
/// recusa (M6): pertence a outra conta ou aceita escrita de grupo/outros.
fn is_untrusted_executable(path: &Path, uid: u32) -> bool {
    path.is_absolute()
        && !path.components().any(|c| c == Component::ParentDir)
        && std::fs::metadata(path).is_ok_and(|m| m.is_file())
        && is_executable_by_current_user(path)
        && !is_trusted_executable(path, uid)
}

/// Resultado da procura por um executável: o caminho aceito ou, sem nenhum aceito, o primeiro
/// encontrado e recusado pela regra de confiança (para o diagnóstico explicar o motivo).
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Resolution {
    pub trusted: Option<PathBuf>,
    pub rejected: Option<PathBuf>,
}

/// Núcleo da resolução, com todos os insumos explícitos (testável com shell e candidatos falsos).
pub fn resolve_tool_detailed(
    shell: &Path,
    tool: Tool,
    candidates: &[PathBuf],
    uid: u32,
    timeout: Duration,
) -> Resolution {
    let mut rejected: Option<PathBuf> = None;
    let spec = ExecSpec::new(shell, timeout)
        .arg("-l")
        .arg("-c")
        .arg(format!("whence -p {}", tool.name()));
    if let Ok((outcome, lines)) = exec::run_collect(spec, &Masker::new()) {
        if outcome.success() {
            if let Some(found) = last_stdout_line(&lines) {
                if is_trusted_executable(&found, uid) {
                    return Resolution {
                        trusted: Some(found),
                        rejected: None,
                    };
                }
                if is_untrusted_executable(&found, uid) {
                    rejected = Some(found);
                }
            }
        }
    }
    for candidate in candidates {
        if is_trusted_executable(candidate, uid) {
            return Resolution {
                trusted: Some(candidate.clone()),
                rejected: None,
            };
        }
        if rejected.is_none() && is_untrusted_executable(candidate, uid) {
            rejected = Some(candidate.clone());
        }
    }
    Resolution {
        trusted: None,
        rejected,
    }
}

/// Só o caminho aceito (`None` se não houver executável confiável).
pub fn resolve_tool(
    shell: &Path,
    tool: Tool,
    candidates: &[PathBuf],
    uid: u32,
    timeout: Duration,
) -> Option<PathBuf> {
    resolve_tool_detailed(shell, tool, candidates, uid, timeout).trusted
}

/// Caminhos absolutos resolvidos; `None` onde o executável não foi encontrado ou não é confiável.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Located {
    pub docker: Option<PathBuf>,
    pub uv: Option<PathBuf>,
    pub colima: Option<PathBuf>,
    /// `docker` encontrado e recusado pela regra de confiança; só preenchido com `docker: None`.
    pub docker_rejected: Option<PathBuf>,
    /// `uv` encontrado e recusado pela regra de confiança; só preenchido com `uv: None`.
    pub uv_rejected: Option<PathBuf>,
}

impl Located {
    /// Diretórios do `docker` e do `uv` resolvidos, sem repetição, para o `PATH` dos filhos.
    pub fn path_dirs(&self) -> Vec<PathBuf> {
        let mut dirs: Vec<PathBuf> = Vec::new();
        for path in [&self.docker, &self.uv].into_iter().flatten() {
            if let Some(dir) = path.parent() {
                let dir = dir.to_path_buf();
                if !dirs.contains(&dir) {
                    dirs.push(dir);
                }
            }
        }
        dirs
    }

    /// Há um executável aceito para `tool`?
    pub fn is_resolved(&self, tool: Tool) -> bool {
        match tool {
            Tool::Docker => self.docker.is_some(),
            Tool::Uv => self.uv.is_some(),
            Tool::Colima => self.colima.is_some(),
        }
    }

    /// O que está guardado para `tool`, no formato de uma procura (o `colima` recusado não é
    /// guardado).
    pub fn resolution_of(&self, tool: Tool) -> Resolution {
        let (trusted, rejected) = match tool {
            Tool::Docker => (&self.docker, &self.docker_rejected),
            Tool::Uv => (&self.uv, &self.uv_rejected),
            Tool::Colima => (&self.colima, &None),
        };
        Resolution {
            trusted: trusted.clone(),
            rejected: rejected.clone(),
        }
    }

    /// Guarda o resultado de uma procura por `tool`.
    fn store(&mut self, tool: Tool, found: Resolution) {
        match tool {
            Tool::Docker => {
                self.docker = found.trusted;
                self.docker_rejected = found.rejected;
            }
            Tool::Uv => {
                self.uv = found.trusted;
                self.uv_rejected = found.rejected;
            }
            Tool::Colima => self.colima = found.trusted,
        }
    }
}

/// O que uma nova tentativa procura. Só entra o que ainda não tem executável aceito. O `colima` é
/// opcional, mas a falta dele também provoca a tentativa: o diagnóstico do runtime só sabe que o
/// colima está instalado pelo executável (`runtime.rs`), e um colima instalado com o app aberto
/// tem de aparecer sem reiniciar (FR-001, cenário 6 da US1).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Retry {
    /// Só o que o diagnóstico do runtime usa (`docker` e `colima`): rodada periódica com o guia
    /// aberto.
    Runtime,
    /// `docker`, `uv` e `colima`: "Verificar novamente".
    Full,
}

impl Retry {
    /// Falta algum executável que esta tentativa procura?
    fn is_pending(self, located: &Located) -> bool {
        let runtime = located.docker.is_none() || located.colima.is_none();
        match self {
            Retry::Runtime => runtime,
            Retry::Full => runtime || located.uv.is_none(),
        }
    }

    fn covers(self, tool: Tool) -> bool {
        self == Retry::Full || tool != Tool::Uv
    }
}

/// Procura por um executável. A real chama o shell de login; os testes usam uma falsa.
pub type Resolver = Box<dyn Fn(Tool) -> Resolution + Send + Sync>;

/// Guarda os executáveis resolvidos e refaz a procura do que ficou sem executável aceito.
///
/// Quem lê recebe um `Arc<Located>` imutável: uma operação que o guardou no início continua com os
/// mesmos caminhos até o fim, mesmo que uma nova tentativa troque o valor guardado. A leitura só
/// pega o `Mutex` do valor, que nunca fica preso durante uma procura; as procuras (cada uma inicia
/// um processo e pode levar até `SHELL_TIMEOUT` por executável) correm uma por vez em `resolving`.
pub struct Locator {
    resolver: Resolver,
    current: Mutex<Option<Arc<Located>>>,
    resolving: Mutex<()>,
    background: AtomicBool,
}

impl Locator {
    /// Ambiente real: `/bin/zsh`, a lista fixa de candidatos a partir de `home` e o uid do processo.
    pub fn system(home: PathBuf) -> Self {
        Self::with_resolver(Box::new(move |tool| {
            resolve_tool_detailed(
                Path::new(LOGIN_SHELL),
                tool,
                &candidate_paths(tool, &home),
                current_uid(),
                SHELL_TIMEOUT,
            )
        }))
    }

    pub fn with_resolver(resolver: Resolver) -> Self {
        Self {
            resolver,
            current: Mutex::new(None),
            resolving: Mutex::new(()),
            background: AtomicBool::new(false),
        }
    }

    /// Executáveis já resolvidos e fixos: uma nova tentativa encontra sempre o mesmo, sem iniciar
    /// processo (testes com `docker` e `uv` falsos).
    pub fn fixed(located: Located) -> Self {
        let answers = located.clone();
        let locator = Self::with_resolver(Box::new(move |tool| answers.resolution_of(tool)));
        *locator.slot() = Some(Arc::new(located));
        locator
    }

    fn slot(&self) -> std::sync::MutexGuard<'_, Option<Arc<Located>>> {
        self.current.lock().unwrap_or_else(|p| p.into_inner())
    }

    fn peek(&self) -> Option<Arc<Located>> {
        self.slot().clone()
    }

    /// Valor guardado. Só a primeira chamada procura os três executáveis (e quem chegar durante
    /// essa procura espera por ela); depois disso nunca inicia processo nem espera.
    pub fn located(&self) -> Arc<Located> {
        match self.peek() {
            Some(located) => located,
            None => self.resolve(None),
        }
    }

    /// Procura de novo o que `retry` cobre e ainda não tem executável aceito, e devolve o valor
    /// resultante. Com tudo resolvido devolve o valor guardado, sem iniciar processo. Bloqueia
    /// durante a procura: chame fora da thread de interface.
    pub fn retry(&self, retry: Retry) -> Arc<Located> {
        match self.peek() {
            Some(located) if !retry.is_pending(&located) => located,
            _ => self.resolve(Some(retry)),
        }
    }

    /// Como `retry`, numa thread própria: quem chama não espera. Devolve `false` sem fazer nada se
    /// não há o que procurar, se a primeira procura ainda não aconteceu ou se uma tentativa em
    /// segundo plano já está em curso (nunca há duas).
    pub fn retry_in_background(self: &Arc<Self>, retry: Retry) -> bool {
        if !self
            .peek()
            .is_some_and(|located| retry.is_pending(&located))
        {
            return false;
        }
        if self.background.swap(true, Ordering::SeqCst) {
            return false;
        }
        let locator = Arc::clone(self);
        thread::spawn(move || {
            // A marca volta a `false` mesmo que a procura entre em pânico: sem isso, nenhuma
            // tentativa em segundo plano aconteceria de novo até o app ser reaberto.
            struct Release<'a>(&'a AtomicBool);
            impl Drop for Release<'_> {
                fn drop(&mut self) {
                    self.0.store(false, Ordering::SeqCst);
                }
            }
            let _release = Release(&locator.background);
            locator.retry(retry);
        });
        true
    }

    /// `retry == None` é a primeira procura (os três executáveis).
    fn resolve(&self, retry: Option<Retry>) -> Arc<Located> {
        let _one_at_a_time = self.resolving.lock().unwrap_or_else(|p| p.into_inner());
        // Outra thread pode ter terminado a procura enquanto esta esperava a vez.
        let current = self.peek();
        if let Some(located) = &current {
            if !retry.is_some_and(|r| r.is_pending(located)) {
                return Arc::clone(located);
            }
        }
        let mut next = current.as_deref().cloned().unwrap_or_default();
        for tool in Tool::ALL {
            let wanted = match (&current, retry) {
                (None, _) => true,
                (Some(_), Some(retry)) => retry.covers(tool) && !next.is_resolved(tool),
                (Some(_), None) => false,
            };
            if wanted {
                next.store(tool, (self.resolver)(tool));
            }
        }
        // Nada mudou: o mesmo `Arc` continua valendo (quem compara por ponteiro não refaz nada).
        if let Some(located) = current.filter(|located| **located == next) {
            return located;
        }
        let next = Arc::new(next);
        *self.slot() = Some(Arc::clone(&next));
        next
    }
}

/// `ExecSpec` pré-configurado com o `PATH` dos filhos: sistema primeiro, depois os diretórios do
/// `docker` e do `uv` resolvidos.
pub fn with_child_path(spec: ExecSpec, located: &Located) -> ExecSpec {
    spec.path_dirs(located.path_dirs())
}

/// Procura falsa para os testes: responde com o que está em `world`, sem iniciar processo, e
/// anota cada executável procurado (para contar as procuras).
#[cfg(test)]
#[derive(Clone, Default)]
pub struct FakeTools {
    world: Arc<Mutex<Located>>,
    asked: Arc<Mutex<Vec<Tool>>>,
}

#[cfg(test)]
impl FakeTools {
    pub fn new(world: Located) -> Self {
        let tools = Self::default();
        tools.set(world);
        tools
    }

    /// Troca o que "está instalado" (a pessoa corrigiu algo fora do app).
    pub fn set(&self, world: Located) {
        *self.world.lock().unwrap() = world;
    }

    /// Executáveis procurados desde a última chamada, na ordem.
    pub fn take_asked(&self) -> Vec<Tool> {
        std::mem::take(&mut *self.asked.lock().unwrap())
    }

    pub fn locator(&self) -> Locator {
        let tools = self.clone();
        Locator::with_resolver(Box::new(move |tool| {
            tools.asked.lock().unwrap().push(tool);
            tools.world.lock().unwrap().resolution_of(tool)
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::os::unix::fs::PermissionsExt;
    use std::sync::mpsc;
    use std::time::Instant;

    const T: Duration = Duration::from_secs(10);

    fn write_exec(dir: &Path, name: &str, body: &str, mode: u32) -> PathBuf {
        let path = dir.join(name);
        fs::write(&path, format!("#!/bin/sh\n{body}\n")).unwrap();
        fs::set_permissions(&path, fs::Permissions::from_mode(mode)).unwrap();
        path
    }

    fn uid() -> u32 {
        current_uid()
    }

    #[test]
    fn accepts_the_shell_answer_when_it_is_a_trusted_executable() {
        let tmp = tempfile::tempdir().unwrap();
        let docker = write_exec(tmp.path(), "docker", "exit 0", 0o755);
        let shell = write_exec(
            tmp.path(),
            "shell.sh",
            &format!("echo 'ruído do rc do usuário'\necho {}", docker.display()),
            0o755,
        );
        let found = resolve_tool(&shell, Tool::Docker, &[], uid(), T);
        assert_eq!(found, Some(docker));
    }

    #[test]
    fn shell_receives_the_fixed_whence_command_and_only_the_name() {
        let tmp = tempfile::tempdir().unwrap();
        let log = tmp.path().join("args.log");
        let uv = write_exec(tmp.path(), "uv", "exit 0", 0o755);
        let shell = write_exec(
            tmp.path(),
            "shell.sh",
            &format!(
                "printf '%s|' \"$@\" > {}\necho {}",
                log.display(),
                uv.display()
            ),
            0o755,
        );
        assert_eq!(resolve_tool(&shell, Tool::Uv, &[], uid(), T), Some(uv));
        assert_eq!(fs::read_to_string(log).unwrap(), "-l|-c|whence -p uv|");
    }

    #[test]
    fn alias_text_and_relative_paths_are_refused_and_fall_back() {
        let tmp = tempfile::tempdir().unwrap();
        let candidate = write_exec(tmp.path(), "docker-fixo", "exit 0", 0o755);
        for answer in [
            "docker: aliased to /tmp/evil/docker",
            "bin/docker",
            "./docker",
            "docker",
        ] {
            let shell = write_exec(tmp.path(), "shell.sh", &format!("echo '{answer}'"), 0o755);
            let found = resolve_tool(
                &shell,
                Tool::Docker,
                std::slice::from_ref(&candidate),
                uid(),
                T,
            );
            assert_eq!(found.as_ref(), Some(&candidate), "resposta: {answer}");
        }
        // Sem candidato válido, nada é aceito.
        let shell = write_exec(tmp.path(), "shell2.sh", "echo bin/docker", 0o755);
        assert_eq!(resolve_tool(&shell, Tool::Docker, &[], uid(), T), None);
    }

    #[test]
    fn only_the_last_line_counts() {
        let tmp = tempfile::tempdir().unwrap();
        let docker = write_exec(tmp.path(), "docker", "exit 0", 0o755);
        let candidate = write_exec(tmp.path(), "fixo", "exit 0", 0o755);
        let shell = write_exec(
            tmp.path(),
            "shell.sh",
            &format!("echo {}\necho 'lixo depois'", docker.display()),
            0o755,
        );
        let found = resolve_tool(
            &shell,
            Tool::Docker,
            std::slice::from_ref(&candidate),
            uid(),
            T,
        );
        assert_eq!(found, Some(candidate));
    }

    #[test]
    fn writable_by_group_or_others_is_refused() {
        let tmp = tempfile::tempdir().unwrap();
        for mode in [0o775, 0o757, 0o777, 0o722] {
            let path = write_exec(tmp.path(), &format!("exe-{mode:o}"), "exit 0", mode);
            assert!(!is_trusted_executable(&path, uid()), "modo {mode:o}");
        }
        let ok = write_exec(tmp.path(), "ok", "exit 0", 0o755);
        assert!(is_trusted_executable(&ok, uid()));
        // O mesmo arquivo gravável por outros também some da resolução.
        let bad = write_exec(tmp.path(), "bad", "exit 0", 0o777);
        let shell = write_exec(
            tmp.path(),
            "shell.sh",
            &format!("echo {}", bad.display()),
            0o755,
        );
        assert_eq!(resolve_tool(&shell, Tool::Docker, &[], uid(), T), None);
    }

    #[test]
    fn other_owner_not_executable_not_regular_and_dotdot_are_refused() {
        let tmp = tempfile::tempdir().unwrap();
        let ok = write_exec(tmp.path(), "ok", "exit 0", 0o755);
        // Dono diferente do uid informado (e não root): recusado. Root é aceito (/bin/sh é de root).
        assert!(!is_trusted_executable(&ok, uid().wrapping_add(4242)));
        assert!(is_trusted_executable(
            Path::new("/bin/sh"),
            uid().wrapping_add(4242)
        ));
        // Sem permissão de execução.
        let plain = write_exec(tmp.path(), "plain", "exit 0", 0o644);
        assert!(!is_trusted_executable(&plain, uid()));
        // Diretório não é arquivo regular.
        assert!(!is_trusted_executable(tmp.path(), uid()));
        // Inexistente, relativo e com `..`.
        assert!(!is_trusted_executable(
            &tmp.path().join("nao-existe"),
            uid()
        ));
        assert!(!is_trusted_executable(Path::new("docker"), uid()));
        let dotdot = tmp.path().join("sub/../ok");
        fs::create_dir(tmp.path().join("sub")).unwrap();
        assert!(dotdot.exists());
        assert!(!is_trusted_executable(&dotdot, uid()));
    }

    #[test]
    fn symlink_is_judged_by_its_target() {
        let tmp = tempfile::tempdir().unwrap();
        let target = write_exec(tmp.path(), "target", "exit 0", 0o755);
        let link = tmp.path().join("link");
        std::os::unix::fs::symlink(&target, &link).unwrap();
        assert!(is_trusted_executable(&link, uid()));
        fs::set_permissions(&target, fs::Permissions::from_mode(0o777)).unwrap();
        assert!(!is_trusted_executable(&link, uid()));
    }

    #[test]
    fn a_found_but_refused_executable_is_reported_only_when_nothing_is_trusted() {
        let tmp = tempfile::tempdir().unwrap();
        let bad = write_exec(tmp.path(), "docker", "exit 0", 0o777); // gravável por outros
        let shell = write_exec(
            tmp.path(),
            "shell.sh",
            &format!("echo {}", bad.display()),
            0o755,
        );
        // Só o recusado existe: o diagnóstico precisa saber que há um `docker` e por que não serve.
        assert_eq!(
            resolve_tool_detailed(&shell, Tool::Docker, &[], uid(), T),
            Resolution {
                trusted: None,
                rejected: Some(bad.clone())
            }
        );
        // O recusado também pode vir da lista fixa.
        let failing = write_exec(tmp.path(), "falha.sh", "exit 1", 0o755);
        let candidates = [tmp.path().join("ausente"), bad.clone()];
        assert_eq!(
            resolve_tool_detailed(&failing, Tool::Docker, &candidates, uid(), T).rejected,
            Some(bad.clone())
        );
        // Havendo um confiável adiante, ele vence e nada é relatado como recusado.
        let good = write_exec(tmp.path(), "bom", "exit 0", 0o755);
        assert_eq!(
            resolve_tool_detailed(&shell, Tool::Docker, std::slice::from_ref(&good), uid(), T),
            Resolution {
                trusted: Some(good),
                rejected: None
            }
        );
        // Ausente, pasta e arquivo sem permissão de execução não são "encontrado e recusado".
        let plain = write_exec(tmp.path(), "sem-x", "exit 0", 0o644);
        let candidates = [tmp.path().join("ausente"), tmp.path().to_path_buf(), plain];
        assert_eq!(
            resolve_tool_detailed(&failing, Tool::Docker, &candidates, uid(), T),
            Resolution::default()
        );
    }

    // ---- `Locator`: nova tentativa do que ficou sem executável aceito ----

    fn path(text: &str) -> Option<PathBuf> {
        Some(PathBuf::from(text))
    }

    fn wait_until(what: &str, done: impl Fn() -> bool) {
        let deadline = Instant::now() + Duration::from_secs(10);
        while !done() {
            assert!(Instant::now() < deadline, "tempo esgotado: {what}");
            thread::sleep(Duration::from_millis(10));
        }
    }

    #[test]
    fn a_complete_set_is_resolved_once_and_never_again() {
        // Os três aceitos: nada mais é procurado nesta execução do app.
        let tools = FakeTools::new(Located {
            docker: path("/usr/local/bin/docker"),
            uv: path("/opt/homebrew/bin/uv"),
            colima: path("/opt/homebrew/bin/colima"),
            ..Located::default()
        });
        let locator = Arc::new(tools.locator());
        let first = locator.located();
        assert_eq!(tools.take_asked(), Tool::ALL);

        // Mesmo que algo mude lá fora, o que foi aceito continua valendo sem nova procura.
        tools.set(Located {
            docker: path("/outro/docker"),
            uv: path("/outro/uv"),
            colima: path("/outro/colima"),
            ..Located::default()
        });
        for located in [
            locator.located(),
            locator.retry(Retry::Runtime),
            locator.retry(Retry::Full),
        ] {
            assert!(Arc::ptr_eq(&first, &located));
        }
        assert!(!locator.retry_in_background(Retry::Full));
        assert_eq!(tools.take_asked(), []);
        assert_eq!(first.docker, path("/usr/local/bin/docker"));
    }

    #[test]
    fn a_retry_looks_only_for_what_is_missing_and_keeps_what_was_accepted() {
        let tools = FakeTools::new(Located {
            uv: path("/opt/homebrew/bin/uv"),
            docker_rejected: path("/Applications/Docker.app/x/docker"),
            ..Located::default()
        });
        let locator = tools.locator();
        let before = locator.located();
        tools.take_asked();

        // Nada mudou lá fora: a tentativa procura, não acha e o valor guardado é o mesmo `Arc`.
        assert!(Arc::ptr_eq(&before, &locator.retry(Retry::Full)));
        assert_eq!(tools.take_asked(), [Tool::Docker, Tool::Colima]);

        // O `docker` foi corrigido; o `uv` "mudou de lugar", mas já estava aceito e não é procurado.
        tools.set(Located {
            docker: path("/usr/local/bin/docker"),
            uv: path("/outro/uv"),
            ..Located::default()
        });
        let after = locator.retry(Retry::Full);
        assert_eq!(tools.take_asked(), [Tool::Docker, Tool::Colima]);
        assert_eq!(after.docker, path("/usr/local/bin/docker"));
        assert_eq!(after.docker_rejected, None);
        assert_eq!(after.uv, path("/opt/homebrew/bin/uv"));
        assert!(Arc::ptr_eq(&after, &locator.located()));
        // Quem guardou o valor antigo (uma operação em andamento) continua com ele, intacto.
        assert_eq!(before.docker, None);
        assert_eq!(
            before.docker_rejected,
            path("/Applications/Docker.app/x/docker")
        );
    }

    #[test]
    fn the_runtime_retry_never_looks_for_uv() {
        let tools = FakeTools::new(Located::default());
        let locator = tools.locator();
        locator.located();
        tools.take_asked();
        tools.set(Located {
            docker: path("/usr/local/bin/docker"),
            uv: path("/opt/homebrew/bin/uv"),
            colima: path("/opt/homebrew/bin/colima"),
            ..Located::default()
        });

        // Guia aberto: só o que o diagnóstico do runtime usa.
        let runtime = locator.retry(Retry::Runtime);
        assert_eq!(tools.take_asked(), [Tool::Docker, Tool::Colima]);
        assert!(runtime.docker.is_some() && runtime.colima.is_some() && runtime.uv.is_none());
        // Com `docker` e `colima` aceitos, a tentativa do runtime não tem mais o que procurar.
        assert!(Arc::ptr_eq(&runtime, &locator.retry(Retry::Runtime)));
        assert_eq!(tools.take_asked(), []);

        // "Verificar novamente" procura só o `uv` que falta.
        let full = locator.retry(Retry::Full);
        assert_eq!(tools.take_asked(), [Tool::Uv]);
        assert!(full.docker.is_some() && full.uv.is_some());
    }

    #[test]
    fn a_colima_installed_with_the_app_open_is_found_by_either_retry() {
        // `docker` e `uv` aceitos na abertura e o `colima` ausente: sem nova procura, um colima
        // instalado depois continuaria "não instalado" até o app ser reaberto.
        for retry in [Retry::Runtime, Retry::Full] {
            let tools = FakeTools::new(Located {
                docker: path("/usr/local/bin/docker"),
                uv: path("/opt/homebrew/bin/uv"),
                ..Located::default()
            });
            let locator = tools.locator();
            let before = locator.located();
            tools.take_asked();

            // Enquanto ele não existe, a tentativa procura só o `colima` e guarda o mesmo valor.
            assert!(Arc::ptr_eq(&before, &locator.retry(retry)));
            assert_eq!(tools.take_asked(), [Tool::Colima]);

            tools.set(Located {
                docker: path("/outro/docker"),
                uv: path("/outro/uv"),
                colima: path("/opt/homebrew/bin/colima"),
                ..Located::default()
            });
            let after = locator.retry(retry);
            assert_eq!(tools.take_asked(), [Tool::Colima]);
            assert_eq!(after.colima, path("/opt/homebrew/bin/colima"));
            // O que já estava aceito não muda.
            assert_eq!(after.docker, path("/usr/local/bin/docker"));
            assert_eq!(after.uv, path("/opt/homebrew/bin/uv"));
            // Completo: nenhuma tentativa procura mais nada.
            assert!(Arc::ptr_eq(&after, &locator.retry(Retry::Full)));
            assert_eq!(tools.take_asked(), []);
        }
    }

    #[test]
    fn an_executable_fixed_outside_the_app_is_accepted_by_a_retry_with_the_real_rule() {
        // Regra de confiança real e shell falso, como nos outros testes deste módulo: o `docker`
        // começa gravável por outras contas (recusado) e o `uv` ainda não existe (ausente).
        let tmp = tempfile::tempdir().unwrap();
        let dir = tmp.path().to_path_buf();
        let docker = write_exec(&dir, "docker", "exit 0", 0o777);
        let uv = dir.join("uv");
        let shell = write_exec(
            &dir,
            "shell.sh",
            &format!(
                "case \"$3\" in\n  *docker) echo '{}';;\n  *uv) echo '{}';;\nesac",
                docker.display(),
                uv.display()
            ),
            0o755,
        );
        let locator = Locator::with_resolver(Box::new(move |tool| {
            resolve_tool_detailed(&shell, tool, &[], uid(), T)
        }));
        let before = locator.located();
        assert_eq!(
            *before,
            Located {
                docker_rejected: Some(docker.clone()),
                ..Located::default()
            }
        );

        // A pessoa corrige os dois fora do app; a regra de confiança é a mesma de sempre.
        fs::set_permissions(&docker, fs::Permissions::from_mode(0o755)).unwrap();
        write_exec(&dir, "uv", "exit 0", 0o755);
        let after = locator.retry(Retry::Full);
        assert_eq!(
            *after,
            Located {
                docker: Some(docker),
                uv: Some(uv),
                ..Located::default()
            }
        );
    }

    #[test]
    fn a_background_retry_never_blocks_readers_and_never_runs_twice() {
        // Procura que avisa quando começou e só termina quando o teste libera.
        let world = Arc::new(Mutex::new(Located::default()));
        let (entered_tx, entered_rx) = mpsc::channel::<()>();
        let slow = Arc::new(AtomicBool::new(false));
        let release = Arc::new(AtomicBool::new(false));
        let locator = {
            let (world, slow, release) =
                (Arc::clone(&world), Arc::clone(&slow), Arc::clone(&release));
            let entered_tx = Mutex::new(entered_tx);
            Arc::new(Locator::with_resolver(Box::new(move |tool| {
                if tool == Tool::Docker && slow.load(Ordering::SeqCst) {
                    let _ = entered_tx.lock().unwrap().send(());
                    while !release.load(Ordering::SeqCst) {
                        thread::sleep(Duration::from_millis(5));
                    }
                }
                world.lock().unwrap().resolution_of(tool)
            })))
        };

        // Antes da primeira procura não há o que tentar de novo.
        assert!(!locator.retry_in_background(Retry::Runtime));
        let before = locator.located();
        assert_eq!(before.docker, None);

        {
            let mut world = world.lock().unwrap();
            world.docker = path("/usr/local/bin/docker");
            world.colima = path("/opt/homebrew/bin/colima");
        }
        slow.store(true, Ordering::SeqCst);
        assert!(locator.retry_in_background(Retry::Runtime));
        entered_rx
            .recv_timeout(Duration::from_secs(10))
            .expect("a procura em segundo plano começou");

        // Com a procura parada no meio, a leitura responde na hora com o valor guardado.
        let (read_tx, read_rx) = mpsc::channel();
        let reader = {
            let locator = Arc::clone(&locator);
            thread::spawn(move || read_tx.send(locator.located()).unwrap())
        };
        let read = read_rx
            .recv_timeout(Duration::from_secs(5))
            .expect("a leitura não espera pela procura");
        assert!(Arc::ptr_eq(&read, &before));
        reader.join().unwrap();
        // E não começa uma segunda tentativa enquanto a primeira corre.
        assert!(!locator.retry_in_background(Retry::Runtime));

        release.store(true, Ordering::SeqCst);
        wait_until("o docker foi aceito", || locator.located().docker.is_some());
        // Terminada a tentativa, com `docker` e `colima` aceitos, não há mais o que procurar.
        wait_until("a tentativa terminou", || {
            !locator.background.load(Ordering::SeqCst)
        });
        assert!(!locator.retry_in_background(Retry::Runtime));
    }

    #[test]
    fn falls_back_to_the_fixed_list_when_the_shell_fails_or_times_out() {
        let tmp = tempfile::tempdir().unwrap();
        let first = write_exec(tmp.path(), "primeiro", "exit 0", 0o777); // não confiável
        let second = write_exec(tmp.path(), "segundo", "exit 0", 0o755);
        let candidates = [tmp.path().join("ausente"), first, second.clone()];

        let failing = write_exec(tmp.path(), "falha.sh", "exit 1", 0o755);
        assert_eq!(
            resolve_tool(&failing, Tool::Colima, &candidates, uid(), T),
            Some(second.clone())
        );

        let missing_shell = tmp.path().join("sem-shell");
        assert_eq!(
            resolve_tool(&missing_shell, Tool::Colima, &candidates, uid(), T),
            Some(second.clone())
        );

        let slow = write_exec(tmp.path(), "lento.sh", "sleep 30", 0o755);
        let started = std::time::Instant::now();
        assert_eq!(
            resolve_tool(
                &slow,
                Tool::Colima,
                &candidates,
                uid(),
                Duration::from_millis(300)
            ),
            Some(second)
        );
        assert!(started.elapsed() < Duration::from_secs(10));
    }

    #[test]
    fn fixed_candidates_follow_decision_3() {
        let home = Path::new("/Users/x");
        assert_eq!(
            candidate_paths(Tool::Docker, home),
            [
                "/Users/x/.docker/bin/docker",
                "/usr/local/bin/docker",
                "/Users/x/.orbstack/bin/docker",
                "/opt/homebrew/bin/docker",
            ]
            .map(PathBuf::from)
        );
        assert_eq!(
            candidate_paths(Tool::Uv, home),
            [PathBuf::from("/opt/homebrew/bin/uv")]
        );
        assert_eq!(
            candidate_paths(Tool::Colima, home),
            ["/usr/local/bin/colima", "/opt/homebrew/bin/colima"].map(PathBuf::from)
        );
        assert_eq!(Tool::Docker.name(), "docker");
        assert_eq!(Tool::Uv.name(), "uv");
        assert_eq!(Tool::Colima.name(), "colima");
    }

    #[test]
    fn child_path_lists_docker_and_uv_dirs_after_the_system_ones() {
        let located = Located {
            docker: Some(PathBuf::from("/Users/x/.docker/bin/docker")),
            uv: Some(PathBuf::from("/opt/homebrew/bin/uv")),
            colima: Some(PathBuf::from("/opt/homebrew/bin/colima")),
            docker_rejected: None,
            uv_rejected: None,
        };
        assert_eq!(
            located.path_dirs(),
            ["/Users/x/.docker/bin", "/opt/homebrew/bin"].map(PathBuf::from)
        );
        assert_eq!(
            exec::build_path(&located.path_dirs()),
            std::ffi::OsString::from(
                "/usr/bin:/bin:/usr/sbin:/sbin:/Users/x/.docker/bin:/opt/homebrew/bin"
            )
        );
        // Mesmo diretório para docker e uv: aparece uma vez só.
        let same = Located {
            docker: Some(PathBuf::from("/opt/homebrew/bin/docker")),
            uv: Some(PathBuf::from("/opt/homebrew/bin/uv")),
            colima: None,
            docker_rejected: None,
            uv_rejected: None,
        };
        assert_eq!(same.path_dirs(), [PathBuf::from("/opt/homebrew/bin")]);
        assert!(Located::default().path_dirs().is_empty());
    }
}
