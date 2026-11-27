//! Cópia confinada e sem sobrescrita (FR-002, FR-013 a FR-016, FR-044; research Decision 6).
//!
//! Tudo o que é gravado fica sob `<dataDir canônico>/sources/<projectId>/`. O original (PDF da
//! pessoa) só é aberto para leitura: nunca é alterado, renomeado nem removido. Nada existente é
//! aberto para escrita: pastas nascem com `create_dir` (falha se existir) e cada arquivo é
//! escrito em `.<nome>.artigo2md-partial` (`create_new`, `sync_all`) e publicado com `hard_link`
//! (falha com `AlreadyExists` em vez de sobrescrever); o parcial é então removido.
use std::fs::{self, File, OpenOptions};
use std::io::{self, ErrorKind, Read};
use std::path::{Component, Path, PathBuf};

use crate::cancel::CancelToken;
use crate::error::{AppError, AppResult, ErrorCode};
use crate::paths::has_unsafe_component;
use crate::project_model::CopyFailure;

pub const SOURCES_DIRNAME: &str = "sources";
const PARTIAL_SUFFIX: &str = ".artigo2md-partial";
/// Tentativas de nome livre (`-2`, `-3`...) antes de desistir.
const MAX_NAME_ATTEMPTS: u32 = 10_000;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CopyOutcome {
    /// Pasta (cópia de pasta) ou arquivo (cópia de arquivo avulso) criado, caminho canônico.
    pub destination: PathBuf,
    /// Caminhos canônicos das cópias feitas com sucesso.
    pub copied: Vec<PathBuf>,
    pub failures: Vec<CopyFailure>,
    /// A cópia parou por pedido de cancelamento (FR-047): o arquivo em andamento foi removido e
    /// `copied` guarda só o que já estava completo.
    pub cancelled: bool,
}

/// Bloco de leitura da cópia; o cancelamento é conferido a cada bloco.
const COPY_CHUNK_BYTES: usize = 64 * 1024;

fn io_reason(e: &io::Error) -> &'static str {
    match e.kind() {
        ErrorKind::PermissionDenied => "permissionDenied",
        ErrorKind::StorageFull => "noSpace",
        ErrorKind::NotFound => "notFound",
        _ => "io",
    }
}

fn outside(detail: &str) -> AppError {
    AppError::new(ErrorCode::OutsideFolder, detail)
}

/// Cria `path` se faltar e confere que é uma pasta de verdade (nem atalho nem arquivo).
fn ensure_real_dir(path: &Path) -> AppResult<()> {
    match fs::create_dir(path) {
        Ok(()) => {}
        Err(e) if e.kind() == ErrorKind::AlreadyExists => {}
        Err(e) => return Err(e.into()),
    }
    let meta = fs::symlink_metadata(path)?;
    if meta.is_dir() {
        Ok(())
    } else {
        Err(outside(
            "o destino não é uma pasta de verdade (atalho ou arquivo)",
        ))
    }
}

/// Raiz da cópia `<dataDir>/sources/<projectId>` canonizada e conferida componente a componente.
/// `dataDir` ausente → `dataDirMissing`; inexistente → `dataDirUnavailable` (antes de copiar).
pub fn prepare_copy_root(data_dir: Option<&str>, project_id: u64) -> AppResult<PathBuf> {
    let raw = data_dir.filter(|s| !s.is_empty()).ok_or_else(|| {
        AppError::new(ErrorCode::DataDirMissing, "pasta de dados não configurada")
    })?;
    let canonical = fs::canonicalize(raw).map_err(|e| match e.kind() {
        ErrorKind::NotFound | ErrorKind::NotADirectory => {
            AppError::new(ErrorCode::DataDirUnavailable, e.to_string())
        }
        _ => AppError::from(e),
    })?;
    if !fs::metadata(&canonical)?.is_dir() {
        return Err(AppError::new(
            ErrorCode::DataDirUnavailable,
            "a pasta de dados não é um diretório",
        ));
    }
    if has_unsafe_component(&canonical) {
        return Err(AppError::new(
            ErrorCode::Io,
            "pasta de dados com caminho inseguro",
        ));
    }
    let sources = canonical.join(SOURCES_DIRNAME);
    ensure_real_dir(&sources)?;
    let root = sources.join(project_id.to_string());
    ensure_real_dir(&root)?;
    let resolved = fs::canonicalize(&root)?;
    // Comparação por componentes: nenhum atalho em `sources` nem no id.
    if resolved != root {
        return Err(outside(
            "a raiz da cópia resolve para fora de <dataDir>/sources/<id>",
        ));
    }
    Ok(resolved)
}

/// Remove parciais antigos (`.<nome>.artigo2md-partial`) deixados por encerramento no meio de uma
/// cópia (FR-044). Não segue atalhos: um atalho com esse nome é removido, nunca o seu destino.
pub fn clean_stale_partials(root: &Path) -> u32 {
    let mut removed = 0;
    let mut stack = vec![root.to_path_buf()];
    while let Some(dir) = stack.pop() {
        let Ok(entries) = fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let Ok(file_type) = entry.file_type() else {
                continue;
            };
            if file_type.is_dir() {
                stack.push(entry.path());
                continue;
            }
            let name = entry.file_name();
            let is_partial = name
                .to_str()
                .is_some_and(|n| n.starts_with('.') && n.ends_with(PARTIAL_SUFFIX));
            if is_partial && fs::remove_file(entry.path()).is_ok() {
                removed += 1;
            }
        }
    }
    removed
}

/// `a.pdf` → `a-2.pdf`; sem extensão: `pasta` → `pasta-2`.
fn numbered(name: &str, n: u32) -> String {
    if n <= 1 {
        return name.to_string();
    }
    match name.rfind('.') {
        Some(i) if i > 0 => format!("{}-{n}{}", &name[..i], &name[i..]),
        _ => format!("{name}-{n}"),
    }
}

/// Cria uma pasta nova em `parent` com o primeiro nome livre; devolve o caminho canônico, conferido
/// dentro de `parent`.
fn reserve_dir(parent: &Path, name: &str) -> AppResult<PathBuf> {
    for n in 1..=MAX_NAME_ATTEMPTS {
        let candidate = parent.join(numbered(name, n));
        match fs::create_dir(&candidate) {
            Ok(()) => {
                let canonical = fs::canonicalize(&candidate)?;
                if canonical != candidate || has_unsafe_component(&canonical) {
                    return Err(outside("a pasta de destino não ficou sob a raiz da cópia"));
                }
                return Ok(canonical);
            }
            Err(e) if e.kind() == ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(e.into()),
        }
    }
    Err(AppError::new(
        ErrorCode::Io,
        "sem nome livre para a pasta de destino",
    ))
}

/// Cria, uma a uma, as subpastas `components` sob `dest_root` (nomes vindos de `read_dir`) e
/// confere que a pasta final, canonizada, continua sob `dest_root` (FR-014).
fn ensure_subdirs(dest_root: &Path, components: &[String]) -> AppResult<PathBuf> {
    let mut current = dest_root.to_path_buf();
    for component in components {
        let mut parts = Path::new(component).components();
        if !matches!(
            (parts.next(), parts.next()),
            (Some(Component::Normal(_)), None)
        ) {
            return Err(outside("componente de caminho inseguro"));
        }
        current.push(component);
        ensure_real_dir(&current)?;
    }
    let canonical = fs::canonicalize(&current)?;
    if !canonical.starts_with(dest_root) || has_unsafe_component(&canonical) {
        return Err(outside("subpasta de destino fora da raiz da cópia"));
    }
    Ok(canonical)
}

/// Escreve `reader` em `dir/<name>` sem sobrescrever nada: parcial → `hard_link` → remove o parcial.
/// Em colisão o nome vira `<nome>-2.<ext>`... Falha no meio remove o parcial e não deixa o final.
/// Copia em blocos, conferindo `cancel` entre eles; cancelado vira `ErrorKind::Interrupted`.
fn copy_chunks(reader: &mut dyn Read, file: &mut File, cancel: &CancelToken) -> io::Result<()> {
    let mut buffer = vec![0_u8; COPY_CHUNK_BYTES];
    loop {
        if cancel.is_cancelled() {
            return Err(io::Error::from(ErrorKind::Interrupted));
        }
        let read = match reader.read(&mut buffer) {
            Ok(0) => return Ok(()),
            Ok(n) => n,
            Err(e) if e.kind() == ErrorKind::Interrupted && !cancel.is_cancelled() => continue,
            Err(e) => return Err(e),
        };
        io::Write::write_all(file, &buffer[..read])?;
    }
}

fn publish_file(
    reader: &mut dyn Read,
    dir: &Path,
    name: &str,
    cancel: &CancelToken,
) -> io::Result<PathBuf> {
    let partial = dir.join(format!(".{name}{PARTIAL_SUFFIX}"));
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&partial)?;
    let written = copy_chunks(reader, &mut file, cancel).and_then(|()| file.sync_all());
    drop(file);
    if let Err(e) = written {
        let _ = fs::remove_file(&partial);
        return Err(e);
    }
    let mut published = Err(io::Error::from(ErrorKind::AlreadyExists));
    for n in 1..=MAX_NAME_ATTEMPTS {
        let final_path = dir.join(numbered(name, n));
        match fs::hard_link(&partial, &final_path) {
            Ok(()) => {
                published = Ok(final_path);
                break;
            }
            Err(e) if e.kind() == ErrorKind::AlreadyExists => continue,
            Err(e) => {
                published = Err(e);
                break;
            }
        }
    }
    let _ = fs::remove_file(&partial);
    published
}

fn failure(relative_path: &str, e: &io::Error) -> CopyFailure {
    CopyFailure {
        relative_path: relative_path.to_string(),
        reason: io_reason(e).to_string(),
    }
}

fn name_of(path: &Path) -> AppResult<&str> {
    path.file_name()
        .and_then(|n| n.to_str())
        .ok_or_else(|| AppError::new(ErrorCode::Io, "nome sem representação UTF-8"))
}

/// Copia os `pdfs` (caminhos canônicos sob `source_root`) para `<copy_root>/<nome da pasta>`,
/// mantendo a estrutura. Falha de um arquivo é registrada e a cópia segue.
pub fn copy_folder(
    copy_root: &Path,
    source_root: &Path,
    pdfs: &[PathBuf],
    on_progress: &mut dyn FnMut(u32, u32),
) -> AppResult<CopyOutcome> {
    copy_folder_cancellable(
        copy_root,
        source_root,
        pdfs,
        &CancelToken::new(),
        on_progress,
    )
}

/// Como `copy_folder`, conferindo `cancel` entre arquivos e entre blocos (FR-047). Cancelado: o
/// arquivo em andamento é removido, as pastas de destino que ficaram vazias também, e os arquivos
/// já completos permanecem em `copied` (FR-016: cópia completa não é apagada).
pub fn copy_folder_cancellable(
    copy_root: &Path,
    source_root: &Path,
    pdfs: &[PathBuf],
    cancel: &CancelToken,
    on_progress: &mut dyn FnMut(u32, u32),
) -> AppResult<CopyOutcome> {
    clean_stale_partials(copy_root);
    let dest_root = reserve_dir(copy_root, name_of(source_root)?)?;
    let total = u32::try_from(pdfs.len()).unwrap_or(u32::MAX);
    let mut outcome = CopyOutcome {
        destination: dest_root.clone(),
        copied: Vec::new(),
        failures: Vec::new(),
        cancelled: false,
    };
    for (index, pdf) in pdfs.iter().enumerate() {
        if cancel.is_cancelled() {
            outcome.cancelled = true;
            break;
        }
        let relative = pdf.strip_prefix(source_root).ok();
        let shown = relative
            .and_then(|r| r.to_str())
            .map(str::to_string)
            .unwrap_or_else(|| "(fora da pasta de origem)".to_string());
        match copy_one(&dest_root, source_root, pdf, cancel) {
            Ok(path) => outcome.copied.push(path),
            Err(_) if cancel.is_cancelled() => {
                outcome.cancelled = true;
                break;
            }
            Err(e) => outcome.failures.push(CopyFailure {
                relative_path: shown,
                reason: e,
            }),
        }
        on_progress(u32::try_from(index + 1).unwrap_or(u32::MAX), total);
    }
    if outcome.cancelled {
        remove_empty_dirs(&dest_root);
    }
    Ok(outcome)
}

/// Remove, de baixo para cima, só as pastas vazias sob `dir` (inclusive `dir`). Nunca apaga arquivo.
fn remove_empty_dirs(dir: &Path) {
    let Ok(entries) = fs::read_dir(dir) else {
        return;
    };
    for entry in entries.flatten() {
        // Só desce em pasta de verdade: atalho nunca é seguido (FR-014).
        if entry.file_type().is_ok_and(|t| t.is_dir()) {
            remove_empty_dirs(&entry.path());
        }
    }
    // Falha se a pasta ainda tem algo (arquivo completo): é o esperado.
    let _ = fs::remove_dir(dir);
}

fn copy_one(
    dest_root: &Path,
    source_root: &Path,
    pdf: &Path,
    cancel: &CancelToken,
) -> Result<PathBuf, String> {
    let relative = pdf
        .strip_prefix(source_root)
        .map_err(|_| "outsideFolder".to_string())?;
    let name = relative
        .file_name()
        .and_then(|n| n.to_str())
        .ok_or_else(|| "io".to_string())?;
    let mut parents: Vec<String> = Vec::new();
    if let Some(parent) = relative.parent() {
        for c in parent.components() {
            match c {
                Component::Normal(n) => parents.push(n.to_str().ok_or("io")?.to_string()),
                _ => return Err("outsideFolder".to_string()),
            }
        }
    }
    let dir = ensure_subdirs(dest_root, &parents).map_err(|e| e.code.as_str().to_string())?;
    let mut source = File::open(pdf).map_err(|e| io_reason(&e).to_string())?;
    let written =
        publish_file(&mut source, &dir, name, cancel).map_err(|e| io_reason(&e).to_string())?;
    if !written.starts_with(dest_root) || has_unsafe_component(&written) {
        return Err("outsideFolder".to_string());
    }
    Ok(written)
}

/// Copia um PDF avulso para `<copy_root>/<nome do arquivo>` (colisão → `<nome>-2.pdf`).
pub fn copy_file(copy_root: &Path, pdf: &Path) -> AppResult<CopyOutcome> {
    copy_file_cancellable(copy_root, pdf, &CancelToken::new())
}

/// Como `copy_file`, conferindo `cancel` antes e durante a leitura (FR-047).
pub fn copy_file_cancellable(
    copy_root: &Path,
    pdf: &Path,
    cancel: &CancelToken,
) -> AppResult<CopyOutcome> {
    clean_stale_partials(copy_root);
    let name = name_of(pdf)?;
    let mut outcome = CopyOutcome {
        destination: copy_root.to_path_buf(),
        copied: Vec::new(),
        failures: Vec::new(),
        cancelled: false,
    };
    if cancel.is_cancelled() {
        outcome.cancelled = true;
        return Ok(outcome);
    }
    let result =
        File::open(pdf).and_then(|mut source| publish_file(&mut source, copy_root, name, cancel));
    match result {
        Err(_) if cancel.is_cancelled() => outcome.cancelled = true,
        Ok(path) if path.starts_with(copy_root) && !has_unsafe_component(&path) => {
            outcome.destination = path.clone();
            outcome.copied.push(path);
        }
        Ok(_) => outcome.failures.push(CopyFailure {
            relative_path: name.to_string(),
            reason: "outsideFolder".to_string(),
        }),
        Err(e) => outcome.failures.push(failure(name, &e)),
    }
    Ok(outcome)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;

    struct Fixture {
        _tmp: tempfile::TempDir,
        base: PathBuf,
        data_dir: PathBuf,
        source: PathBuf,
    }

    fn fixture() -> Fixture {
        let tmp = tempfile::tempdir().unwrap();
        let base = fs::canonicalize(tmp.path()).unwrap();
        let data_dir = base.join("dados");
        let source = base.join("origem").join("artigos");
        fs::create_dir_all(&data_dir).unwrap();
        fs::create_dir_all(&source).unwrap();
        Fixture {
            _tmp: tmp,
            base,
            data_dir,
            source,
        }
    }

    fn pseudo_random(len: usize, seed: u64) -> Vec<u8> {
        let mut x = seed | 1;
        (0..len)
            .map(|_| {
                x ^= x << 13;
                x ^= x >> 7;
                x ^= x << 17;
                (x & 0xff) as u8
            })
            .collect()
    }

    fn put(path: &Path, bytes: &[u8]) {
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, bytes).unwrap();
    }

    fn root_of(f: &Fixture) -> PathBuf {
        prepare_copy_root(f.data_dir.to_str(), 7).unwrap()
    }

    fn files_under(dir: &Path) -> Vec<PathBuf> {
        let mut out = Vec::new();
        let mut stack = vec![dir.to_path_buf()];
        while let Some(d) = stack.pop() {
            for e in fs::read_dir(&d).unwrap() {
                let e = e.unwrap();
                let ft = e.file_type().unwrap();
                if ft.is_dir() {
                    stack.push(e.path());
                } else {
                    out.push(e.path());
                }
            }
        }
        out.sort();
        out
    }

    /// FNV-1a de 64 bits: resumo estável dos bytes (SC-004 compara conteúdo; a igualdade byte a byte
    /// é verificada junto).
    fn fnv1a(bytes: &[u8]) -> u64 {
        bytes.iter().fold(0xcbf29ce484222325, |h, b| {
            (h ^ u64::from(*b)).wrapping_mul(0x100000001b3)
        })
    }

    #[test]
    fn copies_are_byte_identical_and_the_original_is_untouched() {
        let f = fixture();
        let big = pseudo_random(3_000_000, 42);
        let small = pseudo_random(1234, 7);
        put(&f.source.join("a.pdf"), &big);
        put(&f.source.join("sub/b.pdf"), &small);
        let before: Vec<_> = ["a.pdf", "sub/b.pdf"]
            .iter()
            .map(|n| {
                let m = fs::metadata(f.source.join(n)).unwrap();
                (m.modified().unwrap(), m.len())
            })
            .collect();
        let root = root_of(&f);
        let pdfs = vec![f.source.join("a.pdf"), f.source.join("sub/b.pdf")];
        let mut progress = Vec::new();
        let out = copy_folder(&root, &f.source, &pdfs, &mut |d, t| progress.push((d, t))).unwrap();
        assert!(out.failures.is_empty());
        assert_eq!(progress, [(1, 2), (2, 2)]);
        assert_eq!(out.destination, root.join("artigos"));
        assert_eq!(
            out.copied,
            [root.join("artigos/a.pdf"), root.join("artigos/sub/b.pdf")]
        );
        let copy_big = fs::read(root.join("artigos/a.pdf")).unwrap();
        assert_eq!(copy_big, big);
        assert_eq!(fnv1a(&copy_big), fnv1a(&big));
        assert_eq!(fs::read(root.join("artigos/sub/b.pdf")).unwrap(), small);
        // Originais: bytes, tamanho e mtime iguais; continuam existindo.
        for (i, n) in ["a.pdf", "sub/b.pdf"].iter().enumerate() {
            let m = fs::metadata(f.source.join(n)).unwrap();
            assert_eq!((m.modified().unwrap(), m.len()), before[i]);
        }
        assert_eq!(fs::read(f.source.join("a.pdf")).unwrap(), big);
        // Nenhum parcial sobrou.
        assert!(files_under(&root)
            .iter()
            .all(|p| !p.to_str().unwrap().ends_with(PARTIAL_SUFFIX)));
    }

    #[test]
    fn folder_collision_gets_a_numbered_name_and_nothing_existing_is_touched() {
        let f = fixture();
        put(&f.source.join("a.pdf"), b"novo");
        let root = root_of(&f);
        // Uma pasta de mesmo nome já existe na raiz com conteúdo da pessoa.
        put(&root.join("artigos/a.pdf"), b"ORIGINAL");
        let pdfs = vec![f.source.join("a.pdf")];
        let first = copy_folder(&root, &f.source, &pdfs, &mut |_, _| {}).unwrap();
        let second = copy_folder(&root, &f.source, &pdfs, &mut |_, _| {}).unwrap();
        assert_eq!(first.destination, root.join("artigos-2"));
        assert_eq!(second.destination, root.join("artigos-3"));
        assert_eq!(fs::read(root.join("artigos/a.pdf")).unwrap(), b"ORIGINAL");
        assert_eq!(fs::read(root.join("artigos-2/a.pdf")).unwrap(), b"novo");
        assert_eq!(fs::read(root.join("artigos-3/a.pdf")).unwrap(), b"novo");
    }

    #[test]
    fn file_collision_never_overwrites() {
        let f = fixture();
        put(&f.source.join("a.pdf"), b"novo");
        let root = root_of(&f);
        put(&root.join("a.pdf"), b"ORIGINAL");
        let one = copy_file(&root, &f.source.join("a.pdf")).unwrap();
        let two = copy_file(&root, &f.source.join("a.pdf")).unwrap();
        assert_eq!(one.copied, [root.join("a-2.pdf")]);
        assert_eq!(two.copied, [root.join("a-3.pdf")]);
        assert_eq!(fs::read(root.join("a.pdf")).unwrap(), b"ORIGINAL");
        assert_eq!(fs::read(root.join("a-2.pdf")).unwrap(), b"novo");
        assert_eq!(fs::read(f.source.join("a.pdf")).unwrap(), b"novo");
    }

    struct FailsAfter(usize);

    impl Read for FailsAfter {
        fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
            if self.0 == 0 {
                return Err(io::Error::from(ErrorKind::StorageFull));
            }
            let n = self.0.min(buf.len()).min(4);
            buf[..n].fill(b'x');
            self.0 -= n;
            Ok(n)
        }
    }

    #[test]
    fn failure_in_the_middle_removes_the_partial_and_leaves_no_final_file() {
        let f = fixture();
        let root = root_of(&f);
        let e = publish_file(&mut FailsAfter(10), &root, "x.pdf", &CancelToken::new()).unwrap_err();
        assert_eq!(io_reason(&e), "noSpace");
        assert!(
            files_under(&root).is_empty(),
            "sobrou: {:?}",
            files_under(&root)
        );
    }

    struct CancelsOnSecondRead {
        cancel: CancelToken,
        reads: u32,
    }

    impl Read for CancelsOnSecondRead {
        fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
            self.reads += 1;
            if self.reads == 2 {
                self.cancel.cancel();
            }
            buf[..4].fill(b'x');
            Ok(4)
        }
    }

    #[test]
    fn cancel_in_the_middle_of_a_file_removes_the_partial_and_leaves_no_final_file() {
        let f = fixture();
        let root = root_of(&f);
        let cancel = CancelToken::new();
        let mut reader = CancelsOnSecondRead {
            cancel: cancel.clone(),
            reads: 0,
        };
        let e = publish_file(&mut reader, &root, "x.pdf", &cancel).unwrap_err();
        assert_eq!(e.kind(), ErrorKind::Interrupted);
        assert!(
            files_under(&root).is_empty(),
            "sobrou: {:?}",
            files_under(&root)
        );
    }

    #[test]
    fn cancel_between_files_keeps_the_completed_copy_and_never_starts_the_next() {
        let f = fixture();
        let root = root_of(&f);
        put(&f.source.join("a.pdf"), b"%PDF-a");
        put(&f.source.join("sub/b.pdf"), b"%PDF-b");
        put(&f.source.join("sub/c.pdf"), b"%PDF-c");
        let pdfs = vec![
            f.source.join("a.pdf"),
            f.source.join("sub/b.pdf"),
            f.source.join("sub/c.pdf"),
        ];
        let cancel = CancelToken::new();
        let out = copy_folder_cancellable(&root, &f.source, &pdfs, &cancel, &mut |done, _| {
            if done == 1 {
                cancel.cancel();
            }
        })
        .unwrap();
        assert!(out.cancelled);
        assert_eq!(out.copied.len(), 1);
        assert!(out.failures.is_empty());
        let left = files_under(&root);
        assert_eq!(left.len(), 1, "{left:?}");
        assert!(!left[0].to_string_lossy().contains(PARTIAL_SUFFIX));
        assert_eq!(fs::read(&out.copied[0]).unwrap(), b"%PDF-a");
        // O original continua como estava.
        assert_eq!(fs::read(f.source.join("sub/b.pdf")).unwrap(), b"%PDF-b");
    }

    #[test]
    fn cancel_before_the_first_file_leaves_nothing_in_the_copy_root() {
        let f = fixture();
        let root = root_of(&f);
        put(&f.source.join("a.pdf"), b"%PDF-a");
        put(&f.source.join("sub/b.pdf"), b"%PDF-b");
        let pdfs = vec![f.source.join("a.pdf"), f.source.join("sub/b.pdf")];
        let cancel = CancelToken::new();
        cancel.cancel();
        let out =
            copy_folder_cancellable(&root, &f.source, &pdfs, &cancel, &mut |_, _| {}).unwrap();
        assert!(out.cancelled && out.copied.is_empty() && out.failures.is_empty());
        // Nem a pasta de destino, criada e ainda vazia, sobra.
        assert_eq!(fs::read_dir(&root).unwrap().count(), 0);
        let single = copy_file_cancellable(&root, &f.source.join("a.pdf"), &cancel).unwrap();
        assert!(single.cancelled && single.copied.is_empty());
        assert_eq!(fs::read_dir(&root).unwrap().count(), 0);
        assert_eq!(fs::read(f.source.join("a.pdf")).unwrap(), b"%PDF-a");
    }

    #[test]
    fn unreadable_source_is_reported_and_the_copy_continues() {
        use std::os::unix::fs::PermissionsExt;
        let f = fixture();
        put(&f.source.join("a.pdf"), b"aaa");
        put(&f.source.join("b.pdf"), b"bbb");
        fs::set_permissions(f.source.join("a.pdf"), fs::Permissions::from_mode(0o000)).unwrap();
        let privileged = File::open(f.source.join("a.pdf")).is_ok();
        let root = root_of(&f);
        let pdfs = vec![f.source.join("a.pdf"), f.source.join("b.pdf")];
        let out = copy_folder(&root, &f.source, &pdfs, &mut |_, _| {}).unwrap();
        fs::set_permissions(f.source.join("a.pdf"), fs::Permissions::from_mode(0o644)).unwrap();
        assert!(out.copied.contains(&root.join("artigos/b.pdf")));
        if !privileged {
            assert_eq!(
                out.failures,
                [CopyFailure {
                    relative_path: "a.pdf".into(),
                    reason: "permissionDenied".into()
                }]
            );
            assert!(!root.join("artigos/a.pdf").exists());
        }
        assert!(files_under(&root)
            .iter()
            .all(|p| !p.to_str().unwrap().ends_with(PARTIAL_SUFFIX)));
    }

    #[test]
    fn a_shortcut_planted_in_the_copy_root_is_never_followed() {
        let f = fixture();
        put(&f.source.join("a.pdf"), b"conteudo");
        let root = root_of(&f);
        let outside_dir = f.base.join("alvo-fora");
        fs::create_dir(&outside_dir).unwrap();
        // Atalho com o nome da pasta de destino desejada e outro com o nome do arquivo avulso.
        symlink(&outside_dir, root.join("artigos")).unwrap();
        symlink(outside_dir.join("vitima.pdf"), root.join("a.pdf")).unwrap();
        let out = copy_folder(&root, &f.source, &[f.source.join("a.pdf")], &mut |_, _| {}).unwrap();
        assert_eq!(out.destination, root.join("artigos-2"));
        let one = copy_file(&root, &f.source.join("a.pdf")).unwrap();
        assert_eq!(one.copied, [root.join("a-2.pdf")]);
        assert!(
            fs::read_dir(&outside_dir).unwrap().next().is_none(),
            "algo foi escrito fora"
        );
        assert!(!outside_dir.join("vitima.pdf").exists());
    }

    #[test]
    fn a_shortcut_planted_as_a_subfolder_of_the_destination_is_refused() {
        let f = fixture();
        put(&f.source.join("sub/a.pdf"), b"conteudo");
        let root = root_of(&f);
        let outside_dir = f.base.join("alvo-fora");
        fs::create_dir(&outside_dir).unwrap();
        let dest = reserve_dir(&root, "artigos").unwrap();
        symlink(&outside_dir, dest.join("sub")).unwrap();
        let e = copy_one(
            &dest,
            &f.source,
            &f.source.join("sub/a.pdf"),
            &CancelToken::new(),
        )
        .unwrap_err();
        assert_eq!(e, "outsideFolder");
        assert!(fs::read_dir(&outside_dir).unwrap().next().is_none());
    }

    #[test]
    fn data_dir_missing_or_unavailable_fail_before_anything_is_written() {
        let f = fixture();
        assert_eq!(
            prepare_copy_root(None, 1).unwrap_err().code,
            ErrorCode::DataDirMissing
        );
        assert_eq!(
            prepare_copy_root(Some(""), 1).unwrap_err().code,
            ErrorCode::DataDirMissing
        );
        let gone = f.base.join("sumiu");
        let e = prepare_copy_root(gone.to_str(), 1).unwrap_err();
        assert_eq!(e.code, ErrorCode::DataDirUnavailable);
        assert!(!gone.exists());
        let file = f.base.join("arquivo.txt");
        fs::write(&file, b"x").unwrap();
        assert_eq!(
            prepare_copy_root(file.to_str(), 1).unwrap_err().code,
            ErrorCode::DataDirUnavailable
        );
    }

    #[test]
    fn root_is_created_canonical_and_a_shortcut_in_sources_is_refused() {
        let f = fixture();
        let root = root_of(&f);
        assert_eq!(root, f.data_dir.join("sources").join("7"));
        // Pasta de dados informada por um atalho: a raiz sai canônica.
        let link = f.base.join("atalho-dados");
        symlink(&f.data_dir, &link).unwrap();
        assert_eq!(prepare_copy_root(link.to_str(), 7).unwrap(), root);
        // `sources/<id>` trocado por atalho para fora é recusado.
        let outside_dir = f.base.join("fora");
        fs::create_dir(&outside_dir).unwrap();
        symlink(&outside_dir, f.data_dir.join("sources/9")).unwrap();
        let e = prepare_copy_root(f.data_dir.to_str(), 9).unwrap_err();
        assert_eq!(e.code, ErrorCode::OutsideFolder);
        assert!(fs::read_dir(&outside_dir).unwrap().next().is_none());
    }

    #[test]
    fn stale_partials_are_cleaned_when_a_new_copy_starts() {
        let f = fixture();
        put(&f.source.join("a.pdf"), b"a");
        let root = root_of(&f);
        put(&root.join(".velho.pdf.artigo2md-partial"), b"meio");
        put(&root.join("pasta/.outro.pdf.artigo2md-partial"), b"meio");
        put(&root.join(".oculto-da-pessoa.pdf"), b"fica");
        put(&root.join("pasta/normal.pdf"), b"fica");
        let victim = f.base.join("vitima.txt");
        fs::write(&victim, b"intacta").unwrap();
        symlink(&victim, root.join(".atalho.pdf.artigo2md-partial")).unwrap();
        assert_eq!(clean_stale_partials(&root), 3);
        assert!(!root.join(".velho.pdf.artigo2md-partial").exists());
        assert!(!root.join("pasta/.outro.pdf.artigo2md-partial").exists());
        assert!(root.join(".oculto-da-pessoa.pdf").exists());
        assert!(root.join("pasta/normal.pdf").exists());
        assert_eq!(fs::read(&victim).unwrap(), b"intacta");
        // E a limpeza roda no início de cada cópia.
        put(&root.join(".x.pdf.artigo2md-partial"), b"meio");
        copy_file(&root, &f.source.join("a.pdf")).unwrap();
        assert!(!root.join(".x.pdf.artigo2md-partial").exists());
    }

    /// 4.3.7: nada é escrito fora de `<dataDir>/sources/<projectId>/`, mesmo com nomes hostis.
    #[test]
    fn nothing_is_written_outside_the_copy_root_even_with_hostile_names() {
        let f = fixture();
        let hostile = [
            "..pdf.pdf",
            "a..b.pdf",
            "-rf.pdf",
            " espaço .pdf",
            "back\\slash.pdf",
            "c:colon.pdf",
            "~home.pdf",
            "%2e%2e.pdf",
            "sub..dir/x.pdf",
            "..sub/y.pdf",
        ];
        let mut pdfs = Vec::new();
        for n in hostile {
            let p = f.source.join(n);
            put(&p, n.as_bytes());
            pdfs.push(p);
        }
        // Sentinelas fora da raiz da cópia.
        put(&f.base.join("fora.txt"), b"fora");
        put(&f.data_dir.join("pessoal.txt"), b"pessoal");
        let before_outside = files_under(&f.base)
            .into_iter()
            .filter(|p| !p.starts_with(&f.source))
            .collect::<Vec<_>>();
        let root = root_of(&f);
        let out = copy_folder(&root, &f.source, &pdfs, &mut |_, _| {}).unwrap();
        assert!(out.failures.is_empty(), "{:?}", out.failures);
        assert_eq!(out.copied.len(), hostile.len());
        let after: Vec<PathBuf> = files_under(&f.base)
            .into_iter()
            .filter(|p| !p.starts_with(&f.source))
            .collect();
        let new_files: Vec<_> = after
            .iter()
            .filter(|p| !before_outside.contains(p))
            .collect();
        assert_eq!(new_files.len(), hostile.len());
        assert!(
            new_files.iter().all(|p| p.starts_with(&root)),
            "{new_files:?}"
        );
        assert_eq!(fs::read(f.base.join("fora.txt")).unwrap(), b"fora");
        assert_eq!(
            fs::read(f.data_dir.join("pessoal.txt")).unwrap(),
            b"pessoal"
        );
        // Cada cópia mantém o conteúdo do respectivo original.
        for (n, copy) in hostile.iter().zip(&out.copied) {
            assert_eq!(fs::read(copy).unwrap(), n.as_bytes());
        }
    }

    #[test]
    fn unsafe_components_in_the_relative_path_are_refused_before_touching_the_disk() {
        let f = fixture();
        let root = root_of(&f);
        let dest = reserve_dir(&root, "artigos").unwrap();
        for bad in ["..", ".", "/etc", "a/b", ""] {
            assert!(
                ensure_subdirs(&dest, &[bad.to_string()]).is_err(),
                "aceitou `{bad}`"
            );
        }
        // Um caminho de origem que não está sob a pasta de origem também é recusado.
        let stray = f.base.join("estranho.pdf");
        put(&stray, b"x");
        assert_eq!(
            copy_one(&dest, &f.source, &stray, &CancelToken::new()).unwrap_err(),
            "outsideFolder"
        );
        assert!(files_under(&dest).is_empty());
    }

    /// 4.2.6a (FR-038): listagem e cópia rodam em `spawn_blocking` e não seguram o executor assíncrono
    /// (o mesmo em que rodam os comandos Tauri). Mede o maior intervalo entre duas passagens de uma
    /// tarefa que só cede a vez; é a parte nativa do requisito (o laço da interface web não é medido aqui).
    #[test]
    fn async_runtime_stays_responsive_during_listing_and_copy() {
        use std::future::Future;
        use std::pin::Pin;
        use std::sync::atomic::{AtomicBool, Ordering};
        use std::sync::Arc;
        use std::task::{Context, Poll};
        use std::time::{Duration, Instant};

        struct YieldNow(bool);
        impl Future for YieldNow {
            type Output = ();
            fn poll(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<()> {
                if self.0 {
                    Poll::Ready(())
                } else {
                    self.0 = true;
                    cx.waker().wake_by_ref();
                    Poll::Pending
                }
            }
        }

        let f = fixture();
        let payload = pseudo_random(20_000, 5);
        for i in 0..1000 {
            put(&f.source.join(format!("g{}/doc-{i}.pdf", i % 10)), &payload);
        }
        let root = root_of(&f);
        let source = f.source.clone();
        let (max_gap, total) = tauri::async_runtime::block_on(async move {
            let done = Arc::new(AtomicBool::new(false));
            let flag = Arc::clone(&done);
            let ticker = tauri::async_runtime::spawn(async move {
                let mut max = Duration::ZERO;
                let mut last = Instant::now();
                while !flag.load(Ordering::SeqCst) {
                    YieldNow(false).await;
                    let now = Instant::now();
                    max = max.max(now - last);
                    last = now;
                }
                max
            });
            let started = Instant::now();
            let work = tauri::async_runtime::spawn_blocking(move || {
                let scan = crate::pdf_scan::scan_pdfs(&source, &mut |_| {}).unwrap();
                let out = copy_folder(&root, &source, &scan.pdfs, &mut |_, _| {}).unwrap();
                assert_eq!(out.copied.len(), 1000);
            });
            work.await.unwrap();
            let total = started.elapsed();
            done.store(true, Ordering::SeqCst);
            (ticker.await.unwrap(), total)
        });
        eprintln!("MEDICAO 4.2.6a: maior intervalo do executor {max_gap:?} durante listagem+cópia de 1000 PDFs ({total:?})");
        assert!(
            max_gap < Duration::from_millis(200),
            "executor travado por {max_gap:?}"
        );
    }

    #[test]
    fn numbering_keeps_the_extension() {
        assert_eq!(numbered("a.pdf", 1), "a.pdf");
        assert_eq!(numbered("a.pdf", 2), "a-2.pdf");
        assert_eq!(numbered("pasta", 3), "pasta-3");
        assert_eq!(numbered(".oculto", 2), ".oculto-2");
        assert_eq!(numbered("a.b.pdf", 2), "a.b-2.pdf");
    }
}
