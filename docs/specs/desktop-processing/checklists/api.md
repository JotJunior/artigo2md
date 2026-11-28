# API Checklist: Área de processamento no app desktop (desktop-processing)

**Purpose**: qualidade dos requisitos sobre o consumo da project-api (rotas, SSE, erros, exportação em zip)
**Created**: 2026-11-28
**Feature**: [spec.md](../spec.md)

## Completude do contrato consumido

- [x] CHK001 - Cada operação da API usada pela feature tem método, caminho, corpo, sucesso e erros documentados com fonte? [Completude, Spec §Contratos; contracts/project-api-usage.md A1..A11] {auto}
- [x] CHK002 - As lacunas do que a API não expõe (listar jobs, percentual, motores instalados, retomada do SSE) estão explícitas em vez de supridas por contrato suposto? [Completude, Spec §Lacunas L-1..L-8] {auto}
- [x] CHK003 - Os campos de cada evento ao vivo (`progress`, `job_state`, `warning`) e o formato do quadro SSE estão especificados? [Completude, Spec §Contratos linhas progress/job_state/warning; data-model §LiveEvent] {auto}
- [x] CHK004 - O corpo enviado em "Tentar de novo"/"Reprocessar" está restrito a `{"engine"}` com os cinco valores aceitos? [Clareza, Spec §FR-002, §FR-025; contracts/project-api-usage.md A9] {auto}
- [x] CHK005 - O comportamento para campos desconhecidos, eventos com nome desconhecido e `data` malformado está definido? [Edge Case, Spec §Edge Cases "Evento de job desconhecido"; data-model linha do descarte] {auto}
- [x] CHK006 - As transições de estado do job, incluindo `pending → failed` por publicação não confirmada, estão documentadas? [Completude, data-model §State transitions; fonte `store/repository.py:66-72`] {auto}

## Tratamento de erros

- [x] CHK007 - Cada código de erro de cada rota (404 `not_found`/`no_result`, 409 `invalid_transition`/`active_job_exists`/`export_in_progress`, 413, 422, 503) tem reação de interface definida? [Cobertura, Spec §FR-004, §FR-012, §FR-022, §FR-023, §FR-027] {auto}
- [x] CHK008 - Códigos desconhecidos têm destino definido (mensagem genérica em português, reuso do mapeamento herdado)? [Clareza, Spec §FR-004; research Decision 14] {auto}
- [x] CHK009 - O 503 `broker_unavailable` com `job` no corpo está diferenciado de um 503 comum? [Clareza, Spec §FR-023; research Decision 8] {auto}
- [x] CHK010 - A falha parcial (uma consulta de detalhe falha, o resto continua) está especificada? [Cobertura, Spec §FR-019, US3 cenário 10] {auto}
- [x] CHK011 - A falha de gravação local do zip (disco cheio, sem permissão no destino) tem destino definido, além dos erros da API? [Cobertura, research Decision 13: falha apaga o temporário e devolve `io`; Spec §FR-027 cita só erros da API e interrupção] {auto}

## Fluxo ao vivo e reconciliação

- [x] CHK012 - "Intervalos crescentes" de reconexão estão quantificados? [Clareza, Spec §FR-008; plan §Limites: 1 s, 2 s, 4 s, 5 s [PROPOSTA]] {auto}
- [x] CHK013 - "Consultar periodicamente" o estado do consumidor está quantificado? [Clareza, Spec §FR-011; plan §Limites: 5 s [PROPOSTA]] {auto}
- [x] CHK014 - Os momentos de reconciliação pela fonte de verdade estão enumerados (abrir, reconectar, "Atualizar", após 409)? [Completude, Spec §FR-010; plan §Regras de comportamento] {auto}
- [x] CHK015 - A detecção de conexão parada (sem fim explícito do fluxo) tem critério definido? [Clareza, plan §Limites: `read_timeout` 45 s = 3× keep-alive de 15 s] {auto}
- [x] CHK016 - O limite de um fluxo por vez é consistente com o teto de 32 assinantes da API e com a troca de projeto? [Consistência, Spec §FR-009; research Decision 5] {auto}

## Exportação

- [x] CHK017 - O nome sugerido do arquivo deriva do formato real do `Content-Disposition` da API? [Rastreabilidade, Spec §FR-026; contracts/project-api-usage.md A10] {auto}
- [x] CHK018 - A integridade do download (byte a byte, `Content-Length`, sem parcial) está especificada com critério verificável? [Mensurabilidade, Spec §SC-006; research Decision 13 (conferência do `Content-Length` antes do rename)] {auto}
- [x] CHK019 - O teto de 528 MiB [PROPOSTA] no cliente (512 MiB da API + folga de 16 MiB) é aceitável para o produto, sabendo que um zip legítimo acima dele seria recusado? [Risco, research Decision 13; plan §Limites] {humano}
  - Decisão do operador (2026-11-28, repassada pela coordenadora; dec-042): o teto de 528 MiB no cliente é aceito.

## Notes

- Items `{auto}` resolvidos com a evidência citada; items `{humano}` decididos pelo operador em 2026-11-28, com a decisão anotada em cada item.
- Gate `requirement-coverage.sh` sobre a spec: 35 de 35 FRs com cenário (sem `[Gap]` adicional).
