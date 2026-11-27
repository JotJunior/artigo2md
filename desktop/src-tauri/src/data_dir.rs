//! Pasta de dados do app (FR-021): validação da escolha e leitura para a interface.
//!
//! A pasta vem exclusivamente do diálogo nativo aberto pelo Rust; o app nunca lê arquivos da
//! stack para descobri-la nem confere que coincide com a da stack (não há como).

use std::fs::{self, OpenOptions};
use std::io::{self, ErrorKind};
use std::path::{Path, PathBuf};

use crate::error::{AppError, AppResult, ErrorCode};
use crate::model::{AppSettings, DataDirInfo};
use crate::paths::canonical_root;

/// Pasta pessoal da pessoa (variável `HOME`); `None` quando ausente ou vazia.
pub fn home_dir() -> Option<PathBuf> {
    std::env::var_os("HOME")
        .map(PathBuf::from)
        .filter(|p| !p.as_os_str().is_empty())
}

/// Valida e canoniza a pasta escolhida (FR-021): precisa existir, ser diretório legível e
/// gravável, e não pode ser a raiz do volume nem a pasta pessoal (`home`, o próprio diretório;
/// as subpastas são aceitas). Inexistente → `folderUnavailable`; sem leitura → `permissionDenied`;
/// as demais recusas → `invalidDataDir`.
pub fn validate_data_dir(picked: &Path, home: Option<&Path>) -> AppResult<PathBuf> {
    let meta = fs::metadata(picked).map_err(|e| match e.kind() {
        ErrorKind::NotFound => AppError::new(ErrorCode::FolderUnavailable, e.to_string()),
        _ => AppError::from(e),
    })?;
    if !meta.is_dir() {
        return Err(AppError::new(
            ErrorCode::InvalidDataDir,
            "a escolha não é um diretório",
        ));
    }
    let canonical = canonical_root(picked)?;
    if canonical.parent().is_none() {
        return Err(AppError::new(
            ErrorCode::InvalidDataDir,
            "a raiz do volume não pode ser a pasta de dados",
        ));
    }
    if let Some(home) = home.and_then(|h| fs::canonicalize(h).ok()) {
        if canonical == home {
            return Err(AppError::new(
                ErrorCode::InvalidDataDir,
                "a pasta pessoal não pode ser a pasta de dados",
            ));
        }
    }
    ensure_writable(&canonical)?;
    Ok(canonical)
}

/// Prova de gravação: cria e remove um arquivo vazio na própria pasta (respeita ACL e volume
/// somente leitura, o que os bits de permissão não mostram).
fn ensure_writable(dir: &Path) -> AppResult<()> {
    let probe = dir.join(format!(".artigo2md-write-probe-{}", std::process::id()));
    match OpenOptions::new().write(true).create_new(true).open(&probe) {
        Ok(_) => {
            let _ = fs::remove_file(&probe);
            Ok(())
        }
        Err(e) => Err(AppError::new(
            ErrorCode::InvalidDataDir,
            format!("a pasta não permite gravação: {}", describe(&e)),
        )),
    }
}

fn describe(e: &io::Error) -> String {
    e.kind().to_string()
}

/// `DataDirInfo` a partir das configurações: `available` é calculado agora (a pasta pode ter
/// sido removida desde a escolha).
pub fn info(settings: &AppSettings) -> Option<DataDirInfo> {
    settings.data_dir.as_ref().map(|path| DataDirInfo {
        path: path.clone(),
        available: Path::new(path).is_dir(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::PermissionsExt;

    #[test]
    fn accepts_a_writable_directory_and_canonicalizes_it() {
        let tmp = tempfile::tempdir().unwrap();
        let dir = tmp.path().join("dados");
        fs::create_dir(&dir).unwrap();
        let got = validate_data_dir(&dir, None).unwrap();
        assert_eq!(got, fs::canonicalize(&dir).unwrap());
        // A prova de gravação não deixa resíduo.
        assert_eq!(fs::read_dir(&dir).unwrap().count(), 0);
    }

    #[test]
    fn missing_folder_is_folder_unavailable() {
        let tmp = tempfile::tempdir().unwrap();
        let e = validate_data_dir(&tmp.path().join("nao-existe"), None).unwrap_err();
        assert_eq!(e.code, ErrorCode::FolderUnavailable);
    }

    #[test]
    fn a_file_is_invalid_data_dir() {
        let tmp = tempfile::tempdir().unwrap();
        let file = tmp.path().join("arquivo.txt");
        fs::write(&file, "x").unwrap();
        let e = validate_data_dir(&file, None).unwrap_err();
        assert_eq!(e.code, ErrorCode::InvalidDataDir);
    }

    #[test]
    fn volume_root_is_refused() {
        let e = validate_data_dir(Path::new("/"), None).unwrap_err();
        assert_eq!(e.code, ErrorCode::InvalidDataDir);
    }

    #[test]
    fn home_itself_is_refused_but_its_subfolders_are_accepted() {
        let tmp = tempfile::tempdir().unwrap();
        let home = tmp.path().join("home");
        let sub = home.join("dados");
        fs::create_dir_all(&sub).unwrap();
        let e = validate_data_dir(&home, Some(&home)).unwrap_err();
        assert_eq!(e.code, ErrorCode::InvalidDataDir);
        // Também recusa quando o caminho chega por um atalho para a pasta pessoal.
        let link = tmp.path().join("atalho");
        std::os::unix::fs::symlink(&home, &link).unwrap();
        let e = validate_data_dir(&link, Some(&home)).unwrap_err();
        assert_eq!(e.code, ErrorCode::InvalidDataDir);
        assert!(validate_data_dir(&sub, Some(&home)).is_ok());
    }

    #[test]
    fn read_only_folder_is_invalid_data_dir() {
        let tmp = tempfile::tempdir().unwrap();
        let dir = tmp.path().join("leitura");
        fs::create_dir(&dir).unwrap();
        fs::set_permissions(&dir, fs::Permissions::from_mode(0o555)).unwrap();
        let privileged = OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(dir.join("x"))
            .is_ok();
        let result = validate_data_dir(&dir, None);
        fs::set_permissions(&dir, fs::Permissions::from_mode(0o755)).unwrap();
        if !privileged {
            assert_eq!(result.unwrap_err().code, ErrorCode::InvalidDataDir);
        }
    }

    #[test]
    fn info_computes_availability_on_read() {
        let tmp = tempfile::tempdir().unwrap();
        let dir = tmp.path().join("dados");
        fs::create_dir(&dir).unwrap();
        let mut s = AppSettings::default();
        assert_eq!(info(&s), None);
        s.data_dir = Some(dir.to_str().unwrap().to_string());
        let got = info(&s).unwrap();
        assert!(got.available);
        assert_eq!(got.path, dir.to_str().unwrap());
        fs::remove_dir(&dir).unwrap();
        assert!(!info(&s).unwrap().available);
    }

    /// SC-011: o código do app nunca lê o `.env` da stack. A busca é montada em tempo de execução
    /// para que este próprio teste não apareça na varredura; `stack/.env.example` (só citado em
    /// comentário como fonte do padrão da porta) é descontado.
    #[test]
    fn no_source_file_references_the_stack_env_file() {
        let needle = ["stack/", ".env"].concat();
        let allowed = [needle.as_str(), ".example"].concat();
        let mut pending = vec![Path::new(env!("CARGO_MANIFEST_DIR")).join("src")];
        let mut scanned = 0;
        while let Some(dir) = pending.pop() {
            for entry in fs::read_dir(&dir).unwrap() {
                let path = entry.unwrap().path();
                if path.is_dir() {
                    pending.push(path);
                } else if path.extension().is_some_and(|e| e == "rs") {
                    let text = fs::read_to_string(&path).unwrap().replace(&allowed, "");
                    assert!(
                        !text.contains(&needle),
                        "{} referencia o .env da stack",
                        path.display()
                    );
                    scanned += 1;
                }
            }
        }
        assert!(
            scanned >= 10,
            "varredura não encontrou os fontes ({scanned})"
        );
    }
}
