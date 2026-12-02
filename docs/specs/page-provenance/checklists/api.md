# API/Contrato/Dados Checklist: page-provenance

**Purpose**: Validar a qualidade dos requisitos de contrato (marcadores, evento da fila, consulta HTTP) e de persistência do mapa de páginas.
**Created**: 2026-12-02
**Feature**: [spec.md](../spec.md) · plano: [plan.md](../plan.md) · contratos: [contracts/](../contracts/)

## Contrato do evento e da persistência

- [x] CHK001 - O campo novo do evento `result` é opcional e a regra de versionamento (`schema_version` continua 1) está explícita? [Completude, Spec §FR-008, research Decision 8, contracts/queue-result-event.md] {auto}
- [x] CHK002 - Estão definidos os estados do mapa (`present`, `unavailable`, `none`) e as transições entre eles? [Completude, Spec §FR-010, FR-012, FR-013, data-model.md "Transições de estado do mapa"] {auto}
- [x] CHK003 - A ausência de mapa (resultado antigo ou worker anterior) é distinguida de mapa vazio, sem ambiguidade? [Clareza, Spec §FR-010, data-model.md (`page_map_status NULL` = sem mapa), contracts/http-result.md (`none`)] {auto}
- [x] CHK004 - A atomicidade e a idempotência da gravação (estado final + resultado + mapa + evento; reentrega) estão especificadas e ligadas a um mecanismo? [Completude, Spec §FR-009, research Decision 9 (chave primária e descarte de job final)] {auto}
- [x] CHK005 - A unidade dos offsets (code points Unicode, no Markdown gravado com marcadores) e a conversão para UTF-16/bytes pelos consumidores estão documentadas? [Clareza, data-model.md "Offsets em code points", contracts/http-result.md] {auto}
- [x] CHK006 - As invariantes de validação do mapa (ordem, sem sobreposição, `unknown` ⇔ `pages=[]`, páginas em `1..page_count`) são verificáveis objetivamente e atribuídas ao worker e à API? [Mensurabilidade, Spec §FR-014, data-model.md "Invariantes", contracts/queue-result-event.md "Validação na API"] {auto}
- [x] CHK007 - O requisito de leitura idêntica ao produzido (mesmas entradas, mesma ordem) define quais campos são comparados? [Clareza, Spec §FR-012, contracts/http-result.md "Comparação com o evento"] {auto}
- [x] CHK008 - O contrato do marcador define reconhecimento por expressão única, definição de "linha" e inversa exata (remoção devolve o Markdown do motor)? [Clareza, Spec §FR-001, contracts/page-markers.md "Formas", "Remoção"] {auto}
- [x] CHK009 - O caso de o Markdown do motor já conter linhas no formato do marcador tem requisito de tratamento (mapa indisponível + aviso)? [Cobertura de edge case, contracts/page-markers.md "Remoção"] {auto}
- [x] CHK010 - A exposição HTTP está restrita à consulta de resultado existente, somente leitura, sem rota nova nem mudança em `ResultSummary`? [Consistência, Spec §FR-012, contracts/http-result.md] {auto}

## Lacunas e pontos em aberto

- [x] CHK011 - O limite máximo de evento (`MAX_EVENT_BYTES` = 1 MiB) tem fonte rastreável de que o RabbitMQ da stack o aceita? [Gap, research Decision 8 "Não verificado", plan.md "Riscos" 1 e 8] {auto} — resolvido (tarefa 1.1): `max_message_size` efetivo 16777216 bytes, 1 MiB entregue (observado; research Decision 8)
- [x] CHK012 - Os limites superiores de `page_count`, `entries`, `unlocated_pages` e `warnings` estão com valores numéricos definidos? [Gap, plan.md "Notas de segurança" ("com teto" sem valor), contracts/queue-result-event.md] {auto} — resolvido (tarefa 1.2): 3000 / 9000 / 3000 / 20 (data-model.md "Limites numéricos do mapa")
- [x] CHK013 - O requisito para um worker novo publicando contra uma API anterior (evento > 16384 bytes é descartado) está decidido, e não só com alternativa listada? [Ambiguity, plan.md "Riscos" 7; Spec §FR-010 cobre apenas worker antigo + API nova] {auto} — resolvido (dec-023): API antes do worker é requisito (plan.md Riscos 7)
- [x] CHK014 - O orçamento de tempo/trabalho de `annotate` (ao estourar, mapa `unavailable`) tem valor numérico e critério de medição, já que a spec não traz requisito de desempenho para a anotação? [Gap, plan.md "Notas de segurança" (orçamento próprio), Spec §FR-013] {auto} — resolvido (tarefa 1.3): 3000000 sequências e 30 s; medição em plan.md Performance Goals e research.md Decision 5
- [x] CHK015 - Os três contratos marcados `[PROPOSTA — a validar na implementação]` têm momento e responsável de validação definidos (tarefa explícita)? [Assumption, contracts/page-markers.md, queue-result-event.md, http-result.md] {auto}
- [ ] CHK016 - O formato do marcador (`<!-- artigo2md:page=N -->`) como interface estável para `document-index` e `desktop-chat` é aceito pelo dono do produto, dado o acoplamento? [Assumption, Spec Origem (itens 12 e 14), contracts/page-markers.md] {humano}
- [ ] CHK017 - O teto de 1 MiB por evento (2,7x o pior caso medido de 2000 páginas) é adequado para o uso real de documentos longos? [Risco, research Decision 8] {humano}

## Notes

- Itens `{auto}` resolvidos contra spec/plan/research/contratos; `[x]` só com citação.
- Itens `{auto}` abertos (CHK011-CHK015): `[Gap]` vão para `/create-tasks`; `[Ambiguity]` (CHK013) vai para decisão registrada no plan.
- Itens `{humano}` ficam `[ ]` até decisão do dono do produto.
