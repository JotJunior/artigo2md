//! Peças genéricas de um processo nativo gerenciado pelo app (feature desktop-index, research
//! Decision 1; extraídas de `pool.rs` sem mudança de comportamento): registro atômico em disco,
//! sinais, conferência de grupo (M8) e conferência de processo órfão de uma sessão anterior.
//!
//! Cada gerente (o pool de conversão, o worker de embeddings) escolhe o nome do arquivo de registro
//! e o trecho de argv que identifica o seu processo; o resto (estados, retrato, linhas, resumo)
//! continua no módulo do gerente.
//!
//! Invariantes:
//! - O registro é gravado de forma atômica (temporário + `rename`), `0600`, com `O_NOFOLLOW`, e só é
//!   aceito se for arquivo comum do dono atual, sem permissão para grupo/outros, dentro do esquema.
//! - Nenhum sinal sai daqui sem que quem chama tenha conferido os membros do grupo
//!   (`check_group`/`verify_orphan`): qualquer dúvida significa NENHUM sinal (falha fechada de M8).

use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};

use crate::error::{AppError, AppResult, ErrorCode};
use crate::stack::instance_lock::ensure_private_dir;
use crate::stack::procinfo::ProcInspector;

/// Versão do esquema do registro (`schemaVersion`).
pub const RECORD_SCHEMA: u32 = 1;
/// Intervalo entre duas conferências em `wait_until`.
const POLL: Duration = Duration::from_millis(25);

// ---------------------------------------------------------------------------------------------
// Registro (`worker-pool.json`, `embed-worker.json`, ...)
// ---------------------------------------------------------------------------------------------

/// Registro de um processo gerenciado (data-model.md, `WorkerPoolRecord`/`EmbedWorkerRecord`):
/// atômico, `0600`, `deny_unknown_fields`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ProcessRecord {
    pub schema_version: u32,
    pub pid: i32,
    pub pgid: i32,
    /// Início do processo líder, em segundos Unix (`proc_pidinfo`).
    pub started_at: u64,
    pub repo_path: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RecordRead {
    Absent,
    Valid(ProcessRecord),
    /// Ilegível, de outro dono, com permissão aberta ou fora do esquema.
    Invalid,
}

fn record_path(dir: &Path, file: &str) -> PathBuf {
    dir.join(file)
}

/// Leitura de um arquivo JSON privado de `app_data_dir`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum JsonRead<T> {
    Absent,
    Valid(T),
    /// Ilegível, de outro dono, com permissão aberta ou fora do esquema.
    Invalid,
}

/// Lê `dir/file` como JSON: só arquivo comum do dono atual, sem permissão para grupo/outros, aberto
/// com `O_NOFOLLOW` e de até 64 KiB. Falha fechada: qualquer dúvida vira `Invalid`.
pub fn read_private_json<T: serde::de::DeserializeOwned>(dir: &Path, file: &str) -> JsonRead<T> {
    // SAFETY: `geteuid` não tem pré-condições.
    let uid = unsafe { libc::geteuid() };
    read_private_json_as(dir, file, uid)
}

/// Arquivo privado aceitável: comum, do `expected_uid` e sem permissão para grupo/outros. Função
/// pura para provar a regra do dono sem privilégio (`chown` para outro uid só o root faz).
fn private_file_ok(is_file: bool, file_uid: u32, mode: u32, expected_uid: u32) -> bool {
    is_file && file_uid == expected_uid && mode & 0o077 == 0
}

fn read_private_json_as<T: serde::de::DeserializeOwned>(
    dir: &Path,
    file: &str,
    expected_uid: u32,
) -> JsonRead<T> {
    let mut handle = match OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW)
        .open(record_path(dir, file))
    {
        Ok(f) => f,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return JsonRead::Absent,
        Err(_) => return JsonRead::Invalid,
    };
    let Ok(meta) = handle.metadata() else {
        return JsonRead::Invalid;
    };
    if !private_file_ok(meta.is_file(), meta.uid(), meta.mode(), expected_uid) {
        return JsonRead::Invalid;
    }
    let mut bytes = Vec::new();
    if Read::by_ref(&mut handle)
        .take(64 * 1024)
        .read_to_end(&mut bytes)
        .is_err()
    {
        return JsonRead::Invalid;
    }
    match serde_json::from_slice::<T>(&bytes) {
        Ok(value) => JsonRead::Valid(value),
        Err(_) => JsonRead::Invalid,
    }
}

/// Grava `dir/file` de forma atômica (temporário `file.tmp` + `rename`), `0600`, `O_NOFOLLOW`.
pub fn write_private_json<T: Serialize>(dir: &Path, file: &str, value: &T) -> AppResult<()> {
    ensure_private_dir(dir)?;
    let json = serde_json::to_vec_pretty(value)
        .map_err(|e| AppError::new(ErrorCode::Io, e.to_string()))?;
    let temp = dir.join(format!("{file}.tmp"));
    {
        let mut f: File = OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .mode(0o600)
            .custom_flags(libc::O_NOFOLLOW)
            .open(&temp)?;
        f.write_all(&json)?;
        f.sync_all()?;
    }
    fs::rename(&temp, record_path(dir, file))?;
    Ok(())
}

/// Lê `dir/file`. Falha fechada: qualquer dúvida vira `Invalid`.
pub fn read_record(dir: &Path, file: &str) -> RecordRead {
    // SAFETY: `geteuid` não tem pré-condições.
    let uid = unsafe { libc::geteuid() };
    read_record_as(dir, file, uid)
}

/// O processo é líder do próprio grupo (`pgid = pid`, data-model.md): o app o lança com
/// `process_group(0)`. Registro com outro `pgid` é descartado sem sinal.
fn record_is_valid(r: &ProcessRecord) -> bool {
    r.schema_version == RECORD_SCHEMA && r.pid > 1 && r.pgid > 1 && r.pgid == r.pid
}

fn read_record_as(dir: &Path, file: &str, expected_uid: u32) -> RecordRead {
    match read_private_json_as::<ProcessRecord>(dir, file, expected_uid) {
        JsonRead::Absent => RecordRead::Absent,
        JsonRead::Valid(r) if record_is_valid(&r) => RecordRead::Valid(r),
        _ => RecordRead::Invalid,
    }
}

/// Grava `dir/file` de forma atômica (temporário `file.tmp` + `rename`), `0600`, `O_NOFOLLOW`.
pub fn write_record(dir: &Path, file: &str, record: &ProcessRecord) -> AppResult<()> {
    write_private_json(dir, file, record)
}

pub fn remove_record(dir: &Path, file: &str) {
    let _ = fs::remove_file(record_path(dir, file));
}

// ---------------------------------------------------------------------------------------------
// Sinais e conferências (M8)
// ---------------------------------------------------------------------------------------------

pub fn now_secs() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

/// Nenhum processo no grupo: `killpg(pgid, 0)` falha com `ESRCH` (Decision 12).
pub fn group_gone(pgid: i32) -> bool {
    // SAFETY: `killpg` só recebe inteiros; o sinal 0 apenas testa a existência do grupo.
    let rc = unsafe { libc::killpg(pgid, 0) };
    rc == -1 && std::io::Error::last_os_error().raw_os_error() == Some(libc::ESRCH)
}

pub fn pid_gone(pid: i32) -> bool {
    // SAFETY: `kill` só recebe inteiros; o sinal 0 apenas testa a existência do processo.
    let rc = unsafe { libc::kill(pid, 0) };
    rc == -1 && std::io::Error::last_os_error().raw_os_error() == Some(libc::ESRCH)
}

pub fn signal_pid(pid: i32, signal: libc::c_int) {
    // SAFETY: só inteiros; chamado depois da conferência de M8 (ou sobre um filho próprio).
    unsafe {
        libc::kill(pid, signal);
    }
}

pub fn signal_group(pgid: i32, signal: libc::c_int) {
    // SAFETY: só inteiros; chamado depois da conferência de M8.
    unsafe {
        libc::killpg(pgid, signal);
    }
}

pub fn wait_until(limit: Duration, mut done: impl FnMut() -> bool) -> bool {
    let deadline = Instant::now() + limit;
    loop {
        if done() {
            return true;
        }
        if Instant::now() >= deadline {
            return false;
        }
        thread::sleep(POLL);
    }
}

/// Resultado de conferir os membros de um grupo antes de qualquer sinal.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum GroupCheck {
    /// Há membros e todos começaram em `startedAt` ou depois, no grupo esperado.
    Valid,
    /// Nenhum membro vivo.
    Empty,
    /// Algum membro começou antes de `startedAt` ou está em outro grupo: não é nosso.
    Foreign,
    /// A listagem falhou: não confirmado.
    Unknown,
}

pub fn check_group(inspector: &dyn ProcInspector, pgid: i32, started_at: u64) -> GroupCheck {
    let Some(members) = inspector.group_members(pgid) else {
        return GroupCheck::Unknown;
    };
    let mut seen = 0;
    for pid in members {
        // Membro que sumiu (ou zumbi) entre a listagem e a consulta: não conta.
        let Some(start) = inspector.start_time(pid) else {
            continue;
        };
        if start < started_at {
            return GroupCheck::Foreign;
        }
        if inspector.group_of(pid).is_some_and(|g| g != pgid) {
            return GroupCheck::Foreign;
        }
        seen += 1;
    }
    if seen == 0 {
        GroupCheck::Empty
    } else {
        GroupCheck::Valid
    }
}

/// Resultado da conferência completa de um registro de sessão anterior.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Verdict {
    /// O processo do registro não existe mais (ou o PID foi reutilizado): nada a fazer.
    Gone,
    Verified,
    /// Existe algo, mas não deu para confirmar que é o processo deste app: nenhum sinal.
    Unverified,
}

pub fn same_path(a: &Path, b: &Path) -> bool {
    match (fs::canonicalize(a), fs::canonicalize(b)) {
        (Ok(a), Ok(b)) => a == b,
        _ => false,
    }
}

/// O argv traz `expected` como trecho contíguo? Trecho vazio nunca confirma (falha fechada).
fn has_args(args: &[String], expected: &[&str]) -> bool {
    !expected.is_empty()
        && args
            .windows(expected.len())
            .any(|w| w.iter().zip(expected).all(|(a, e)| a == e))
}

/// Confere um registro de sessão anterior: PID vivo com a mesma hora de início, líder do grupo do
/// registro, executável igual a `uv`, argv com o trecho `expected_args` e membros do grupo válidos.
pub fn verify_orphan(
    inspector: &dyn ProcInspector,
    record: &ProcessRecord,
    uv: Option<&Path>,
    expected_args: &[&str],
) -> Verdict {
    match inspector.start_time(record.pid) {
        None if pid_gone(record.pid) => return Verdict::Gone,
        None => return Verdict::Unverified,
        // Horário diferente: o PID foi reutilizado por outro processo; o worker de antes se foi.
        Some(start) if start != record.started_at => return Verdict::Gone,
        Some(_) => {}
    }
    if inspector.group_of(record.pid) != Some(record.pgid) {
        return Verdict::Unverified;
    }
    let (Some(exe), Some(uv)) = (inspector.exe_path(record.pid), uv) else {
        return Verdict::Unverified;
    };
    if !same_path(&exe, uv) {
        return Verdict::Unverified;
    }
    if !inspector
        .args(record.pid)
        .is_some_and(|args| has_args(&args, expected_args))
    {
        return Verdict::Unverified;
    }
    match check_group(inspector, record.pgid, record.started_at) {
        GroupCheck::Valid => Verdict::Verified,
        _ => Verdict::Unverified,
    }
}

/// Sobras do grupo depois do fim do líder: `SIGKILL` ao grupo só se os membros forem conferidos
/// (`GroupCheck::Valid`); espera até `kill_wait` o grupo esvaziar.
pub fn kill_leftovers(
    inspector: &dyn ProcInspector,
    pgid: i32,
    started_at: u64,
    kill_wait: Duration,
) {
    if group_gone(pgid) {
        return;
    }
    if check_group(inspector, pgid, started_at) == GroupCheck::Valid {
        signal_group(pgid, libc::SIGKILL);
        wait_until(kill_wait, || group_gone(pgid));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;
    use std::os::unix::fs::{symlink, PermissionsExt};
    use std::os::unix::process::CommandExt;
    use std::process::{Child, Command, Stdio};

    const FILE: &str = "managed-test.json";
    const STARTED: u64 = 1_700_000_000;
    const ARGV: [&str; 2] = ["artigo2md", "embed-worker"];

    #[derive(Default)]
    struct FakeProc {
        start: HashMap<i32, u64>,
        group: HashMap<i32, i32>,
        exe: HashMap<i32, PathBuf>,
        args: HashMap<i32, Vec<String>>,
        members: HashMap<i32, Vec<i32>>,
    }

    impl ProcInspector for FakeProc {
        fn group_members(&self, pgid: i32) -> Option<Vec<i32>> {
            self.members.get(&pgid).cloned()
        }
        fn start_time(&self, pid: i32) -> Option<u64> {
            self.start.get(&pid).copied()
        }
        fn group_of(&self, pid: i32) -> Option<i32> {
            self.group.get(&pid).copied()
        }
        fn exe_path(&self, pid: i32) -> Option<PathBuf> {
            self.exe.get(&pid).cloned()
        }
        fn args(&self, pid: i32) -> Option<Vec<String>> {
            self.args.get(&pid).cloned()
        }
    }

    fn record(pid: i32) -> ProcessRecord {
        ProcessRecord {
            schema_version: RECORD_SCHEMA,
            pid,
            pgid: pid,
            started_at: STARTED,
            repo_path: "/repo".to_string(),
        }
    }

    fn private_dir() -> (tempfile::TempDir, PathBuf) {
        let tmp = tempfile::tempdir().unwrap();
        let dir = fs::canonicalize(tmp.path()).unwrap().join("app");
        (tmp, dir)
    }

    // --- registro ---

    #[test]
    fn record_round_trips_with_0600_and_no_leftover_temp() {
        let (_tmp, dir) = private_dir();
        assert_eq!(read_record(&dir, FILE), RecordRead::Absent);
        write_record(&dir, FILE, &record(4242)).unwrap();
        assert_eq!(
            fs::metadata(dir.join(FILE)).unwrap().permissions().mode() & 0o777,
            0o600
        );
        assert!(!dir.join(format!("{FILE}.tmp")).exists());
        assert_eq!(read_record(&dir, FILE), RecordRead::Valid(record(4242)));
        // Reescrever substitui o conteúdo.
        let mut other = record(4243);
        other.repo_path = "/outro".to_string();
        write_record(&dir, FILE, &other).unwrap();
        assert_eq!(read_record(&dir, FILE), RecordRead::Valid(other));
        remove_record(&dir, FILE);
        assert_eq!(read_record(&dir, FILE), RecordRead::Absent);
    }

    #[test]
    fn serialized_record_uses_the_documented_camel_case_fields() {
        let json = serde_json::to_value(record(4242)).unwrap();
        let mut keys: Vec<_> = json.as_object().unwrap().keys().cloned().collect();
        keys.sort();
        assert_eq!(
            keys,
            ["pgid", "pid", "repoPath", "schemaVersion", "startedAt"]
        );
    }

    #[test]
    fn tampered_record_is_invalid() {
        let (_tmp, dir) = private_dir();
        write_record(&dir, FILE, &record(4242)).unwrap();
        let path = dir.join(FILE);
        let good = serde_json::to_string(&record(4242)).unwrap();
        let cases: [(&str, String, u32); 7] = [
            ("não é JSON", "{".to_string(), 0o600),
            (
                "campo desconhecido",
                good.replace('}', ",\"extra\":1}"),
                0o600,
            ),
            (
                "esquema de outra versão",
                good.replace("\"schemaVersion\":1", "\"schemaVersion\":2"),
                0o600,
            ),
            (
                "pid reservado",
                good.replace("\"pid\":4242", "\"pid\":1"),
                0o600,
            ),
            (
                "pgid reservado",
                good.replace("\"pgid\":4242", "\"pgid\":0"),
                0o600,
            ),
            ("permissão para o grupo", good.clone(), 0o640),
            ("permissão para outros", good, 0o644),
        ];
        for (name, text, mode) in cases {
            fs::write(&path, text).unwrap();
            fs::set_permissions(&path, fs::Permissions::from_mode(mode)).unwrap();
            assert_eq!(read_record(&dir, FILE), RecordRead::Invalid, "{name}");
        }
    }

    #[test]
    fn symlinked_or_non_regular_record_is_invalid_and_never_followed() {
        let (_tmp, dir) = private_dir();
        write_record(&dir, FILE, &record(4242)).unwrap();
        let real = dir.join("real.json");
        fs::rename(dir.join(FILE), &real).unwrap();
        symlink(&real, dir.join(FILE)).unwrap();
        // O_NOFOLLOW: o link para um registro válido não é aceito.
        assert_eq!(read_record(&dir, FILE), RecordRead::Invalid);
        fs::remove_file(dir.join(FILE)).unwrap();
        // Diretório no lugar do arquivo.
        fs::create_dir(dir.join(FILE)).unwrap();
        assert_eq!(read_record(&dir, FILE), RecordRead::Invalid);
    }

    #[test]
    fn write_refuses_to_follow_a_symlinked_temp_file() {
        let (_tmp, dir) = private_dir();
        ensure_private_dir(&dir).unwrap();
        let victim = dir.join("victim.txt");
        fs::write(&victim, "intacto").unwrap();
        symlink(&victim, dir.join(format!("{FILE}.tmp"))).unwrap();
        assert!(write_record(&dir, FILE, &record(4242)).is_err());
        assert_eq!(fs::read_to_string(&victim).unwrap(), "intacto");
        assert_eq!(read_record(&dir, FILE), RecordRead::Absent);
    }

    #[test]
    fn a_record_of_another_owner_is_discarded_without_privilege() {
        // `chown` para outro uid só o root faz; a conferência do dono recebe o uid esperado, então
        // um registro do dono atual é "de outro dono" para quem espera um uid diferente.
        let (_tmp, dir) = private_dir();
        write_record(&dir, FILE, &record(4242)).unwrap();
        let mine = fs::metadata(dir.join(FILE)).unwrap().uid();
        assert_eq!(
            read_record_as(&dir, FILE, mine),
            RecordRead::Valid(record(4242))
        );
        assert_eq!(read_record_as(&dir, FILE, mine + 1), RecordRead::Invalid);
        // A regra pura, caso a caso: só arquivo comum, do dono esperado e sem acesso de terceiros.
        assert!(private_file_ok(true, 501, 0o100600, 501));
        assert!(!private_file_ok(true, 0, 0o100600, 501));
        assert!(!private_file_ok(true, 502, 0o100600, 501));
        assert!(!private_file_ok(false, 501, 0o040700, 501));
        assert!(!private_file_ok(true, 501, 0o100640, 501));
        assert!(!private_file_ok(true, 501, 0o100604, 501));
    }

    #[test]
    fn a_record_whose_pgid_differs_from_its_pid_is_discarded() {
        let (_tmp, dir) = private_dir();
        let mut r = record(4242);
        r.pgid = 4243;
        write_record(&dir, FILE, &r).unwrap();
        assert_eq!(read_record(&dir, FILE), RecordRead::Invalid);
        r.pgid = 4242;
        write_record(&dir, FILE, &r).unwrap();
        assert_eq!(read_record(&dir, FILE), RecordRead::Valid(r));
    }

    // --- conferência de grupo ---

    #[test]
    fn check_group_classifies_members() {
        let mut p = FakeProc::default();
        // Sem listagem: não confirmado.
        assert_eq!(check_group(&p, 100, STARTED), GroupCheck::Unknown);
        // Grupo sem membros, ou só com membro que sumiu: vazio.
        p.members.insert(100, vec![]);
        assert_eq!(check_group(&p, 100, STARTED), GroupCheck::Empty);
        p.members.insert(100, vec![100]);
        assert_eq!(check_group(&p, 100, STARTED), GroupCheck::Empty);
        // Membro válido.
        p.start.insert(100, STARTED);
        p.group.insert(100, 100);
        assert_eq!(check_group(&p, 100, STARTED), GroupCheck::Valid);
        // Membro iniciado antes do registro: alheio.
        p.start.insert(100, STARTED - 1);
        assert_eq!(check_group(&p, 100, STARTED), GroupCheck::Foreign);
        // Membro em outro grupo: alheio.
        p.start.insert(100, STARTED);
        p.group.insert(100, 7);
        assert_eq!(check_group(&p, 100, STARTED), GroupCheck::Foreign);
    }

    // --- conferência de órfão: nenhum veredito "Verified" (logo, nenhum sinal) com divergência ---

    /// "Processo" real (um `sleep` em grupo próprio) que o teste colhe numa thread.
    struct Sleeper {
        pid: i32,
        reaper: Option<thread::JoinHandle<()>>,
    }

    impl Sleeper {
        fn spawn() -> Sleeper {
            let mut child: Child = Command::new("/bin/sleep")
                .arg("60")
                .stdin(Stdio::null())
                .process_group(0)
                .spawn()
                .unwrap();
            let pid = child.id() as i32;
            let reaper = thread::spawn(move || {
                let _ = child.wait();
            });
            Sleeper {
                pid,
                reaper: Some(reaper),
            }
        }
    }

    impl Drop for Sleeper {
        fn drop(&mut self) {
            signal_group(self.pid, libc::SIGKILL);
            if let Some(h) = self.reaper.take() {
                let _ = h.join();
            }
        }
    }

    /// Descreve `pid` como o `uv` do registro, com tudo conferindo.
    fn proc_ok(pid: i32, uv: &Path) -> FakeProc {
        let mut p = FakeProc::default();
        p.start.insert(pid, STARTED);
        p.group.insert(pid, pid);
        p.exe.insert(pid, uv.to_path_buf());
        p.args.insert(
            pid,
            ["uv", "run", "--no-sync", "artigo2md", "embed-worker"]
                .map(String::from)
                .to_vec(),
        );
        p.members.insert(pid, vec![pid]);
        p
    }

    fn fake_uv() -> (tempfile::TempDir, PathBuf) {
        let tmp = tempfile::tempdir().unwrap();
        let uv = fs::canonicalize(tmp.path()).unwrap().join("uv");
        fs::write(&uv, "#!/bin/sh\n").unwrap();
        (tmp, uv)
    }

    #[test]
    fn matching_orphan_is_verified() {
        let s = Sleeper::spawn();
        let (_tmp, uv) = fake_uv();
        let p = proc_ok(s.pid, &uv);
        assert_eq!(
            verify_orphan(&p, &record(s.pid), Some(&uv), &ARGV),
            Verdict::Verified
        );
    }

    #[test]
    fn different_start_time_is_gone_and_gets_no_signal() {
        let s = Sleeper::spawn();
        let (_tmp, uv) = fake_uv();
        let mut p = proc_ok(s.pid, &uv);
        p.start.insert(s.pid, STARTED + 5);
        assert_eq!(
            verify_orphan(&p, &record(s.pid), Some(&uv), &ARGV),
            Verdict::Gone
        );
        // `verify_orphan` nunca sinaliza; o processo real segue vivo.
        assert!(!pid_gone(s.pid));
    }

    #[test]
    fn different_argv_is_unverified() {
        let s = Sleeper::spawn();
        let (_tmp, uv) = fake_uv();
        for argv in [
            vec!["uv", "run", "artigo2md", "worker"],
            vec!["uv", "run", "embed-worker", "artigo2md"],
            vec!["artigo2md"],
            vec![],
        ] {
            let mut p = proc_ok(s.pid, &uv);
            p.args
                .insert(s.pid, argv.iter().map(|a| a.to_string()).collect());
            assert_eq!(
                verify_orphan(&p, &record(s.pid), Some(&uv), &ARGV),
                Verdict::Unverified,
                "{argv:?}"
            );
        }
        // Argv ilegível e trecho esperado vazio também não confirmam.
        let mut p = proc_ok(s.pid, &uv);
        p.args.remove(&s.pid);
        assert_eq!(
            verify_orphan(&p, &record(s.pid), Some(&uv), &ARGV),
            Verdict::Unverified
        );
        let p = proc_ok(s.pid, &uv);
        assert_eq!(
            verify_orphan(&p, &record(s.pid), Some(&uv), &[]),
            Verdict::Unverified
        );
        assert!(!pid_gone(s.pid));
    }

    #[test]
    fn different_pgid_is_unverified() {
        let s = Sleeper::spawn();
        let (_tmp, uv) = fake_uv();
        // O processo está em outro grupo que o do registro.
        let mut p = proc_ok(s.pid, &uv);
        p.group.insert(s.pid, s.pid + 1);
        assert_eq!(
            verify_orphan(&p, &record(s.pid), Some(&uv), &ARGV),
            Verdict::Unverified
        );
        // O registro aponta para outro grupo que o do processo.
        let p = proc_ok(s.pid, &uv);
        let mut r = record(s.pid);
        r.pgid = s.pid + 1;
        assert_eq!(verify_orphan(&p, &r, Some(&uv), &ARGV), Verdict::Unverified);
        assert!(!pid_gone(s.pid));
    }

    #[test]
    fn other_executable_foreign_member_or_missing_uv_is_unverified() {
        let s = Sleeper::spawn();
        let (_tmp, uv) = fake_uv();
        let other = uv.with_file_name("outro");
        fs::write(&other, "x").unwrap();

        let mut p = proc_ok(s.pid, &uv);
        p.exe.insert(s.pid, other);
        assert_eq!(
            verify_orphan(&p, &record(s.pid), Some(&uv), &ARGV),
            Verdict::Unverified
        );

        // Membro do grupo iniciado antes do registro.
        let mut p = proc_ok(s.pid, &uv);
        p.members.insert(s.pid, vec![s.pid, s.pid + 1]);
        p.start.insert(s.pid + 1, STARTED - 10);
        assert_eq!(
            verify_orphan(&p, &record(s.pid), Some(&uv), &ARGV),
            Verdict::Unverified
        );

        // `uv` não resolvido, ou inexistente.
        let p = proc_ok(s.pid, &uv);
        assert_eq!(
            verify_orphan(&p, &record(s.pid), None, &ARGV),
            Verdict::Unverified
        );
        assert_eq!(
            verify_orphan(&p, &record(s.pid), Some(&uv.with_file_name("nada")), &ARGV),
            Verdict::Unverified
        );
        assert!(!pid_gone(s.pid));
    }

    #[test]
    fn unlisted_live_pid_is_unverified_and_dead_pid_is_gone() {
        let s = Sleeper::spawn();
        let (_tmp, uv) = fake_uv();
        // O inspetor não sabe a hora de início, mas o processo existe: não confirmado.
        assert_eq!(
            verify_orphan(&FakeProc::default(), &record(s.pid), Some(&uv), &ARGV),
            Verdict::Unverified
        );
        // Processo que já terminou e foi colhido: sumiu.
        let mut child = Command::new("/usr/bin/true").spawn().unwrap();
        let dead = child.id() as i32;
        child.wait().unwrap();
        assert_eq!(
            verify_orphan(&FakeProc::default(), &record(dead), Some(&uv), &ARGV),
            Verdict::Gone
        );
    }

    // --- kill_leftovers ---

    #[test]
    fn kill_leftovers_signals_only_a_verified_group() {
        let (_tmp, uv) = fake_uv();
        let s = Sleeper::spawn();

        // Membro iniciado antes do registro: grupo alheio, nenhum sinal.
        let mut foreign = proc_ok(s.pid, &uv);
        foreign.start.insert(s.pid, STARTED - 1);
        kill_leftovers(&foreign, s.pid, STARTED, Duration::from_secs(1));
        assert!(!group_gone(s.pid), "grupo alheio não pode receber sinal");

        // Listagem falhou: não confirmado, nenhum sinal.
        kill_leftovers(&FakeProc::default(), s.pid, STARTED, Duration::from_secs(1));
        assert!(!group_gone(s.pid), "grupo não confirmado não recebe sinal");

        // Grupo conferido: SIGKILL e espera o grupo esvaziar.
        let ok = proc_ok(s.pid, &uv);
        kill_leftovers(&ok, s.pid, STARTED, Duration::from_secs(5));
        assert!(wait_until(Duration::from_secs(5), || group_gone(s.pid)));

        // Grupo que já não existe: nada a fazer, sem pânico.
        kill_leftovers(&ok, s.pid, STARTED, Duration::from_millis(10));
    }

    #[test]
    fn wait_until_returns_true_as_soon_as_done_and_false_at_the_deadline() {
        let mut calls = 0;
        assert!(wait_until(Duration::from_secs(5), || {
            calls += 1;
            calls == 3
        }));
        assert_eq!(calls, 3);
        assert!(!wait_until(Duration::from_millis(60), || false));
    }
}
