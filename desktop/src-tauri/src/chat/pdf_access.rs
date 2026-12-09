//! Acesso seguro ao PDF de um documento (`document_pdf_probe` e `document_pdf_read`; contracts/tauri-commands.md,
//! "Comportamento de `document_pdf_probe` e `document_pdf_read`"; research Decision 4 e Decision 12 F3).
//!
//! A interface só informa o `documentId`. O caminho vem da API (`GET /v1/documents/{id}`), fica neste módulo e **nunca**
//! sai dele: o resultado é só bytes ou um `PdfReason`, e nenhum erro, log nem retorno carrega o caminho.
//!
//! Ordem das regras: caminho absoluto; extensão `.pdf`; abertura sem seguir link simbólico não confirmado; arquivo
//! regular, tamanho e assinatura `%PDF` conferidos no **mesmo descritor** da leitura (sem janela entre verificar e ler).

use std::fs::File;
use std::io::{ErrorKind, Read, Seek, SeekFrom};
use std::os::unix::fs::OpenOptionsExt;
use std::path::Path;

use serde::Serialize;

use crate::api_client::chat::DocumentLocation;
use crate::api_client::ApiClient;
use crate::error::{AppError, AppResult, ErrorCode};
use crate::stack::secret::Secret;

/// Motivo de o PDF não estar disponível (`PdfReason` do contrato). Senha e corrupção estrutural são do pdf.js.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum PdfReason {
    /// O arquivo não existe mais no disco.
    Missing,
    /// Existe, mas não pode ser lido (permissão, não é arquivo regular, caminho relativo ou erro de leitura).
    Unreadable,
    /// Não é PDF: extensão diferente de `.pdf` ou assinatura `%PDF` ausente.
    NotPdf,
    /// Acima de `MAX_PDF_BYTES`.
    TooLarge,
    /// A API não conhece o documento (404).
    DocumentUnknown,
}

/// `{ available, reason }` de `document_pdf_probe`: sem bytes e sem caminho.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub struct PdfProbe {
    pub available: bool,
    pub reason: Option<PdfReason>,
}

impl PdfProbe {
    fn from_result<T>(result: &Result<T, PdfReason>) -> Self {
        match result {
            Ok(_) => Self {
                available: true,
                reason: None,
            },
            Err(reason) => Self {
                available: false,
                reason: Some(*reason),
            },
        }
    }
}

/// Erro de comando para um motivo de recusa. O texto é fixo: nada do caminho nem do sistema de arquivos entra aqui.
impl From<PdfReason> for AppError {
    fn from(reason: PdfReason) -> Self {
        let (code, detail) = match reason {
            PdfReason::Missing => (ErrorCode::NotFound, "o PDF não existe mais"),
            PdfReason::Unreadable => (ErrorCode::Io, "o PDF não pôde ser lido"),
            PdfReason::NotPdf => (ErrorCode::UnsupportedFormat, "o arquivo não é um PDF"),
            PdfReason::TooLarge => (ErrorCode::TooLarge, "o PDF passa do tamanho aceito"),
            PdfReason::DocumentUnknown => (ErrorCode::NotFound, "documento desconhecido"),
        };
        AppError::new(code, detail)
    }
}

const PDF_SIGNATURE: &[u8] = b"%PDF";

fn has_pdf_extension(path: &Path) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .is_some_and(|e| e.eq_ignore_ascii_case("pdf"))
}

fn classify_io(kind: ErrorKind) -> PdfReason {
    match kind {
        ErrorKind::NotFound => PdfReason::Missing,
        _ => PdfReason::Unreadable,
    }
}

/// Abre sem seguir link simbólico e sem bloquear em FIFO (`O_NONBLOCK`; arquivo regular não é afetado).
fn open_no_follow(path: &Path) -> std::io::Result<File> {
    File::options()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_CLOEXEC)
        .open(path)
}

/// Abre o PDF e confere tipo, tamanho e assinatura no descritor aberto. Devolve o arquivo posicionado no início.
/// Link simbólico: só é aceito se o destino canônico também terminar em `.pdf` (contrato); a abertura final continua sem
/// seguir links (`O_NOFOLLOW` sobre o caminho canônico).
fn open_checked(path: &str, max_bytes: u64) -> Result<File, PdfReason> {
    let path = Path::new(path);
    if !path.is_absolute() {
        return Err(PdfReason::Unreadable);
    }
    if !has_pdf_extension(path) {
        return Err(PdfReason::NotPdf);
    }
    let mut file = match open_no_follow(path) {
        Ok(file) => file,
        Err(err) if err.raw_os_error() == Some(libc::ELOOP) => {
            // Link simbólico: confirma o destino e reabre o caminho canônico, também sem seguir links.
            let target = std::fs::canonicalize(path).map_err(|e| classify_io(e.kind()))?;
            if !has_pdf_extension(&target) {
                return Err(PdfReason::NotPdf);
            }
            open_no_follow(&target).map_err(|e| classify_io(e.kind()))?
        }
        Err(err) => return Err(classify_io(err.kind())),
    };
    let meta = file.metadata().map_err(|e| classify_io(e.kind()))?;
    if !meta.is_file() {
        return Err(PdfReason::Unreadable);
    }
    if meta.len() > max_bytes {
        return Err(PdfReason::TooLarge);
    }
    let mut head = [0u8; PDF_SIGNATURE.len()];
    file.read_exact(&mut head).map_err(|e| match e.kind() {
        ErrorKind::UnexpectedEof => PdfReason::NotPdf,
        other => classify_io(other),
    })?;
    if head != PDF_SIGNATURE {
        return Err(PdfReason::NotPdf);
    }
    file.seek(SeekFrom::Start(0))
        .map_err(|e| classify_io(e.kind()))?;
    Ok(file)
}

/// Só verifica (cabeçalho lido; sem entregar bytes).
pub fn probe_path(path: &str, max_bytes: u64) -> Result<(), PdfReason> {
    open_checked(path, max_bytes).map(|_| ())
}

/// Lê o PDF inteiro, com no máximo `max_bytes + 1` bytes lidos: um arquivo que cresce depois da checagem de tamanho
/// também é recusado (`TooLarge`).
pub fn read_path(path: &str, max_bytes: u64) -> Result<Vec<u8>, PdfReason> {
    let file = open_checked(path, max_bytes)?;
    let mut bytes = Vec::new();
    file.take(max_bytes.saturating_add(1))
        .read_to_end(&mut bytes)
        .map_err(|e| classify_io(e.kind()))?;
    if bytes.len() as u64 > max_bytes {
        return Err(PdfReason::TooLarge);
    }
    Ok(bytes)
}

/// 404 da API vira `DocumentUnknown`; qualquer outro erro segue como está (sem caminho: a API só entrega o `message`
/// dela, que o núcleo já trata como texto da API).
async fn locate(
    client: &ApiClient,
    token: &Secret,
    document_id: u64,
) -> AppResult<Result<DocumentLocation, PdfReason>> {
    match client.get_document_location(token, document_id).await {
        Ok(location) => Ok(Ok(location)),
        Err(err) if err.api().is_some_and(|info| info.status == 404) => {
            Ok(Err(PdfReason::DocumentUnknown))
        }
        Err(err) => Err(err),
    }
}

pub async fn probe_with(
    client: &ApiClient,
    token: &Secret,
    document_id: u64,
    max_bytes: u64,
) -> AppResult<PdfProbe> {
    let result = match locate(client, token, document_id).await? {
        Ok(location) => probe_path(&location.path, max_bytes),
        Err(reason) => Err(reason),
    };
    Ok(PdfProbe::from_result(&result))
}

pub async fn read_with(
    client: &ApiClient,
    token: &Secret,
    document_id: u64,
    max_bytes: u64,
) -> AppResult<Vec<u8>> {
    let location = locate(client, token, document_id).await??;
    Ok(read_path(&location.path, max_bytes)?)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_http::{ok_json, run, Canned, Captured, TestServer};
    use serde_json::json;
    use std::io::Write;
    use std::os::unix::fs::symlink;

    const TOKEN: &str = "tok-ficticio-do-app-0123456789abcdef0123456789abcdef";
    const MAX: u64 = 1_000;

    fn token() -> Secret {
        Secret::new(TOKEN)
    }

    fn write(dir: &Path, name: &str, bytes: &[u8]) -> String {
        let path = dir.join(name);
        std::fs::File::create(&path)
            .unwrap()
            .write_all(bytes)
            .unwrap();
        path.to_str().unwrap().to_string()
    }

    #[test]
    fn a_regular_pdf_is_probed_and_read_whole() {
        let dir = tempfile::tempdir().unwrap();
        let path = write(dir.path(), "a.PDF", b"%PDF-1.7\nconteudo\n");
        assert_eq!(probe_path(&path, MAX), Ok(()));
        assert_eq!(read_path(&path, MAX).unwrap(), b"%PDF-1.7\nconteudo\n");
    }

    #[test]
    fn relative_paths_and_other_extensions_are_refused_before_opening() {
        let dir = tempfile::tempdir().unwrap();
        let txt = write(dir.path(), "a.txt", b"%PDF-1.7");
        assert_eq!(probe_path(&txt, MAX), Err(PdfReason::NotPdf));
        assert_eq!(probe_path("a.pdf", MAX), Err(PdfReason::Unreadable));
        assert_eq!(probe_path("../a.pdf", MAX), Err(PdfReason::Unreadable));
    }

    #[test]
    fn a_missing_file_is_missing() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("nao-existe.pdf");
        assert_eq!(
            probe_path(path.to_str().unwrap(), MAX),
            Err(PdfReason::Missing)
        );
    }

    #[test]
    fn a_file_without_the_signature_is_not_a_pdf() {
        let dir = tempfile::tempdir().unwrap();
        let fake = write(dir.path(), "falso.pdf", b"<html>nao sou pdf</html>");
        let tiny = write(dir.path(), "curto.pdf", b"%P");
        let empty = write(dir.path(), "vazio.pdf", b"");
        for path in [fake, tiny, empty] {
            assert_eq!(read_path(&path, MAX), Err(PdfReason::NotPdf), "{path}");
        }
    }

    #[test]
    fn a_file_over_the_limit_is_too_large_and_the_limit_itself_is_accepted() {
        let dir = tempfile::tempdir().unwrap();
        let mut bytes = b"%PDF-".to_vec();
        bytes.resize(MAX as usize, b'x');
        let exact = write(dir.path(), "exato.pdf", &bytes);
        assert_eq!(read_path(&exact, MAX).unwrap().len(), MAX as usize);
        bytes.push(b'x');
        let over = write(dir.path(), "grande.pdf", &bytes);
        assert_eq!(probe_path(&over, MAX), Err(PdfReason::TooLarge));
        assert_eq!(read_path(&over, MAX), Err(PdfReason::TooLarge));
    }

    #[test]
    fn a_file_that_grows_after_the_size_check_is_still_capped_by_the_read() {
        // O tamanho do descritor (fstat) já passou; a leitura limitada pega o crescimento posterior.
        let dir = tempfile::tempdir().unwrap();
        let path = write(dir.path(), "cresce.pdf", b"%PDF-1.7\n");
        let file = open_checked(&path, 20).unwrap();
        let mut writer = std::fs::OpenOptions::new()
            .append(true)
            .open(&path)
            .unwrap();
        writer.write_all(&[b'y'; 100]).unwrap();
        let mut bytes = Vec::new();
        file.take(20 + 1).read_to_end(&mut bytes).unwrap();
        assert_eq!(bytes.len() as u64, 21, "a leitura nunca passa de max + 1");
        // E o mesmo caminho público, com o arquivo já grande, recusa.
        assert_eq!(read_path(&path, 20), Err(PdfReason::TooLarge));
    }

    #[test]
    fn a_symlink_is_followed_only_to_a_pdf_and_a_dangling_one_is_missing() {
        let dir = tempfile::tempdir().unwrap();
        let other = tempfile::tempdir().unwrap();
        let real = write(other.path(), "real.pdf", b"%PDF-1.7\n");
        let secret = write(other.path(), "segredo.txt", b"%PDF-1.7\n");
        let to_pdf = dir.path().join("link.pdf");
        symlink(&real, &to_pdf).unwrap();
        let to_other = dir.path().join("outro.pdf");
        symlink(&secret, &to_other).unwrap();
        let dangling = dir.path().join("solto.pdf");
        symlink(dir.path().join("sumiu.pdf"), &dangling).unwrap();
        assert_eq!(
            read_path(to_pdf.to_str().unwrap(), MAX).unwrap(),
            b"%PDF-1.7\n"
        );
        assert_eq!(
            probe_path(to_other.to_str().unwrap(), MAX),
            Err(PdfReason::NotPdf),
            "link com extensão .pdf para um arquivo que não é .pdf"
        );
        assert_eq!(
            probe_path(dangling.to_str().unwrap(), MAX),
            Err(PdfReason::Missing)
        );
    }

    #[test]
    fn a_directory_named_pdf_and_a_fifo_are_unreadable_without_blocking() {
        let dir = tempfile::tempdir().unwrap();
        let folder = dir.path().join("pasta.pdf");
        std::fs::create_dir(&folder).unwrap();
        assert_eq!(
            probe_path(folder.to_str().unwrap(), MAX),
            Err(PdfReason::Unreadable)
        );
        let fifo = dir.path().join("fila.pdf");
        let c_path = std::ffi::CString::new(fifo.to_str().unwrap()).unwrap();
        // SAFETY: `c_path` é uma cadeia C válida e termina em NUL; `mkfifo` não guarda o ponteiro.
        assert_eq!(unsafe { libc::mkfifo(c_path.as_ptr(), 0o600) }, 0);
        assert_eq!(
            probe_path(fifo.to_str().unwrap(), MAX),
            Err(PdfReason::Unreadable)
        );
    }

    #[test]
    fn a_character_device_is_unreadable() {
        // `/dev/null` com extensão `.pdf` não existe: o link para ele é recusado pela extensão do destino.
        let dir = tempfile::tempdir().unwrap();
        let link = dir.path().join("dev.pdf");
        symlink("/dev/null", &link).unwrap();
        assert_eq!(
            probe_path(link.to_str().unwrap(), MAX),
            Err(PdfReason::NotPdf)
        );
    }

    // ---- Resultado dos comandos: nunca o caminho (tarefa 5.3.5) ----

    fn document_server(path: String) -> TestServer {
        TestServer::start(move |req: &Captured| match req.target.as_str() {
            "/v1/documents/7" => ok_json(
                200,
                json!({"document_id": 7, "project_id": 3, "path": path, "name": "a.pdf"}),
            ),
            _ => Canned {
                status: 404,
                headers: vec![],
                body: r#"{"error":{"code":"not_found","message":"Documento não encontrado."}}"#
                    .as_bytes()
                    .to_vec(),
            },
        })
    }

    fn assert_no_path(label: &str, text: &str, secret_dir: &str) {
        assert!(
            !text.contains(secret_dir) && !text.contains("segredo-do-usuario"),
            "{label} vazou o caminho: {text}"
        );
    }

    #[test]
    fn probe_and_read_return_only_state_and_bytes() {
        let dir = tempfile::Builder::new()
            .prefix("segredo-do-usuario")
            .tempdir()
            .unwrap();
        let secret_dir = dir.path().to_str().unwrap().to_string();
        let good = write(dir.path(), "a.pdf", b"%PDF-1.7\n");
        let server = document_server(good);
        let client = server.client();
        let probe = run(probe_with(&client, &token(), 7, MAX)).unwrap();
        assert_eq!(
            probe,
            PdfProbe {
                available: true,
                reason: None
            }
        );
        assert_no_path("probe (Debug)", &format!("{probe:?}"), &secret_dir);
        assert_no_path(
            "probe (JSON)",
            &serde_json::to_string(&probe).unwrap(),
            &secret_dir,
        );
        assert_eq!(
            run(read_with(&client, &token(), 7, MAX)).unwrap(),
            b"%PDF-1.7\n"
        );
    }

    #[test]
    fn refusals_carry_a_reason_and_never_the_path() {
        let dir = tempfile::Builder::new()
            .prefix("segredo-do-usuario")
            .tempdir()
            .unwrap();
        let secret_dir = dir.path().to_str().unwrap().to_string();
        let cases = [
            (dir.path().join("sumiu.pdf"), PdfReason::Missing, "missing"),
            (dir.path().join("falso.pdf"), PdfReason::NotPdf, "not_pdf"),
        ];
        write(dir.path(), "falso.pdf", b"texto");
        for (path, reason, wire) in cases {
            let server = document_server(path.to_str().unwrap().to_string());
            let client = server.client();
            let probe = run(probe_with(&client, &token(), 7, MAX)).unwrap();
            assert_eq!(
                probe,
                PdfProbe {
                    available: false,
                    reason: Some(reason)
                }
            );
            let json = serde_json::to_string(&probe).unwrap();
            assert!(json.contains(wire), "{json}");
            assert_no_path("probe", &json, &secret_dir);
            let err = run(read_with(&client, &token(), 7, MAX)).unwrap_err();
            assert_no_path("erro (detail)", err.detail(), &secret_dir);
            assert_no_path("erro (Debug)", &format!("{err:?}"), &secret_dir);
            assert_no_path("erro (Display)", &err.to_string(), &secret_dir);
        }
    }

    #[test]
    fn an_unknown_document_is_document_unknown_and_other_api_errors_pass_through() {
        let server = document_server("/x/a.pdf".to_string());
        let client = server.client();
        let probe = run(probe_with(&client, &token(), 8, MAX)).unwrap();
        assert_eq!(
            probe,
            PdfProbe {
                available: false,
                reason: Some(PdfReason::DocumentUnknown)
            }
        );
        let err = run(read_with(&client, &token(), 8, MAX)).unwrap_err();
        assert_eq!(err.code, ErrorCode::NotFound);
        let broken = TestServer::start(|_: &Captured| Canned {
            status: 500,
            headers: vec![],
            body: b"{}".to_vec(),
        });
        let err = run(probe_with(&broken.client(), &token(), 7, MAX)).unwrap_err();
        assert_eq!(err.code, ErrorCode::ApiError);
    }

    #[test]
    fn reasons_serialize_in_snake_case() {
        let all = [
            (PdfReason::Missing, "\"missing\""),
            (PdfReason::Unreadable, "\"unreadable\""),
            (PdfReason::NotPdf, "\"not_pdf\""),
            (PdfReason::TooLarge, "\"too_large\""),
            (PdfReason::DocumentUnknown, "\"document_unknown\""),
        ];
        for (reason, wire) in all {
            assert_eq!(serde_json::to_string(&reason).unwrap(), wire);
        }
    }
}
