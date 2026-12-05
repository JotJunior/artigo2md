# Feature Specification: Índice local do acervo, por projeto (document-index)

**Feature**: `document-index`
**Created**: 2026-12-04
**Status**: Draft

> **Origem**: item 12 do roadmap do ciclo 2 (fonte: `docs/roadmap.md`, tabela "Ordem sugerida", item 12) e item 16 do escopo do briefing 2.1 (fonte: `docs/briefing.md`, linha 60: "Índice local do acervo, por projeto: trechos página a página, embeddings gerados localmente e busca híbrida (por sentido e por palavra exata) no banco do projeto, com extensão de vetores"). Depende de `page-provenance`, que entrega os marcadores de página no Markdown e o mapa de páginas guardado junto do resultado (fonte: `docs/roadmap.md`, campo `depende-de` do item 12; `docs/specs/page-provenance/spec.md`; `src/artigo2md/store/migrations/0003_page_maps.sql`, tabelas `job_results` e `job_page_maps`). É a base das features `chat-engine` (item 13), que recupera trechos para o assistente, e `desktop-chat` (item 14), que cita documento e página (fonte: `docs/roadmap.md`, itens 13 e 14).
>
> **Escopo**: esta feature cria, para cada projeto, o índice local dos documentos já convertidos: corta o Markdown em trechos página a página, gera os embeddings localmente por uma fila própria, guarda tudo no banco local do projeto e oferece a busca híbrida (por sentido e por palavra exata) com reordenação dos melhores resultados, além do status honesto, da indexação por amostra, da trava contra remoção em massa e do índice de teste isolado. Ela não cria conversas, chamada a LLM, citações no chat, tela do app desktop nem acesso externo; o Ollama não é requisito dela (o briefing o declara opcional: `docs/briefing.md`, linhas 62 e 63). Não há busca entre projetos.
>
> **Regra de veracidade (Constitution V)**: nome e licença do modelo de embeddings, do modelo de reordenação, da extensão de vetores e da imagem do banco que a contém, formatos de mensagem e rotas HTTP não são afirmados aqui. São decididos e conferidos em fonte oficial na etapa `plan` (Princípio II e V de `docs/constitution.md`; o roadmap e o briefing já registram a licença como "a confirmar no plan": `docs/briefing.md`, linha 112). O que esta spec afirma sobre o repositório vem dos arquivos citados: a stack usa hoje a imagem do banco definida em `stack/compose.yaml`, linha 11, cujo suporte à extensão de vetores o `plan` confere em fonte oficial (fonte: `stack/compose.yaml`), o mapa de páginas tem `entries` com `{start, end, pages, kind, source}` e a lista `unlocated_pages` (fonte: `src/artigo2md/store/migrations/0003_page_maps.sql`), e os workers não acessam o banco (fonte: `docs/briefing.md`, linha 90).
>
> **Decisões de infraestrutura**: a feature não agenda trabalho periódico (a indexação nasce de uma ação do usuário ou de um evento de conversão concluída, FR-006 e FR-036), não criptografa dados, não consome token externo e não roda em várias réplicas (app monousuário e local: `docs/briefing.md`, linha 27). Ficam explícitas: serialização da indexação por documento (FR-010), idempotência por (documento, resultado vigente) (FR-009), e backup N/A: o índice é derivado dos resultados de conversão e se reconstrói reindexando (FR-035), sempre sob a trava de FR-027.

## Clarifications

### Session 2026-12-04

Respostas confirmadas pelo operador nesta etapa (cinco perguntas, todas pela opção que a spec já assumia como padrão), mais uma política de design herdada da `page-provenance`.

- Q: Qual regra aciona a trava contra remoção em massa do índice (FR-027)? → A: Confirmado pelo operador: a trava aciona quando a remoção passa de 20% dos documentos indexados do projeto; com menos de 5 documentos indexados, só a remoção do índice inteiro aciona a trava.
- Q: Depois da carga completa confirmada, o documento que termina de converter entra sozinho na fila de indexação (US7 cenário 6 / FR-036)? → A: Confirmado pelo operador: sim, automaticamente, com opção de desligar isso por projeto; antes da confirmação da carga completa, o documento novo só fica apto.
- Q: O documento convertido sem mapa de páginas é indexado (FR-002/FR-016)? → A: Confirmado pelo operador: não. Documento convertido antes da `page-provenance` ("sem mapa de páginas") ou com mapa indisponível não é apto: fica fora do índice e é listado como "precisa ser reprocessado", porque indexar página a página sem mapa obrigaria a inventar a página (Princípio V).
- Q: A amostra antes da carga completa é obrigatória (FR-024/FR-026)? → A: Confirmado pelo operador: sim, inclusive quando o pedido vem direto pela API; só é dispensada em projeto com poucos documentos aptos (número menor ou igual ao da amostra padrão), caso em que a carga completa é a própria amostra.
- Q: A busca atravessa projetos e que idiomas têm qualidade garantida (FR-001/FR-019)? → A: Confirmado pelo operador: a busca fica restrita a um projeto por consulta, sem busca entre projetos, e a qualidade garantida cobre português e inglês; outros idiomas funcionam com qualidade não garantida, e isso consta do contrato.
- Q: Trecho cuja página é desconhecida entra no índice? → A: Entra e é pesquisável, mas é devolvido como "página desconhecida", sem número; a página nunca é interpolada dos vizinhos (herda FR-003 da `page-provenance`; política de design, não foi objeto de pergunta ao operador).

### Session 2026-12-04 (execução, onda-010) — decisões do operador sobre conflitos e ambiguidades dos checklists

Respostas do operador (dadas por seletor interativo; blocos block-008, block-009 e block-010; Decisão dec-044), aplicadas nas tarefas 1.1, 1.2 e 1.3. Respostas de 2026-12-05 (block-012; Decisão dec-058) aplicadas na onda-014: base da soma da janela (FR-032), documento ausente na busca (FR-031) e amostra nova depois da carga completa (FR-024).

- Q: Como auditar a exclusão de um projeto inteiro, dado que o histórico cai em cascata com o projeto (FR-028 × `0001_initial.sql:181`)? → A: Decisão do operador em 2026-12-04 (opção a): tabela de auditoria sem chave estrangeira para `projects`, fora da cascata, com o identificador do projeto, as contagens, o instante e a origem; sem nome, caminho nem conteúdo.
- Q: Qual a regra quando um pedido que cria trabalho é repetido? → A: Decisão do operador em 2026-12-04 (opção d, regra mista): carga completa, nova tentativa e reindexação em massa são idempotentes (devolvem o pedido existente); amostra nova depois de amostra concluída substitui a corrente sem descartar o que já foi indexado; amostra em curso continua recusada com 409 `invalid_transition`.
- Q: Na soma da janela da trava (FR-032), qual é a base do percentual de 20% e do piso de 5 documentos? → A: Decisão do operador em 2026-12-05 (block-012, opção B, dec-058): a base é a soma dos documentos indexados agora MAIS os removidos na janela de 24 h (o total que o projeto tinha antes das remoções da janela). Vários pedidos pequenos valem o mesmo que um pedido único do mesmo tamanho.
- Q: O documento marcado como ausente (`absent`) aparece na busca? → A: Decisão do operador em 2026-12-05 (dec-058): sim, os trechos continuam aparecendo, e o resultado indica que o documento está ausente (mesmo critério dos trechos desatualizados, FR-035).
- Q: Uma amostra nova pedida depois da carga completa substitui a corrente? → A: Confirmado pelo operador em 2026-12-05 (dec-058): sim, aceita e substitui a amostra corrente sem descartar o que já está indexado, igual ao caso antes da carga completa.
- Q: Em projeto arquivado, apagar o índice e excluir o projeto são permitidos? → A: Decisão do operador em 2026-12-04 (opção a): `DELETE /index` e `DELETE /projects/{id}` são permitidos em projeto arquivado, sempre sob a trava contra remoção em massa.

## User Scenarios & Testing

### User Story 1 - Indexar os documentos de um projeto, página a página (Priority: P1)

O usuário tem um projeto com PDFs já convertidos e quer que o conteúdo fique pesquisável sem sair do computador. O sistema corta o Markdown de cada documento apto em trechos que respeitam as páginas do PDF, gera os embeddings localmente por uma fila própria e guarda os trechos, com documento, página e posição, no índice do projeto.

**Why this priority**: É a base de tudo: sem trechos por página e embeddings guardados não existe busca, nem citação por página nas features seguintes (fonte: `docs/roadmap.md`, itens 13 e 14). Entrega valor sozinha: um documento indexado pode ser verificado trecho a trecho.

**Independent Test**: Converter um PDF de teste de 5 páginas, em que cada página tem um texto único e conhecido, indexar o documento com um gerador de embeddings falso e determinístico e conferir, trecho a trecho, a página, a posição e a presença do vetor.

**Acceptance Scenarios**:

1. **Given** um documento apto cujo mapa liga os trechos às páginas 1 a 5, **When** ele é indexado, **Then** cada trecho do índice pertence a uma única entrada do mapa, nunca atravessa a fronteira de uma página conhecida e traz documento, página e posição no Markdown (cobre FR-003, FR-004)
2. **Given** uma entrada do mapa ligada a um intervalo de páginas (`pages=A-B`) e outra com página desconhecida, **When** o documento é indexado, **Then** o trecho da primeira traz o intervalo como origem, o da segunda fica "página desconhecida" sem número, e nenhuma página é interpolada (cobre FR-003, FR-004)
3. **Given** um documento apto, **When** a indexação é pedida, **Then** os embeddings são pedidos por uma fila própria do broker local, distinta da fila de conversão, e o processo que os gera não abre conexão com o banco: quem grava os trechos e os vetores é a API (cobre FR-005, FR-006)
4. **Given** uma máquina sem Ollama instalado e sem rede, com os modelos já baixados, **When** um documento é indexado, **Then** a indexação conclui normalmente (cobre FR-007, FR-040)
5. **Given** um documento convertido antes da `page-provenance`, sem mapa de páginas, **When** o usuário tenta indexar o projeto, **Then** esse documento não é indexado, é listado como "precisa ser reprocessado" com o motivo em português, e os demais documentos aptos são indexados (cobre FR-002)
6. **Given** o mesmo documento indexado duas vezes, ou o mesmo evento de resultado de embeddings entregue duas vezes, **When** a segunda execução termina, **Then** o índice tem exatamente os mesmos trechos, sem duplicata (cobre FR-009)
7. **Given** dois pedidos de indexação simultâneos para o mesmo documento, **When** ambos são aceitos, **Then** só uma execução por vez altera esse documento e o resultado final é o mesmo de uma execução única (cobre FR-010)

---

### User Story 2 - Buscar no acervo por sentido e por palavra exata (Priority: P1)

O usuário (e, mais tarde, o assistente) faz uma pergunta ou digita um termo e recebe os melhores trechos do projeto, cada um com documento e página. A busca combina o que tem sentido parecido com o que contém a palavra exata (uma sigla, o número de uma tabela, um nome próprio, uma dose) e reordena os melhores resultados para colocar o mais relevante no topo.

**Why this priority**: É o motivo do índice (fonte: `docs/briefing.md`, item 16 do escopo) e a entrada do `chat-engine`. Só a busca por sentido perde siglas e números; só a textual perde paráfrases; as duas juntas são o requisito do operador.

**Independent Test**: Num projeto de teste com um conjunto de consultas de referência (documento e página de resposta conhecidos), medir se a página correta aparece entre os primeiros resultados com a busca híbrida e com cada parte isolada.

**Acceptance Scenarios**:

1. **Given** um projeto indexado em que uma sigla rara aparece só numa página, **When** o usuário busca essa sigla, **Then** o trecho dessa página aparece entre os primeiros resultados, e o resultado indica que o acerto veio da palavra exata (cobre FR-011, FR-013, FR-014)
2. **Given** um trecho que responde à pergunta com outras palavras (paráfrase), **When** o usuário faz a pergunta, **Then** o trecho aparece entre os primeiros resultados, e o resultado indica que o acerto veio do sentido (cobre FR-011, FR-014)
3. **Given** uma lista combinada de resultados, **When** a reordenação é aplicada, **Then** só os melhores N da lista combinada são reordenados, a ordem final reflete a reordenação, e cada resultado informa se passou por ela (cobre FR-012, FR-014)
4. **Given** um projeto com dois documentos e outro projeto com um terceiro documento, **When** o usuário busca no primeiro projeto um termo que só existe no terceiro documento, **Then** nenhum resultado vem do outro projeto (cobre FR-001)
5. **Given** um projeto em que só parte dos documentos aptos está indexada, **When** o usuário busca, **Then** a resposta informa a cobertura ("X de Y documentos aptos indexados") em vez de se apresentar como busca completa (cobre FR-016)
6. **Given** o processo de embeddings parado e a consulta por sentido impossível, **When** o usuário busca, **Then** a resposta traz só os resultados da palavra exata, com um aviso explícito em português de que a parte por sentido não rodou, e nunca simula resultados por sentido (cobre FR-017)
7. **Given** um reordenador indisponível, **When** o usuário busca, **Then** a resposta traz a ordem combinada, marcada como "sem reordenação" (cobre FR-012, FR-017)
8. **Given** uma consulta vazia ou longa demais, **When** ela é enviada, **Then** é recusada com mensagem em português, e uma consulta com aspas, barras ou comandos de banco é tratada como texto comum (cobre FR-018)
9. **Given** o termo digitado com ou sem acento e com maiúsculas diferentes, **When** a busca roda, **Then** o trecho com a palavra exata é encontrado nas duas formas, e uma frase entre aspas só casa com a frase na ordem dada (cobre FR-019)

---

### User Story 3 - Status honesto do índice na API (Priority: P1)

O usuário (e o app, em feature futura) precisa saber, a qualquer momento, quantos documentos do projeto estão aptos, quantos já estão indexados, quantos falharam e por quê, sem números otimistas. O status é lido do que está de fato gravado.

**Why this priority**: O roadmap pede "status honesto (aptos × indexados)" (fonte: `docs/roadmap.md`, item 12) e o projeto Biblioteca registrou o risco de o assistente afirmar dados que não existem (fonte: `docs/briefing.md`, seção 8). Um índice parcial apresentado como completo faz o assistente afirmar "não está no acervo" quando está.

**Independent Test**: Indexar um projeto de teste com um documento sem mapa, um documento que falha de propósito e os demais normais, e conferir as contagens, os motivos e a soma.

**Acceptance Scenarios**:

1. **Given** um projeto com 6 documentos (3 indexados, 1 falho, 1 em andamento, 1 sem mapa), **When** o status é consultado, **Then** a API informa aptos = 5, indexados = 3, falhos = 1, em andamento = 1 e não aptos = 1 com o motivo, e cada documento aparece em exatamente uma categoria (cobre FR-020)
2. **Given** um documento cuja indexação foi interrompida no meio (processo morto após gravar parte dos trechos), **When** o status é consultado, **Then** o documento não conta como indexado, e a contagem reflete o que está gravado, não um contador de memória (cobre FR-021)
3. **Given** um documento falho, **When** o status é consultado, **Then** ele traz o motivo em português, o instante e o número de tentativas, sem texto bruto de erro de driver nem conteúdo do documento (cobre FR-022, FR-040)
4. **Given** um documento falho, **When** o usuário pede nova tentativa só dele, ou de todos os falhos, **Then** só esses documentos são reprocessados, e a falha de um não impede os demais de concluir (cobre FR-023)
5. **Given** uma indexação em curso, **When** o usuário consulta o progresso, **Then** recebe a contagem de documentos concluídos sobre o total previsto, e o início, o fim e a falha de cada documento ficam no histórico do projeto (cobre FR-022)
6. **Given** a API reiniciada no meio de uma indexação, **When** ela volta, **Then** o status reflete o estado gravado e as mensagens pendentes são consumidas sem duplicar trechos (cobre FR-021, FR-009)
7. **Given** uma nova tentativa (`retry`) de documentos falhos ainda em curso, **When** o mesmo pedido é repetido, **Then** a API devolve o pedido existente (mesmo identificador), sem abrir execução nova nem contar tentativa a mais (cobre FR-009, FR-010, FR-023; decisão do operador em 2026-12-04, block-009)

---

### User Story 4 - Indexar uma amostra antes da carga completa (Priority: P2)

Antes de gastar tempo e espaço com todos os PDFs, o usuário indexa uma amostra pequena e variada, vê o que foi medido (tempo, espaço, falhas), testa algumas buscas e só então confirma a carga completa.

**Why this priority**: Evita descobrir depois de horas que o modelo escolhido não serve para o acervo ou que o computador não aguenta; o texto do operador exige a amostra antes da carga completa. Vem depois de indexar e buscar porque depende das duas.

**Independent Test**: Num projeto de teste com 20 documentos aptos, indexar uma amostra de 3, conferir a estimativa, tentar a carga completa sem confirmar (recusada) e depois confirmar.

**Acceptance Scenarios**:

1. **Given** um projeto com documentos aptos e nenhuma indexação, **When** o usuário pede a amostra, **Then** o sistema propõe uma amostra pequena e variada (por tamanho e motor de conversão), o usuário pode trocar os documentos, e só eles são indexados (cobre FR-024)
2. **Given** a amostra concluída, **When** o usuário consulta o resultado dela, **Then** vê tempo e espaço medidos, falhas, e uma projeção da carga completa rotulada como estimativa derivada do medido, e pode fazer buscas de teste sobre a amostra (cobre FR-025)
3. **Given** a amostra concluída e nenhuma confirmação, **When** o usuário (ou um cliente da API) pede a carga completa sem confirmar, **Then** o pedido é recusado e nenhum documento além da amostra é indexado (cobre FR-025, FR-026)
4. **Given** a amostra concluída, **When** o usuário confirma a carga completa, **Then** os documentos da amostra continuam indexados e não são reindexados, e os demais aptos entram na fila (cobre FR-026)
5. **Given** um projeto cujo número de documentos aptos é menor ou igual ao da amostra padrão, **When** o usuário pede a indexação, **Then** a amostra é a própria carga completa, sem etapa extra de confirmação além da do pedido (cobre FR-024)
6. **Given** uma amostra em que boa parte dos documentos falhou, **When** o usuário consulta o resultado, **Then** a taxa de falha aparece em destaque antes da pergunta de confirmação (cobre FR-025)
7. **Given** uma amostra concluída e ainda sem confirmação da carga completa, **When** o usuário pede uma amostra nova, **Then** a nova amostra substitui a corrente, e os documentos já indexados continuam indexados, sem descarte (cobre FR-009, FR-024, FR-026; decisão do operador em 2026-12-04, block-009)
8. **Given** a carga completa já confirmada ou em curso, **When** o pedido de carga completa é repetido com os mesmos dados, **Then** a API devolve o mesmo pedido (mesmo identificador), sem indexar nada a mais (cobre FR-010, FR-026; decisão do operador em 2026-12-04, block-009)
9. **Given** uma amostra ainda em curso, **When** o usuário pede outra amostra, **Then** o pedido é recusado com 409 `invalid_transition` e a amostra em curso segue (cobre FR-010, FR-024; decisão do operador em 2026-12-04, block-009)

---

### User Story 5 - Trava contra remoção em massa (Priority: P2)

O usuário não deve perder horas de indexação por um clique errado, por uma pasta temporariamente vazia ou por um script que apaga demais. Operações que removeriam muito do índice exigem confirmação explícita que mostra o tamanho da perda.

**Why this priority**: Pedido explícito do operador. O índice é reconstruível, mas a um custo alto de tempo; a trava protege esse investimento. É P2 porque a feature já entrega valor sem ela, mas não deve ir a uso real sem ela.

**Independent Test**: Num projeto de teste com 20 documentos indexados, tentar apagar o índice sem confirmação (recusada, nada apagado), tentar com confirmação e conferir a remoção; repetir com remoções pequenas em sequência.

**Acceptance Scenarios**:

1. **Given** um projeto com 20 documentos indexados, **When** alguém pede apagar o índice do projeto sem confirmação, **Then** o pedido é recusado com mensagem em português que informa quantos documentos e trechos seriam removidos, e nada é apagado (cobre FR-027, FR-028)
2. **Given** a mesma recusa, **When** o usuário confirma informando a contagem apresentada, **Then** a remoção ocorre e fica registrada no histórico com a contagem (cobre FR-028, FR-030)
3. **Given** a contagem que mudou entre a recusa e a confirmação (um documento a mais foi indexado), **When** a confirmação antiga é usada, **Then** ela é recusada e o sistema pede uma nova, com a contagem atual (cobre FR-029)
4. **Given** uma pasta indicada que ficou vazia ou inacessível, de modo que a lista de documentos do projeto encolhe de repente, **When** o sistema recebe essa lista, **Then** o índice dos documentos que sumiram da lista não é apagado automaticamente: os documentos ficam marcados como ausentes e a remoção definitiva passa pela trava (cobre FR-027, FR-031)
5. **Given** vários pedidos pequenos de remoção em sequência, cada um abaixo do limite, **When** o acumulado na janela de tempo passa do limite, **Then** o pedido que o ultrapassa exige confirmação, medido sobre o total que o projeto tinha antes das remoções da janela (indexados agora mais removidos na janela), de modo que vários pedidos pequenos valem o mesmo que um pedido único do mesmo tamanho (cobre FR-032; decisão do operador em 2026-12-05, block-012, opção B)
6. **Given** a exclusão de um projeto com índice, **When** ela é pedida, **Then** a remoção do índice em cascata passa pela mesma trava e informa o tamanho do índice que será perdido (cobre FR-027, FR-031)
7. **Given** o reprocessamento de um único documento, que substitui só os trechos dele, **When** ele termina, **Then** a trava não é acionada, porque a remoção é pequena (cobre FR-027)
8. **Given** um projeto com 4 documentos indexados (abaixo do piso de 5), **When** é pedida a remoção de 1 documento e, em outro pedido, a remoção do índice inteiro, **Then** a primeira não aciona a trava e a segunda exige confirmação explícita (cobre FR-027)
9. **Given** a exclusão confirmada de um projeto com índice, **When** a exclusão termina e o histórico do projeto cai junto com ele, **Then** continua existindo um registro de auditoria fora da cascata, com o identificador do projeto, as contagens de documentos e de trechos, o instante e a origem, sem nome, caminho nem conteúdo (cobre FR-028; decisão do operador em 2026-12-04, block-008)
10. **Given** uma reindexação em massa já em curso, **When** o mesmo pedido de reindexação é repetido, **Then** a API devolve o pedido existente (mesmo identificador), sem pedir nova confirmação nem consumir outro token (cobre FR-010, FR-027, FR-031; decisão do operador em 2026-12-04, block-009)
11. **Given** um projeto arquivado com índice, **When** o usuário pede apagar o índice, **Then** o pedido é permitido e passa pela mesma trava: sem confirmação é recusado com a contagem, com confirmação válida remove (cobre FR-027, FR-035; decisão do operador em 2026-12-04, block-010)
12. **Given** um projeto arquivado com índice, **When** o usuário pede a exclusão do projeto, **Then** o pedido é permitido e passa pela mesma trava, e as demais escritas do índice (indexar, tentar de novo, reindexar, alterar configurações) continuam recusadas com 409 `project_archived` (cobre FR-027, FR-031, FR-035; decisão do operador em 2026-12-04, block-010)

---

### User Story 6 - Índice de teste isolado do índice real (Priority: P2)

Quem desenvolve e testa a feature (e o próprio usuário, ao experimentar modelos) roda ingestões, buscas e limpezas em um índice de teste que nunca toca o índice real do projeto.

**Why this priority**: Pedido explícito do operador. Sem isolamento, um teste de limpeza pode apagar o índice real do usuário. É P2 pela mesma razão da trava: não bloqueia o valor funcional, mas é condição para testar com segurança.

**Independent Test**: Rodar a suíte de integração apontando para o índice de teste com o índice real populado, e conferir que o real não mudou; tentar apontar os testes para o índice real e conferir a recusa.

**Acceptance Scenarios**:

1. **Given** um índice real populado e um índice de teste vazio, **When** a suíte de integração roda, **Then** o índice real tem, depois dela, as mesmas contagens e a mesma impressão digital de conteúdo de antes (cobre FR-033)
2. **Given** a configuração de teste apontando para o índice real, **When** a suíte tenta iniciar, **Then** ela recusa com mensagem em português e nada é lido nem escrito (cobre FR-033)
3. **Given** a operação de limpeza usada nos testes, **When** ela é chamada contra um índice que não está marcado como de teste, **Then** ela recusa (cobre FR-033)
4. **Given** a API em uso normal, **When** alguém tenta selecionar o índice de teste como índice de um projeto real, **Then** a seleção é recusada (cobre FR-033)
5. **Given** os testes que não precisam de Docker, **When** `uv run pytest` roda, **Then** passam sem banco nem broker, usando um gerador de embeddings falso e determinístico; os que exigem a stack ficam atrás de `ARTIGO2MD_STACK=1` (cobre FR-034)

---

### User Story 7 - O índice acompanha o ciclo de vida do acervo (Priority: P2)

Reprocessar um documento, trocar o modelo, excluir um documento, arquivar um projeto ou subir a stack com outra imagem de banco não pode deixar o índice mentindo nem destruir dados do usuário.

**Why this priority**: O acervo muda o tempo todo; sem essa história o índice envelhece e passa a citar páginas de resultados que não valem mais. A troca da imagem do banco, necessária para a extensão de vetores, é o risco de perda de dados da feature.

**Independent Test**: Reprocessar um documento indexado e conferir o estado "desatualizado" e a reindexação; trocar o modelo registrado e conferir que nenhum vetor de modelo antigo é misturado; atualizar a stack com dados existentes e conferir que nada se perdeu.

**Acceptance Scenarios**:

1. **Given** um documento indexado, **When** ele é reprocessado e gera um resultado novo, **Then** ele passa a "desatualizado", os trechos antigos continuam pesquisáveis marcados como desatualizados até a reindexação, e a substituição pelos novos acontece de uma vez, sem a busca ver metade de cada (cobre FR-009, FR-035)
2. **Given** a troca do modelo de embeddings registrado, **When** o sistema detecta a diferença, **Then** os documentos indexados com o modelo anterior passam a "desatualizados", a busca por sentido não mistura vetores de modelos diferentes, e a reindexação em massa passa pela trava (cobre FR-008, FR-027)
3. **Given** uma stack com projetos, documentos e resultados já gravados, **When** a imagem do banco é trocada pela que contém a extensão de vetores, **Then** nenhum dado existente se perde, e a extensão é habilitada por migração versionada (cobre FR-037)
4. **Given** um documento excluído do projeto, **When** a exclusão termina, **Then** os trechos dele saem do índice e deixam de aparecer na busca (cobre FR-035)
5. **Given** um projeto arquivado, **When** o usuário o desarquiva, **Then** o índice está como estava; enquanto arquivado, nada é indexado (cobre FR-035)
6. **Given** um projeto com a carga completa confirmada, **When** um documento novo termina a conversão, **Then** ele entra sozinho na fila de indexação, a menos que o usuário tenha desligado a indexação automática desse projeto; antes da confirmação da carga completa, o documento novo só fica apto (cobre FR-036)

---

### Edge Cases

- **Documento sem nenhum texto aproveitável** (PDF só de imagem, páginas em branco com `empty_page` no mapa): o documento é apto e indexado com zero ou poucos trechos, aparece como indexado "sem conteúdo pesquisável" no status, nunca como falho nem como indexado cheio (cobre FR-003, FR-021).
- **Trecho maior que o limite do modelo de embeddings**: é dividido em subtrechos da mesma página, sem cortar no meio de uma palavra; o limite vem do modelo escolhido no `plan` (cobre FR-003).
- **Tabela ou fórmula que ocupa várias páginas**: o trecho carrega o intervalo de páginas do mapa; ele não é dividido em páginas por palpite (cobre FR-003, FR-004).
- **Texto repetido em muitas páginas** (cabeçalho, rodapé): cada trecho mantém a própria página; a busca pode devolver várias páginas iguais, e cada uma é uma citação correta (cobre FR-004, FR-014).
- **Mapa com entradas fora do total de páginas** (já tratado pela `page-provenance`): entradas inválidas não são indexadas com número de página; o trecho fica "página desconhecida" (cobre FR-003).
- **Processo de embeddings morre no meio de um documento**: a mensagem volta à fila, o documento não conta como indexado, e a reentrega termina a indexação sem duplicar trechos (cobre FR-006, FR-009, FR-021).
- **Mensagem que falha sempre** (documento que quebra o gerador): após as tentativas configuradas vai para a fila de mensagens mortas, o documento fica falho com motivo em português, e os outros documentos seguem (cobre FR-006, FR-023).
- **Pouca RAM livre** quando há conversões em andamento: o gerador de embeddings segue a mesma proteção de memória do worker de conversão e adia o trabalho em vez de derrubar a máquina (cobre FR-043).
- **Consulta antes de qualquer indexação**: devolve zero resultados com a cobertura "0 de Y documentos aptos indexados", nunca erro genérico (cobre FR-016).
- **Consulta com termos só em outro idioma do acervo**: a busca por sentido pode achar, a por palavra exata não; cada resultado informa de onde veio o acerto (cobre FR-014, FR-019).
- **Disco cheio durante a indexação**: o documento fica falho com motivo em português, sem deixar meio trecho gravado como se estivesse indexado (cobre FR-021).
- **Dois projetos com documentos de mesmo nome**: o índice usa o identificador do documento no projeto, nunca o nome de arquivo (cobre FR-001).
- **Confirmação de remoção reutilizada** (a mesma confirmação enviada duas vezes): vale uma vez só (cobre FR-029).
- **Usuário que nunca confirma a carga completa**: a amostra permanece como índice do projeto, pesquisável, com a cobertura baixa informada (cobre FR-016, FR-025).
- **Troca de imagem do banco que falha** (imagem indisponível, volume incompatível): a stack não sobe com dados parcialmente migrados, os dados originais ficam intactos e a mensagem em português diz o que fazer (cobre FR-037).

## Requirements

### Functional Requirements

**Índice e indexação**

- **FR-001**: O sistema MUST manter um índice por projeto: todo trecho pertence a um projeto e a um documento dele, cada consulta de busca MUST ser restrita a um único projeto (não há busca entre projetos) e MUST NOT devolver trecho de outro projeto, e a identificação do documento no índice usa o identificador do documento e nunca o nome do arquivo.
- **FR-002**: O sistema MUST considerar apto a indexar o documento que tenha resultado de conversão vigente concluído, Markdown legível e mapa de páginas presente; o documento sem mapa de páginas ("sem mapa de páginas" ou mapa indisponível, conforme `page-provenance`) MUST NOT ser indexado, MUST ser listado como "precisa ser reprocessado" com o motivo em português, e nenhuma página MUST ser inventada para ele (Princípio V).
- **FR-003**: O sistema MUST cortar o Markdown do resultado vigente em trechos página a página: cada trecho pertence a uma única entrada do mapa de páginas e MUST NOT atravessar a fronteira de uma página conhecida; entrada ligada a um intervalo de páginas gera trechos com o intervalo como origem; entrada de página desconhecida gera trechos "página desconhecida" (indexados e pesquisáveis, sem número); trecho acima do limite do modelo de embeddings é dividido em subtrechos da mesma página.
- **FR-004**: Cada trecho MUST guardar o documento, o resultado de conversão de que veio, a página, o intervalo de páginas ou a marca "página desconhecida", a posição inicial e final no Markdown gravado (em code points, a mesma unidade do mapa de páginas: fonte `docs/specs/page-provenance/spec.md`) e o texto; a página de um trecho MUST ser exatamente a do mapa, sem interpolar a partir de vizinhos.
- **FR-005**: O sistema MUST gerar os embeddings localmente, no computador do usuário, sem enviar nenhum trecho ou documento a serviço externo e sem depender do Ollama (que é opcional), de acordo com o Princípio I.
- **FR-006**: O sistema MUST gerar os embeddings por uma fila própria do broker local da stack, distinta da fila de conversão, com tentativas limitadas, atraso entre tentativas e fila de mensagens mortas, e com contrato de mensagens JSON versionado (mesma disciplina da `conversion-queue`: fonte `docs/specs/conversion-queue/spec.md`); o processo que gera os embeddings MUST NOT abrir conexão com o banco, e a gravação dos trechos e dos vetores é da API (fonte: `docs/briefing.md`, linha 90).
- **FR-007**: O modelo de embeddings e a forma de execução (por exemplo, no worker nativo, com aceleração da GPU Apple, ou em outro lugar) MUST ser decididos no `plan` com fonte rastreável, com a licença do modelo confirmada em fonte oficial e permissiva (Princípio II); sem modelo com licença verificável, a decisão MUST ir a bloqueio humano.
- **FR-008**: O índice MUST registrar, por vetor ou por lote, o modelo de embeddings e a dimensão usados; a busca por sentido MUST comparar só vetores do mesmo modelo, e a mudança do modelo registrado MUST marcar os documentos indexados com o modelo anterior como desatualizados, sem misturar vetores de modelos diferentes numa consulta.
- **FR-009**: A indexação MUST ser idempotente por (documento, resultado vigente): repetir o pedido, reentregar a mensagem ou repetir o evento de resultado dos embeddings MUST NOT duplicar trechos nem gerar erro tratado como falha do documento; a substituição dos trechos de um documento (reindexação) MUST ocorrer de forma atômica, de modo que uma busca nunca veja metade dos trechos antigos e metade dos novos.
- **FR-010**: O sistema MUST serializar a indexação por documento: no máximo uma execução por vez altera os trechos de um mesmo documento, e dois pedidos simultâneos produzem o mesmo resultado final de um só.
**Busca**

- **FR-011**: O sistema MUST oferecer busca híbrida por projeto: a busca por sentido (sobre os embeddings) e a busca por palavra exata (busca textual do próprio banco) MUST rodar sobre o mesmo conjunto de trechos do projeto e ter seus resultados combinados num único ranking.
- **FR-012**: O sistema MUST reordenar os melhores N resultados do ranking combinado com um modelo local de reordenação (modelo e licença decididos e confirmados no `plan`, Princípios II e V; N configurável); quando o reordenador não estiver disponível, a busca MUST devolver a ordem combinada com a indicação "sem reordenação", nunca fingir que reordenou.
- **FR-013**: A busca MUST aceitar um filtro opcional por documentos do projeto; sem filtro, busca no projeto inteiro, e o número máximo de resultados MUST ter padrão e teto definidos no `plan`.
- **FR-014**: Cada resultado MUST informar o documento (identificador e nome), a página, o intervalo ou "página desconhecida", o texto do trecho, a origem do acerto (sentido, palavra exata ou ambos), as pontuações que o compõem, se o resultado passou pela reordenação e se o documento está desatualizado.
- **FR-015**: A busca MUST considerar só trechos de documentos do projeto presentes no índice; um documento em indexação nunca aparece pela metade (FR-009).
- **FR-016**: A resposta da busca MUST informar a cobertura do índice no momento da consulta (quantos documentos aptos estão indexados do total de aptos), inclusive quando a cobertura for zero.
- **FR-017**: Quando uma das partes da busca não puder rodar (geração do embedding da consulta indisponível, reordenador indisponível), o sistema MUST degradar de forma explícita, devolvendo o que for possível com aviso em português sobre o que não rodou, e MUST NOT simular resultados nem apresentar uma busca parcial como completa; quando a busca por palavra exata também não puder rodar, MUST responder com erro claro em português.
- **FR-018**: O sistema MUST validar a consulta (não vazia, comprimento máximo definido no `plan`) e MUST tratar o texto digitado sempre como dado, nunca como comando de banco: nenhum comando de banco é montado por concatenação de texto do usuário (mesma regra da `job-store`: fonte `docs/specs/job-store/spec.md`, FR-015).
- **FR-019**: A busca por palavra exata MUST ignorar maiúsculas e acentos por padrão, encontrar termos isolados (siglas, números, nomes próprios) e frases exatas em ordem, e MUST funcionar para português e inglês; outros idiomas têm qualidade não garantida e isso MUST constar do contrato.

**Status e operação**

- **FR-020**: A API MUST expor, por projeto, o status do índice com as contagens de documentos aptos, indexados, falhos, pendentes, em andamento, desatualizados e não aptos (estes com o motivo), mais o total de documentos do projeto; cada documento MUST estar em exatamente uma categoria de estado do índice, e aptos MUST ser igual à soma de indexados, falhos, pendentes, em andamento e desatualizados.
- **FR-021**: Um documento só conta como indexado quando todos os trechos dele, com o embedding e o texto pesquisável, estão gravados e confirmados para o resultado vigente; indexação parcial MUST NOT contar como indexada, e o status MUST ser calculado a partir do estado gravado, não de contadores em memória, de modo que sobreviva a quedas e reinícios.
- **FR-022**: O sistema MUST registrar no histórico do projeto o início, o fim e a falha da indexação de cada documento, MUST oferecer a consulta do progresso de uma indexação em curso e MUST, para cada falho, informar o motivo em português, o instante e o número de tentativas, sem texto bruto de erro de driver nem conteúdo do documento.
- **FR-023**: O sistema MUST permitir tentar de novo a indexação de um documento falho, ou de todos os falhos de um projeto, e a falha de um documento MUST NOT impedir os demais de concluir.

**Amostra e carga completa**

- **FR-024**: A indexação de uma amostra antes da carga completa é obrigatória, inclusive para pedidos feitos direto pela API: o sistema MUST oferecer essa indexação, propõe uma amostra pequena e variada (por tamanho e motor de conversão, tamanho padrão definido no `plan`), permite ao usuário trocar os documentos, e indexa só eles; quando o número de documentos aptos for menor ou igual ao da amostra, a amostra é a carga completa. Uma amostra nova pedida depois de uma amostra concluída, antes ou depois da carga completa, substitui a corrente sem descartar o que já está indexado (decisão do operador em 2026-12-04, block-009, confirmada para o caso depois da carga completa em 2026-12-05).
- **FR-025**: Concluída a amostra, o sistema MUST mostrar o que foi medido (tempo e espaço usados, falhas e taxa de falha) e uma projeção da carga completa rotulada como estimativa derivada do medido, MUST permitir buscas de teste sobre a amostra, e MUST exigir confirmação explícita do usuário para iniciar a carga completa.
- **FR-026**: O sistema MUST recusar o pedido de carga completa sem amostra concluída e sem a confirmação (inclusive quando feito direto pela API), MUST NOT indexar nenhum documento além da amostra antes da confirmação, e MUST manter indexados, sem reindexar, os documentos da amostra quando a carga completa for confirmada.

**Trava contra remoção em massa**

- **FR-027**: O sistema MUST proteger o índice contra remoção em massa: toda operação que removeria do índice de um projeto o índice inteiro, ou mais do que o limite configurável de documentos indexados (padrão: mais de 20% dos documentos indexados do projeto), MUST ser recusada sem confirmação explícita; em projeto com menos de 5 documentos indexados (piso absoluto), só a remoção do índice inteiro aciona a trava (confirmado pelo operador).
- **FR-028**: A recusa MUST informar, em português, quantos documentos e trechos seriam removidos e como confirmar; a confirmação MUST informar a contagem apresentada, e a remoção confirmada MUST ser registrada no histórico com a contagem, o instante e a origem do pedido. Como o histórico do projeto cai em cascata com a exclusão do projeto, a exclusão confirmada de um projeto com índice MUST ser registrada também numa tabela de auditoria sem chave estrangeira para o projeto (fora da cascata), com o identificador do projeto, as contagens de documentos e de trechos, o instante e a origem, e MUST NOT guardar nome, caminho nem conteúdo (decisão do operador em 2026-12-04, block-008).
- **FR-029**: A confirmação MUST ser de uso único e ligada à contagem informada: se a contagem mudou entre a recusa e a confirmação, ou se a confirmação já foi usada, ela MUST ser recusada e o sistema MUST pedir uma nova com a contagem atual.
- **FR-030**: Toda recusa por trava MUST ser registrada no histórico do projeto, sem apagar nada.
- **FR-031**: A trava MUST valer para toda causa de remoção: pedido direto de apagar o índice, reindexação em massa, troca de modelo com descarte, exclusão de projeto, de fonte ou de muitos documentos, e lista de documentos que encolhe de repente (pasta indicada vazia ou inacessível), caso em que os documentos que sumiram da lista MUST ficar marcados como ausentes, sem remoção automática do índice; os trechos de um documento ausente MUST continuar aparecendo na busca, com o resultado indicando que o documento está ausente (mesmo critério dos trechos desatualizados, FR-035; decisão do operador em 2026-12-05, dec-058).
- **FR-032**: A trava MUST somar as remoções acumuladas numa janela de tempo (duração definida no `plan`), de modo que pedidos pequenos em sequência não contornem o limite; a base do percentual e do piso nessa soma MUST ser o total de documentos indexados agora mais os removidos na janela, isto é, o total que o projeto tinha antes das remoções da janela (decisão do operador em 2026-12-05, block-012, opção B); a substituição dos trechos de um único documento por reprocessamento (FR-009) MUST NOT acionar a trava.

**Índice de teste e testes**

- **FR-033**: O sistema MUST manter um índice de teste isolado do índice real: nenhuma operação de teste, inclusive a limpeza, MUST ler, escrever ou apagar no índice real; o ambiente de teste MUST recusar iniciar se a configuração apontar para o índice real, a operação de limpeza MUST recusar-se a agir sobre índice que não esteja marcado como de teste, e a API em uso normal MUST recusar usar o índice de teste.
- **FR-034**: A feature MUST ter testes automatizados que passem em `uv run pytest` sem Docker, usando um gerador de embeddings falso e determinístico e fakes do banco e da fila (padrão de `tests/fake_amqp.py`), e testes de integração com a stack real (banco com a extensão de vetores e broker) atrás de `ARTIGO2MD_STACK=1`; os testes MUST rodar sem Ollama e sem acesso à internet, protegidos pelo guarda de rede existente (`tests/network_guard.py`).

**Ciclo de vida e infraestrutura**

- **FR-035**: O índice MUST acompanhar o resultado vigente de cada documento: o reprocessamento do documento o marca como desatualizado até a reindexação, os trechos antigos seguem pesquisáveis marcados como desatualizados até a substituição atômica, e a exclusão de um documento (sujeita à trava, FR-031) remove os trechos dele; arquivar um projeto preserva o índice e suspende a indexação, e a busca em projeto arquivado é recusada com mensagem em português; em projeto arquivado, apagar o índice e excluir o projeto continuam permitidos, sempre sob a trava (FR-027), e toda outra escrita do índice é recusada com 409 `project_archived` (decisão do operador em 2026-12-04, block-010); o índice é derivado dos resultados e MUST poder ser reconstruído reindexando.
- **FR-036**: Depois da carga completa confirmada, o sistema MUST indexar sozinho o documento cuja conversão termina, com opção de desligar isso por projeto; antes da confirmação, o documento novo só fica apto.
- **FR-037**: A stack MUST passar a usar uma imagem do banco que contenha a extensão de vetores, com a imagem e a licença do software que ela entrega confirmadas em fonte oficial no `plan` (Princípio II: o enquadramento da licença vale para o serviço que a imagem entrega); a troca MUST preservar os dados existentes (projetos, fontes, documentos, resultados, mapas de páginas, configurações), MUST habilitar a extensão por migração versionada e MUST NOT subir com dados parcialmente migrados; sem imagem com licença verificável, a decisão MUST ir a bloqueio humano.
- **FR-038**: O sistema MUST manter todos os serviços novos e alterados (inclusive o broker e o banco) escutando só em `127.0.0.1`, sem telemetria, e MUST NOT enviar nenhum trecho, documento, embedding ou consulta a serviço externo; modelos só são baixados na instalação, na primeira execução ou em atualização pedida pelo usuário, e depois disso indexação e busca funcionam sem internet (Princípio I).
- **FR-039**: Toda dependência nova de código (pip, npm, cargo) MUST ter licença permissiva confirmada em fonte oficial no `plan` antes da adoção (Princípio II); GPL e AGPL MUST ser rejeitadas, e o modelo de embeddings e o de reordenação MUST ter licença que permita uso local e redistribuição de acordo com o Princípio II.
- **FR-040**: Toda mensagem de erro ao cliente ou em log MUST estar em português e MUST NOT conter senha, credencial (inclusive o token de confirmação de remoção, `X-Index-Removal-Token`, em log de acesso, log da API, histórico e mensagem de erro; só o SHA-256 é gravado), texto bruto de erro do driver, caminho interno do servidor nem texto de trechos de documentos; a indexação e a busca MUST funcionar com o Ollama ausente.
- **FR-041**: O sistema MUST publicar neste repositório o contrato HTTP das operações novas (status do índice, amostra, confirmação da carga completa, indexar, tentar de novo, buscar, apagar com confirmação), com nomes de rotas, campos e valores em inglês, definidos no `plan` e não afirmados nesta spec; as features `chat-engine` e `desktop-chat` só poderão usar o que esse contrato de fato expõe, e a política de evolução do contrato (o que muda sem nova versão e o que exige `/v2` ou `schema_version` 2) fica em `contracts/http-index.md`; o `text` devolvido pela busca é conteúdo não confiável também para telas (renderizar sem executar HTML nem carregar recurso remoto, escapando ou sanitizando antes do DOM), dever do consumidor de interface.
- **FR-042**: O sistema MUST manter inalterados o comportamento de `convert`, `doctor` e `serve` e a regra de que a API não importa motores de conversão; o processo principal da API MUST NOT importar bibliotecas de geração de embeddings pesadas se a geração for feita por processo separado (decisão no `plan`), e as migrações existentes (`0001` a `0004`) MUST NOT ser alteradas.

- **FR-043**: O sistema MUST proteger a RAM durante a geração de embeddings, adiando o trabalho (e não o descartando) quando a memória livre estiver abaixo do mínimo configurável, de modo semelhante ao worker de conversão (fonte: `docs/specs/conversion-queue/spec.md`); o limite e a convivência com conversões em andamento são definidos no `plan` com medição.

### Glossário

- **Trecho**: unidade do índice, um pedaço do Markdown do resultado vigente de um documento, contido numa única entrada do mapa de páginas, com a página (ou intervalo, ou "desconhecida"), a posição no texto e o texto. Não é o mesmo que a "entrada do mapa" da `page-provenance`: uma entrada do mapa pode virar mais de um trecho quando é longa.
- **Documento apto**: o que atende FR-002.
- **Indexado**: estado de um documento apto cujos trechos estão todos gravados com embedding e texto pesquisável para o resultado vigente (FR-021).
- **Falho**: documento apto cuja indexação terminou em erro depois das tentativas configuradas.
- **Desatualizado**: documento indexado cujo resultado vigente mudou ou cujos vetores foram gerados por um modelo de embeddings diferente do registrado (FR-008, FR-035).
- **Cobertura**: parcela dos documentos aptos de um projeto que está indexada num dado momento (FR-016).
- **Amostra**: subconjunto pequeno e variado dos documentos aptos indexado antes da carga completa (FR-024).
- **Índice de teste**: índice separado, marcado como de teste, usado só por testes e experimentos, sem relação com o índice real do projeto (FR-033).

### Key Entities

- **Índice do projeto**: o conjunto dos trechos indexados de um projeto, com o modelo de embeddings registrado e a marca de real ou de teste.
- **Trecho**: ver glossário; liga projeto, documento, resultado de conversão, página, posição, texto e vetor.
- **Estado do documento no índice**: apto ou não apto (com motivo), e, se apto, pendente, em andamento, indexado, falho ou desatualizado, mais ausente; guarda tentativas, motivo da falha e instantes.
- **Execução de indexação**: um pedido de indexar (documento, amostra ou carga completa), com progresso, medições de tempo e espaço e resultado.
- **Amostra**: conjunto de documentos escolhido, com as medições e a projeção da carga completa.
- **Confirmação de remoção**: autorização de uso único, ligada à contagem de documentos e trechos informada na recusa.
- **Resultado de busca**: trecho devolvido com documento, página, origem do acerto, pontuações e indicações de reordenação e de documento desatualizado, mais a cobertura do índice no momento.

## Success Criteria

### Measurable Outcomes

- **SC-001**: Num conjunto de consultas de referência com documento e página de resposta conhecidos, a página correta aparece entre os 5 primeiros resultados em pelo menos 80% das consultas, e a busca híbrida com reordenação acerta pelo menos tanto quanto cada parte isolada, sem ficar abaixo de nenhuma das duas; a meta de 80% é um alvo de partida, a ser calibrado na amostra e registrado no `plan`, e o conjunto de referência é montado a partir de PDFs de teste do repositório (nada é presumido sobre o acervo real do usuário).
- **SC-002**: Em 100% das consultas de teste por um termo exato (sigla, número de tabela, nome próprio) que existe no acervo de teste, o trecho que o contém aparece entre os resultados devolvidos.
- **SC-003**: Em 95% das buscas num projeto de referência (método de montagem em `research.md`, Decision 8; o número de documentos e de trechos só é registrado depois de medido, pela tarefa 12.3), a resposta chega em até 2 segundos no computador de referência (o da medição em `docs/specs/conversion-queue/ram-measurement.md`); o valor é um alvo de partida a validar com medição.
- **SC-004**: Em 100% dos testes de queda e reinício (processo de embeddings morto, API reiniciada, mensagem reentregue), a contagem de indexados do status é igual ao número de documentos com todos os trechos gravados, nenhum documento parcial conta como indexado e não há trecho duplicado.
- **SC-005**: Em 100% dos testes de indexação e de busca com o guarda de rede ativo, a quantidade de conexões a destinos fora de `127.0.0.1` é zero, e os mesmos testes passam sem Ollama instalado.
- **SC-006**: Em 100% das tentativas de remoção acima do limite sem confirmação válida, o pedido é recusado e a contagem e o conteúdo do índice antes e depois são idênticos; confirmações reutilizadas ou com contagem desatualizada são recusadas em 100% dos casos.
- **SC-007**: Depois de toda a suíte de integração, um índice real preparado de antemão para a verificação (populado e com impressão digital calculada) tem as mesmas contagens e a mesma impressão digital de conteúdo de antes; a tentativa de apontar os testes para o índice real é recusada em 100% dos casos.
- **SC-008**: Em 100% dos projetos de teste, nenhum documento além da amostra é indexado antes da confirmação da carga completa, e a projeção da carga completa traz o rótulo de estimativa.
- **SC-009**: Quando um documento da carga falha, 100% dos demais documentos válidos do mesmo projeto concluem a indexação, e o falho traz motivo em português no status.
- **SC-010**: Em 100% dos casos de teste com dados pré-existentes, as contagens de projetos, fontes, documentos, resultados e mapas de páginas são iguais antes e depois da troca da imagem do banco e da migração.
- **SC-011**: Em 100% das consultas de teste com a geração de embedding da consulta indisponível, a resposta traz o aviso de degradação em português e só resultados da palavra exata; nenhum teste observa resultado por sentido simulado.
- **SC-012**: A suíte `uv run pytest` anterior à feature continua passando integralmente e a nova passa sem Docker, e os testes de integração passam com `ARTIGO2MD_STACK=1` antes do merge.

## Delta Requirements

**Skip**: o corpus canônico `docs/specs/current/` não existe neste projeto (nenhuma capacidade ativa registrada nele para alterar por delta); as mudanças em comportamento já entregue (imagem do banco da stack, exclusão de projeto que passa pela trava, evento de resultado de conversão que dispara a indexação automática) estão descritas nos FRs acima e serão reconciliadas com as specs `container-stack`, `project-api` e `page-provenance` na etapa de documentação — feature-00c, 2026-12-04.
