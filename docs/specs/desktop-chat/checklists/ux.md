# UX Checklist: Aba "Assistente" no app desktop (desktop-chat)

**Purpose**: validar a qualidade dos requisitos de interface (hierarquia, estados, interacao, fluxo) da aba "Assistente". Valida o requisito escrito, nao a implementacao.
**Created**: 2026-12-08
**Feature**: [spec.md](../spec.md) | [plan.md](../plan.md)

## Estrutura e navegacao

- [x] CHK001 - A aba esta posicionada na disposicao estilo JetBrains (faixa de icones, abas, paineis, barra de status)? [Completude, Spec §FR-001; Plan "Sidebar: item Assistente em WORK"] {auto}
- [x] CHK002 - O requisito de preservar conversa selecionada, rascunho e rolagem ao trocar de aba esta definido e e mensuravel por teste? [Clareza, Spec §FR-002; Plan chat-shell.test.ts] {auto}
- [x] CHK003 - O comportamento de rolagem durante o streaming (acompanhar o fim do texto, ou parar de acompanhar quando a pessoa rola para cima) esta definido? [Gap, Spec §FR-010 so define acrescimo, nao rolagem] {auto} -> Resolvido: Decision 13 em research.md
- [x] CHK004 - A navegacao para trazer mensagens antigas (paginacao por `limit`/`offset`) tem requisito de interface (botao, rolagem infinita, indicador)? [Gap, Spec Edge Cases "Texto muito longo ou muitas mensagens"] {auto} -> Resolvido: Decision 13 em research.md
- [x] CHK005 - Estados vazios estao especificados: nenhuma conversa, nenhum projeto ativo para escolher escopo, projeto sem documentos indexados (`empty_index`)? [Gap, Spec §US1.1 assume "um projeto ativo"] {auto} -> Resolvido: Decision 13 em research.md

## Estados de interacao

- [x] CHK006 - Cada `status` de mensagem (`generating`, `completed`, `interrupted`, `error`, `incomplete`) tem estado visual distinto e mensagem em portugues? [Completude, Spec §FR-015] {auto}
- [x] CHK007 - O progresso de `tool_round` esta quantificado (texto, numero da rodada, quando aparece e some) com criterio de aceite? [Clareza, Spec §FR-011, SC-002] {auto}
- [x] CHK008 - O requisito de "Parar" define quando cancela (so por acao explicita) e o estado resultante (texto parcial, campo reabilitado)? [Completude, Spec §FR-012, US1.4] {auto}
- [x] CHK009 - O indicador de geracao na barra de status define quando liga, quando desliga e que nao tira o foco? [Clareza, Spec §FR-003; Plan "forma + texto + aria-label"] {auto}
- [x] CHK010 - A preservacao do rascunho em caso de erro esta especificada? [Completude, Spec §FR-045] {auto}
- [x] CHK011 - "Troca de conversa com o PDF aberto" tem requisito fechado (fechar ou continuar)? A spec delega a escolha ao plan e o plan nao a registra. [Ambiguity, Spec Edge Cases "PDF aberto e troca de conversa"; Plan sem decisao] {auto} -> Resolvido: Decision 14 em research.md
- [x] CHK012 - A indicacao de "geracao em segundo plano" na lista de conversas tem forma definida (icone, texto) alem de `generating`? [Ambiguity, Spec Edge Cases "Varias conversas gerando"] {auto} -> Resolvido: Decision 14 em research.md

## Citacoes, custo e propostas

- [x] CHK013 - Os tres rotulos de pagina (`page`, `range`, `unknown`) tem texto exigido e nenhuma pagina inventada? [Completude, Spec §FR-027, US2.4-2.6] {auto}
- [x] CHK014 - A diferenca visual entre citacao `verified` e `unverified` e exigida e o rotulo de `verified` e proibido de afirmar "confirmado"/"fato"? [Clareza, Spec §FR-025, FR-026, SC-004] {auto}
- [x] CHK015 - A diferenca `verified` x `unverified` nao depende so de cor (forma, texto ou icone exigido)? [Ambiguity, Spec §US2.3 diz "visualmente distinta" sem criterio] {auto} -> Resolvido: Decision 14 em research.md
- [x] CHK016 - A exibicao de custo separa valor calculado de contagens `unknown`/`unavailable`/`local_zero`, com textos "nao calculado" e "local, sem custo"? [Consistencia, Spec §FR-020, FR-021, US3.3-3.6] {auto}
- [x] CHK017 - O requisito de status do job na proposta define rotulo do momento da leitura e ausencia de polling? [Clareza, Spec §FR-032, Clarifications Q5] {auto}
- [x] CHK018 - A confirmacao de apagar conversa exige dialogo e define o texto sobre o que e apagado e o que continua? [Completude, Spec §FR-007, US6.3] {auto}

## Provedor e configuracao

- [x] CHK019 - Os caminhos de "assistente indisponivel" estao mapeados por codigo de `missing`, com orientacao para cada um? [Cobertura, Spec §FR-019, Edge Cases] {auto}
- [x] CHK020 - O requisito de Ollama indisponivel define o atalho para o guia sem baixar nem instalar nada? [Completude, Spec §FR-018, US3.1] {auto}
- [x] CHK021 - A conversa criada sem titulo e reaberta: o criterio de reconhecer "sem titulo" esta decidido? O plan o liga a uma constante testada, mas a regra de deteccao nao esta escrita como requisito. [Ambiguity, Spec "Lacunas conhecidas" 1; Plan "Riscos: Reabrir sem titulo"] {auto} -> Resolvido: Decision 14 em research.md
- [x] CHK022 - O que o app mostra quando o provedor global e trocado enquanto outra conversa esta gerando? [Gap, Spec "Lacunas" 4 (provedor e global)] {auto} -> Resolvido: Decision 13 em research.md

## Metas e priorizacao

- [x] CHK023 - As metas SC-001 e SC-003 estao quantificadas e marcadas como `[PROPOSTA]` com a validacao registrada no plan? [Mensurabilidade, Spec §SC-001, SC-003; Plan "Metas [PROPOSTA]"] {auto}
- [x] CHK024 - Ha tamanho minimo de janela e comportamento de layout (largura da lista, painel de PDF ao lado) especificados? [Gap, Spec §FR-033 diz "ao lado" sem larguras ou minimo] {auto} -> Resolvido: Decision 13 em research.md
- [ ] CHK025 - A ordem de prioridade P1..P8 reflete o apetite do operador (por exemplo, PDF so em P7 sustentando P2)? [Risco] {humano}
- [ ] CHK026 - O texto final de cada mensagem de erro em portugues (catalogo `messages.ts`) foi lido e aprovado em tom e clareza por quem usa o app? [Assumption, Plan "Catalogo unico lib/messages.ts"] {humano}

## Notes

- Itens `{auto}` ja vem resolvidos pelo agente (`[x]` com citacao, ou marcador `[Gap]`/`[Ambiguity]`).
- Itens `{humano}` ficam `[ ]` aguardando decisao do dono do produto.
- Destino dos abertos: `[Ambiguity]` (CHK011, CHK012, CHK015, CHK021) vao para `/clarify` ou decisao registrada no backlog; `[Gap]` (CHK003, CHK004, CHK005, CHK022, CHK024) viram tarefas "definir/especificar X".
