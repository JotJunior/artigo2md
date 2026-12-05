# Feature Specification: Página de origem de cada trecho do Markdown (page-provenance)

**Feature**: `page-provenance`
**Created**: 2026-12-02
**Status**: Draft

> **Origem**: item 10 do roadmap do ciclo 2 (fonte: `docs/roadmap.md`, seção "10. page-provenance") e item 15 do escopo do briefing 2.1 (fonte: `docs/briefing.md`, linha 59: "A conversão registra a página de origem de cada trecho do Markdown, para permitir citação por página"). A feature não depende de outra do roadmap (fonte: `docs/roadmap.md`, campo `depende-de` = "-"); ela é a base das features `document-index` (item 12) e `desktop-chat` (item 14), que precisam citar documento e página (fonte: `docs/roadmap.md`, itens 12 e 14). Hoje o resultado de uma conversão guarda só o caminho do Markdown e as métricas de qualidade (fonte: `docs/roadmap.md`, "Justificativa" do item 10; `src/artigo2md/store/migrations/0001_initial.sql`, tabela `job_results`).
>
> **Escopo**: esta feature faz a conversão registrar de qual página do PDF vem cada trecho do Markdown, de duas formas complementares: marcadores de página dentro do Markdown e um mapa de páginas guardado junto do resultado. Ela não cria índice, busca, chat nem visualizador de PDF. O que cada motor informa sobre páginas não é afirmado aqui: é conferido na fonte, motor por motor, na etapa `plan` (Princípio V, `docs/constitution.md`).
>
> **Decisões de infraestrutura**: N/A explícito. A feature não agenda trabalho periódico, não criptografa dados, não consome token externo, não roda em várias réplicas e não aceita chamadas externas repetidas; a idempotência da gravação do resultado já é regida pela feature `project-api` (fonte: `docs/specs/project-api/spec.md`, cenário 7 da história de jobs) e é preservada aqui (FR-009).

## Clarifications

### Session 2026-12-02 (suposições da spec; a confirmar na etapa `clarify`)

- Q: Os números de página seguem qual convenção? → A: Contam a partir de 1, como em qualquer leitor de PDF, para que a citação "página 7" abra a mesma página que o usuário vê (política de design; padrão assumido).
- Q: O marcador de página atrapalha a leitura do Markdown? → A: Não deve; o marcador é um elemento que os renderizadores de Markdown não exibem, e o texto fora dos marcadores permanece idêntico ao de hoje (política de design; padrão assumido).
- Q: Documentos já convertidos recebem o mapa sozinhos? → A: Não; só ao serem reprocessados, como diz a descrição da feature, sem reprocessamento automático em massa (fonte: `docs/roadmap.md`, item 10).

### Session 2026-12-02 (clarify autônomo, feature-00c)

- Q: A `project-api` deve expor o mapa de páginas nesta feature, e de que forma? → A: Sim, na consulta de resultado já existente, somente leitura, com o estado do mapa (presente, indisponível, "sem mapa de páginas") e descrita no contrato da API; sem rota própria (FR-012; decisão dec-009, score 2).
- Q: Os marcadores de página aparecem sempre na saída da CLI (`convert`) e da web legada, ou só sob pedido? → A: Sempre, em todas as saídas; só o mapa guardado é exclusivo do app desktop (FR-016; decisão dec-010, score 2).
- Q: Como fica uma página cuja posição no Markdown não é conhecida? → A: Ajuste pós-plan (gate validate-documentation, onda-004): marcador só onde a posição é conhecida; segmento de várias páginas usa `pages=A-B`; página sem posição conhecida vai para `unlocated_pages` sem marcador; Princípio V prevalece sobre FR-001/SC-002 (research, Decision 7).

### Session 2026-12-02 (esclarecimentos da etapa checklist, decisões dec-023 a dec-025)

- Q: Qual a ordem de implantação entre API e worker? → A: A API (imagem da `stack/`) é atualizada antes do worker; a ordem é requisito, e o worker não degrada o mapa por conta de uma API anterior (dec-023; detalhes em `plan.md`, Riscos 7).
- Q: Um trecho ligado a `pages=A-B` que contém a página correta conta como acerto no SC-001? → A: Sim; a medição reporta também a fração de acertos exatos (dec-024).
- Q: O que vale para o MinerU, sem medição, no SC-007? → A: Registrado como "não medido", sem valor numérico (dec-025).
- Q: O que é "trecho"? → A: Ver o glossário abaixo.

## User Scenarios & Testing

### User Story 1 - Saber de qual página vem cada trecho (Priority: P1)

Quem consome o resultado de uma conversão (o usuário que cita um trecho, e as futuras features de índice e chat) precisa saber, para qualquer trecho do Markdown, de qual página do PDF ele veio, para citar "documento X, página N" e abrir o PDF no lugar certo (fonte: `docs/roadmap.md`, itens 12 e 14; `docs/briefing.md`, item 15 do escopo). O resultado passa a trazer marcadores de página dentro do Markdown e, junto dele, um mapa de páginas que liga cada trecho à sua página de origem.

**Why this priority**: É o objetivo da feature e o requisito de entrada do índice por página e das citações do assistente; sem isso as features seguintes não têm como citar página. Entrega valor sozinha: o Markdown já fica navegável por página.

**Independent Test**: Converter um PDF de teste de várias páginas, em que cada página tem um texto inconfundível e conhecido, e conferir que o Markdown tem um marcador para cada página e que o mapa liga cada trecho à página onde o texto de teste está de fato.

**Acceptance Scenarios**:

1. **Given** um PDF de teste de 5 páginas em que cada página tem um texto único e conhecido, **When** ele é convertido, **Then** cada página do PDF está coberta por um marcador (de uma página ou de um intervalo `pages=A-B`), na ordem das páginas, ou listada no mapa como sem posição conhecida; com um motor cujo sinal cobre todas as páginas há um marcador por página, e o texto único de cada página aparece depois do marcador que a cobre (cobre FR-001)
2. **Given** o mesmo PDF convertido, **When** se lê o mapa de páginas, **Then** cada trecho do Markdown aparece ligado à página em que o texto de teste está no PDF, e a ligação é a mesma que a dos marcadores (cobre FR-002)
3. **Given** um Markdown com marcadores, **When** ele é aberto num renderizador de Markdown comum, **Then** os marcadores não aparecem na leitura e o texto restante é idêntico ao que a conversão produzia antes da feature (cobre FR-001)
4. **Given** um trecho que atravessa a quebra entre duas páginas, **When** o mapa é gerado, **Then** o trecho aparece ligado às duas páginas que ele cobre, e não a só uma delas (cobre FR-002)
5. **Given** uma página do PDF sem texto aproveitável (por exemplo, uma página em branco), **When** o Markdown é gerado, **Then** quando a posição dela é conhecida (entre vizinhas localizadas) ela recebe um marcador e o mapa a indica como página sem conteúdo (`empty_page`); senão, ela é listada no mapa como sem posição conhecida; em nenhum caso a página é omitida do mapa ou recebe o conteúdo vizinho (cobre FR-001, FR-002)
6. **Given** um PDF convertido pela linha de comando (`artigo2md convert`), **When** o Markdown é gravado, **Then** ele traz os mesmos marcadores de página que o resultado do app, sem que a CLI guarde mapa (cobre FR-016)

---

### User Story 2 - Página desconhecida nunca é inventada (Priority: P1)

Quando o motor usado não informa a página de um trecho e a conversão não consegue determiná-la com evidência, o trecho fica marcado como "página desconhecida". O sistema jamais completa a lacuna com um palpite plausível, porque uma citação com página errada é pior do que uma citação sem página (fonte: `docs/constitution.md`, Princípio V: "Plausibilidade não é veracidade"; `docs/roadmap.md`, item 10).

**Why this priority**: É a regra inegociável da feature; sem ela os marcadores e o mapa não merecem confiança, e as citações do assistente herdariam o erro.

**Independent Test**: Converter um PDF de teste com um motor cujo resultado não permite determinar a página de parte do texto (ou simular essa situação com um resultado de motor sem informação de página) e conferir que os trechos sem evidência saem marcados como desconhecidos, nunca com número de página.

**Acceptance Scenarios**:

1. **Given** um trecho cuja página não pode ser determinada nem pelo motor nem pelo recurso de reserva, **When** o mapa e os marcadores são gerados, **Then** o trecho fica marcado como "página desconhecida", sem número de página (cobre FR-003)
2. **Given** um resultado em que o motor informa páginas só para parte do documento, **When** o mapa é gerado, **Then** os trechos com página informada ou reconstruída trazem o número e os demais ficam desconhecidos, sem interpolar a página a partir dos trechos vizinhos (cobre FR-003, FR-005)
3. **Given** um mapa com entradas de procedências diferentes, **When** ele é lido de volta, **Then** cada entrada diz se a página foi informada pelo motor, reconstruída pelo recurso de reserva ou é desconhecida (cobre FR-006)
4. **Given** uma informação de página vinda do motor ou do recurso de reserva que contradiz o PDF (por exemplo, um número maior que o total de páginas do arquivo), **When** o mapa é montado, **Then** a informação é descartada, o trecho fica "página desconhecida" e um aviso em português é registrado (cobre FR-003, FR-014, FR-015)

---

### User Story 3 - Todos os motores deixam a página registrada (Priority: P1)

O usuário não escolhe o motor pensando em páginas: a escolha automática e o fallback entre motores continuam como hoje (fonte: `docs/briefing.md`, item 2 do escopo). Por isso o registro de páginas funciona com o resultado de qualquer um dos quatro motores (Docling, MarkItDown, pymupdf4llm e MinerU), ainda que os motores informem coisas diferentes sobre páginas. Quando um motor não informa a página, uma reserva, que usa só o próprio PDF, completa o que for possível com evidência (fonte: `docs/roadmap.md`, item 10, que cita como exemplo o texto por página do pypdfium2).

**Why this priority**: O roteador pode terminar o job com qualquer motor; se só um deles registrasse páginas, parte dos documentos ficaria sem mapa conforme o acaso da escolha do motor.

**Independent Test**: Para cada motor disponível no ambiente de teste, converter o mesmo PDF de teste com esse motor pedido explicitamente e conferir que o resultado traz marcadores e mapa, com cada trecho na página correta ou marcado como desconhecido.

**Acceptance Scenarios**:

1. **Given** um PDF de teste e cada um dos motores Docling, MarkItDown e pymupdf4llm disponíveis, **When** o PDF é convertido pedindo cada motor, **Then** cada resultado traz marcadores e mapa de páginas, e nenhum trecho aparece em página errada (cobre FR-004, FR-005)
2. **Given** o motor MinerU instalado (opcional), **When** o PDF é convertido com ele, **Then** o resultado também traz marcadores e mapa; **When** o MinerU não está instalado, **Then** a feature não o exige e o comportamento de hoje (motor ausente fora do plano) se mantém (cobre FR-004)
3. **Given** um motor que não informa páginas, **When** a conversão termina, **Then** o recurso de reserva reconstrói a página dos trechos em que há evidência de correspondência com o texto do PDF, e o que não tem evidência fica desconhecido (cobre FR-005)
4. **Given** uma conversão em que o roteador troca de motor por qualidade ruim, **When** o job termina, **Then** o marcador e o mapa pertencem ao motor cujo resultado foi mantido, não a um motor descartado (cobre FR-004, FR-002)
5. **Given** um PDF escaneado cujo texto vem de reconhecimento óptico, **When** ele é convertido, **Then** o mapa trata o resultado como qualquer outro: página reconhecida com evidência ou desconhecida (cobre FR-004, FR-003)

---

### User Story 4 - O mapa viaja com o resultado até o banco (Priority: P2)

No app desktop, o worker converte o PDF, publica o resultado, e a `project-api` grava o resultado no banco por meio da camada de persistência (`job-store`) (fonte: `docs/specs/project-api/spec.md`, cenário 5 da história de jobs; `docs/specs/conversion-queue/spec.md`, cenário 1 da história do worker). O mapa de páginas passa a fazer parte desse caminho: o worker o produz, a API o grava junto do resultado e ele pode ser lido de volta idêntico ao gravado.

**Why this priority**: Sem guardar o mapa o benefício se perde assim que o job termina, mas o Markdown com marcadores (história 1) já tem valor sem ele; por isso vem depois das três primeiras.

**Independent Test**: Com a stack no ar, converter um PDF de teste pelo fluxo do app, consultar o resultado gravado e comparar o mapa lido com o mapa que o worker produziu.

**Acceptance Scenarios**:

1. **Given** um job concluído pelo worker, **When** o evento de resultado é publicado, **Then** ele carrega o mapa de páginas, obedecendo ao contrato versionado das mensagens (cobre FR-008)
2. **Given** um evento de resultado válido com mapa, **When** a API o consome, **Then** o mapa é gravado junto do resultado, na mesma operação atômica que grava o estado final do job, o resultado e o evento de conclusão (cobre FR-009)
3. **Given** o mesmo evento de resultado entregue duas vezes, **When** a API o consome de novo, **Then** o mapa não é duplicado e nenhum erro é registrado como falha da API (cobre FR-009)
4. **Given** o mapa gravado, **When** ele é lido de volta, **Then** é idêntico ao produzido pelo worker, na mesma ordem das entradas (cobre FR-012)
5. **Given** o worker em execução, **When** ele conclui uma conversão, **Then** continua sem abrir conexão com banco de dados e sem acessar nada fora do disco do host e do broker local (cobre FR-008)
6. **Given** um evento de resultado com mapa inconsistente (por exemplo, página fora do total do documento), **When** a API o consome, **Then** o mapa inválido não é gravado como se fosse válido, o aviso em português fica registrado, e o resultado do job em si continua gravado (cobre FR-014, FR-013)

---

### User Story 5 - Resultados antigos continuam válidos e ganham o mapa ao reprocessar (Priority: P2)

Quem já converteu documentos antes da feature não perde nada: os resultados antigos continuam legíveis, indicados como "sem mapa de páginas". Quando o usuário reprocessa um documento (pedido já existente na API, inclusive com outro motor), o novo resultado nasce com marcadores e mapa (fonte: `docs/specs/project-api/spec.md`, cenário 1 da história de reprocessamento).

**Why this priority**: Evita migração forçada e reprocessamento em massa, mas depende de a produção e a gravação do mapa (histórias 1 e 4) existirem.

**Independent Test**: Com um documento convertido antes da feature, abrir o resultado e confirmar a indicação "sem mapa"; reprocessar o documento e conferir que o novo resultado traz marcadores e mapa, enquanto o resultado do job anterior permanece intacto.

**Acceptance Scenarios**:

1. **Given** um documento cujo resultado foi gravado antes da feature, **When** o resultado é consultado, **Then** ele continua válido e é indicado como "sem mapa de páginas", sem mapa vazio que pareça completo (cobre FR-010)
2. **Given** esse documento, **When** o usuário pede o reprocessamento, **Then** um job novo é criado e seu resultado traz marcadores e mapa, e o job anterior, suas tentativas e seu resultado permanecem intactos (cobre FR-011)
3. **Given** um projeto com vários documentos antigos, **When** a feature é instalada ou o app é atualizado, **Then** nenhum reprocessamento é disparado sozinho (cobre FR-011)
4. **Given** um worker de versão anterior que publica resultado sem mapa, **When** a API consome o evento, **Then** o resultado é aceito e fica indicado como "sem mapa de páginas", sem erro (cobre FR-010)

---

### User Story 6 - A falta do mapa não derruba a conversão (Priority: P2)

A conversão continua cumprindo o seu propósito principal, que é entregar o Markdown com a melhor qualidade. Se a produção do mapa falhar por qualquer motivo, o Markdown e as métricas de qualidade são entregues do mesmo jeito, e o resultado indica que o mapa não está disponível.

**Why this priority**: Garante que a feature só acrescenta valor e nunca reduz a taxa de conversões bem-sucedidas que existe hoje.

**Independent Test**: Simular uma falha na reconstrução de páginas durante a conversão de um PDF que converteria normalmente e conferir que o job conclui, com Markdown e qualidade idênticos aos de uma conversão sem a feature e com a indicação de mapa indisponível e um aviso em português.

**Acceptance Scenarios**:

1. **Given** um PDF que converte normalmente, **When** a reconstrução de páginas falha, **Then** o job termina como concluído com o Markdown e a qualidade, o mapa fica marcado como indisponível e um aviso em português é registrado (cobre FR-013, FR-015)
2. **Given** um PDF convertido com e sem os marcadores, **When** a qualidade é avaliada, **Then** a nota, o aceite, as contagens de tabelas e os demais campos de qualidade são iguais nas duas conversões, e a escolha de motor e o fallback não mudam (cobre FR-007)
3. **Given** o conjunto de testes já existente do projeto, **When** `uv run pytest` roda sem Docker, **Then** todos os testes anteriores continuam passando (cobre FR-007, FR-017)

---

### Edge Cases

- **Trecho que atravessa duas ou mais páginas** (parágrafo longo, tabela que continua na página seguinte): o mapa o liga a todas as páginas que ele cobre, em vez de escolher uma (cobre FR-002).
- **Página sem texto** (em branco, só imagem sem texto reconhecível): quando a posição dela é conhecida (entre vizinhas localizadas), ela recebe um marcador e o mapa a indica como página sem conteúdo (`empty_page`); senão, é listada no mapa como sem posição conhecida; o conteúdo vizinho nunca é atribuído a ela (cobre FR-001, FR-002).
- **Motor informa menos páginas do que o PDF tem** (ou mais): a divergência é tratada como informação contraditória; as páginas fora do total do PDF são descartadas e o que não bate fica desconhecido (cobre FR-003, FR-014).
- **Texto repetido em várias páginas** (cabeçalho e rodapé, legenda igual): quando a correspondência com o texto do PDF é ambígua, o trecho fica desconhecido em vez de receber a primeira página que combinou (cobre FR-003, FR-005).
- **Resultado do motor reordena ou reformata o texto** (colunas, tabelas, fórmulas): sem evidência de correspondência, o trecho fica desconhecido (cobre FR-003, FR-005).
- **PDF muito longo** (centenas de páginas): o mapa cresce com o documento; a gravação não pode ser recusada só pelo tamanho do mapa de um documento dentro do uso normal do app, e o limite, se houver, é definido no `plan` com medição (cobre FR-012).
- **Reentrega do mesmo job** (reentrega do broker, worker reiniciado): o Markdown é regravado no mesmo destino com os mesmos marcadores, e o mapa não é duplicado (cobre FR-009).
- **Resultado de job cancelado que chega tarde**: continua ignorado, como hoje, e o mapa dele também (cobre FR-009).
- **Documento convertido antes da feature, nunca reprocessado**: segue sem mapa por tempo indeterminado, indicado como "sem mapa de páginas" (cobre FR-010, FR-011).
- **Markdown exportado pelo app**: a exportação entrega o conteúdo do arquivo gravado pelo worker (fonte: `docs/specs/project-api/spec.md`, cenário 4 da história de resultados), portanto os marcadores, que não aparecem na leitura, vão junto (cobre FR-001).
- **Visões do Markdown cru** (interface web legada, arquivo gravado pela CLI): mostram os marcadores como texto, como qualquer outra linha do arquivo, conforme o FR-016 já implica (cobre FR-016).

## Requirements

### Functional Requirements

- **FR-001**: O sistema MUST inserir no Markdown de cada conversão um marcador de página no início de cada página do PDF cuja posição inicial no Markdown é conhecida (informada pelo motor ou reconstruída pelo recurso de reserva), na ordem das páginas, numerando as páginas a partir de 1; um trecho que atravessa páginas MUST receber um único marcador de intervalo (`pages=A-B`); uma página sem posição conhecida MUST NOT receber marcador e MUST ser listada no mapa como sem posição conhecida, nunca com posição inventada (FR-003); o marcador MUST ser invisível na leitura renderizada e o texto fora dos marcadores MUST permanecer idêntico ao produzido hoje pelo mesmo motor.
- **FR-002**: O sistema MUST produzir, junto de cada resultado, um mapa de páginas que liga cada trecho do Markdown à sua página de origem (ou ao conjunto de páginas, quando o trecho atravessa uma quebra de página), indica as páginas sem conteúdo e coincide com os marcadores do FR-001.
- **FR-003**: O sistema MUST marcar explicitamente como "página desconhecida" todo trecho cuja página não puder ser determinada com evidência, e MUST NOT atribuir página por suposição, interpolação ou preenchimento a partir de trechos vizinhos; o mesmo vale nos marcadores e no mapa (Princípio V, `docs/constitution.md`).
- **FR-004**: O sistema MUST registrar marcadores e mapa para o resultado de cada um dos quatro motores (Docling, MarkItDown, pymupdf4llm e MinerU), inclusive quando o roteador troca de motor (o registro pertence ao resultado mantido); o que cada motor informa sobre páginas MUST ser conferido em fonte rastreável (código-fonte, documentação oficial ou execução real) na etapa `plan`, e nenhum comportamento de motor MUST ser suposto.
- **FR-005**: Quando o motor não informar a página de um trecho, o sistema MUST tentar determiná-la por um recurso de reserva que use só o próprio PDF, localmente (Princípio I), e MUST atribuir página somente quando houver evidência de correspondência entre o trecho e o texto da página; sem evidência, o trecho MUST ficar desconhecido (FR-003).
- **FR-006**: Cada entrada do mapa MUST registrar a procedência da página: informada pelo motor, reconstruída pelo recurso de reserva ou desconhecida.
- **FR-007**: Os marcadores e o mapa MUST NOT alterar a avaliação de qualidade (nota, aceite, contagens de tabelas, caracteres por página, avisos), nem a escolha de motor e o fallback; a conversão de um mesmo PDF MUST produzir as mesmas métricas com e sem a feature.
- **FR-008**: O worker MUST produzir o mapa e publicá-lo no evento de resultado, que MUST seguir o contrato versionado das mensagens (com a versão do esquema tratada conforme `docs/specs/conversion-queue/spec.md`, história do contrato); o worker MUST continuar sem abrir conexão com banco e sem acessar nada fora do disco do host e do broker local.
- **FR-009**: A `project-api` MUST gravar o mapa pela camada de persistência (`job-store`) junto do resultado, na mesma operação atômica que grava o estado final do job, o resultado e o evento de conclusão; a gravação MUST ser idempotente para o mesmo evento entregue mais de uma vez, e o resultado de job cancelado, recusado hoje, MUST continuar recusado (com o mapa).
- **FR-010**: Resultados sem mapa (gravados antes da feature, ou publicados por worker de versão anterior) MUST continuar válidos e legíveis e MUST ser indicados como "sem mapa de páginas"; o sistema MUST NOT representar a ausência de mapa como um mapa vazio ou completo.
- **FR-011**: O reprocessamento de um documento, pelo pedido já existente, MUST gerar marcadores e mapa no novo resultado, mantendo intactos o job anterior, suas tentativas e seu resultado; o sistema MUST NOT reprocessar documentos sozinho nem em massa por causa desta feature.
- **FR-012**: O mapa gravado MUST poder ser lido de volta pela camada de persistência idêntico ao produzido (mesmas entradas, mesma ordem, mesmas procedências); a `project-api` MUST expor o mapa de páginas e o estado dele (presente, indisponível ou "sem mapa de páginas") na consulta de resultado que já existe, somente leitura e descrita no contrato da API, sem rota de consulta própria para o mapa nesta feature.
- **FR-013**: Se a produção do mapa falhar, o sistema MUST concluir o job com o Markdown e a qualidade normalmente, marcar o mapa como indisponível e registrar um aviso em português; a falha do mapa MUST NOT transformar um job que concluiria em job falho.
- **FR-014**: O sistema MUST validar o mapa em dois níveis: (a) o worker, ao montar o mapa, MUST descartar por trecho a informação de página que contradiz o PDF (página fora de 1 até o total de páginas, entradas incoerentes entre si ou com os marcadores), marcar esse trecho como desconhecido (FR-003) e registrar um aviso; (b) a API MUST validar a estrutura do mapa recebido antes de gravá-lo e, se ele for inválido, MUST NOT gravá-lo, marcando o mapa como indisponível com aviso, e MUST gravar o resultado do job mesmo assim (US4, cenário 6).
- **FR-015**: Os avisos e as mensagens geradas por esta feature para o usuário MUST estar em português (Princípio III).
- **FR-016**: Os marcadores de página MUST aparecer também no Markdown da conversão pela linha de comando (`artigo2md convert`) e pela interface web legada, e o mapa guardado MUST ser exclusivo do caminho do app desktop. A emissão dos marcadores é sempre ativa em todas as saídas (app, CLI e web legada), sem opção para desligá-la, porque o texto fora dos marcadores permanece idêntico ao de hoje (FR-001).
- **FR-017**: A feature MUST ter testes automatizados, com PDFs de teste em que a página de cada texto é conhecida de antemão, que rodem em `uv run pytest` sem Docker (testes que exigem Docker ficam atrás de `ARTIGO2MD_STACK=1`); qualquer dependência nova de código MUST ter licença permissiva confirmada em fonte oficial antes da adoção, e GPL ou AGPL MUST ser rejeitada (Princípio II).
- **FR-018**: Depois de o resultado e o mapa serem gravados (a operação atômica do FR-009, já concluída), a `project-api` MAY iniciar a indexação automática do documento (feature `document-index`, FR-036 dela), e só quando o projeto tem a carga completa do índice confirmada, a indexação automática ligada (padrão), o projeto não está arquivado, o banco é de índice real e a fila de indexação existe; qualquer falha dessa etapa MUST ser registrada só pelo tipo e engolida, sem desfazer nem repetir a gravação do resultado, e o resultado recusado ou o evento duplicado não a disparam. O mapa de páginas é requisito do índice: documento "sem mapa de páginas" ou com mapa indisponível não é indexado (FR-002 da `document-index`). (fonte: `src/artigo2md/api/consumer.py:326`, `src/artigo2md/api/consumer.py:329`) [reconciled:added 2026-12-05 evidence=src/artigo2md/api/consumer.py:326]

### Glossário

- **Trecho**: uma entrada do mapa de páginas (`PageMapEntry`, [data-model.md](./data-model.md)): um bloco do Markdown entre dois marcadores de página, delimitado por `start` e `end` no texto gravado, com a página ou páginas de origem e a procedência. "Trecho" na US1 e no FR-002 tem sempre este significado.

### Key Entities

- **Marcador de página**: elemento do Markdown que indica o ponto em que uma página do PDF começa, com o número da página (a partir de 1) ou a indicação "desconhecida"; invisível na leitura renderizada.
- **Mapa de páginas**: conjunto ordenado de entradas guardado junto do resultado da conversão (um por job concluído), que liga cada trecho do Markdown à página de origem.
- **Entrada do mapa**: um trecho do Markdown (posição no texto), a página ou páginas de origem (ou "desconhecida" ou "página sem conteúdo") e a procedência (informada pelo motor, reconstruída pelo recurso de reserva ou desconhecida).
- **Resultado do job** (já existente): passa a ter o mapa associado e a indicação de estado do mapa: presente, indisponível ou "sem mapa de páginas" (resultados antigos).

## Success Criteria

### Measurable Outcomes

- **SC-001**: Em PDFs de teste em que a página de cada trecho é conhecida, 100% dos trechos que recebem número de página apontam para a página correta, para cada um dos motores disponíveis no ambiente de teste. Um trecho ligado a um intervalo (`pages=A-B`) que contém a página correta conta como acerto (esclarecimento dec-024); a medição reporta também a fração de acertos exatos (trechos ligados a uma única página, a correta). Todo trecho cuja página não é determinável com evidência sai marcado como desconhecido, e o número de páginas inventadas (atribuídas sem evidência) é zero.
- **SC-002**: Em 100% das conversões de teste concluídas, toda página do PDF aparece num marcador (de uma página ou de intervalo) ou na lista de páginas sem posição conhecida do mapa, e o mapa coincide com os marcadores; para os motores cujo sinal cobre todas as páginas (pymupdf4llm e MarkItDown no caminho de prosa, research Decisions 2, 3 e 7), o Markdown tem um marcador `page=N` por página, na ordem.
- **SC-003**: A nota de qualidade, o aceite e as contagens de tabelas de cada PDF de teste são iguais antes e depois da feature em 100% dos casos, e a suíte de testes anterior (`uv run pytest`, sem Docker) continua passando integralmente.
- **SC-004**: Nenhum job que concluiria antes da feature passa a falhar por causa do mapa: nos testes com falha simulada na produção do mapa, 100% dos jobs concluem com Markdown e qualidade e indicação de mapa indisponível.
- **SC-005**: O mapa lido de volta do banco é idêntico ao produzido pelo worker em 100% dos casos de teste, inclusive com o evento de resultado entregue duas vezes (sem duplicação).
- **SC-006**: Em 100% dos resultados gravados antes da feature, a consulta continua funcionando e os indica como "sem mapa de páginas"; após o reprocessamento de um deles, o novo resultado tem mapa e o resultado anterior segue intacto.
- **SC-007**: Para cada motor disponível no ambiente de teste, a cobertura do mapa (parcela dos trechos com página informada ou reconstruída, o resto desconhecido) é medida em PDFs de teste e registrada no `plan`, de modo que o limite do que cada motor consegue informar fique documentado com números, não suposto. Motor não instalado no ambiente de teste (hoje, o MinerU, opcional e pesado) é registrado como "não medido", sem valor numérico estimado (esclarecimento dec-025); o script de medição mede o MinerU quando o executável `mineru` 3.x estiver presente.

## Delta Requirements

**Skip**: o corpus canônico `docs/specs/current/` não existe neste projeto (nenhuma capacidade ativa registrada nele para alterar por delta); as mudanças em comportamento já entregue (resultado do job, evento de resultado, saída do Markdown) estão descritas nos FRs acima e serão reconciliadas com as specs `job-store`, `project-api` e `conversion-queue` na etapa de documentação — feature-00c, 2026-12-02
