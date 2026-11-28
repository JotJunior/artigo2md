//! Árvore do projeto montada no Rust (FR-022 a FR-026; research Decision 7).
//!
//! `get_project_tree` junta `GET .../sources` e `GET .../documents`: cada documento é posto sob a sua
//! fonte pelo caminho relativo ao `path` da fonte (por componentes). A interface recebe só nomes e
//! caminhos RELATIVOS, nunca o caminho absoluto de um documento. O `path` vindo da API não é confiável:
//! só é conferido no disco se for absoluto, sem componente vazio, `.` ou `..`, e ficar sob a fonte.
use std::collections::{BTreeMap, HashSet};
use std::path::{Component, Path};

use tauri::State;

use crate::api_client::ApiClient;
use crate::api_types::{DocumentStatus, Source};
use crate::error::{AppError, AppResult, ErrorCode};
use crate::paths::has_unsafe_component;
use crate::project_model::{ProjectTree, SourceNode, TreeNode, TreeNodeType};
use crate::stack::config::StackContext;
use crate::state::AppState;

const STATUS_NOT_PROCESSED: &str = "not_processed";

/// Nome do último componente de `path` (nunca o caminho absoluto inteiro).
fn last_component(path: &str) -> String {
    Path::new(path)
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_else(|| "(sem nome)".to_string())
}

/// Componentes normais de `path` relativos a `base`; `None` se `path` não está sob `base` ou traz
/// componente que não é nome (`..`, `.`).
fn relative_components(base: &str, path: &str) -> Option<Vec<String>> {
    let rel = Path::new(path).strip_prefix(Path::new(base)).ok()?;
    let mut parts = Vec::new();
    for c in rel.components() {
        match c {
            Component::Normal(n) => parts.push(n.to_str()?.to_string()),
            _ => return None,
        }
    }
    Some(parts)
}

fn is_checkable(source: &Source, document: &DocumentStatus) -> bool {
    !has_unsafe_component(Path::new(&document.path))
        && !has_unsafe_component(Path::new(&source.path))
        && relative_components(&source.path, &document.path).is_some()
}

/// Ids dos documentos cujo arquivo NÃO existe no caminho registrado (FR-025). Só confere o disco para
/// documento cujo `path` passa na regra de caminho e fica sob o `path` da fonte; erro ao consultar
/// (por exemplo, sem permissão) não marca o documento como ausente.
pub fn missing_document_ids(sources: &[Source], documents: &[DocumentStatus]) -> HashSet<i64> {
    let by_id: BTreeMap<i64, &Source> = sources.iter().map(|s| (s.id, s)).collect();
    documents
        .iter()
        .filter(|d| by_id.get(&d.source_id).is_some_and(|s| is_checkable(s, d)))
        .filter(|d| matches!(Path::new(&d.path).try_exists(), Ok(false)))
        .map(|d| d.document_id)
        .collect()
}

#[derive(Default)]
struct Trie {
    folders: BTreeMap<String, Trie>,
    documents: Vec<(String, TreeNode)>,
}

fn sort_key(name: &str) -> (String, String) {
    (name.to_lowercase(), name.to_string())
}

fn join(prefix: &str, name: &str) -> String {
    if prefix.is_empty() {
        name.to_string()
    } else {
        format!("{prefix}/{name}")
    }
}

/// Pastas antes de arquivos; nome sem diferenciar maiúsculas e, no empate, nome exato (como `fs_tree.rs`).
fn into_nodes(trie: Trie, prefix: &str) -> Vec<TreeNode> {
    let mut folders: Vec<(String, Trie)> = trie.folders.into_iter().collect();
    folders.sort_by_cached_key(|(name, _)| sort_key(name));
    let mut documents = trie.documents;
    documents.sort_by_cached_key(|(name, _)| sort_key(name));
    let mut nodes = Vec::with_capacity(folders.len() + documents.len());
    for (name, child) in folders {
        let relative_path = join(prefix, &name);
        let children = into_nodes(child, &relative_path);
        nodes.push(TreeNode {
            node_type: TreeNodeType::Folder,
            name,
            relative_path,
            children: Some(children),
            document_id: None,
            status: None,
            has_result: None,
            missing_on_disk: None,
        });
    }
    nodes.extend(documents.into_iter().map(|(_, node)| node));
    nodes
}

/// Monta a árvore. `missing` vem de `missing_document_ids`.
pub fn build_tree(
    project_id: i64,
    sources: &[Source],
    documents: &[DocumentStatus],
    missing: &HashSet<i64>,
) -> ProjectTree {
    let not_processed_count = documents
        .iter()
        .filter(|d| d.status == STATUS_NOT_PROCESSED)
        .count();
    let mut nodes = Vec::with_capacity(sources.len());
    for source in sources {
        let mut trie = Trie::default();
        for document in documents.iter().filter(|d| d.source_id == source.id) {
            // Fora da fonte (ou com componente estranho): primeiro nível, só com o nome do arquivo.
            let parts = relative_components(&source.path, &document.path)
                .filter(|p| !p.is_empty())
                .unwrap_or_else(|| vec![last_component(&document.path)]);
            let (name, folders) = parts.split_last().expect("ao menos um componente");
            let mut cursor = &mut trie;
            for folder in folders {
                cursor = cursor.folders.entry(folder.clone()).or_default();
            }
            let relative_path = join(&folders.join("/"), name);
            cursor.documents.push((
                name.clone(),
                TreeNode {
                    node_type: TreeNodeType::Document,
                    name: name.clone(),
                    relative_path,
                    children: None,
                    document_id: Some(document.document_id),
                    status: Some(document.status.clone()),
                    has_result: Some(document.last_result.is_some()),
                    missing_on_disk: Some(missing.contains(&document.document_id)),
                },
            ));
        }
        nodes.push(SourceNode {
            source_id: source.id,
            kind: source.kind.clone(),
            mode: source.mode.clone(),
            display_name: last_component(&source.path),
            can_refresh: source.kind == "folder" && source.mode == "in_place",
            children: into_nodes(trie, ""),
        });
    }
    ProjectTree {
        project_id,
        sources: nodes,
        not_processed_count: u32::try_from(not_processed_count).unwrap_or(u32::MAX),
    }
}

/// `GET .../sources` + `GET .../documents`; a conferência de disco roda em `spawn_blocking` (FR-025).
pub async fn get_project_tree_with(client: &ApiClient, project_id: u64) -> AppResult<ProjectTree> {
    let sources = client.list_sources(project_id).await?.sources;
    let documents = client.list_documents(project_id).await?.documents;
    let id = i64::try_from(project_id)
        .map_err(|_| AppError::new(ErrorCode::NotFound, "id de projeto inválido"))?;
    tauri::async_runtime::spawn_blocking(move || {
        let missing = missing_document_ids(&sources, &documents);
        build_tree(id, &sources, &documents, &missing)
    })
    .await
    .map_err(|e| AppError::new(ErrorCode::Io, e.to_string()))
}

#[tauri::command]
pub async fn get_project_tree(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
) -> Result<ProjectTree, AppError> {
    let result = match crate::project_config::client_for(&stack) {
        Ok(client) => get_project_tree_with(&client, project_id).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_http::*;
    use serde_json::json;
    use std::fs;

    fn source(id: i64, kind: &str, mode: &str, path: &str) -> Source {
        serde_json::from_value(
            json!({"id": id, "project_id": 7, "kind": kind, "mode": mode,
            "path": path, "created_at": "2026-01-01T00:00:00+00:00"}),
        )
        .unwrap()
    }

    fn document(id: i64, source_id: i64, path: &str, status: &str, result: bool) -> DocumentStatus {
        serde_json::from_value(
            json!({"document_id": id, "project_id": 7, "source_id": source_id,
            "path": path, "status": status, "latest_job_id": null, "latest_job_requested_at": null,
            "last_result": if result { json!({"job_id": 1}) } else { json!(null) }}),
        )
        .unwrap()
    }

    fn names(nodes: &[TreeNode]) -> Vec<&str> {
        nodes.iter().map(|n| n.name.as_str()).collect()
    }

    #[test]
    fn relativizes_by_components_and_orders_folders_first_ignoring_case() {
        let s = source(1, "folder", "in_place", "/dados/Artigos");
        let docs = [
            document(1, 1, "/dados/Artigos/b.pdf", "not_processed", false),
            document(2, 1, "/dados/Artigos/B.pdf", "succeeded", true),
            document(3, 1, "/dados/Artigos/a.pdf", "failed", true),
            document(4, 1, "/dados/Artigos/Zeta/x.pdf", "pending", false),
            document(5, 1, "/dados/Artigos/alfa/sub/y.pdf", "running", false),
            document(6, 1, "/dados/Artigos/alfa/z.pdf", "cancelled", false),
        ];
        let tree = build_tree(7, &[s], &docs, &HashSet::new());
        let root = &tree.sources[0];
        assert_eq!(root.display_name, "Artigos");
        assert!(root.can_refresh);
        assert_eq!(
            names(&root.children),
            ["alfa", "Zeta", "a.pdf", "B.pdf", "b.pdf"]
        );
        let alfa = &root.children[0];
        assert_eq!(alfa.relative_path, "alfa");
        assert_eq!(names(alfa.children.as_ref().unwrap()), ["sub", "z.pdf"]);
        let y = &alfa.children.as_ref().unwrap()[0]
            .children
            .as_ref()
            .unwrap()[0];
        assert_eq!(
            (y.name.as_str(), y.relative_path.as_str(), y.document_id),
            ("y.pdf", "alfa/sub/y.pdf", Some(5))
        );
        assert_eq!(y.status.as_deref(), Some("running"));
        let a = &root.children[2];
        assert_eq!((a.has_result, a.missing_on_disk), (Some(true), Some(false)));
        assert_eq!((tree.project_id, tree.not_processed_count), (7, 1));
    }

    #[test]
    fn file_source_has_the_document_at_the_first_level() {
        let s = source(2, "file", "copied", "/dados/sources/7/ensaio.pdf");
        let docs = [document(
            9,
            2,
            "/dados/sources/7/ensaio.pdf",
            "not_processed",
            false,
        )];
        let tree = build_tree(7, &[s], &docs, &HashSet::new());
        let node = &tree.sources[0];
        assert_eq!(
            (
                node.display_name.as_str(),
                node.can_refresh,
                node.mode.as_str()
            ),
            ("ensaio.pdf", false, "copied")
        );
        assert_eq!(node.children.len(), 1);
        assert_eq!(node.children[0].node_type, TreeNodeType::Document);
        assert_eq!(node.children[0].relative_path, "ensaio.pdf");
        assert!(node.children[0].children.is_none());
    }

    #[test]
    fn document_outside_the_source_goes_to_the_first_level_and_is_not_checked_on_disk() {
        let tmp = tempfile::tempdir().unwrap();
        let outside = tmp.path().join("fora/x.pdf"); // não existe
        let s = source(1, "folder", "in_place", "/dados/a");
        let docs = [
            document(1, 1, outside.to_str().unwrap(), "not_processed", false),
            document(2, 1, "/dados/a/../b.pdf", "not_processed", false),
            document(3, 1, "relativo/c.pdf", "not_processed", false),
            document(4, 1, "/dados/aa/d.pdf", "not_processed", false),
        ];
        let missing = missing_document_ids(std::slice::from_ref(&s), &docs);
        assert!(
            missing.is_empty(),
            "nada fora da regra pode ser conferido: {missing:?}"
        );
        let tree = build_tree(7, &[s], &docs, &missing);
        let children = &tree.sources[0].children;
        assert_eq!(names(children), ["b.pdf", "c.pdf", "d.pdf", "x.pdf"]);
        assert!(children
            .iter()
            .all(|n| n.missing_on_disk == Some(false) && n.relative_path == n.name));
    }

    #[test]
    fn missing_on_disk_is_set_only_for_registered_files_that_are_gone() {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap().join("pasta");
        fs::create_dir_all(root.join("sub")).unwrap();
        fs::write(root.join("a.pdf"), b"%PDF").unwrap();
        let s = source(1, "folder", "in_place", root.to_str().unwrap());
        let docs = [
            document(
                1,
                1,
                root.join("a.pdf").to_str().unwrap(),
                "succeeded",
                true,
            ),
            document(
                2,
                1,
                root.join("sub/sumiu.pdf").to_str().unwrap(),
                "failed",
                true,
            ),
        ];
        let missing = missing_document_ids(std::slice::from_ref(&s), &docs);
        assert_eq!(missing, HashSet::from([2]));
        let tree = build_tree(7, &[s], &docs, &missing);
        let sub = &tree.sources[0].children[0];
        let gone = &sub.children.as_ref().unwrap()[0];
        // O PDF continua na árvore, com o status dele, marcado como ausente (FR-025).
        assert_eq!(
            (
                gone.missing_on_disk,
                gone.status.as_deref(),
                gone.has_result
            ),
            (Some(true), Some("failed"), Some(true))
        );
    }

    #[test]
    fn unknown_status_kind_and_mode_pass_through_raw() {
        let s = source(1, "tipo_novo", "modo_novo", "/x/pasta");
        let docs = [document(1, 1, "/x/pasta/a.pdf", "estado_novo", false)];
        let tree = build_tree(7, &[s], &docs, &HashSet::new());
        let node = &tree.sources[0];
        assert_eq!(
            (node.kind.as_str(), node.mode.as_str(), node.can_refresh),
            ("tipo_novo", "modo_novo", false)
        );
        assert_eq!(node.children[0].status.as_deref(), Some("estado_novo"));
        assert_eq!(tree.not_processed_count, 0);
    }

    #[test]
    fn tree_for_the_interface_has_no_absolute_paths() {
        let s = source(1, "folder", "in_place", "/Users/pessoa/segredo/artigos");
        let docs = [document(
            1,
            1,
            "/Users/pessoa/segredo/artigos/sub/a.pdf",
            "not_processed",
            false,
        )];
        let json = serde_json::to_string(&build_tree(7, &[s], &docs, &HashSet::new())).unwrap();
        assert!(!json.contains("/Users"), "{json}");
        assert!(!json.contains("segredo"), "{json}");
    }

    #[test]
    fn get_project_tree_calls_sources_then_documents() {
        let server = TestServer::start(|req| match (req.method.as_str(), req.target.as_str()) {
            ("GET", "/v1/projects/7/sources") => ok_json(
                200,
                json!({"sources": [{"id": 1, "project_id": 7, "kind": "folder", "mode": "in_place", "path": "/x/a", "created_at": "t"}]}),
            ),
            ("GET", "/v1/projects/7/documents") => ok_json(
                200,
                json!({"documents": [{"document_id": 3, "project_id": 7, "source_id": 1, "path": "/x/a/s/p.pdf", "status": "not_processed"}]}),
            ),
            _ => error_json(404, "not_found", "x"),
        });
        let tree = run(get_project_tree_with(&server.client(), 7)).unwrap();
        assert_eq!(tree.project_id, 7);
        assert_eq!(
            tree.sources[0].children[0].children.as_ref().unwrap()[0].document_id,
            Some(3)
        );
        let targets: Vec<String> = server.requests().iter().map(|r| r.target.clone()).collect();
        assert_eq!(
            targets,
            ["/v1/projects/7/sources", "/v1/projects/7/documents"]
        );
        let down = TestServer::start(|_| error_json(503, "database_unavailable", "x"));
        assert_eq!(
            run(get_project_tree_with(&down.client(), 7))
                .unwrap_err()
                .code,
            ErrorCode::ApiError
        );
    }

    #[test]
    fn five_thousand_documents_build_the_tree_and_the_time_is_measured() {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap().join("grande");
        let s = source(1, "folder", "in_place", root.to_str().unwrap());
        let docs: Vec<DocumentStatus> = (0..5000)
            .map(|i| {
                let path = root.join(format!("g{}/h{}/doc-{i}.pdf", i % 50, i % 7));
                document(i + 1, 1, path.to_str().unwrap(), "not_processed", false)
            })
            .collect();
        let started = std::time::Instant::now();
        let missing = missing_document_ids(std::slice::from_ref(&s), &docs);
        let tree = build_tree(7, &[s], &docs, &missing);
        let elapsed = started.elapsed();
        assert_eq!(tree.not_processed_count, 5000);
        assert_eq!(missing.len(), 5000, "nenhum arquivo existe: todos ausentes");
        assert_eq!(tree.sources[0].children.len(), 50);
        eprintln!("MEDICAO 5.1.7: 5000 documentos (com 5000 try_exists) em {elapsed:?}");
    }
}
