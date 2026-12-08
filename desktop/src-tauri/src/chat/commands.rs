//! Lista fechada dos comandos Tauri do módulo `chat` (contracts/tauri-commands.md, tabela "Comandos").
//!
//! O registro em `lib.rs` usa o prefixo `chat::commands::`; cada tarefa de entrega registra o seu comando e o
//! teste confere que nada fora da lista é registrado, que a lista é a do contrato e que nenhum nome contém uma
//! palavra barrada pela guarda de nomes (`project_commands::commands_exist_only_for_the_allowed_operations`).

/// Comandos do módulo `chat`, na ordem da tabela do contrato. `assistant_*` de chave e Ollama já existentes
/// ficam em `assistant::commands` e não entram aqui (Decision 3 e Decision 9).
pub const CHAT_COMMANDS: [&str; 15] = [
    "conversation_list",
    "conversation_create",
    "conversation_get",
    "conversation_messages",
    "conversation_drop",
    "chat_send",
    "chat_stop",
    "proposal_confirm",
    "proposal_decline",
    "assistant_availability_get",
    "assistant_notice_get",
    "assistant_notice_accept",
    "assistant_provider_set",
    "document_pdf_probe",
    "document_pdf_read",
];

#[cfg(test)]
mod tests {
    use super::*;

    const FORBIDDEN_WORDS: [&str; 9] = [
        "delete",
        "remove",
        "cancel",
        "retry",
        "reprocess",
        "engine",
        "history",
        "events",
        "stream",
    ];

    fn lib_rs() -> String {
        std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/src/lib.rs")).unwrap()
    }

    /// Nomes da primeira coluna da tabela "Comandos" do contrato (linhas `| \`nome\` | ...`).
    fn contract_command_names() -> Vec<String> {
        let md = std::fs::read_to_string(concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../docs/specs/desktop-chat/contracts/tauri-commands.md"
        ))
        .unwrap();
        let start = md
            .find("## Comandos (Svelte → Rust)")
            .expect("seção Comandos");
        let section = &md[start..];
        let end = section[3..]
            .find("\n##")
            .map(|i| i + 3)
            .unwrap_or(section.len());
        section[..end]
            .lines()
            .filter_map(|line| line.strip_prefix("| `"))
            .filter_map(|rest| rest.split('`').next())
            .map(str::to_string)
            .collect()
    }

    #[test]
    fn the_closed_list_is_the_contract_table() {
        let mut from_contract = contract_command_names();
        from_contract.sort_unstable();
        let mut ours: Vec<String> = CHAT_COMMANDS.iter().map(|s| s.to_string()).collect();
        ours.sort_unstable();
        assert_eq!(ours, from_contract);
    }

    #[test]
    fn no_chat_command_name_contains_a_barred_word() {
        for name in CHAT_COMMANDS {
            for word in FORBIDDEN_WORDS {
                assert!(!name.contains(word), "{name} contém {word}");
            }
        }
    }

    #[test]
    fn registered_chat_commands_are_a_subset_of_the_closed_list() {
        let lib = lib_rs();
        let registered: Vec<&str> = lib
            .lines()
            .filter_map(|l| l.trim().strip_prefix("chat::commands::"))
            .map(|l| l.trim_end_matches(','))
            .collect();
        for name in &registered {
            assert!(
                CHAT_COMMANDS.contains(name),
                "comando fora da lista: {name}"
            );
        }
        let mut sorted = registered.clone();
        sorted.sort_unstable();
        sorted.dedup();
        assert_eq!(
            sorted.len(),
            registered.len(),
            "comando registrado duas vezes"
        );
    }

    #[test]
    fn registered_chat_lines_are_scanned_by_the_name_guard() {
        // As linhas `chat::commands::` NÃO têm exceção na guarda: um nome com palavra barrada derrubaria
        // `commands_exist_only_for_the_allowed_operations`. Aqui só se confere que a lista não traz exceção.
        let lib = lib_rs();
        for line in lib.lines().filter(|l| l.contains("chat::commands::")) {
            for word in FORBIDDEN_WORDS {
                assert!(!line.contains(word), "{line}");
            }
        }
    }
}
