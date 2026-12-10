//! Arquivo do token do túnel: validação do caminho (FR-009, US6; research D6; data-model `TunnelConfig`).
//!
//! O app guarda só o CAMINHO do arquivo (em `ARTIGO2MD_TUNNEL_TOKEN_FILE` de `<repo>/stack/.env`) e o
//! valida sem nunca ler o conteúdo: tipo e tamanho vêm de `symlink_metadata`/`metadata`, e a abertura
//! para leitura é só uma prova de permissão (o arquivo é fechado sem ler um byte). O conteúdo nunca é
//! exibido, copiado, registrado em log nem incluído em mensagem de erro.

use std::fs::{self, OpenOptions};
use std::io;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::Path;

use serde::Serialize;

use crate::stack::data_dir::{is_forbidden, is_within};

/// Leitura por grupo (`0o040`) ou outros (`0o004`): aviso, nunca recusa (`[PROPOSTA]`).
const WIDE_READ_MASK: u32 = 0o044;

/// Resultado da validação (`TunnelConfig.status`, data-model.md).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum TokenFileStatus {
    NotConfigured,
    Ok,
    NotAbsolute,
    Missing,
    NotRegularFile,
    Empty,
    Unreadable,
    InsideRepo,
    UnsupportedChars,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct TokenFileCheck {
    pub status: TokenFileStatus,
    /// Legível por grupo ou outros: aviso, nunca recusa (`[PROPOSTA]`).
    pub wide_mode: bool,
}

/// Texto que o formato do `.env` não comporta com segurança (proteção contra injeção de linha):
/// caractere de controle, `$`, aspas simples ou duplas, `#` e espaço nas pontas.
pub fn has_unsupported_chars(path: &str) -> bool {
    path.chars()
        .any(|c| c.is_control() || matches!(c, '$' | '"' | '\'' | '#'))
        || path.trim_matches(|c: char| c.is_whitespace()) != path
}

/// Valida o caminho do arquivo do token. `repo` é a pasta do repositório (`None` se desconhecida).
///
/// Ordem: texto (sem tocar no disco), caminho absoluto, `symlink_metadata` (o caminho é avaliado sem
/// seguir o link: um link é "não é arquivo comum"), fora do repositório, tamanho pelo `metadata` e
/// abertura sem bloqueio para leitura, fechada sem ler.
pub fn validate(path: &str, home: &Path, repo: Option<&Path>) -> TokenFileCheck {
    let refused = |status| TokenFileCheck {
        status,
        wide_mode: false,
    };
    if has_unsupported_chars(path) {
        return refused(TokenFileStatus::UnsupportedChars);
    }
    let target = Path::new(path);
    if !target.is_absolute() {
        return refused(TokenFileStatus::NotAbsolute);
    }
    let meta = match fs::symlink_metadata(target) {
        Ok(m) => m,
        Err(e) if matches!(e.kind(), io::ErrorKind::NotFound | io::ErrorKind::NotADirectory) => {
            return refused(TokenFileStatus::Missing)
        }
        Err(_) => return refused(TokenFileStatus::Unreadable),
    };
    if !meta.file_type().is_file() {
        return refused(TokenFileStatus::NotRegularFile);
    }
    if let Some(repo) = repo {
        if is_forbidden(target, home, Some(repo)) || is_within(target, repo) {
            return refused(TokenFileStatus::InsideRepo);
        }
    }
    // `O_NONBLOCK`: se o arquivo for trocado por um FIFO depois da conferência, a abertura não trava.
    // `O_NOFOLLOW`: se for trocado por um link, a abertura falha. Nenhum byte é lido.
    let file = match OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_CLOEXEC)
        .open(target)
    {
        Ok(f) => f,
        Err(e) if e.raw_os_error() == Some(libc::ELOOP) => {
            return refused(TokenFileStatus::NotRegularFile)
        }
        Err(_) => return refused(TokenFileStatus::Unreadable),
    };
    // Tipo e tamanho do que foi de fato aberto (não do que `symlink_metadata` viu antes).
    let opened = match file.metadata() {
        Ok(m) => m,
        Err(_) => return refused(TokenFileStatus::Unreadable),
    };
    if !opened.file_type().is_file() {
        return refused(TokenFileStatus::NotRegularFile);
    }
    if opened.len() == 0 {
        return refused(TokenFileStatus::Empty);
    }
    TokenFileCheck {
        status: TokenFileStatus::Ok,
        wide_mode: opened.mode() & WIDE_READ_MASK != 0,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::os::unix::fs::{symlink, PermissionsExt};
    use std::path::PathBuf;

    const MARKER: &str = "MARCADOR-SECRETO-DO-TOKEN-0123456789";

    struct Fx {
        _tmp: tempfile::TempDir,
        home: PathBuf,
        repo: PathBuf,
        outside: PathBuf,
    }

    fn fx() -> Fx {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let home = root.join("home");
        let repo = home.join("repo");
        let outside = home.join("segredos");
        fs::create_dir_all(repo.join("stack")).unwrap();
        fs::create_dir_all(&outside).unwrap();
        Fx {
            _tmp: tmp,
            home,
            repo,
            outside,
        }
    }

    fn token(fx: &Fx, name: &str, mode: u32) -> PathBuf {
        let p = fx.outside.join(name);
        fs::write(&p, MARKER).unwrap();
        fs::set_permissions(&p, fs::Permissions::from_mode(mode)).unwrap();
        p
    }

    fn check(fx: &Fx, path: &Path) -> TokenFileCheck {
        validate(path.to_str().unwrap(), &fx.home, Some(&fx.repo))
    }

    fn status(fx: &Fx, path: &Path) -> TokenFileStatus {
        check(fx, path).status
    }

    #[test]
    fn a_regular_non_empty_readable_file_outside_the_repo_is_ok() {
        let fx = fx();
        let p = token(&fx, "token", 0o600);
        let out = check(&fx, &p);
        assert_eq!(out.status, TokenFileStatus::Ok);
        assert!(!out.wide_mode);
    }

    #[test]
    fn relative_and_empty_paths_are_not_absolute() {
        let fx = fx();
        for p in ["", "token", "./token", "../token", "~/token"] {
            assert_eq!(
                validate(p, &fx.home, Some(&fx.repo)).status,
                TokenFileStatus::NotAbsolute,
                "{p:?}"
            );
        }
    }

    #[test]
    fn a_missing_path_is_missing() {
        let fx = fx();
        assert_eq!(status(&fx, &fx.outside.join("nao-existe")), TokenFileStatus::Missing);
        // O pai não ser uma pasta também é "não existe".
        let file = token(&fx, "arquivo", 0o600);
        assert_eq!(status(&fx, &file.join("filho")), TokenFileStatus::Missing);
    }

    #[test]
    fn directories_and_special_files_are_not_regular_files() {
        let fx = fx();
        assert_eq!(status(&fx, &fx.outside), TokenFileStatus::NotRegularFile);
        let fifo = fx.outside.join("fifo");
        let c = std::ffi::CString::new(fifo.to_str().unwrap()).unwrap();
        // SAFETY: `mkfifo` recebe um C string válido e um modo.
        assert_eq!(unsafe { libc::mkfifo(c.as_ptr(), 0o600) }, 0);
        assert_eq!(status(&fx, &fifo), TokenFileStatus::NotRegularFile);
    }

    #[test]
    fn a_symlink_is_refused_even_when_it_points_to_a_good_file() {
        let fx = fx();
        let real = token(&fx, "real", 0o600);
        let link = fx.outside.join("atalho");
        symlink(&real, &link).unwrap();
        assert_eq!(status(&fx, &link), TokenFileStatus::NotRegularFile);
        // Link quebrado: também é recusado como "não é arquivo comum" (o caminho existe, o alvo não importa).
        let broken = fx.outside.join("quebrado");
        symlink(fx.outside.join("sumiu"), &broken).unwrap();
        assert_eq!(status(&fx, &broken), TokenFileStatus::NotRegularFile);
    }

    #[test]
    fn an_empty_file_is_empty_decided_by_metadata_only() {
        let fx = fx();
        let p = fx.outside.join("vazio");
        fs::write(&p, "").unwrap();
        assert_eq!(status(&fx, &p), TokenFileStatus::Empty);
    }

    #[test]
    fn a_file_the_user_cannot_open_is_unreadable() {
        let fx = fx();
        let p = token(&fx, "sem-leitura", 0o200);
        // Rodando como root a permissão não impede a abertura: o teste só vale para usuário comum.
        // SAFETY: `geteuid` não tem argumentos.
        if unsafe { libc::geteuid() } == 0 {
            return;
        }
        assert_eq!(status(&fx, &p), TokenFileStatus::Unreadable);
    }

    #[test]
    fn a_file_inside_the_repo_is_refused_including_through_a_link_to_a_parent() {
        let fx = fx();
        let inside = fx.repo.join("stack/token");
        fs::write(&inside, MARKER).unwrap();
        assert_eq!(status(&fx, &inside), TokenFileStatus::InsideRepo);
        // Um caminho que atravessa um link para dentro do repositório também é "dentro".
        let via = fx.outside.join("via-repo");
        symlink(&fx.repo, &via).unwrap();
        assert_eq!(status(&fx, &via.join("stack/token")), TokenFileStatus::InsideRepo);
        // `..` não escapa da verificação.
        let dotdot = fx.outside.join("../repo/stack/token");
        assert_eq!(status(&fx, &dotdot), TokenFileStatus::InsideRepo);
        // Nome de pasta com o mesmo prefixo não é "dentro".
        let sibling = fx.home.join("repo2");
        fs::create_dir(&sibling).unwrap();
        let ok = sibling.join("token");
        fs::write(&ok, MARKER).unwrap();
        assert_eq!(status(&fx, &ok), TokenFileStatus::Ok);
    }

    #[test]
    fn without_a_known_repo_the_repo_rule_cannot_apply_but_the_rest_still_does() {
        let fx = fx();
        let p = token(&fx, "token", 0o600);
        assert_eq!(
            validate(p.to_str().unwrap(), &fx.home, None).status,
            TokenFileStatus::Ok
        );
        assert_eq!(
            validate(fx.outside.join("nao").to_str().unwrap(), &fx.home, None).status,
            TokenFileStatus::Missing
        );
    }

    #[test]
    fn characters_the_env_format_cannot_hold_are_refused_before_touching_the_disk() {
        let fx = fx();
        // Cada caminho existe de verdade (exceto os de controle, que não cabem no nome); a recusa é pelo texto.
        for name in ["com$cifrao", "com\"aspas", "com'aspa", "com#hash", "$HOME", "a#"] {
            let p = fx.outside.join(name);
            fs::write(&p, MARKER).unwrap();
            assert_eq!(status(&fx, &p), TokenFileStatus::UnsupportedChars, "{name:?}");
        }
        for bad in [
            "/tmp/a\nb",
            "/tmp/a\rb",
            "/tmp/a\tb",
            "/tmp/a\0b",
            "/tmp/a\u{7f}b",
            "/tmp/a\u{1b}[0m",
            " /tmp/espaco-no-inicio",
            "/tmp/espaco-no-fim ",
            "/tmp/tab-no-fim\t",
        ] {
            assert_eq!(
                validate(bad, &fx.home, Some(&fx.repo)).status,
                TokenFileStatus::UnsupportedChars,
                "{bad:?}"
            );
        }
        // Um caminho com texto proibido que também não existe é recusado pelo texto, não por "não existe".
        assert_eq!(
            validate("/nao/existe/$x", &fx.home, Some(&fx.repo)).status,
            TokenFileStatus::UnsupportedChars
        );
    }

    #[test]
    fn interior_spaces_are_not_refused_by_the_text_rules() {
        // A aceitação de espaço interno depende da verificação opt-in do Compose (research D6, R2): aqui só
        // se confirma que a regra de texto não o recusa.
        let fx = fx();
        let dir = fx.outside.join("minha pasta");
        fs::create_dir(&dir).unwrap();
        let p = dir.join("meu token");
        fs::write(&p, MARKER).unwrap();
        assert_eq!(status(&fx, &p), TokenFileStatus::Ok);
    }

    #[test]
    fn group_or_others_readable_is_ok_with_a_wide_mode_warning() {
        let fx = fx();
        for (mode, wide) in [(0o600, false), (0o400, false), (0o640, true), (0o604, true), (0o644, true)] {
            let p = token(&fx, &format!("modo-{mode:o}"), mode);
            let out = check(&fx, &p);
            assert_eq!(out.status, TokenFileStatus::Ok, "{mode:o}");
            assert_eq!(out.wide_mode, wide, "{mode:o}");
        }
    }

    #[test]
    fn a_refused_path_never_reports_wide_mode() {
        let fx = fx();
        let p = fx.outside.join("vazio-amplo");
        fs::write(&p, "").unwrap();
        fs::set_permissions(&p, fs::Permissions::from_mode(0o644)).unwrap();
        let out = check(&fx, &p);
        assert_eq!(out.status, TokenFileStatus::Empty);
        assert!(!out.wide_mode);
    }

    /// 2.4.4: o conteúdo nunca é lido, exibido nem registrado. Um arquivo com marcador conhecido passa
    /// pela validação e o marcador não aparece em nada que o módulo produz; o código de produção não tem
    /// nenhuma chamada de leitura de bytes.
    #[test]
    fn the_content_is_never_read_or_exposed() {
        let fx = fx();
        let p = token(&fx, "token", 0o640);
        let out = check(&fx, &p);
        assert_eq!(out.status, TokenFileStatus::Ok);
        let shown = format!("{out:?} {}", serde_json::to_string(&out.status).unwrap());
        assert!(!shown.contains(MARKER));
        assert!(!shown.contains("SECRETO"));

        let src = include_str!("token_file.rs");
        let code = src.split("#[cfg(test)]").next().unwrap();
        for forbidden in [
            "fs::read(",
            "read_to_string",
            "read_to_end",
            "read_exact",
            ".read(&mut",
            "BufReader",
            "use std::io::Read",
            "Read::",
            "mmap",
        ] {
            assert!(!code.contains(forbidden), "{forbidden}");
        }

        // Um FIFO trocado pelo arquivo depois da conferência de tipo não trava a validação (abertura sem bloqueio).
        let fifo = fx.outside.join("fifo2");
        let c = std::ffi::CString::new(fifo.to_str().unwrap()).unwrap();
        // SAFETY: `mkfifo` recebe um C string válido e um modo.
        assert_eq!(unsafe { libc::mkfifo(c.as_ptr(), 0o600) }, 0);
        assert_eq!(status(&fx, &fifo), TokenFileStatus::NotRegularFile);
    }

    #[test]
    fn statuses_serialize_in_camel_case() {
        for (status, name) in [
            (TokenFileStatus::NotConfigured, "notConfigured"),
            (TokenFileStatus::Ok, "ok"),
            (TokenFileStatus::NotAbsolute, "notAbsolute"),
            (TokenFileStatus::Missing, "missing"),
            (TokenFileStatus::NotRegularFile, "notRegularFile"),
            (TokenFileStatus::Empty, "empty"),
            (TokenFileStatus::Unreadable, "unreadable"),
            (TokenFileStatus::InsideRepo, "insideRepo"),
            (TokenFileStatus::UnsupportedChars, "unsupportedChars"),
        ] {
            assert_eq!(serde_json::to_string(&status).unwrap(), format!("\"{name}\""));
        }
    }
}
