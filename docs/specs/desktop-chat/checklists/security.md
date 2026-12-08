# Security Checklist: Aba "Assistente" no app desktop (desktop-chat)

**Purpose**: validar a qualidade dos requisitos de seguranca e privacidade (Principio I da constitution, conteudo nao confiavel, chave, PDF local). Valida o requisito escrito, nao a implementacao.
**Created**: 2026-12-08
**Feature**: [spec.md](../spec.md) | [plan.md](../plan.md) (secao "Endurecimento")

## Saida de dados da maquina (Principio I)

- [x] CHK001 - O requisito proibe enviar o arquivo ou o Markdown completo a qualquer servico e proibe telemetria? [Completude, Spec §FR-043] {auto}
- [x] CHK002 - O que sai com Claude Haiku (pergunta, historico, trechos) e o que nunca sai esta escrito de forma identica no aviso, no README e na spec? [Consistencia, Spec §FR-047, US8.1, SC-012] {auto}
- [x] CHK003 - O visualizador de PDF exige funcionar sem rede, sem copiar o arquivo, sem recurso remoto e somente leitura? [Completude, Spec §FR-034, US7.4-7.5] {auto}
- [x] CHK004 - A ausencia de requisicao de rede da interface e verificavel por guarda de rede em teste? [Mensurabilidade, Spec §SC-007, SC-011; Plan "chat-display-security.test.ts"] {auto}
- [x] CHK005 - A CSP de producao sem origem remota, sem `data:` e sem `unsafe-eval` e declarada, e o spike T-pdf nao pode afrouxa-la alem de `'self'`? [Clareza, Plan "Constraints", "Riscos: pdf.js sob a CSP"] {auto}
- [x] CHK006 - O requisito cobre que o modelo local (Ollama) e acessado so em `host.docker.internal`/loopback e nada dele sai? [Gap, Spec §US8.1 afirma "Ollama: nada sai" sem requisito de teste] {auto} -> Resolvido: Decision 16 em research.md

## Conteudo nao confiavel

- [x] CHK007 - `Message.content`, `text_delta`, `passage.text` e `reason` sao exibidos como texto simples, sem Markdown nem HTML, com links como texto? [Completude, Spec §FR-041, FR-042] {auto}
- [x] CHK008 - Ha criterio de aceite mensuravel para HTML, script, imagem remota, iframe e link no texto do modelo? [Mensurabilidade, Spec §SC-007] {auto}
- [x] CHK009 - O requisito se estende a `document_name`, `project_name` e `error.message`/`notices[].message` (tambem texto vindo de fora do app)? [Consistencia, Plan "helper unico de exibicao de texto"; Spec §FR-016] {auto}
- [x] CHK010 - Esta especificado que nomes de documento e de projeto, que a pessoa controla via arquivos, tambem passam pelo helper de texto? A spec lista so quatro campos em FR-041. [Ambiguity, Spec §FR-041 x Plan Endurecimento] {auto} -> Resolvido: Decision 16 em research.md
- [x] CHK011 - Campos e eventos desconhecidos sao ignorados sem erro, sem executar nada? [Completude, Spec §FR-014, Edge Cases] {auto}
- [x] CHK012 - Offsets de citacao (`start`/`end` em code points) tem requisito de validacao contra o texto, sem alterar o texto recebido? [Clareza, Spec §FR-023; Plan "validacao de offsets de citacao"] {auto}
- [x] CHK013 - A proposta de acao so executa apos confirmacao explicita e `reason` e tratado como texto nao confiavel? [Completude, Spec §FR-030, FR-031] {auto}

## Chave e aviso

- [x] CHK014 - A chave nunca e exibida, registrada, copiada, repetida nem gravada fora do Keychain, com falha explicita se o Keychain falhar? [Completude, Spec §FR-037, US4.2, US4.6] {auto}
- [x] CHK015 - SC-008 e mensuravel (varredura de DOM, log e IPC procurando o valor da chave)? [Mensurabilidade, Spec §SC-008; Plan chat-key-notice.test.ts] {auto}
- [x] CHK016 - O Claude Haiku so e liberado com chave entregue e aviso aceito na versao atual, com novo aceite quando a versao muda? [Completude, Spec §FR-038, FR-039, US4.4] {auto}
- [x] CHK017 - O requisito de limpar o campo da chave da memoria da interface apos salvar (valor em `type=password`, sem eco) tem criterio verificavel? O plan cita `type=password`; a spec nao. [Gap, Plan "Endurecimento"; Spec §FR-037] {auto} -> Resolvido: Decision 16 em research.md
- [x] CHK018 - Esta definido que o caminho local do PDF nunca aparece em erro, log ou mensagem da interface? O plan o exige; a spec nao tem FR equivalente. [Gap, Plan "sem path em erro/log"; Spec §FR-035] {auto} -> Resolvido: Decision 16 em research.md

## Acesso a disco e limites

- [x] CHK019 - A leitura de PDF define regras de caminho (absoluto, `.pdf`, arquivo regular, assinatura `%PDF`, simlink so com destino `.pdf`)? [Completude, research Decision 4] {auto}
- [x] CHK020 - Os limites numericos (`MAX_PDF_BYTES`, area de canvas, teto de buffer SSE, gerações simultaneas) tem valores e criterio de teste? Todos adiados para a implementacao. [Gap, Plan "Endurecimento"; research F4-F6] {auto} -> Resolvido: Decision 18 (todos os valores e criterios de teste; `MAX_PDF_BYTES` e area de canvas confirmados no spike 5.2)
- [ ] CHK021 - O requisito da dependencia `pdfjs-dist` fecha com `LICENSE` real, `npm audit` e CVEs avaliados antes de o painel de PDF ser implementado? E condicao do plan (T-licenca), nao tarefa ainda. [Gap, Spec §FR-036; Plan "PASS CONDICIONAL"] {auto}
- [x] CHK022 - O PDF malicioso (MediaBox gigante, JavaScript embutido, XFA, recurso remoto) tem requisitos de comportamento alem do que o plan lista como opcoes a conferir no spike? [Ambiguity, research F4 "nomes a conferir no spike"] {auto} -> Resolvido: Decision 16 em research.md

## Governanca de risco

- [ ] CHK023 - O apetite de risco de manter o `pdfjs-dist` (WebAssembly sob CSP, CVEs historicos) e aceitavel, ou prefere-se renderizador nativo/Quick Look? [Risco, Plan "Riscos"] {humano}
- [ ] CHK024 - O texto do aviso (o que sai e o que fica) foi lido e aprovado pelo operador? [Assumption, Spec §FR-048, "Pendencias humanas" CHK028] {humano}
- [ ] CHK025 - O operador aceita que Claude Haiku receba trechos de documentos do acervo mediante aviso, tal como a constitution (Excecao A) permite? [Assumption, constitution Principio I] {humano}

## Notes

- Itens `{auto}` ja resolvidos pelo agente; `{humano}` aguardam o operador.
- Destino: CHK010 vai para `/clarify`; CHK006, CHK017, CHK018, CHK020, CHK021, CHK022 viram tarefas (T-licenca, T-pdf e fixacao de limites).
