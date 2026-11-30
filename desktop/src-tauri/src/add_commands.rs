//! `add_selection` e `refresh_source` (contracts/commands.md, "Adicionar fontes"; FR-011, FR-016,
//! FR-017, SC-009; research Decisions 8 e 9). Os comandos são finos; a lógica está em `*_with`/`*_run`,
//! que os testes exercitam contra a API simulada e diretórios temporários.
//!
//! A interface nunca fornece caminho: a seleção vem por token (`selection.rs`) e o caminho enviado à
//! API e lido na cópia é sempre o canônico. O `path` devolvido pela API é tratado como não confiável.
use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use tauri::ipc::Channel;
use tauri::State;

use crate::api_client::{split_batches, ApiClient};
use crate::api_types::DocumentOutcomes;
use crate::cancel::CancelToken;
use crate::copy::{copy_file_cancellable, copy_folder_cancellable, prepare_copy_root, CopyOutcome};
use crate::error::{AppError, AppResult, ErrorCode};
use crate::paths::has_unsafe_component;
use crate::pdf_scan::scan_pdfs_cancellable;
use crate::project_config::{self, client_for};
use crate::project_model::{
    AddOutcome, AddedSource, OperationPhase, OperationProgress, RejectedItem, SelectionItemKind,
};
use crate::selection::PendingItem;
use crate::stack::config::StackContext;
use crate::state::AppState;

pub type ProgressFn = Arc<dyn Fn(OperationProgress) + Send + Sync>;

const MODE_IN_PLACE: &str = "in_place";
const MODE_COPIED: &str = "copied";
const SOURCE_KIND_FOLDER: &str = "folder";
const SOURCE_KIND_FILE: &str = "file";

fn count(n: usize) -> u32 {
    u32::try_from(n).unwrap_or(u32::MAX)
}

async fn blocking<T, F>(f: F) -> AppResult<T>
where
    T: Send + 'static,
    F: FnOnce() -> AppResult<T> + Send + 'static,
{
    tauri::async_runtime::spawn_blocking(f)
        .await
        .map_err(|e| AppError::new(ErrorCode::Io, e.to_string()))?
}

fn report(progress: &ProgressFn, phase: OperationPhase, done: u32, total: Option<u32>) {
    progress(OperationProgress { phase, done, total });
}

/// O projeto precisa estar ativo (FR-008); a API devolve 404 como `apiError`.
async fn ensure_active(client: &ApiClient, project_id: u64) -> AppResult<()> {
    let project = client.get_project(project_id).await?;
    if project.status == "active" {
        Ok(())
    } else {
        Err(AppError::new(
            ErrorCode::ProjectArchived,
            "projeto arquivado",
        ))
    }
}

/// Caminho para exibição: relativo à fonte; nunca o caminho absoluto.
fn display_relative(path: &str, source: &Path) -> String {
    let p = Path::new(path);
    p.strip_prefix(source)
        .ok()
        .and_then(|r| r.to_str())
        .filter(|r| !r.is_empty())
        .or_else(|| p.file_name().and_then(|n| n.to_str()))
        .unwrap_or("(sem nome)")
        .to_string()
}

fn absorb(added: &mut AddedSource, docs: DocumentOutcomes, source: &Path) {
    added.created += count(docs.created.len());
    added.existing += count(docs.existing.len());
    added
        .rejected
        .extend(docs.rejected.into_iter().map(|r| RejectedItem {
            relative_path: display_relative(&r.path, source),
            message: r.message,
        }));
}

/// Registra `paths` em lotes: o primeiro em `POST .../sources` (se `source_id` ainda não existe), os
/// demais em `POST .../sources/{id}/documents`. Erro de um lote interrompe só este item; os lotes já
/// aceitos ficam. Devolve `true` se algum lote foi aceito.
/// Onde registrar: projeto, fonte (se já existe), tipo, modo e caminho da fonte.
struct RegisterTarget<'a> {
    project_id: u64,
    source_id: Option<u64>,
    kind: &'a str,
    mode: &'a str,
    source_path: &'a Path,
}

async fn register(
    client: &ApiClient,
    target: RegisterTarget<'_>,
    paths: &[PathBuf],
    added: &mut AddedSource,
    progress: &ProgressFn,
) {
    let RegisterTarget {
        project_id,
        mut source_id,
        kind,
        mode,
        source_path,
    } = target;
    let texts: Vec<String> = paths
        .iter()
        .filter(|p| !has_unsafe_component(p))
        .filter_map(|p| p.to_str().map(str::to_string))
        .collect();
    let total = count(texts.len());
    let mut done = 0;
    for batch in split_batches(&texts) {
        let sent = match source_id {
            None => match source_path.to_str() {
                Some(path) => client
                    .add_source(project_id, kind, mode, path, &batch)
                    .await
                    .map(|r| (u64::try_from(r.source.id).ok(), r.documents)),
                None => Err(AppError::new(
                    ErrorCode::Io,
                    "caminho sem representação UTF-8",
                )),
            },
            Some(id) => client
                .add_documents(project_id, id, &batch)
                .await
                .map(|docs| (None, docs)),
        };
        match sent {
            Ok((new_id, docs)) => {
                if new_id.is_some() {
                    source_id = new_id;
                }
                added.registered = true;
                // Documento recusado num lote aceito: a cópia dele também fica na pasta de dados
                // sem registro (FR-016).
                if mode == MODE_COPIED && !docs.rejected.is_empty() {
                    added.copied_unregistered = true;
                }
                absorb(added, docs, source_path);
                done += count(batch.len());
                report(progress, OperationPhase::Registering, done, Some(total));
            }
            Err(e) => {
                added.error = Some(e);
                // Cópias já feitas que a API não aceitou ficam na pasta de dados (FR-016).
                added.copied_unregistered = mode == MODE_COPIED;
                return;
            }
        }
    }
}

async fn list_folder(
    path: PathBuf,
    added: &mut AddedSource,
    progress: &ProgressFn,
    cancel: &CancelToken,
) -> Option<(PathBuf, Vec<PathBuf>)> {
    let p = Arc::clone(progress);
    let scan_root = path.clone();
    let token = cancel.clone();
    let scanned = blocking(move || {
        scan_pdfs_cancellable(&scan_root, &token, &mut |n| {
            report(&p, OperationPhase::Listing, n, None)
        })
    })
    .await;
    match scanned {
        Ok(scan) if scan.cancelled => {
            // Cancelado na listagem: nada é registrado (FR-047, a).
            added.cancelled = true;
            None
        }
        Ok(scan) => {
            added.symlinks_ignored = scan.symlinks_ignored;
            added.non_utf8_skipped = scan.non_utf8_skipped;
            added.inaccessible = scan.inaccessible;
            Some((path, scan.pdfs))
        }
        Err(e) => {
            added.error = Some(e);
            None
        }
    }
}

async fn add_item(
    client: &ApiClient,
    project_id: u64,
    mode: &str,
    copy_root: Option<&Path>,
    item: PendingItem,
    progress: &ProgressFn,
    cancel: &CancelToken,
) -> AddedSource {
    let mut added = AddedSource::new(item.display_name.clone());
    let (kind, root, pdfs) = match item.kind {
        SelectionItemKind::Folder => {
            let Some((root, pdfs)) =
                list_folder(item.path.clone(), &mut added, progress, cancel).await
            else {
                return added;
            };
            (SOURCE_KIND_FOLDER, root, pdfs)
        }
        SelectionItemKind::Pdf => (SOURCE_KIND_FILE, item.path.clone(), vec![item.path.clone()]),
    };
    if pdfs.is_empty() {
        added.no_pdf = true;
        return added;
    }
    if cancel.is_cancelled() {
        added.cancelled = true;
        return added;
    }
    let (source_path, to_register) = match (mode, copy_root) {
        (MODE_COPIED, Some(copy_root)) => {
            let copied = copy_item(copy_root, kind, &root, &pdfs, progress, cancel).await;
            match copied {
                Ok(outcome) => {
                    added.copy_failures = outcome.failures;
                    if outcome.cancelled {
                        // FR-047 (b) e (c): o parcial já foi removido; as cópias completas ficam
                        // na pasta de dados sem registro (FR-016) e nada é enviado à API.
                        added.cancelled = true;
                        added.copied_unregistered = !outcome.copied.is_empty();
                        return added;
                    }
                    if outcome.copied.is_empty() {
                        return added;
                    }
                    (outcome.destination, outcome.copied)
                }
                Err(e) => {
                    added.error = Some(e);
                    return added;
                }
            }
        }
        _ => (root, pdfs),
    };
    // Último ponto de cancelamento do item: o registro, uma vez iniciado, termina (FR-047, h).
    if cancel.is_cancelled() {
        added.cancelled = true;
        added.copied_unregistered = mode == MODE_COPIED;
        return added;
    }
    let target = RegisterTarget {
        project_id,
        source_id: None,
        kind,
        mode,
        source_path: &source_path,
    };
    register(client, target, &to_register, &mut added, progress).await;
    added
}

async fn copy_item(
    copy_root: &Path,
    kind: &'static str,
    root: &Path,
    pdfs: &[PathBuf],
    progress: &ProgressFn,
    cancel: &CancelToken,
) -> AppResult<CopyOutcome> {
    let (copy_root, root, pdfs, p, token) = (
        copy_root.to_path_buf(),
        root.to_path_buf(),
        pdfs.to_vec(),
        Arc::clone(progress),
        cancel.clone(),
    );
    blocking(move || {
        if kind == SOURCE_KIND_FILE {
            let out = copy_file_cancellable(&copy_root, &root, &token)?;
            report(&p, OperationPhase::Copying, 1, Some(1));
            Ok(out)
        } else {
            copy_folder_cancellable(&copy_root, &root, &pdfs, &token, &mut |done, total| {
                report(&p, OperationPhase::Copying, done, Some(total));
            })
        }
    })
    .await
}

/// Passos 1 a 6 de `commands.md` para cada item da seleção (já consumida pelo chamador).
// Os oito argumentos são entradas independentes dos testes (API simulada, pasta de dados, seleção,
// progresso e o sinal de cancelamento); agrupá-las em struct só moveria a lista para outro lugar.
#[allow(clippy::too_many_arguments)]
pub async fn add_selection_with(
    client: &ApiClient,
    data_dir: &str,
    project_id: u64,
    items: Vec<PendingItem>,
    ignored: Vec<String>,
    mode: &str,
    progress: &ProgressFn,
    cancel: &CancelToken,
) -> AppResult<AddOutcome> {
    if mode != MODE_IN_PLACE && mode != MODE_COPIED {
        return Err(AppError::new(ErrorCode::Io, "modo de adição inválido"));
    }
    ensure_active(client, project_id).await?;
    let copy_root = if mode == MODE_COPIED {
        let data_dir = data_dir.to_string();
        Some(blocking(move || prepare_copy_root(&data_dir, project_id)).await?)
    } else {
        None
    };
    let mut sources = Vec::with_capacity(items.len());
    let mut cancelled = false;
    for item in items {
        // Itens já concluídos ficam registrados; o item em andamento e os seguintes não (FR-047, d).
        if cancel.is_cancelled() {
            cancelled = true;
            break;
        }
        let added = add_item(
            client,
            project_id,
            mode,
            copy_root.as_deref(),
            item,
            progress,
            cancel,
        )
        .await;
        cancelled |= added.cancelled;
        sources.push(added);
    }
    Ok(AddOutcome {
        sources,
        ignored,
        cancelled,
    })
}

/// Reconsulta uma fonte `folder` + `in_place` e registra só os PDFs ainda desconhecidos (FR-011).
pub async fn refresh_source_with(
    client: &ApiClient,
    project_id: u64,
    source_id: u64,
    progress: &ProgressFn,
    cancel: &CancelToken,
) -> AppResult<AddedSource> {
    ensure_active(client, project_id).await?;
    let sources = client.list_sources(project_id).await?.sources;
    let source = sources
        .into_iter()
        .find(|s| {
            u64::try_from(s.id) == Ok(source_id)
                && s.kind == SOURCE_KIND_FOLDER
                && s.mode == MODE_IN_PLACE
        })
        .ok_or_else(|| {
            AppError::new(
                ErrorCode::NotFound,
                "fonte não é uma pasta no lugar deste projeto",
            )
        })?;
    // O `path` vindo da API não é confiável: absoluto, sem componente vazio, `.` ou `..`.
    let folder = PathBuf::from(&source.path);
    if has_unsafe_component(&folder) {
        return Err(AppError::new(
            ErrorCode::FolderUnavailable,
            "caminho da fonte recusado",
        ));
    }
    let known: HashSet<String> = client
        .list_documents(project_id)
        .await?
        .documents
        .into_iter()
        .filter(|d| u64::try_from(d.source_id) == Ok(source_id))
        .map(|d| d.path)
        .collect();
    let name = folder
        .file_name()
        .and_then(|n| n.to_str())
        .unwrap_or("pasta")
        .to_string();
    let mut added = AddedSource::new(name);
    let Some((root, pdfs)) = list_folder(folder, &mut added, progress, cancel).await else {
        return Ok(added);
    };
    if pdfs.is_empty() {
        added.no_pdf = true;
        return Ok(added);
    }
    let (new, old): (Vec<PathBuf>, Vec<PathBuf>) = pdfs
        .into_iter()
        .partition(|p| p.to_str().is_some_and(|s| !known.contains(s)));
    added.existing = count(old.len());
    if new.is_empty() {
        added.registered = true;
        return Ok(added);
    }
    if cancel.is_cancelled() {
        added.existing = 0;
        added.cancelled = true;
        return Ok(added);
    }
    let target = RegisterTarget {
        project_id,
        source_id: Some(source_id),
        kind: SOURCE_KIND_FOLDER,
        mode: MODE_IN_PLACE,
        source_path: &root,
    };
    register(client, target, &new, &mut added, progress).await;
    Ok(added)
}

/// Corpo de `add_selection` sobre o estado: reserva a operação única ANTES de consumir a seleção
/// (assim `operationInProgress` não gasta o token) e libera em qualquer saída.
pub async fn add_selection_run(
    state: &AppState,
    client: AppResult<ApiClient>,
    data_dir: String,
    project_id: u64,
    selection_id: &str,
    mode: &str,
    progress: &ProgressFn,
) -> AppResult<AddOutcome> {
    let _guard = state.begin_operation()?;
    let selection = state.selections.take(selection_id)?;
    add_selection_with(
        &client?,
        &data_dir,
        project_id,
        selection.items,
        selection.ignored,
        mode,
        progress,
        &state.cancel,
    )
    .await
}

pub async fn refresh_source_run(
    state: &AppState,
    client: AppResult<ApiClient>,
    project_id: u64,
    source_id: u64,
    progress: &ProgressFn,
) -> AppResult<AddedSource> {
    let _guard = state.begin_operation()?;
    refresh_source_with(&client?, project_id, source_id, progress, &state.cancel).await
}

fn channel_progress(channel: Channel<OperationProgress>) -> ProgressFn {
    Arc::new(move |p| {
        // Interface fechada não é erro do app.
        let _ = channel.send(p);
    })
}

#[tauri::command]
pub async fn add_selection(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
    selection_id: String,
    mode: String,
    on_progress: Channel<OperationProgress>,
) -> Result<AddOutcome, AppError> {
    let progress = channel_progress(on_progress);
    // Pasta de dados e porta vêm da configuração da infraestrutura (FR-021).
    let (client, data_dir) = match project_config::load(&stack) {
        Ok(cfg) => (ApiClient::new(cfg.api_port), cfg.data_dir),
        Err(e) => (Err(e), String::new()),
    };
    let result = add_selection_run(
        &state,
        client,
        data_dir,
        project_id,
        &selection_id,
        &mode,
        &progress,
    )
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn refresh_source(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
    source_id: u64,
    on_progress: Channel<OperationProgress>,
) -> Result<AddedSource, AppError> {
    let progress = channel_progress(on_progress);
    let result =
        refresh_source_run(&state, client_for(&stack), project_id, source_id, &progress).await;
    state.logged(result)
}

/// Pede o cancelamento da operação de adicionar em andamento (FR-047). Sem operação, não faz nada.
/// Devolve `true` se havia uma operação a cancelar. Não recebe argumento algum.
#[tauri::command]
pub fn cancel_operation(state: State<'_, AppState>) -> bool {
    state.request_cancel()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::selection::{classify_paths, PendingSelection};
    use crate::test_http::*;
    use serde_json::{json, Value};
    use std::collections::BTreeSet;
    use std::fs;
    use std::os::unix::fs::symlink;
    use std::sync::Mutex;

    #[derive(Default)]
    struct Fake {
        archived: bool,
        known: BTreeSet<String>,
        sources: Vec<Value>,
        reject_containing: Option<String>,
        /// (n-ésimo POST de registro que falha, status, código)
        fail: Option<(usize, u16, &'static str)>,
        posts: usize,
    }

    fn doc(id: usize, path: &str) -> Value {
        json!({"id": id, "project_id": 7, "source_id": 1, "path": path, "created_at": "2026-01-01T00:00:00+00:00"})
    }

    fn outcomes(fake: &mut Fake, body: &Value) -> Value {
        let (mut created, mut existing, mut rejected) = (vec![], vec![], vec![]);
        for p in body["documents"].as_array().unwrap() {
            let path = p.as_str().unwrap();
            if fake
                .reject_containing
                .as_deref()
                .is_some_and(|r| path.contains(r))
            {
                rejected.push(json!({"path": path, "message": "caminho recusado"}));
            } else if fake.known.contains(path) {
                existing.push(doc(1, path));
            } else {
                fake.known.insert(path.to_string());
                created.push(doc(fake.known.len(), path));
            }
        }
        json!({"created": created, "existing": existing, "rejected": rejected})
    }

    fn start(fake: Fake) -> (TestServer, Arc<Mutex<Fake>>) {
        let fake = Arc::new(Mutex::new(fake));
        let shared = Arc::clone(&fake);
        let server = TestServer::start(move |req| {
            let mut f = shared.lock().unwrap();
            match (req.method.as_str(), req.target.as_str()) {
                ("GET", "/v1/projects/7") => ok_json(
                    200,
                    project_json(7, "P", if f.archived { "archived" } else { "active" }),
                ),
                ("GET", "/v1/projects/7/sources") => ok_json(200, json!({"sources": f.sources})),
                ("GET", "/v1/projects/7/documents") => {
                    let docs: Vec<Value> = f
                        .known
                        .iter()
                        .enumerate()
                        .map(|(i, p)| json!({"document_id": i + 1, "project_id": 7, "source_id": 1, "path": p, "status": "not_processed"}))
                        .collect();
                    ok_json(200, json!({"documents": docs}))
                }
                ("POST", t)
                    if t == "/v1/projects/7/sources"
                        || t == "/v1/projects/7/sources/1/documents" =>
                {
                    f.posts += 1;
                    if let Some((nth, status, code)) = f.fail {
                        if f.posts == nth {
                            return error_json(status, code, "falha simulada");
                        }
                    }
                    let body = req.json();
                    let documents = outcomes(&mut f, &body);
                    if t.ends_with("/sources") {
                        let source = json!({"id": 1, "project_id": 7, "kind": body["kind"], "mode": body["mode"], "path": body["path"], "created_at": "2026-01-01T00:00:00+00:00"});
                        f.sources.push(source.clone());
                        ok_json(201, json!({"source": source, "documents": documents}))
                    } else {
                        ok_json(200, documents)
                    }
                }
                _ => error_json(404, "not_found", "rota inesperada"),
            }
        });
        (server, fake)
    }

    fn quiet() -> (ProgressFn, Arc<Mutex<Vec<OperationProgress>>>) {
        let log = Arc::new(Mutex::new(Vec::new()));
        let sink = Arc::clone(&log);
        (Arc::new(move |p| sink.lock().unwrap().push(p)), log)
    }

    fn base() -> (tempfile::TempDir, PathBuf) {
        let tmp = tempfile::tempdir().unwrap();
        let base = fs::canonicalize(tmp.path()).unwrap();
        (tmp, base)
    }

    fn put(path: &Path, bytes: &[u8]) {
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, bytes).unwrap();
    }

    fn pending(paths: Vec<PathBuf>) -> PendingSelection {
        classify_paths(paths)
    }

    fn add(
        server: &TestServer,
        data_dir: Option<&Path>,
        sel: PendingSelection,
        mode: &str,
    ) -> (AppResult<AddOutcome>, Vec<OperationProgress>) {
        let (progress, log) = quiet();
        let result = run(add_selection_with(
            &server.client(),
            data_dir.map_or("", |d| d.to_str().unwrap()),
            7,
            sel.items,
            sel.ignored,
            mode,
            &progress,
            &CancelToken::new(),
        ));
        let events = log.lock().unwrap().clone();
        (result, events)
    }

    fn posts(server: &TestServer) -> Vec<Captured> {
        server
            .requests()
            .into_iter()
            .filter(|r| r.method == "POST")
            .collect()
    }

    fn folder_with_three(base: &Path) -> PathBuf {
        let dir = base.join("arquivos");
        put(&dir.join("a.pdf"), b"%PDF-a");
        put(&dir.join("sub/b.pdf"), b"%PDF-b");
        put(&dir.join("sub/c.PDF"), b"%PDF-c");
        put(&dir.join("nota.txt"), b"x");
        dir
    }

    #[test]
    fn folder_in_place_registers_the_canonical_pdfs_in_one_source() {
        let (_t, base) = base();
        let dir = folder_with_three(&base);
        let (server, _f) = start(Fake::default());
        let (out, events) = add(&server, None, pending(vec![dir.clone()]), MODE_IN_PLACE);
        let out = out.unwrap();
        assert_eq!(out.sources.len(), 1);
        let s = &out.sources[0];
        assert_eq!(
            (s.registered, s.created, s.existing, s.no_pdf),
            (true, 3, 0, false)
        );
        let req = posts(&server);
        assert_eq!(req.len(), 1);
        assert_eq!(req[0].target, "/v1/projects/7/sources");
        let body = req[0].json();
        assert_eq!(body["kind"], "folder");
        assert_eq!(body["mode"], "in_place");
        assert_eq!(body["path"], dir.to_str().unwrap());
        let docs: Vec<&str> = body["documents"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v.as_str().unwrap())
            .collect();
        assert_eq!(
            docs,
            [
                dir.join("a.pdf"),
                dir.join("sub/b.pdf"),
                dir.join("sub/c.PDF")
            ]
            .map(|p| p.to_str().unwrap().to_string())
        );
        assert!(events
            .iter()
            .any(|e| e.phase == OperationPhase::Listing && e.total.is_none()));
        let last = events.last().unwrap();
        assert_eq!(
            (last.phase, last.done, last.total),
            (OperationPhase::Registering, 3, Some(3))
        );
        assert!(!serde_json::to_string(&out)
            .unwrap()
            .contains(base.to_str().unwrap()));
    }

    #[test]
    fn standalone_file_and_shortcut_use_the_canonical_path_and_other_items_are_ignored() {
        let (_t, base) = base();
        put(&base.join("x.pdf"), b"%PDF");
        put(&base.join("nota.txt"), b"x");
        symlink(base.join("x.pdf"), base.join("atalho.pdf")).unwrap();
        let (server, _f) = start(Fake::default());
        let sel = pending(vec![base.join("atalho.pdf"), base.join("nota.txt")]);
        let (out, _) = add(&server, None, sel, MODE_IN_PLACE);
        let out = out.unwrap();
        assert_eq!(out.ignored, ["nota.txt"]);
        assert_eq!(out.sources.len(), 1);
        let body = posts(&server)[0].json();
        assert_eq!(body["kind"], "file");
        assert_eq!(body["path"], base.join("x.pdf").to_str().unwrap());
        assert_eq!(
            body["documents"],
            json!([base.join("x.pdf").to_str().unwrap()])
        );
    }

    #[test]
    fn folder_without_pdf_registers_nothing() {
        let (_t, base) = base();
        put(&base.join("vazia/nota.txt"), b"x");
        let (server, _f) = start(Fake::default());
        let (out, _) = add(
            &server,
            None,
            pending(vec![base.join("vazia")]),
            MODE_IN_PLACE,
        );
        let s = &out.unwrap().sources[0];
        assert!(s.no_pdf && !s.registered && s.error.is_none());
        assert!(posts(&server).is_empty());
    }

    #[test]
    fn rejected_paths_do_not_undo_the_accepted_ones() {
        let (_t, base) = base();
        let dir = folder_with_three(&base);
        let (server, _f) = start(Fake {
            reject_containing: Some("b.pdf".into()),
            ..Fake::default()
        });
        let (out, _) = add(&server, None, pending(vec![dir]), MODE_IN_PLACE);
        let s = &out.unwrap().sources[0];
        assert_eq!((s.registered, s.created, s.rejected.len()), (true, 2, 1));
        assert_eq!(s.rejected[0].relative_path, "sub/b.pdf");
        assert_eq!(s.rejected[0].message, "caminho recusado");
        // Fonte indicada: nada foi copiado, então não há cópia sem registro.
        assert!(!s.copied_unregistered);
    }

    #[test]
    fn second_addition_reports_only_existing() {
        let (_t, base) = base();
        let dir = folder_with_three(&base);
        let (server, _f) = start(Fake::default());
        let (first, _) = add(&server, None, pending(vec![dir.clone()]), MODE_IN_PLACE);
        assert_eq!(first.unwrap().sources[0].created, 3);
        let (second, _) = add(&server, None, pending(vec![dir]), MODE_IN_PLACE);
        let s = &second.unwrap().sources[0];
        assert_eq!((s.created, s.existing, s.registered), (0, 3, true));
    }

    fn big_folder(base: &Path) -> PathBuf {
        let dir = base.join("grande");
        for i in 0..10_005 {
            put(&dir.join(format!("d{}/f{i}.pdf", i % 5)), b"");
        }
        dir
    }

    #[test]
    fn more_than_ten_thousand_paths_go_in_batches_and_an_intermediate_failure_keeps_the_accepted_batch(
    ) {
        let (_t, base) = base();
        let dir = big_folder(&base);
        let (server, _f) = start(Fake::default());
        let (out, events) = add(&server, None, pending(vec![dir.clone()]), MODE_IN_PLACE);
        let s = &out.unwrap().sources[0];
        assert_eq!(
            (s.created, s.registered, s.error.is_none()),
            (10_005, true, true)
        );
        let req = posts(&server);
        assert_eq!(req.len(), 2);
        assert_eq!(req[0].target, "/v1/projects/7/sources");
        assert_eq!(req[0].json()["documents"].as_array().unwrap().len(), 10_000);
        assert_eq!(req[1].target, "/v1/projects/7/sources/1/documents");
        assert_eq!(req[1].json()["documents"].as_array().unwrap().len(), 5);
        assert_eq!(events.last().unwrap().done, 10_005);
        // Segundo lote falha: o primeiro fica aceito e só este item é interrompido.
        let (server, _f) = start(Fake {
            fail: Some((2, 500, "internal_error")),
            ..Fake::default()
        });
        let (out, _) = add(&server, None, pending(vec![dir]), MODE_IN_PLACE);
        let s = &out.unwrap().sources[0];
        assert_eq!((s.created, s.registered), (10_000, true));
        assert_eq!(s.error.as_ref().unwrap().code, ErrorCode::ApiError);
    }

    #[test]
    fn archived_project_and_unavailable_data_dir_fail_before_touching_the_disk() {
        let (_t, base) = base();
        let dir = folder_with_three(&base);
        let (server, _f) = start(Fake {
            archived: true,
            ..Fake::default()
        });
        let (out, _) = add(&server, None, pending(vec![dir.clone()]), MODE_IN_PLACE);
        assert_eq!(out.unwrap_err().code, ErrorCode::ProjectArchived);
        assert_eq!(server.requests().len(), 1);
        let (server, _f) = start(Fake::default());
        // Pasta de dados vazia (sem valor utilizável) é indisponível, como a que sumiu do disco.
        let (out, _) = add(&server, None, pending(vec![dir.clone()]), MODE_COPIED);
        assert_eq!(out.unwrap_err().code, ErrorCode::DataDirUnavailable);
        let gone = base.join("sumiu");
        let (out, _) = add(&server, Some(&gone), pending(vec![dir]), MODE_COPIED);
        assert_eq!(out.unwrap_err().code, ErrorCode::DataDirUnavailable);
        assert!(posts(&server).is_empty());
        assert!(!gone.exists());
        assert!(!base.join("sources").exists());
    }

    #[test]
    fn operation_in_progress_does_not_consume_the_selection_and_the_flag_is_always_released() {
        let (_t, base) = base();
        let dir = folder_with_three(&base);
        let (server, _f) = start(Fake::default());
        let state = AppState::new(base.join("config"), base.join("logs"));
        let info = state.selections.register(pending(vec![dir]));
        let (progress, _) = quiet();
        let guard = state.begin_operation().unwrap();
        let busy = run(add_selection_run(
            &state,
            Ok(server.client()),
            String::new(),
            7,
            &info.selection_id,
            MODE_IN_PLACE,
            &progress,
        ));
        assert_eq!(busy.unwrap_err().code, ErrorCode::OperationInProgress);
        drop(guard);
        assert!(server.requests().is_empty());
        let done = run(add_selection_run(
            &state,
            Ok(server.client()),
            String::new(),
            7,
            &info.selection_id,
            MODE_IN_PLACE,
            &progress,
        ))
        .unwrap();
        assert_eq!(done.sources[0].created, 3);
        assert!(!state.operation_in_progress());
        // Seleção já consumida: erro e flag liberada.
        let again = run(add_selection_run(
            &state,
            Ok(server.client()),
            String::new(),
            7,
            &info.selection_id,
            MODE_IN_PLACE,
            &progress,
        ));
        assert_eq!(again.unwrap_err().code, ErrorCode::SelectionExpired);
        assert!(!state.operation_in_progress());
    }

    #[test]
    fn copied_folder_registers_the_copies_and_leaves_the_original_alone() {
        let (_t, base) = base();
        let dir = folder_with_three(&base);
        let data = base.join("dados");
        fs::create_dir(&data).unwrap();
        let (server, _f) = start(Fake::default());
        let (out, events) = add(
            &server,
            Some(&data),
            pending(vec![dir.clone()]),
            MODE_COPIED,
        );
        let s = &out.unwrap().sources[0];
        assert_eq!(
            (s.registered, s.created, s.copy_failures.len()),
            (true, 3, 0)
        );
        let dest = data.join("sources/7/arquivos");
        let body = posts(&server)[0].json();
        assert_eq!(body["mode"], "copied");
        assert_eq!(body["path"], dest.to_str().unwrap());
        assert_eq!(body["documents"][0], dest.join("a.pdf").to_str().unwrap());
        assert_eq!(fs::read(dest.join("sub/b.pdf")).unwrap(), b"%PDF-b");
        assert_eq!(fs::read(dir.join("sub/b.pdf")).unwrap(), b"%PDF-b");
        assert!(events
            .iter()
            .any(|e| e.phase == OperationPhase::Copying && e.total == Some(3)));
    }

    #[test]
    fn copies_without_registration_are_reported_after_422_403_and_503() {
        for (status, code) in [
            (422, "validation_failed"),
            (403, "path_not_allowed"),
            (503, "data_dir_unavailable"),
        ] {
            let (_t, base) = base();
            let dir = folder_with_three(&base);
            let data = base.join("dados");
            fs::create_dir(&data).unwrap();
            let (server, _f) = start(Fake {
                fail: Some((1, status, code)),
                ..Fake::default()
            });
            let (out, _) = add(
                &server,
                Some(&data),
                pending(vec![dir.clone()]),
                MODE_COPIED,
            );
            let s = &out.unwrap().sources[0];
            assert!(!s.registered && s.copied_unregistered, "status {status}");
            let api = s.error.as_ref().unwrap().api().unwrap();
            assert_eq!((api.status, api.code.as_str()), (status, code));
            // As cópias ficam na pasta de dados; o original segue intacto.
            assert!(data.join("sources/7/arquivos/a.pdf").exists());
            assert_eq!(fs::read(dir.join("a.pdf")).unwrap(), b"%PDF-a");
        }
    }

    #[test]
    fn rejected_documents_of_a_copied_source_are_reported_as_unregistered_copies() {
        let (_t, base) = base();
        let dir = folder_with_three(&base);
        let data = base.join("dados");
        fs::create_dir(&data).unwrap();
        let (server, _f) = start(Fake {
            reject_containing: Some("b.pdf".into()),
            ..Fake::default()
        });
        let (out, _) = add(
            &server,
            Some(&data),
            pending(vec![dir.clone()]),
            MODE_COPIED,
        );
        let s = &out.unwrap().sources[0];
        assert_eq!((s.registered, s.created, s.rejected.len()), (true, 2, 1));
        assert!(s.error.is_none() && s.copied_unregistered);
        // A cópia do documento recusado continua na pasta de dados; as aceitas também.
        assert!(data.join("sources/7/arquivos/sub/b.pdf").exists());
        assert!(data.join("sources/7/arquivos/a.pdf").exists());
    }

    fn source_value(path: &str, kind: &str, mode: &str) -> Value {
        json!({"id": 1, "project_id": 7, "kind": kind, "mode": mode, "path": path, "created_at": "2026-01-01T00:00:00+00:00"})
    }

    fn refresh(server: &TestServer, source_id: u64) -> AppResult<AddedSource> {
        let (progress, _) = quiet();
        run(refresh_source_with(
            &server.client(),
            7,
            source_id,
            &progress,
            &CancelToken::new(),
        ))
    }

    #[test]
    fn refresh_sends_only_the_new_pdfs_of_an_in_place_folder() {
        let (_t, base) = base();
        let dir = folder_with_three(&base);
        let mut fake = Fake::default();
        fake.sources
            .push(source_value(dir.to_str().unwrap(), "folder", "in_place"));
        for p in ["a.pdf", "sub/b.pdf"] {
            fake.known.insert(dir.join(p).to_str().unwrap().to_string());
        }
        let (server, _f) = start(fake);
        let s = refresh(&server, 1).unwrap();
        assert_eq!((s.created, s.existing, s.registered), (1, 2, true));
        let req = posts(&server);
        assert_eq!(req.len(), 1);
        assert_eq!(req[0].target, "/v1/projects/7/sources/1/documents");
        assert_eq!(
            req[0].json()["documents"],
            json!([dir.join("sub/c.PDF").to_str().unwrap()])
        );
    }

    #[test]
    fn refresh_refuses_copied_sources_unknown_ids_and_unsafe_paths_from_the_api() {
        let (_t, base) = base();
        let dir = folder_with_three(&base);
        let mut fake = Fake::default();
        fake.sources
            .push(source_value(dir.to_str().unwrap(), "folder", "copied"));
        let (server, _f) = start(fake);
        assert_eq!(refresh(&server, 1).unwrap_err().code, ErrorCode::NotFound);
        assert_eq!(refresh(&server, 99).unwrap_err().code, ErrorCode::NotFound);
        for bad in ["relativo/a", "/a/../b", "/a/./b", "/a//b", "/a/b/"] {
            let mut fake = Fake::default();
            fake.sources.push(source_value(bad, "folder", "in_place"));
            let (server, _f) = start(fake);
            assert_eq!(
                refresh(&server, 1).unwrap_err().code,
                ErrorCode::FolderUnavailable,
                "{bad}"
            );
            assert!(posts(&server).is_empty());
            // Nenhum GET de documentos: o caminho foi recusado antes de qualquer outra coisa.
            assert!(server
                .requests()
                .iter()
                .all(|r| !r.target.ends_with("/documents")));
        }
    }

    #[test]
    fn refresh_on_an_archived_project_is_refused() {
        let (server, _f) = start(Fake {
            archived: true,
            ..Fake::default()
        });
        assert_eq!(
            refresh(&server, 1).unwrap_err().code,
            ErrorCode::ProjectArchived
        );
    }

    // ---- Cancelamento (FR-047; tarefa 10.1) ----

    /// Progresso que pede o cancelamento quando `hit` reconhece o evento (como a pessoa clicando).
    fn cancel_when(state: &Arc<AppState>, hit: fn(&OperationProgress) -> bool) -> ProgressFn {
        let state = Arc::clone(state);
        Arc::new(move |p| {
            if hit(&p) {
                state.request_cancel();
            }
        })
    }

    fn new_state(base: &Path) -> Arc<AppState> {
        Arc::new(AppState::new(base.join("config"), base.join("logs")))
    }

    fn files_below(dir: &Path) -> Vec<PathBuf> {
        let mut out = Vec::new();
        let mut stack = vec![dir.to_path_buf()];
        while let Some(d) = stack.pop() {
            let Ok(entries) = fs::read_dir(&d) else {
                continue;
            };
            for e in entries.flatten() {
                if e.file_type().unwrap().is_dir() {
                    stack.push(e.path());
                } else {
                    out.push(e.path());
                }
            }
        }
        out.sort();
        out
    }

    fn many_pdfs(dir: &Path, n: usize) {
        for i in 0..n {
            put(&dir.join(format!("g{}/f{i}.pdf", i % 5)), b"%PDF");
        }
    }

    #[test]
    fn cancel_during_the_copy_leaves_no_partial_registers_nothing_and_keeps_the_origin() {
        let (_t, base) = base();
        let dir = base.join("cinco");
        for i in 0..5 {
            put(
                &dir.join(format!("f{i}.pdf")),
                format!("%PDF-{i}").as_bytes(),
            );
        }
        let data = base.join("dados");
        fs::create_dir(&data).unwrap();
        let (server, _f) = start(Fake::default());
        let state = new_state(&base);
        let info = state.selections.register(pending(vec![dir.clone()]));
        let selection = state.selections.take(&info.selection_id).unwrap();
        let progress = cancel_when(&state, |p| {
            p.phase == OperationPhase::Copying && p.done == 2
        });
        let guard = state.begin_operation().unwrap();
        let out = run(add_selection_with(
            &server.client(),
            data.to_str().unwrap(),
            7,
            selection.items,
            selection.ignored,
            MODE_COPIED,
            &progress,
            &state.cancel,
        ))
        .unwrap();
        drop(guard);
        assert!(out.cancelled);
        let s = &out.sources[0];
        assert!(s.cancelled && !s.registered && s.error.is_none());
        assert_eq!(s.created, 0);
        // Nada foi enviado à API para registrar.
        assert!(posts(&server).is_empty());
        // As duas cópias completas ficam, sem registro e informadas; nenhum parcial sobra.
        assert!(s.copied_unregistered);
        let left = files_below(&data.join("sources/7"));
        assert_eq!(left.len(), 2, "{left:?}");
        assert!(left
            .iter()
            .all(|p| !p.to_string_lossy().contains("artigo2md-partial")));
        // Os 5 originais seguem intactos.
        for i in 0..5 {
            let original = fs::read(dir.join(format!("f{i}.pdf"))).unwrap();
            assert_eq!(original, format!("%PDF-{i}").as_bytes());
        }
        assert!(!state.operation_in_progress());
    }

    #[test]
    fn cancel_during_the_listing_registers_nothing_and_the_next_operation_runs_normally() {
        let (_t, base) = base();
        let dir = base.join("grande");
        many_pdfs(&dir, 250);
        let (server, _f) = start(Fake::default());
        let state = new_state(&base);
        let info = state.selections.register(pending(vec![dir.clone()]));
        let progress = cancel_when(&state, |p| p.phase == OperationPhase::Listing);
        let out = run(add_selection_run(
            &state,
            Ok(server.client()),
            String::new(),
            7,
            &info.selection_id,
            MODE_IN_PLACE,
            &progress,
        ))
        .unwrap();
        assert!(out.cancelled);
        let s = &out.sources[0];
        assert!(s.cancelled && !s.registered && !s.copied_unregistered);
        assert!(posts(&server).is_empty());
        // A trava de operação em andamento foi liberada ao cancelar.
        assert!(!state.operation_in_progress());
        // A operação seguinte não herda o pedido anterior.
        let again = state.selections.register(pending(vec![dir]));
        let (quiet_progress, _) = quiet();
        let done = run(add_selection_run(
            &state,
            Ok(server.client()),
            String::new(),
            7,
            &again.selection_id,
            MODE_IN_PLACE,
            &quiet_progress,
        ))
        .unwrap();
        assert!(!done.cancelled);
        assert_eq!(
            (done.sources[0].registered, done.sources[0].created),
            (true, 250)
        );
    }

    #[test]
    fn cancel_keeps_the_items_already_registered_and_skips_the_next_ones() {
        let (_t, base) = base();
        let first = folder_with_three(&base);
        let second = base.join("segunda");
        put(&second.join("z.pdf"), b"%PDF-z");
        let (server, _f) = start(Fake::default());
        let state = new_state(&base);
        let info = state
            .selections
            .register(pending(vec![first.clone(), second]));
        let selection = state.selections.take(&info.selection_id).unwrap();
        // O pedido chega durante o registro do primeiro item: o registro termina (FR-047, h).
        let progress = cancel_when(&state, |p| p.phase == OperationPhase::Registering);
        let guard = state.begin_operation().unwrap();
        let out = run(add_selection_with(
            &server.client(),
            "",
            7,
            selection.items,
            selection.ignored,
            MODE_IN_PLACE,
            &progress,
            &state.cancel,
        ))
        .unwrap();
        drop(guard);
        assert!(out.cancelled);
        assert_eq!(out.sources.len(), 1, "o segundo item nem começa");
        assert_eq!(
            (out.sources[0].registered, out.sources[0].created),
            (true, 3)
        );
        assert!(!out.sources[0].cancelled);
        assert_eq!(posts(&server).len(), 1);
    }

    #[test]
    fn cancel_while_refreshing_a_folder_registers_nothing() {
        let (_t, base) = base();
        let dir = base.join("grande");
        many_pdfs(&dir, 250);
        let mut fake = Fake::default();
        fake.sources
            .push(source_value(dir.to_str().unwrap(), "folder", "in_place"));
        let (server, _f) = start(fake);
        let state = new_state(&base);
        let progress = cancel_when(&state, |p| p.phase == OperationPhase::Listing);
        let guard = state.begin_operation().unwrap();
        let added = run(refresh_source_with(
            &server.client(),
            7,
            1,
            &progress,
            &state.cancel,
        ))
        .unwrap();
        drop(guard);
        assert!(added.cancelled && !added.registered);
        assert_eq!((added.created, added.existing), (0, 0));
        assert!(posts(&server).is_empty());
    }

    // ---- Política do log local (FR-048; tarefa 10.7) ----

    fn all_log_text(logs: &Path) -> String {
        ["artigo2md.log", "artigo2md.log.1"]
            .iter()
            .filter_map(|n| fs::read_to_string(logs.join(n)).ok())
            .collect()
    }

    #[test]
    fn the_log_never_holds_a_pdf_path_nor_the_api_message() {
        let (_t, base) = base();
        let secret_dir = base.join("pasta-sigilosa-xyz");
        put(&secret_dir.join("contrato-confidencial.pdf"), b"%PDF");
        let secret_message = "MENSAGEM-SECRETA da API";
        let hostile_code = "/Users/pessoa/contrato-confidencial.pdf";
        // Cada rota devolve um erro cujo texto cita caminho do usuário e uma `message` reconhecível.
        let hostile_dir = secret_dir.clone();
        let server = TestServer::start(move |req| match req.target.as_str() {
            "/v1/projects/7" => error_json(
                404,
                "not_found",
                &format!("{secret_message}: pasta-sigilosa-xyz/contrato-confidencial.pdf"),
            ),
            "/v1/projects/8" => error_json(500, hostile_code, secret_message),
            "/v1/projects/9" => ok_json(200, project_json(9, "P", "archived")),
            "/v1/projects/10" => ok_json(200, project_json(10, "P", "active")),
            "/v1/projects/10/sources" => ok_json(
                200,
                json!({"sources": [source_value(&format!("{}/../fora", hostile_dir.display()), "folder", "in_place")]}),
            ),
            _ => error_json(404, "not_found", secret_message),
        });
        let state = new_state(&base);
        let (progress, _) = quiet();
        let in_place_item = || pending(vec![secret_dir.clone()]);
        for project in [7_u64, 8, 9] {
            let info = state.selections.register(in_place_item());
            let result = run(add_selection_run(
                &state,
                Ok(server.client()),
                String::new(),
                project,
                &info.selection_id,
                MODE_IN_PLACE,
                &progress,
            ));
            assert!(state.logged(result).is_err());
        }
        // Pasta de dados que não existe, com o nome sigiloso no caminho.
        let info = state.selections.register(in_place_item());
        let missing = base.join("dados-sigilosos-xyz");
        let selection = state.selections.take(&info.selection_id).unwrap();
        let result = run(add_selection_with(
            &server.client(),
            missing.to_str().unwrap(),
            10,
            selection.items,
            selection.ignored,
            MODE_COPIED,
            &progress,
            &CancelToken::new(),
        ));
        assert!(state.logged(result).is_err());
        // Fonte devolvida pela API com caminho inseguro.
        let result = run(refresh_source_run(
            &state,
            Ok(server.client()),
            10,
            1,
            &progress,
        ));
        assert!(state.logged(result).is_err());
        // Seleção já usada.
        let result = run(add_selection_run(
            &state,
            Ok(server.client()),
            String::new(),
            7,
            &info.selection_id,
            MODE_IN_PLACE,
            &progress,
        ));
        assert!(state.logged(result).is_err());

        let log = all_log_text(&base.join("logs"));
        assert!(
            log.lines().count() >= 6,
            "o log ficou vazio ou curto:\n{log}"
        );
        // O que a política proíbe: caminho de PDF/pasta do usuário e a `message` da API.
        for forbidden in [
            "sigilos",
            "confidencial",
            "MENSAGEM-SECRETA",
            "/Users/pessoa",
            base.to_str().unwrap(),
            ".pdf",
        ] {
            assert!(
                !log.contains(forbidden),
                "o log contém {forbidden:?}:\n{log}"
            );
        }
        // O que a política permite: código, status e código da API.
        assert!(log.contains("apiError status=404 code=not_found"), "{log}");
        assert!(log.contains("apiError status=500 code=invalid"), "{log}");
        assert!(log.contains("projectArchived"), "{log}");
        assert!(log.contains("selectionExpired"), "{log}");
    }
}
