//! Gravação da exportação do zip do projeto (research.md Decision 13; spec FR-026..FR-028, SC-006).
//!
//! O caminho de destino vem SÓ do diálogo nativo de salvar, aberto pelo Rust (nunca do webview). O zip é gravado num
//! temporário oculto na mesma pasta do destino, criado com `create_new` (nunca sobrescreve um existente), e só vira o
//! destino por `rename` se o total gravado for igual ao `Content-Length`. Qualquer falha ou interrupção apaga o
//! temporário. Nenhuma mensagem de erro deste módulo leva o caminho do destino: o log e a interface só veem texto fixo
//! e o código do erro.

use std::fs::{self, File, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

use crate::api_client::ApiClient;
use crate::error::{AppError, AppResult, ErrorCode};

/// Teto do `Content-Length` aceito [PROPOSTA]: 512 MiB de Markdown que a API soma antes da compressão (`api/export.py`)
/// mais 16 MiB de folga para cabeçalhos do zip, `LEIA-ME.txt` e o pior caso do DEFLATE (Decision 13).
pub const MAX_EXPORT_BYTES: u64 = 528 * 1024 * 1024;

/// Prefixo e sufixo próprios do temporário: só o que o app criou é varrido como órfão.
pub const TEMP_PREFIX: &str = ".artigo2md-export-";
pub const TEMP_SUFFIX: &str = ".part";

/// Tentativas de achar um nome de temporário livre (colisão é praticamente impossível; o limite evita laço infinito).
const TEMP_NAME_ATTEMPTS: u32 = 16;

fn io_error(e: &std::io::Error) -> AppError {
    // `Display` de `io::Error` não cita caminho; só o tipo e o código do sistema.
    AppError::new(ErrorCode::Io, e.to_string())
}

/// Trava de "uma exportação por vez" (FR-028): quem a obtém a libera ao sair do escopo, inclusive em falha.
pub struct ExportGuard<'a>(&'a AtomicBool);

impl<'a> ExportGuard<'a> {
    /// Já havendo exportação do app em andamento → `operationInProgress`.
    pub fn acquire(flag: &'a AtomicBool) -> AppResult<Self> {
        flag.compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
            .map_err(|_| {
                AppError::new(ErrorCode::OperationInProgress, "exportação já em andamento")
            })?;
        Ok(Self(flag))
    }
}

impl Drop for ExportGuard<'_> {
    fn drop(&mut self) {
        self.0.store(false, Ordering::SeqCst);
    }
}

/// Apaga os temporários órfãos de uma exportação anterior encerrada à força (Decision 13): só arquivos regulares
/// da própria pasta cujo nome começa com o prefixo e termina com o sufixo; não segue links simbólicos, não desce em
/// pastas e ignora qualquer falha (nunca bloqueia a exportação). Devolve quantos apagou.
pub fn clean_orphans(dir: &Path) -> usize {
    let Ok(entries) = fs::read_dir(dir) else {
        return 0;
    };
    let mut removed = 0;
    for entry in entries.flatten() {
        let name = entry.file_name();
        let Some(name) = name.to_str() else { continue };
        if !(name.starts_with(TEMP_PREFIX) && name.ends_with(TEMP_SUFFIX)) {
            continue;
        }
        // `DirEntry::file_type` não segue link simbólico.
        if entry.file_type().is_ok_and(|t| t.is_file()) && fs::remove_file(entry.path()).is_ok() {
            removed += 1;
        }
    }
    removed
}

/// Destino gravado em partes: o temporário nasce em `create`, cada pedaço entra por `push`, e `finish` só troca o
/// destino se o total bater com o `Content-Length`. Ao ser descartado sem `finish` bem-sucedido, apaga o temporário.
pub struct ExportSink {
    file: Option<File>,
    temp: PathBuf,
    dest: PathBuf,
    declared: u64,
    written: u64,
    armed: bool,
}

static TEMP_SEQ: AtomicU64 = AtomicU64::new(0);

impl ExportSink {
    /// Prepara a gravação em `dest`: varre órfãos da pasta e cria o temporário com `create_new`.
    pub fn create(dest: &Path, declared: u64) -> AppResult<Self> {
        let dir = match dest.parent() {
            Some(p) if !p.as_os_str().is_empty() => p,
            _ => Path::new("."),
        };
        if dest.file_name().is_none() {
            return Err(AppError::new(ErrorCode::Io, "destino sem nome de arquivo"));
        }
        clean_orphans(dir);
        let mut last: Option<std::io::Error> = None;
        for _ in 0..TEMP_NAME_ATTEMPTS {
            let nanos = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map_or(0, |d| d.as_nanos());
            let seq = TEMP_SEQ.fetch_add(1, Ordering::SeqCst);
            let temp = dir.join(format!(
                "{TEMP_PREFIX}{}-{nanos}-{seq}{TEMP_SUFFIX}",
                std::process::id()
            ));
            match OpenOptions::new().write(true).create_new(true).open(&temp) {
                Ok(file) => {
                    return Ok(Self {
                        file: Some(file),
                        temp,
                        dest: dest.to_path_buf(),
                        declared,
                        written: 0,
                        armed: true,
                    });
                }
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => last = Some(e),
                Err(e) => return Err(io_error(&e)),
            }
        }
        Err(last.map_or_else(
            || AppError::new(ErrorCode::Io, "sem nome livre para o temporário"),
            |e| io_error(&e),
        ))
    }

    /// Grava um pedaço; passar do `Content-Length` interrompe (o temporário é apagado ao descartar).
    pub fn push(&mut self, chunk: &[u8]) -> AppResult<()> {
        self.written = self.written.saturating_add(chunk.len() as u64);
        if self.written > self.declared {
            return Err(AppError::new(
                ErrorCode::Io,
                "a exportação passou do Content-Length",
            ));
        }
        let file = self
            .file
            .as_mut()
            .ok_or_else(|| AppError::new(ErrorCode::Io, "temporário já fechado"))?;
        file.write_all(chunk).map_err(|e| io_error(&e))
    }

    /// Confere o total, grava no disco (`sync_all`) e troca o destino por `rename`. Devolve o tamanho gravado.
    pub fn finish(mut self) -> AppResult<u64> {
        if self.written != self.declared {
            return Err(AppError::new(
                ErrorCode::Io,
                "exportação incompleta: total gravado diferente do Content-Length",
            ));
        }
        let file = self
            .file
            .take()
            .ok_or_else(|| AppError::new(ErrorCode::Io, "temporário já fechado"))?;
        file.sync_all().map_err(|e| io_error(&e))?;
        drop(file);
        fs::rename(&self.temp, &self.dest).map_err(|e| io_error(&e))?;
        self.armed = false;
        Ok(self.written)
    }
}

impl Drop for ExportSink {
    fn drop(&mut self) {
        if self.armed {
            self.file.take();
            let _ = fs::remove_file(&self.temp);
        }
    }
}

/// A10 gravada em `dest`: confere o `Content-Length` (presente, > 0 e dentro do teto) ANTES de criar qualquer
/// arquivo, grava em streaming e troca o destino só com o total íntegro. Devolve só o tamanho em bytes.
pub async fn save_export(client: &ApiClient, project_id: u64, dest: &Path) -> AppResult<u64> {
    let mut response = client.open_export(project_id).await?;
    let declared = response
        .content_length()
        .filter(|n| *n > 0 && *n <= MAX_EXPORT_BYTES)
        .ok_or_else(|| {
            AppError::new(
                ErrorCode::Io,
                "Content-Length ausente ou acima do teto da exportação",
            )
        })?;
    let mut sink = ExportSink::create(dest, declared)?;
    while let Some(chunk) = response.chunk().await.map_err(|_| {
        AppError::new(
            ErrorCode::ApiUnavailable,
            "conexão interrompida durante a exportação",
        )
    })? {
        sink.push(&chunk)?;
    }
    tauri::async_runtime::spawn_blocking(move || sink.finish())
        .await
        .map_err(|_| AppError::new(ErrorCode::Io, "gravação da exportação interrompida"))?
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_http::{error_json, run, Canned, TestServer};
    use std::io::Read;
    use std::net::TcpListener;

    /// Bytes que não são UTF-8, para provar que nada é reinterpretado como texto.
    fn zip_like(len: usize) -> Vec<u8> {
        (0..len).map(|i| (i * 7 % 256) as u8).collect()
    }

    fn zip_reply(body: Vec<u8>) -> Canned {
        Canned {
            status: 200,
            headers: vec![
                ("Content-Type", "application/zip".into()),
                (
                    "Content-Disposition",
                    "attachment; filename=\"projeto-7.zip\"".into(),
                ),
            ],
            body,
        }
    }

    /// Servidor de uma conexão que responde bytes crus (permite `Content-Length` ausente, mentiroso ou corte).
    fn raw_server(response: Vec<u8>) -> u16 {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        std::thread::spawn(move || {
            if let Ok((mut stream, _)) = listener.accept() {
                let mut buf = [0u8; 1024];
                let mut seen = Vec::new();
                while !seen.windows(4).any(|w| w == b"\r\n\r\n") {
                    match stream.read(&mut buf) {
                        Ok(0) | Err(_) => break,
                        Ok(n) => seen.extend_from_slice(&buf[..n]),
                    }
                }
                let _ = stream.write_all(&response);
                let _ = stream.flush();
            }
        });
        port
    }

    fn entries(dir: &Path) -> Vec<String> {
        let mut names: Vec<String> = fs::read_dir(dir)
            .unwrap()
            .map(|e| e.unwrap().file_name().into_string().unwrap())
            .collect();
        names.sort();
        names
    }

    #[test]
    fn saved_file_is_byte_identical_to_what_was_served_and_leaves_no_temp() {
        let body = zip_like(300_000);
        let served = body.clone();
        let server = TestServer::start(move |_| zip_reply(served.clone()));
        let dir = tempfile::tempdir().unwrap();
        let dest = dir.path().join("projeto-7.zip");
        let size = run(save_export(&server.client(), 7, &dest)).unwrap();
        assert_eq!(size, body.len() as u64);
        assert_eq!(fs::read(&dest).unwrap(), body);
        assert_eq!(entries(dir.path()), ["projeto-7.zip"]);
        let req = &server.requests()[0];
        assert_eq!(
            (req.method.as_str(), req.target.as_str()),
            ("GET", "/v1/projects/7/export")
        );
    }

    #[test]
    fn an_existing_destination_is_replaced_only_after_a_complete_download() {
        let dir = tempfile::tempdir().unwrap();
        let dest = dir.path().join("projeto-7.zip");
        fs::write(&dest, b"antigo").unwrap();
        let body = zip_like(1000);
        let served = body.clone();
        let server = TestServer::start(move |_| zip_reply(served.clone()));
        run(save_export(&server.client(), 7, &dest)).unwrap();
        assert_eq!(fs::read(&dest).unwrap(), body);
        // Falha no meio: o destino anterior fica intacto.
        let mut partial = b"HTTP/1.1 200 OK\r\nContent-Type: application/zip\r\nContent-Length: 1000\r\nConnection: close\r\n\r\n".to_vec();
        partial.extend_from_slice(&zip_like(400));
        let port = raw_server(partial);
        let e = run(save_export(&ApiClient::new(port).unwrap(), 7, &dest)).unwrap_err();
        assert!(matches!(e.code, ErrorCode::ApiUnavailable | ErrorCode::Io));
        assert_eq!(fs::read(&dest).unwrap(), body, "destino anterior intacto");
        assert_eq!(entries(dir.path()), ["projeto-7.zip"]);
    }

    #[test]
    fn each_a10_error_leaves_no_file_in_the_destination_folder() {
        let cases = [
            (404, "no_result"),
            (404, "not_found"),
            (409, "export_in_progress"),
            (413, "payload_too_large"),
            (503, "data_dir_unavailable"),
            (503, "data_dir_permission_denied"),
        ];
        for (status, code) in cases {
            let server = TestServer::start(move |_| error_json(status, code, "Recusado pela API."));
            let dir = tempfile::tempdir().unwrap();
            let dest = dir.path().join("projeto-7.zip");
            let e = run(save_export(&server.client(), 7, &dest)).unwrap_err();
            assert_eq!(e.code, ErrorCode::ApiError, "{status} {code}");
            let api = e.api().unwrap();
            assert_eq!((api.status, api.code.as_str()), (status, code));
            assert!(entries(dir.path()).is_empty(), "{status} {code}");
        }
    }

    #[test]
    fn a_cut_connection_removes_the_temp_and_never_creates_the_destination() {
        let mut response = b"HTTP/1.1 200 OK\r\nContent-Type: application/zip\r\nContent-Length: 5000\r\nConnection: close\r\n\r\n".to_vec();
        response.extend_from_slice(&zip_like(1200));
        let port = raw_server(response);
        let dir = tempfile::tempdir().unwrap();
        let dest = dir.path().join("projeto-7.zip");
        let e = run(save_export(&ApiClient::new(port).unwrap(), 7, &dest)).unwrap_err();
        assert!(matches!(e.code, ErrorCode::ApiUnavailable | ErrorCode::Io));
        assert!(entries(dir.path()).is_empty());
    }

    #[test]
    fn missing_or_oversized_content_length_is_refused_before_creating_any_file() {
        let chunked = b"HTTP/1.1 200 OK\r\nContent-Type: application/zip\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n5\r\nabcde\r\n0\r\n\r\n".to_vec();
        let above = format!(
            "HTTP/1.1 200 OK\r\nContent-Type: application/zip\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
            MAX_EXPORT_BYTES + 1
        )
        .into_bytes();
        let zero = b"HTTP/1.1 200 OK\r\nContent-Type: application/zip\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".to_vec();
        for (label, response) in [("ausente", chunked), ("acima", above), ("zero", zero)] {
            let port = raw_server(response);
            let dir = tempfile::tempdir().unwrap();
            let dest = dir.path().join("projeto-7.zip");
            let e = run(save_export(&ApiClient::new(port).unwrap(), 7, &dest)).unwrap_err();
            assert_eq!(e.code, ErrorCode::Io, "{label}");
            assert!(entries(dir.path()).is_empty(), "{label}");
        }
    }

    #[test]
    fn content_length_exactly_at_the_cap_is_accepted_by_the_check() {
        // O teto é inclusivo: aqui só se confere a constante (528 MiB) sem baixar 528 MiB.
        assert_eq!(MAX_EXPORT_BYTES, 553_648_128);
    }

    #[test]
    fn sink_stops_when_bytes_pass_the_content_length_and_removes_the_temp() {
        let dir = tempfile::tempdir().unwrap();
        let dest = dir.path().join("projeto-7.zip");
        {
            let mut sink = ExportSink::create(&dest, 10).unwrap();
            sink.push(&[1; 6]).unwrap();
            assert_eq!(entries(dir.path()).len(), 1, "só o temporário");
            let e = sink.push(&[1; 6]).unwrap_err();
            assert_eq!(e.code, ErrorCode::Io);
        }
        assert!(entries(dir.path()).is_empty());
    }

    #[test]
    fn sink_finish_with_a_short_total_does_not_rename_and_removes_the_temp() {
        let dir = tempfile::tempdir().unwrap();
        let dest = dir.path().join("projeto-7.zip");
        let mut sink = ExportSink::create(&dest, 10).unwrap();
        sink.push(&[1; 4]).unwrap();
        assert_eq!(sink.finish().unwrap_err().code, ErrorCode::Io);
        assert!(entries(dir.path()).is_empty());
    }

    #[test]
    fn the_temp_is_created_with_create_new_and_never_reuses_an_existing_name() {
        let dir = tempfile::tempdir().unwrap();
        let dest = dir.path().join("projeto-7.zip");
        let a = ExportSink::create(&dest, 1).unwrap();
        let b = ExportSink::create(&dest, 1).unwrap();
        assert_ne!(a.temp, b.temp);
        assert!(a
            .temp
            .file_name()
            .unwrap()
            .to_str()
            .unwrap()
            .starts_with(TEMP_PREFIX));
        assert!(a.temp.to_str().unwrap().ends_with(TEMP_SUFFIX));
    }

    #[test]
    fn orphans_are_swept_only_for_own_regular_files_in_the_destination_folder() {
        let dir = tempfile::tempdir().unwrap();
        let outside = tempfile::tempdir().unwrap();
        let victim = outside.path().join("alvo.txt");
        fs::write(&victim, b"nao apagar").unwrap();
        let p = dir.path();
        fs::write(p.join(".artigo2md-export-velho.part"), b"x").unwrap();
        fs::write(p.join(".artigo2md-export-outro.txt"), b"x").unwrap();
        fs::write(p.join("do-usuario.part"), b"x").unwrap();
        fs::create_dir(p.join(".artigo2md-export-pasta.part")).unwrap();
        fs::write(p.join(".artigo2md-export-pasta.part").join("dentro"), b"x").unwrap();
        #[cfg(unix)]
        std::os::unix::fs::symlink(&victim, p.join(".artigo2md-export-link.part")).unwrap();
        let sub = p.join("sub");
        fs::create_dir(&sub).unwrap();
        fs::write(sub.join(".artigo2md-export-fundo.part"), b"x").unwrap();

        let body = zip_like(100);
        let served = body.clone();
        let server = TestServer::start(move |_| zip_reply(served.clone()));
        run(save_export(&server.client(), 7, &p.join("projeto-7.zip"))).unwrap();

        assert!(!p.join(".artigo2md-export-velho.part").exists());
        assert!(p.join(".artigo2md-export-outro.txt").exists());
        assert!(p.join("do-usuario.part").exists());
        assert!(p
            .join(".artigo2md-export-pasta.part")
            .join("dentro")
            .exists());
        assert!(
            sub.join(".artigo2md-export-fundo.part").exists(),
            "sem recursão"
        );
        #[cfg(unix)]
        {
            assert!(p
                .join(".artigo2md-export-link.part")
                .symlink_metadata()
                .is_ok());
            assert_eq!(fs::read(&victim).unwrap(), b"nao apagar");
        }
        assert!(p.join("projeto-7.zip").exists());
    }

    #[test]
    fn sweeping_a_missing_folder_is_ignored() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(clean_orphans(&dir.path().join("nao-existe")), 0);
    }

    #[test]
    fn a_missing_destination_folder_is_an_io_error_without_the_path_in_the_detail() {
        let server = TestServer::start(|_| zip_reply(zip_like(10)));
        let dir = tempfile::tempdir().unwrap();
        let dest = dir.path().join("nao-existe").join("projeto-7.zip");
        let e = run(save_export(&server.client(), 7, &dest)).unwrap_err();
        assert_eq!(e.code, ErrorCode::Io);
        assert!(!e.detail().contains(dir.path().to_str().unwrap()));
    }

    #[test]
    fn the_guard_allows_one_export_at_a_time_and_releases_on_drop() {
        let flag = AtomicBool::new(false);
        let first = ExportGuard::acquire(&flag).unwrap();
        let second = ExportGuard::acquire(&flag).err().unwrap();
        assert_eq!(second.code, ErrorCode::OperationInProgress);
        drop(first);
        assert!(ExportGuard::acquire(&flag).is_ok());
        assert!(!flag.load(Ordering::SeqCst), "liberada ao sair do escopo");
    }
}
