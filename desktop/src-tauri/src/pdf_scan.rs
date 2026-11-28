//! Listagem recursiva de PDFs (FR-010, FR-045, FR-046; research Decision 5).
//!
//! Percorre com pilha explícita a partir da raiz canonizada. Itens ocultos (nome iniciado por
//! ponto) são omitidos e `.pdf` não distingue maiúsculas. Atalhos simbólicos (FR-046, decisão do
//! operador): só são seguidos quando o destino CANÔNICO é um arquivo regular `.pdf` dentro da raiz
//! canônica (comparação por componentes) e não oculto; qualquer outro atalho é ignorado e
//! contado. Atalho de pasta nunca é descido. O PDF alcançado por dois caminhos entra uma vez,
//! pelo caminho canônico.
use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

use crate::cancel::CancelToken;
use crate::error::{AppError, AppResult, ErrorCode};
use crate::paths::{canonical_root, has_extension, has_unsafe_component};

/// A cada quantos itens visitados o progresso `listing` é enviado.
pub const LISTING_PROGRESS_EVERY: u32 = 100;

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct ScanResult {
    /// Caminhos absolutos canônicos (UTF-8), em ordem estável.
    pub pdfs: Vec<PathBuf>,
    /// Atalhos não seguidos e contados (FR-046).
    pub symlinks_ignored: u32,
    /// Nomes que não são UTF-8 válido, ignorados e contados (FR-045).
    pub non_utf8_skipped: u32,
    /// Subpastas sem permissão (ou que sumiram durante a leitura): caminho relativo à raiz.
    pub inaccessible: Vec<String>,
    /// A listagem foi interrompida por um pedido de cancelamento (FR-047): `pdfs` fica vazio.
    pub cancelled: bool,
}

fn is_hidden(name: &str) -> bool {
    name.starts_with('.')
}

/// O destino canônico (relativo à raiz) tem algum componente oculto?
fn target_is_hidden(root: &Path, target: &Path) -> bool {
    target
        .strip_prefix(root)
        .map(|rel| {
            rel.components()
                .any(|c| c.as_os_str().to_str().is_some_and(is_hidden))
        })
        .unwrap_or(true)
}

/// Lista os PDFs sob `root`. `on_progress` recebe o total de PDFs achados até o momento.
pub fn scan_pdfs(root: &Path, on_progress: &mut dyn FnMut(u32)) -> AppResult<ScanResult> {
    scan_pdfs_cancellable(root, &CancelToken::new(), on_progress)
}

/// Como `scan_pdfs`, mas confere `cancel` a cada entrada visitada (FR-047). Cancelado: devolve
/// `cancelled: true` e nenhum PDF; nada é gravado nem alterado no disco.
pub fn scan_pdfs_cancellable(
    root: &Path,
    cancel: &CancelToken,
    on_progress: &mut dyn FnMut(u32),
) -> AppResult<ScanResult> {
    let root = canonical_root(root)?;
    if root.to_str().is_none() {
        return Err(AppError::new(
            ErrorCode::Io,
            "a pasta escolhida não tem caminho UTF-8",
        ));
    }
    let mut found: BTreeSet<PathBuf> = BTreeSet::new();
    let mut result = ScanResult::default();
    let mut visited: u32 = 0;
    // (pasta canônica, caminho relativo com `/`)
    let mut stack: Vec<(PathBuf, String)> = vec![(root.clone(), String::new())];
    while let Some((dir, rel)) = stack.pop() {
        let entries = match fs::read_dir(&dir) {
            Ok(entries) => entries,
            Err(e) if dir == root => return Err(AppError::from(e)),
            Err(_) => {
                result.inaccessible.push(rel);
                continue;
            }
        };
        for entry in entries {
            let Ok(entry) = entry else {
                result.inaccessible.push(rel.clone());
                continue;
            };
            if cancel.is_cancelled() {
                return Ok(ScanResult {
                    cancelled: true,
                    ..ScanResult::default()
                });
            }
            visited += 1;
            if visited.is_multiple_of(LISTING_PROGRESS_EVERY) {
                on_progress(u32::try_from(found.len()).unwrap_or(u32::MAX));
            }
            let file_name = entry.file_name();
            let Some(name) = utf8_name(&file_name, &mut result) else {
                continue;
            };
            if is_hidden(name) {
                continue;
            }
            let Ok(file_type) = entry.file_type() else {
                result.inaccessible.push(join_rel(&rel, name));
                continue;
            };
            // `dir` é canônico e `name` vem de `read_dir`: o caminho direto já é canônico.
            let path = dir.join(name);
            if file_type.is_dir() {
                stack.push((path, join_rel(&rel, name)));
            } else if file_type.is_file() {
                if has_extension(name, "pdf") {
                    found.insert(path);
                }
            } else if file_type.is_symlink() {
                match follow_symlink(&root, &path) {
                    Some(target) => {
                        found.insert(target);
                    }
                    None => result.symlinks_ignored += 1,
                }
            }
        }
    }
    on_progress(u32::try_from(found.len()).unwrap_or(u32::MAX));
    result.pdfs = found
        .into_iter()
        .filter(|p| !has_unsafe_component(p))
        .collect();
    result.inaccessible.sort();
    Ok(result)
}

/// Nome UTF-8 do item; se não for, conta em `non_utf8_skipped` (FR-045) e devolve `None`.
fn utf8_name<'a>(file_name: &'a std::ffi::OsStr, result: &mut ScanResult) -> Option<&'a str> {
    let name = file_name.to_str();
    if name.is_none() {
        result.non_utf8_skipped += 1;
    }
    name
}

fn join_rel(rel: &str, name: &str) -> String {
    if rel.is_empty() {
        name.to_string()
    } else {
        format!("{rel}/{name}")
    }
}

/// Destino canônico do atalho se ele deve ser registrado; `None` = ignorar e contar.
fn follow_symlink(root: &Path, link: &Path) -> Option<PathBuf> {
    // Atalho quebrado ou em ciclo: `canonicalize` falha.
    let target = fs::canonicalize(link).ok()?;
    // Dentro da pasta decidido sobre o caminho canônico, por componentes (`pasta2` não é `pasta`).
    if !target.starts_with(root) || target == root {
        return None;
    }
    let name = target.file_name()?.to_str()?;
    if !has_extension(name, "pdf") || target_is_hidden(root, &target) {
        return None;
    }
    // Pasta, dispositivo ou qualquer coisa que não seja arquivo regular fica de fora.
    if !fs::metadata(&target).ok()?.is_file() {
        return None;
    }
    Some(target)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::{symlink, PermissionsExt};

    fn setup() -> (tempfile::TempDir, PathBuf) {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap().join("pasta");
        fs::create_dir(&root).unwrap();
        (tmp, root)
    }

    fn touch(path: &Path) {
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, b"%PDF-1.4\n").unwrap();
    }

    fn scan(root: &Path) -> ScanResult {
        scan_pdfs(root, &mut |_| {}).unwrap()
    }

    fn names(root: &Path, r: &ScanResult) -> Vec<String> {
        r.pdfs
            .iter()
            .map(|p| p.strip_prefix(root).unwrap().to_str().unwrap().to_string())
            .collect()
    }

    #[test]
    fn hidden_items_are_omitted_and_extension_ignores_case() {
        let (_t, root) = setup();
        touch(&root.join("a.pdf"));
        touch(&root.join("B.PDF"));
        touch(&root.join("c.Pdf"));
        touch(&root.join("nota.txt"));
        touch(&root.join(".oculto.pdf"));
        touch(&root.join(".pasta-oculta/d.pdf"));
        touch(&root.join("sub/e.pdf"));
        let r = scan(&root);
        assert_eq!(names(&root, &r), ["B.PDF", "a.pdf", "c.Pdf", "sub/e.pdf"]);
        assert_eq!(r.symlinks_ignored, 0);
        assert!(r.inaccessible.is_empty());
    }

    #[test]
    fn shortcut_to_pdf_inside_is_registered_by_the_canonical_path() {
        let (_t, root) = setup();
        touch(&root.join("real/a.pdf"));
        symlink(root.join("real/a.pdf"), root.join("atalho.pdf")).unwrap();
        let r = scan(&root);
        // O atalho aponta para o mesmo arquivo: uma única entrada, pelo caminho canônico.
        assert_eq!(names(&root, &r), ["real/a.pdf"]);
        assert_eq!(r.symlinks_ignored, 0);
    }

    #[test]
    fn shortcut_only_path_registers_the_canonical_target() {
        let (_t, root) = setup();
        touch(&root.join(".store/a.pdf"));
        // destino oculto: ignorado
        symlink(root.join(".store/a.pdf"), root.join("visivel.pdf")).unwrap();
        // atalho com outro nome para um PDF visível fora do caminho direto percorrido
        touch(&root.join("alvo/b.pdf"));
        symlink(root.join("alvo/b.pdf"), root.join("apelido.pdf")).unwrap();
        let r = scan(&root);
        assert_eq!(names(&root, &r), ["alvo/b.pdf"]);
        assert_eq!(r.symlinks_ignored, 1);
    }

    #[test]
    fn shortcut_to_outside_is_not_followed_and_counted() {
        let (_t, root) = setup();
        let outside = root.parent().unwrap().join("fora");
        touch(&outside.join("x.pdf"));
        symlink(outside.join("x.pdf"), root.join("x.pdf")).unwrap();
        symlink(&outside, root.join("pasta-fora")).unwrap();
        touch(&root.join("a.pdf"));
        let r = scan(&root);
        assert_eq!(names(&root, &r), ["a.pdf"]);
        assert_eq!(r.symlinks_ignored, 2);
    }

    #[test]
    fn sibling_folder_with_same_prefix_is_outside() {
        let (_t, root) = setup();
        // `<tmp>/pasta2` compartilha o prefixo de texto de `<tmp>/pasta`.
        let sibling = root.parent().unwrap().join("pasta2");
        touch(&sibling.join("y.pdf"));
        symlink(sibling.join("y.pdf"), root.join("y.pdf")).unwrap();
        let r = scan(&root);
        assert!(r.pdfs.is_empty());
        assert_eq!(r.symlinks_ignored, 1);
        assert!(sibling
            .to_str()
            .unwrap()
            .starts_with(root.to_str().unwrap()));
    }

    #[test]
    fn broken_and_cyclic_shortcuts_are_ignored() {
        let (_t, root) = setup();
        symlink(root.join("nao-existe.pdf"), root.join("quebrado.pdf")).unwrap();
        symlink(root.join("ciclo-b.pdf"), root.join("ciclo-a.pdf")).unwrap();
        symlink(root.join("ciclo-a.pdf"), root.join("ciclo-b.pdf")).unwrap();
        let r = scan(&root);
        assert!(r.pdfs.is_empty());
        assert_eq!(r.symlinks_ignored, 3);
    }

    #[test]
    fn shortcut_to_a_folder_inside_is_not_descended() {
        let (_t, root) = setup();
        touch(&root.join("real/a.pdf"));
        symlink(root.join("real"), root.join("atalho-pasta")).unwrap();
        // atalho de pasta que aponta para um ancestral (ciclo de diretórios)
        symlink(&root, root.join("real/volta")).unwrap();
        let r = scan(&root);
        assert_eq!(names(&root, &r), ["real/a.pdf"]);
        assert_eq!(r.symlinks_ignored, 2);
    }

    #[test]
    fn shortcut_to_a_non_pdf_is_ignored() {
        let (_t, root) = setup();
        touch(&root.join("nota.txt"));
        symlink(root.join("nota.txt"), root.join("falso.pdf")).unwrap();
        let r = scan(&root);
        assert!(r.pdfs.is_empty());
        assert_eq!(r.symlinks_ignored, 1);
    }

    #[test]
    fn same_pdf_by_two_paths_is_registered_once() {
        let (_t, root) = setup();
        touch(&root.join("a/doc.pdf"));
        symlink(root.join("a/doc.pdf"), root.join("b-link.pdf")).unwrap();
        symlink(root.join("a/doc.pdf"), root.join("c-link.pdf")).unwrap();
        let r = scan(&root);
        assert_eq!(names(&root, &r), ["a/doc.pdf"]);
    }

    #[test]
    fn unreadable_subfolder_is_reported_with_its_relative_path() {
        let (_t, root) = setup();
        touch(&root.join("ok/a.pdf"));
        touch(&root.join("fechada/b.pdf"));
        fs::set_permissions(root.join("fechada"), fs::Permissions::from_mode(0o000)).unwrap();
        let privileged = fs::read_dir(root.join("fechada")).is_ok();
        let r = scan(&root);
        fs::set_permissions(root.join("fechada"), fs::Permissions::from_mode(0o755)).unwrap();
        if !privileged {
            assert_eq!(names(&root, &r), ["ok/a.pdf"]);
            assert_eq!(r.inaccessible, ["fechada"]);
        }
    }

    #[test]
    fn non_utf8_names_are_skipped_and_counted() {
        use std::ffi::OsStr;
        use std::os::unix::ffi::OsStrExt;
        let bad = OsStr::from_bytes(&[0x66, 0xff, 0x2e, 0x70, 0x64, 0x66]);
        // A lógica de decisão usa `to_str`: bytes inválidos nunca viram nome.
        assert!(bad.to_str().is_none());
        let mut counted = ScanResult::default();
        assert_eq!(utf8_name(bad, &mut counted), None);
        assert_eq!(
            utf8_name(OsStr::new("ok.pdf"), &mut counted),
            Some("ok.pdf")
        );
        assert_eq!(counted.non_utf8_skipped, 1);
        let (_t, root) = setup();
        touch(&root.join("a.pdf"));
        // Alguns sistemas de arquivos (APFS) recusam nomes que não são UTF-8; aí só a verificação
        // acima vale e o teste de varredura real não é aplicável (registrado no relatório).
        if fs::write(root.join(bad), b"%PDF").is_ok() {
            let r = scan(&root);
            assert_eq!(names(&root, &r), ["a.pdf"]);
            assert_eq!(r.non_utf8_skipped, 1);
        } else {
            eprintln!(
                "nota: o sistema de arquivos recusou nome não-UTF-8; varredura real não exercitada"
            );
        }
    }

    #[test]
    fn empty_folder_and_exact_unicode_names() {
        let (_t, root) = setup();
        let r = scan(&root);
        assert!(r.pdfs.is_empty());
        let nfc = "relat\u{f3}rio-a\u{e7}\u{e3}o.pdf";
        touch(&root.join(nfc));
        let r = scan(&root);
        let on_disk: Vec<String> = fs::read_dir(&root)
            .unwrap()
            .map(|e| e.unwrap().file_name().into_string().unwrap())
            .collect();
        assert_eq!(names(&root, &r), on_disk);
    }

    #[test]
    fn root_that_is_a_shortcut_is_canonicalized() {
        let (_t, root) = setup();
        touch(&root.join("a.pdf"));
        let link = root.parent().unwrap().join("atalho-raiz");
        symlink(&root, &link).unwrap();
        let r = scan_pdfs(&link, &mut |_| {}).unwrap();
        assert_eq!(r.pdfs, [root.join("a.pdf")]);
    }

    #[test]
    fn missing_root_is_folder_unavailable() {
        let (_t, root) = setup();
        let e = scan_pdfs(&root.join("nao-existe"), &mut |_| {}).unwrap_err();
        assert_eq!(e.code, ErrorCode::FolderUnavailable);
    }

    #[test]
    fn progress_is_reported_every_n_items() {
        let (_t, root) = setup();
        for i in 0..250 {
            touch(&root.join(format!("d{}/f{i}.pdf", i % 5)));
        }
        let mut calls = Vec::new();
        let r = scan_pdfs(&root, &mut |n| calls.push(n)).unwrap();
        assert_eq!(r.pdfs.len(), 250);
        // 250 PDFs + 5 pastas = 255 itens: 2 relatos periódicos + o final.
        assert!(calls.len() >= 3);
        assert_eq!(*calls.last().unwrap(), 250);
        assert!(calls.windows(2).all(|w| w[0] <= w[1]));
    }

    #[test]
    fn one_thousand_pdfs_in_subfolders_list_and_the_time_is_measured() {
        let (_t, root) = setup();
        for i in 0..1000 {
            touch(&root.join(format!("g{}/h{}/doc-{i}.pdf", i % 10, i % 7)));
        }
        let started = std::time::Instant::now();
        let r = scan(&root);
        let elapsed = started.elapsed();
        assert_eq!(r.pdfs.len(), 1000);
        eprintln!("MEDICAO 4.2.6: listagem de 1000 PDFs em {elapsed:?}");
    }
}
