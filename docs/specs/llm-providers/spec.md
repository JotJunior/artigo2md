# Feature Specification: Camada única de LLM do assistente (llm-providers)

**Feature**: `llm-providers`
**Created**: 2026-12-02
**Status**: Implementado (gates verdes em 2026-12-02); conferências manuais do operador e itens `{humano}` abertos em [closing.md](closing.md)

> **Origem**: item 11 do roadmap do ciclo 2 (fonte: `docs/roadmap.md`), item 17 do escopo do briefing 2.1 (fonte: `docs/briefing.md`) e Princípio I, Exceção A, da constitution 2.0.0 (fonte: `docs/constitution.md`). A feature não depende de nenhuma outra do ciclo 2 (fonte: `docs/roadmap.md`, coluna "Depende de"). Ela é consumida depois pela `chat-engine` (item 13) e pela `desktop-chat` (item 14), que não existem ainda.

> **Fronteira de escopo**
>
> - **Entra nesta feature**: a camada que fala com o provedor de LLM (Claude Haiku pela API da Anthropic como padrão; Ollama local como opção) com uma interface única; a guarda da chave do usuário; o registro do aviso aceito e a recusa de uso remoto sem ele; a detecção do Ollama e o guia de instalação do modo local; a resposta em streaming; o uso de ferramentas; o custo real por mensagem.
> - **Fica para a `chat-engine`**: conversas persistidas, montagem do contexto a partir do índice, ciclo de decisão de ferramentas, citações conferidas e ações propostas.
> - **Fica para a `desktop-chat`**: a aba "Assistente", a tela onde o usuário digita a chave e lê o aviso (fonte: `docs/roadmap.md`, item 14, "configuração da chave com o aviso do Princípio I"), a escolha de modelo e a exibição do custo. Esta feature entrega as operações que essa tela usa (guardar, consultar e remover a chave; registrar o aceite do aviso), não a tela.
> - **Fora de escopo**: embeddings (são locais e independem do Ollama; fonte: `docs/briefing.md`, tabela de stack), índice e busca, acesso externo ao chat (Exceção B) e qualquer provedor além dos dois citados.

## Clarifications

### Session 2026-12-02 (autônoma, sem operador presente)

- Defaults adotados nesta rodada, a confirmar na etapa `clarify` (marcadores abaixo):
  - O aviso é aceito uma vez por instalação e volta a ser exigido quando o texto do aviso muda de versão.
  - No modo local o custo é zero e a mensagem é marcada como local; nunca se mostra custo "estimado".
  - A tela de chave e de aviso é da `desktop-chat`; a detecção do Ollama e o guia de instalação aparecem no app já nesta feature.

### Session 2026-12-02 (clarify autônomo, sem operador presente)

- Q: Qual o escopo do aceite do aviso da Exceção A? → A: uma vez por instalação, renovado só quando a versão do texto muda; vale apenas para a Exceção A (LLM remoto); a Exceção B (acesso externo) terá aviso e aceite próprios na feature `chat-gateway` (dec-009; fontes: FR-006, `docs/constitution.md` Princípio I).
- Q: Em geração interrompida ou cancelada sem o uso final da API, o que a camada informa? → A: custo "indisponível" e uso marcado "parcial", apenas com o que o provedor já informou antes da interrupção; nenhum valor derivado ou estimado (dec-010; fontes: FR-017, Princípio V).
- Q: O que esta feature entrega ao app desktop sobre o diagnóstico do Ollama e o guia? → A: a operação de diagnóstico, a lista de modelos e o conteúdo do guia como dado consumível, mais uma tela mínima de diagnóstico e guia nas Configurações do app; a aba "Assistente" e a tela de chave e aviso ficam na `desktop-chat` (dec-011; fontes: FR-021, Fronteira de escopo).

### Session 2026-12-02 (respostas do operador aos bloqueios estruturais)

- Q: Onde a chave do usuário vive e como chega à camada que chama a Anthropic? (marcador 1; eixo arquitetura; block-001, dec-014) → A: Opção A. A chave fica no Keychain do macOS, sob responsabilidade do app nativo. O app a entrega à API por loopback ao subir a stack e sempre que a chave mudar. A API a guarda só em memória, nunca em disco, banco ou log (fontes: resposta do operador a block-001; FR-003, FR-028).
- Q: Onde ficam o diagnóstico e o atendimento do Ollama em relação ao container da API? (marcador 2; eixo ambiente-alvo; block-002, dec-015) → A: Opção C. O app faz o diagnóstico e guia a instalação do Ollama; a API em container chama o Ollama pelo endereço de host de cada runtime Docker (Docker Desktop, OrbStack, colima), com a fonte oficial por runtime registrada no `plan`. O Ollama nunca escuta fora do loopback (FR-022; Princípio I). Se um runtime não alcança o loopback do Mac, o modo local fica indisponível nele, com mensagem clara em português e sem contorno (fontes: resposta do operador a block-002; FR-019, FR-022, FR-029).
- Consequência aceita pelo operador (opção A): o assistente, inclusive o futuro chat externo (Exceção B), só funciona enquanto o app entregou a chave e a stack está de pé; com a API reiniciada e o app fechado, o provedor remoto fica "indisponível" até nova entrega (FR-023, FR-028).
- Q: Como o diagnóstico trata o Ollama que responde em porta diferente da padrão? (tarefa 8.4.1; block-003, dec-045/dec-047) → A: O usuário informa a porta. Há um campo em Configurações só para a porta do Ollama (padrão 11434); o host é fixo em `127.0.0.1` (a API usa `host.docker.internal`) e nunca é aceito como entrada. O diagnóstico testa só a porta configurada, sem inspecionar processos, varrer portas nem ler o `launchd`; porta sem resposta com o executável presente é "instalado e parado", com dica em português para conferir a porta em Configurações. A API usa a mesma porta (fontes: resposta do operador a block-003; FR-019, FR-022, FR-030; research D9).
- Não há mais marcadores de clarificação em aberto nesta spec; a fonte oficial de cada endereço de host por runtime, de preços, de ids de modelo, de versões de API e de licenças é obrigação do `plan` (FR-002, FR-016, FR-027, FR-029).

## User Scenarios & Testing

### User Story 1 - Conversar com o Claude Haiku usando a chave do próprio usuário (Priority: P1)

A `chat-engine` precisa enviar a pergunta, o histórico e os trechos recuperados a um LLM e receber a resposta. Pelo padrão ratificado, o LLM é o Claude Haiku, acessado pela API da Anthropic com a chave do próprio usuário, e só depois de o usuário ter aceito o aviso que explica o que sai da máquina (fonte: `docs/constitution.md`, Princípio I, Exceção A). A camada recebe um pedido em formato único, fala com o provedor e devolve a resposta no mesmo formato, qualquer que seja o provedor.

**Why this priority**: Sem uma chamada ao LLM funcionando não existe assistente; é o caminho padrão e o de maior risco de privacidade, por isso carrega a trava do aviso e da chave.

**Independent Test**: Com um provedor simulado que reproduz as respostas da API (sem rede e sem chave real), guardar uma chave, registrar o aceite do aviso, enviar um pedido simples e conferir a resposta no formato único; repetir sem o aceite e sem a chave e conferir as recusas. Um teste com a API real fica atrás de variável de ambiente e exige chave do operador.

**Acceptance Scenarios**:

1. **Given** uma chave guardada e o aviso aceito, **When** a camada recebe um pedido com mensagens de texto, **Then** devolve a resposta completa no formato único, com o texto, o motivo de término e o uso de tokens informado pelo provedor (cobre FR-001, FR-002)
2. **Given** o aviso não aceito, **When** a camada recebe um pedido para o provedor remoto, **Then** recusa o pedido com erro tipificado "aviso não aceito" e nenhuma conexão externa é aberta (cobre FR-005, FR-006)
3. **Given** o aviso aceito mas nenhuma chave guardada, **When** a camada recebe um pedido para o provedor remoto, **Then** recusa com erro tipificado "chave ausente", em português, sem conexão externa (cobre FR-005)
4. **Given** uma chave que o provedor rejeita como inválida ou revogada, **When** a camada faz o pedido, **Then** devolve erro tipificado "chave recusada pelo provedor", sem repetir o pedido nem expor a chave na mensagem (cobre FR-003, FR-012)
5. **Given** o texto do aviso mudou de versão depois do último aceite, **When** a camada recebe um pedido remoto, **Then** recusa com "aviso não aceito" até um novo aceite (cobre FR-006)

---

### User Story 2 - Guardar a chave sem expô-la (Priority: P1)

O usuário informa a própria chave da API uma vez; a camada a guarda de forma que ela nunca apareça em texto claro no repositório nem no banco, e a consulta posterior só diz se há uma chave, nunca devolve o valor para a interface.

**Why this priority**: Vazar a chave gera gasto na conta do usuário; a regra "nunca em texto claro no repositório nem no banco" é requisito explícito do roadmap (fonte: `docs/roadmap.md`, item 11) e depende de ser resolvida antes de qualquer uso remoto.

**Independent Test**: Guardar uma chave de teste reconhecível, executar um fluxo completo (pedido, erro, remoção) e procurar o valor literal em todos os arquivos do repositório, em um despejo do banco do projeto, nos arquivos de configuração do app e nos logs gerados; a busca deve achar zero ocorrências.

**Acceptance Scenarios**:

1. **Given** nenhuma chave guardada, **When** o usuário informa uma chave, **Then** a camada a guarda e passa a informar "chave presente", sem devolver o valor nem partes legíveis dele além de um sufixo curto de identificação (cobre FR-003, FR-004)
2. **Given** uma chave guardada, **When** o usuário a remove, **Then** a camada deixa de ter a chave, passa a informar "chave ausente" e nenhum vestígio legível permanece no armazenamento (cobre FR-004)
3. **Given** uma chave guardada, **When** o usuário informa outra chave, **Then** a nova substitui a anterior sem deixar a antiga acessível (cobre FR-004)
4. **Given** uma chave guardada e um fluxo completo executado, **When** se procura o valor literal da chave no repositório, no banco, nas configurações do app e nos logs, **Then** há zero ocorrências (cobre FR-003, FR-012)
5. **Given** uma chave informada com espaços ou quebra de linha nas pontas por colagem, **When** a camada a recebe, **Then** remove essas sobras antes de guardar; uma chave vazia é recusada com mensagem em português (cobre FR-004)
6. **Given** uma chave guardada no Keychain pelo app, **When** a stack sobe ou a chave muda, **Then** o app a entrega à API por loopback e a API a mantém só em memória: reiniciar a API sem nova entrega faz a disponibilidade informar "chave não entregue à API", sem erro mudo (cobre FR-003, FR-023, FR-028)
7. **Given** a API recebendo a chave, **When** se inspeciona o disco, o banco, os volumes da stack e os logs da API, **Then** não há ocorrência da chave, e a API recusa a entrega vinda de origem que não seja loopback (cobre FR-003, FR-028)

---

### User Story 3 - Respostas em streaming (Priority: P1)

O assistente mostra a resposta conforme ela é gerada. A camada entrega a resposta em pedaços, na ordem em que o provedor os emite, e permite cancelar a geração no meio.

**Why this priority**: Resposta que só aparece inteira ao final parece travada; o streaming é parte do que a descrição pede e a `chat-engine` o repassa por SSE (fonte: `docs/roadmap.md`, item 13).

**Independent Test**: Com um provedor simulado que emite N pedaços com pausas, conferir que o consumidor recebe o primeiro pedaço antes de o último ser emitido, que a concatenação dos pedaços é igual à resposta completa e que cancelar no meio interrompe a emissão.

**Acceptance Scenarios**:

1. **Given** um pedido com streaming, **When** o provedor emite os pedaços, **Then** a camada os entrega na mesma ordem, assim que chegam, e termina com um evento final que traz o motivo de término e o uso de tokens (cobre FR-007)
2. **Given** uma geração em andamento, **When** o consumidor cancela, **Then** a camada interrompe a leitura do provedor, libera a conexão e devolve um evento final "cancelado" (cobre FR-008)
3. **Given** uma geração em andamento, **When** a conexão cai antes do fim, **Then** a camada devolve um evento final de erro tipificado "interrompida", mantendo entregue o que já chegou, sem repetir o pedido sozinha (cobre FR-009)
4. **Given** o mesmo pedido, **When** é feito com e sem streaming, **Then** o texto final e o uso de tokens são equivalentes nos dois modos (cobre FR-001, FR-007)

---

### User Story 4 - Uso de ferramentas (Priority: P1)

A `chat-engine` oferece ao modelo ferramentas (por exemplo, buscar trechos no índice). A camada transmite a definição das ferramentas, devolve ao consumidor os pedidos de chamada de ferramenta que o modelo emitir e aceita de volta os resultados, em formato único, sem executar nenhuma ferramenta por conta própria.

**Why this priority**: O assistente responde a partir de trechos recuperados por ferramentas; sem isso a camada serve só para conversa solta.

**Independent Test**: Com provedor simulado, enviar um pedido com a definição de uma ferramenta, receber um pedido de chamada com argumentos, devolver o resultado e receber a resposta final; repetir em streaming, em que os argumentos chegam em partes.

**Acceptance Scenarios**:

1. **Given** um pedido com a definição de uma ferramenta, **When** o modelo decide usá-la, **Then** a camada devolve um pedido de chamada com identificador, nome e argumentos já completos e válidos como estrutura, e o motivo de término "ferramenta solicitada" (cobre FR-010)
2. **Given** um pedido de chamada recebido, **When** o consumidor devolve o resultado da ferramenta numa nova rodada, **Then** a camada o repassa ao modelo associado ao mesmo identificador e devolve a resposta seguinte (cobre FR-010)
3. **Given** streaming com chamada de ferramenta, **When** os argumentos chegam em partes, **Then** a camada só entrega o pedido de chamada quando os argumentos estão completos; nunca entrega argumentos truncados como se fossem válidos (cobre FR-010, FR-007)
4. **Given** o modelo emite argumentos que não formam estrutura válida, **When** a camada os recebe, **Then** devolve erro tipificado "chamada de ferramenta inválida", com o texto bruto disponível só para diagnóstico local e fora do log padrão (cobre FR-010, FR-012)
5. **Given** um modelo local que não suporta ferramentas, **When** o pedido traz ferramentas, **Then** a camada recusa com erro tipificado "modelo sem suporte a ferramentas", sem ignorar a lista em silêncio (cobre FR-010, FR-014)

---

### User Story 5 - Custo real por mensagem (Priority: P2)

Cada resposta do provedor remoto vem acompanhada do custo daquela mensagem, calculado com o uso de tokens que a própria API devolveu e com a tabela de preços oficial registrada no `plan`. A Exceção A exige que o custo real seja mostrado ao usuário (fonte: `docs/constitution.md`, Princípio I).

**Why this priority**: É a transparência exigida pela constitution e a mitigação do risco de custo registrado no briefing (fonte: `docs/briefing.md`, riscos conhecidos); depende de P1 funcionar, mas pode ser entregue logo depois dele.

**Independent Test**: Com respostas simuladas que trazem o uso de tokens, calcular o custo e comparar com um cálculo manual feito a partir da tabela de preços; repetir com modelo fora da tabela, com uso ausente e com o modo local.

**Acceptance Scenarios**:

1. **Given** uma resposta com uso de tokens informado pelo provedor e o modelo presente na tabela de preços, **When** a mensagem termina, **Then** a camada devolve o custo igual ao cálculo feito com esse uso e com os preços da tabela, junto do detalhamento (tokens por categoria, preço aplicado, data e fonte do preço) (cobre FR-015, FR-016)
2. **Given** uma resposta cujo modelo não consta da tabela de preços, **When** a mensagem termina, **Then** o custo vem como "desconhecido", nunca zero nem estimado, e o uso de tokens continua informado (cobre FR-017)
3. **Given** uma geração interrompida ou cancelada sem o uso final do provedor, **When** a mensagem termina, **Then** o custo vem como "indisponível" e o uso é marcado como "parcial", contendo apenas o que o provedor já informou antes da interrupção (ou "ausente" quando nada foi informado), sem derivar nem estimar números (cobre FR-017, FR-009)
4. **Given** uma resposta de modelo local, **When** a mensagem termina, **Then** o custo vem como zero marcado "local", com o uso de tokens quando o Ollama o informar (cobre FR-018)
5. **Given** um turno com ferramenta (duas chamadas ao provedor para a mesma pergunta), **When** o consumidor soma o custo, **Then** cada chamada traz o seu custo e o uso individual, de modo que a soma por pergunta ou por conversa seja exata (cobre FR-015)
6. **Given** a tabela de preços, **When** um preço é consultado, **Then** cada entrada carrega a fonte oficial e a data em que foi registrada, e uma entrada sem fonte é recusada pela camada (cobre FR-016)

---

### User Story 6 - Usar o Ollama local, com detecção e guia de instalação (Priority: P2)

O usuário que prefere que nada saia da máquina pode escolher o Ollama local. O app detecta se o Ollama está instalado e em execução e quais modelos ele tem; se não estiver, mostra um guia passo a passo em português para instalá-lo e prepará-lo. Escolhido o modo local, as mesmas operações das histórias anteriores funcionam com o Ollama, sem chave e sem aviso (fonte: `docs/constitution.md`, Exceção A: "quando o usuário o instala e o escolhe, nada sai da máquina").

**Why this priority**: É opcional por decisão do operador; o assistente já entrega valor com o Claude Haiku (P1), e o modo local amplia o público que não aceita enviar trechos a um serviço remoto.

**Independent Test**: Simular as quatro situações do Ollama (não instalado, instalado e parado, em execução sem modelos, pronto) e conferir o diagnóstico e o texto do guia em cada uma; com um servidor local simulado do Ollama, executar pedido, streaming e ferramentas e conferir que nenhuma conexão sai da máquina.

**Acceptance Scenarios**:

1. **Given** o Ollama não instalado, **When** o app faz o diagnóstico, **Then** informa "não instalado" em português e oferece o guia de instalação (cobre FR-019, FR-021)
2. **Given** o Ollama instalado e parado, **When** o app faz o diagnóstico, **Then** informa "instalado e parado" e orienta como iniciá-lo, sem iniciá-lo sozinho (cobre FR-019, FR-021)
3. **Given** o Ollama em execução sem nenhum modelo baixado, **When** o app faz o diagnóstico, **Then** informa "sem modelos" e orienta como obter um modelo, sem baixá-lo sozinho (cobre FR-019, FR-021)
4. **Given** o Ollama em execução com modelos, **When** o app faz o diagnóstico, **Then** informa "pronto", lista os modelos instalados e indica, por modelo, se suporta ferramentas e streaming (cobre FR-019, FR-020)
5. **Given** o modo local escolhido e o Ollama pronto, **When** a camada recebe um pedido, **Then** o atende só por conexão de loopback, sem exigir chave nem aviso, e sem abrir nenhuma conexão externa (cobre FR-005, FR-022)
6. **Given** o guia aberto sem internet, **When** o usuário o percorre, **Then** todo o conteúdo aparece e endereços oficiais surgem como texto copiável, sem o app abrir navegador, baixar ou executar instalador (cobre FR-021)
7. **Given** o Ollama parado no meio de uma geração, **When** a conexão cai, **Then** a camada devolve o erro tipificado "provedor local indisponível", com instrução em português para iniciá-lo (cobre FR-009, FR-019)
8. **Given** um runtime Docker cujo container da API não alcança o loopback do Mac, **When** o modo local é escolhido, **Then** o modo local aparece "indisponível neste runtime", com mensagem clara em português e sem contorno (sem abrir o Ollama a outras interfaces) (cobre FR-022, FR-029)

---

### User Story 7 - Escolher o provedor e saber se o assistente está disponível (Priority: P3)

O consumidor precisa saber, a qualquer momento, qual provedor está ativo, se ele está pronto para uso e, se não estiver, o que falta (chave, aviso ou Ollama). O usuário alterna entre o Claude Haiku e o modo local sem que o consumidor mude.

**Why this priority**: Dá o estado que a `desktop-chat` mostrará e garante a regra "sem chave e sem LLM local, o assistente fica indisponível" (fonte: `docs/constitution.md`, Exceção A); depende das histórias anteriores.

**Independent Test**: Percorrer as combinações de chave (presente/ausente), aviso (aceito/não) e Ollama (quatro estados) e conferir o estado de disponibilidade e o motivo em cada uma; alternar o provedor e repetir o mesmo pedido.

**Acceptance Scenarios**:

1. **Given** nenhuma chave e nenhum Ollama pronto, **When** o consumidor consulta a disponibilidade, **Then** recebe "indisponível" com a lista do que falta, em português, e a conversão, o índice e a busca seguem sem ser afetados (cobre FR-023, FR-024)
2. **Given** chave presente e aviso aceito, **When** o consumidor consulta, **Then** o provedor remoto aparece como "pronto" e é o padrão escolhido (cobre FR-023, FR-025)
3. **Given** os dois provedores prontos, **When** o usuário escolhe o modo local e depois volta ao remoto, **Then** a escolha persiste entre execuções e o mesmo pedido é atendido por cada provedor no mesmo formato de resposta (cobre FR-001, FR-025)
4. **Given** a escolha de provedor persistida for o remoto e a chave tiver sido removida, **When** o consumidor consulta, **Then** o estado é "indisponível" e a camada não troca de provedor sozinha para o local (cobre FR-025)

---

### Edge Cases

- A internet cai antes de a conexão com a API abrir: erro tipificado "sem conexão", em português, sem nova tentativa silenciosa (FR-009).
- O provedor responde limite de requisições: erro tipificado "limite atingido", com o tempo de espera informado pelo provedor quando existir (FR-009).
- O histórico enviado excede o que o modelo aceita: o sinal de "contexto excedido" é o término `context_exceeded` quando a API o sinaliza (`stop_reason` `model_context_window_exceeded`; a documentação de erros não traz um erro HTTP próprio para isso, research D2, tarefa 1.4), sem truncar em silêncio (FR-009). Ajustado pela tarefa 1.4.3.
- A resposta é cortada por limite de tamanho de saída: o motivo de término informa o corte; o texto parcial é entregue (FR-001).
- Um erro de provedor traz a chave ou parte dela no corpo da mensagem: a camada a mascara antes de repassar ou registrar (FR-012).
- O pedido inclui conteúdo que não é texto (arquivo, PDF, imagem): a camada recusa, porque só pergunta, histórico e trechos de texto podem sair da máquina (FR-011).
- O modo local é escolhido mas o Ollama atende em porta diferente da configurada: o diagnóstico consulta só a porta configurada (padrão 11434; dec-047) e, sem resposta e com o executável presente, informa "instalado e parado", com a dica em português para conferir a porta em Configurações; ele não procura o Ollama em outras portas nem inspeciona processos (FR-019, FR-030). Já o container da API que, no runtime Docker em uso, não alcança o loopback do Mac: o diagnóstico informa "não alcançável" (sonda do container), e o modo local fica indisponível nesse runtime, com mensagem clara em português e sem contorno (FR-019, FR-029).
- O app entrega a chave à API mas a API não está de pé, ou a API reinicia depois da entrega: a API não tem a chave até o app entregá-la de novo; a disponibilidade informa "chave não entregue à API" (FR-023, FR-028).
- O aceite do aviso é registrado, mas o armazenamento do aceite está corrompido: a camada trata como "não aceito" (FR-006).
- Duas gerações simultâneas usam o mesmo provedor: cada uma tem seu fluxo, seu cancelamento e seu custo independentes (FR-007, FR-015).
- O armazenamento seguro de chaves do sistema está indisponível ou bloqueado: a camada informa "não foi possível guardar a chave com segurança" e não grava em texto claro como alternativa (FR-003).

## Requirements

### Functional Requirements

- **FR-001**: O sistema MUST oferecer uma interface única de provedor de LLM: o consumidor envia mensagens de texto (papéis de sistema, usuário e assistente), definições de ferramentas opcionais e parâmetros de geração, e recebe resposta, motivo de término e uso de tokens no mesmo formato, qualquer que seja o provedor, com ou sem streaming.
- **FR-002**: O sistema MUST ter o Claude Haiku, pela API da Anthropic, como provedor remoto padrão. O identificador exato do modelo, a versão da API e o endereço do serviço MUST ser registrados no `plan` com fonte oficial e nunca presumidos por esta spec (Princípio V).
- **FR-003**: O sistema MUST guardar a chave da API do usuário de modo que ela não apareça em texto claro no repositório, no banco, em arquivos de configuração do app, em variáveis de ambiente persistidas, em logs nem em mensagens de erro. A chave MUST viver no Keychain do macOS, sob responsabilidade do app nativo (decisão do operador, dec-014); a API MUST mantê-la apenas em memória, nunca em disco, banco ou log (FR-028). O detalhe do acesso ao Keychain é decidido no `plan`. Se o Keychain não estiver disponível, o sistema MUST recusar guardar a chave em vez de usar texto claro.
- **FR-004**: O sistema MUST oferecer as operações de guardar, substituir, remover e consultar a chave; a consulta MUST informar só presença e um sufixo curto de identificação e MUST NOT devolver o valor completo à interface. A chave MUST ser normalizada (sobras de espaço e de quebra de linha nas pontas removidas) e uma chave vazia MUST ser recusada. As operações são do app (Keychain); a API recebe a chave pela entrega do FR-028 e só informa presença e sufixo curto.
- **FR-005**: O sistema MUST recusar qualquer pedido ao provedor remoto sem chave guardada ou sem aviso aceito, com erro tipificado e mensagem em português, sem abrir conexão externa. O provedor local MUST NOT exigir chave nem aviso.
- **FR-006**: O sistema MUST registrar localmente o aceite do aviso, com a versão do texto do aviso e a data do aceite, MUST exigir novo aceite quando a versão do texto mudar e MUST tratar registro ausente ou ilegível como "não aceito". O aceite é único por instalação e vale somente para a Exceção A (LLM remoto); o acesso externo (Exceção B) terá aviso e aceite próprios na feature `chat-gateway`. O texto do aviso explica o que sai da máquina (pergunta, histórico da conversa e trechos recuperados) e o que não sai (arquivo original e Markdown completo); o texto final é aprovado na `desktop-chat`, e esta feature define o conteúdo mínimo e o mecanismo de versão.
- **FR-007**: O sistema MUST oferecer resposta em streaming: entregar os pedaços na ordem de chegada sem acumular a resposta inteira antes de repassar, terminar com um evento final que traga o motivo de término e o uso, e produzir, ao final, texto e uso equivalentes aos do modo sem streaming. Cada geração MUST ter fluxo, cancelamento e custo independentes das demais.
- **FR-008**: O sistema MUST permitir cancelar uma geração em andamento, interrompendo a leitura do provedor, liberando os recursos e devolvendo o evento final "cancelado".
- **FR-009**: O sistema MUST classificar as falhas em erros tipificados, cada um com mensagem em português: chave recusada, aviso não aceito, chave ausente, sem conexão, limite de requisições atingido, contexto excedido, geração interrompida, provedor local indisponível, modelo sem suporte a ferramentas, chamada de ferramenta inválida, tempo esgotado e erro do provedor. A camada MUST NOT repetir pedidos sozinha nem trocar de provedor sozinha; a política de nova tentativa é do consumidor. O sistema MUST aplicar um limite de tempo configurável, com valor padrão definido no `plan`, à abertura da conexão e ao intervalo entre pedaços do streaming.
- **FR-010**: O sistema MUST suportar uso de ferramentas: transmitir as definições ao modelo, devolver cada pedido de chamada com identificador, nome e argumentos completos e válidos, aceitar os resultados associados ao identificador na rodada seguinte e MUST NOT executar nenhuma ferramenta. No streaming, MUST entregar o pedido de chamada só com os argumentos completos. Argumentos que não formem estrutura válida MUST gerar erro tipificado, nunca uma chamada com argumentos truncados.
- **FR-011**: O sistema MUST aceitar somente conteúdo textual nos pedidos e MUST recusar anexos, arquivos e dados binários, mantendo-se dentro do que a Exceção A permite sair da máquina. O único destino externo permitido à camada é o serviço da Anthropic, e o único destino do modo local é o Ollama em loopback. A camada MUST NOT enviar telemetria nem contatar qualquer outro endereço.
- **FR-012**: O sistema MUST mascarar a chave em qualquer mensagem de erro, log ou diagnóstico e MUST NOT registrar, no log padrão, o conteúdo das mensagens, das respostas nem dos argumentos de ferramentas; o conteúdo só aparece em modo de diagnóstico explícito, ativado pelo usuário, e nunca com a chave.
- **FR-013**: O sistema MUST permitir trocar o modelo do provedor remoto por configuração, sem alterar o consumidor, desde que o modelo conste da tabela de preços ou seja assumido o custo "desconhecido" (FR-017).
- **FR-014**: O sistema MUST informar, por modelo, as capacidades que a camada usa (suporte a ferramentas e a streaming). Quando o modelo não suportar uma capacidade pedida, MUST recusar com erro tipificado em vez de ignorar o pedido em silêncio.
- **FR-015**: O sistema MUST calcular o custo de cada chamada ao provedor remoto a partir do uso de tokens devolvido pela própria API, por categoria de token, e da tabela de preços registrada, e MUST devolver, junto do custo, o detalhamento (tokens por categoria, preço aplicado, fonte e data do preço). Em turnos com ferramentas, cada chamada MUST trazer o seu custo, para que a soma por pergunta ou por conversa seja exata. O custo MUST NOT ser estimado antes do fim da chamada.
- **FR-016**: O sistema MUST manter a tabela de preços como dado versionado no repositório, com a fonte oficial e a data de registro em cada entrada, e MUST recusar entrada sem fonte. Os valores concretos MUST ser registrados no `plan` com a fonte oficial e nunca presumidos por esta spec (Princípio V).
- **FR-017**: O sistema MUST devolver custo "desconhecido" quando o modelo não constar da tabela de preços e "indisponível" quando a API não tiver devolvido o uso final (geração interrompida ou cancelada); em nenhum dos dois casos MUST devolver zero nem estimativa. Nos casos de "indisponível", o uso de tokens MUST ser marcado "parcial" e conter somente os números que o provedor já tiver informado antes da interrupção, ou "ausente" quando não houver nenhum; MUST NOT conter valor derivado ou estimado.
- **FR-018**: O sistema MUST devolver custo zero marcado "local" para respostas do Ollama, com o uso de tokens quando o Ollama o informar.
- **FR-019**: O sistema MUST diagnosticar o Ollama em cinco situações: não instalado, instalado e parado, em execução sem modelos, pronto e não alcançável. O diagnóstico e o guia ficam no app nativo (decisão do operador, dec-015), MUST usar só conexão de loopback, MUST funcionar sem internet e MUST NOT iniciar, baixar nem instalar nada sozinho. A situação "não alcançável" MUST cobrir também o caso do container da API que não alcança o Ollama (FR-029). O diagnóstico MUST consultar apenas a porta configurada (FR-030), sem procurar o Ollama em outras portas, listar processos nem ler a configuração do sistema; porta sem resposta com o executável presente MUST ser "instalado e parado", com mensagem em português que lembra de conferir a porta em Configurações.
- **FR-020**: O sistema MUST listar os modelos instalados no Ollama, com a indicação de suporte a ferramentas e a streaming quando o Ollama a fornecer, e MUST permitir escolher o modelo local.
- **FR-021**: O sistema MUST oferecer, no app (por uma tela mínima de diagnóstico e guia nas Configurações; a aba "Assistente" e a tela de chave e aviso são da `desktop-chat`), um guia passo a passo em português, para pessoas não técnicas, que cubra instalar o Ollama, iniciá-lo e obter um modelo, conforme a situação diagnosticada. O conteúdo de cada passo MUST se basear na documentação oficial, conferida no `plan` com a fonte registrada (esta spec não presume nenhum endereço, comando ou nome de modelo). O guia MUST fazer parte do app, funcionar sem internet, mostrar endereços como texto copiável e MUST NOT abrir o navegador, baixar nem executar instalador. A escolha do modelo local (FR-020) é feita nessa tela mínima por um seletor da lista diagnosticada; a escolha do provedor fica na `desktop-chat` (tarefa 1.7.4).
- **FR-022**: O sistema MUST atender pedidos do modo local sem nenhuma conexão externa. O Ollama MUST NOT escutar fora do loopback do Mac (Princípio I): a feature MUST NOT exigir, configurar nem orientar o usuário a expor o Ollama em outra interface ou em `0.0.0.0`. A API em container o alcança pelo endereço de host do runtime Docker (FR-029), o que MUST permanecer dentro da máquina do usuário.
- **FR-023**: O sistema MUST informar a disponibilidade do assistente: provedor ativo, estado "pronto" ou "indisponível" e, quando indisponível, o que falta (chave ou chave não entregue à API, aviso, Ollama pronto, runtime sem alcance ao Ollama), em português. A API usa um código único, `credential_not_delivered`, para "chave ausente" e "chave não entregue à API", porque só sabe se tem a chave em memória; quem distingue as duas situações é o app, que consulta o Keychain (`assistant_key_status`: `present` e `delivered`), e a mensagem em português de `availability` cobre as duas (tarefa 1.5).
- **FR-024**: O sistema MUST manter conversão, inspeção, índice e busca funcionando integralmente quando o assistente estiver indisponível; a ausência de chave ou de Ollama MUST NOT gerar erro nem lentidão fora do assistente.
- **FR-025**: O sistema MUST persistir a escolha do provedor entre execuções, com o Claude Haiku como padrão, e MUST NOT trocar de provedor automaticamente em caso de falha ou de chave removida.
- **FR-026**: O sistema MUST permitir testar a camada inteira sem rede e sem chave real, por meio de um provedor simulado; os testes que usam a API real da Anthropic ou um Ollama real MUST ficar atrás de variável de ambiente, como já ocorre com `ARTIGO2MD_SLOW` e `ARTIGO2MD_STACK` (fonte: `CLAUDE.md`, "Regras do projeto").
- **FR-027**: As licenças do SDK ou cliente da Anthropic (se usado) e do Ollama, com as de suas dependências diretas e transitivas obrigatórias, MUST ser conferidas em fonte oficial e registradas no `plan`; nada com licença incompatível com o Princípio II pode entrar como obrigatório. O Ollama é um serviço opcional do usuário e MUST NOT ser dependência obrigatória do app nem da stack.
- **FR-028**: O app nativo MUST entregar a chave à API por loopback ao subir a stack e sempre que a chave mudar (guardar, substituir ou remover). A API MUST aceitar a entrega somente de origem em loopback, MUST mantê-la só em memória (nunca em disco, banco, volume ou log), MUST descartá-la ao receber a remoção e MUST informar "chave não entregue" quando não a tiver. A entrega MUST NOT usar argumento de linha de comando, variável de ambiente persistida nem arquivo. O app MUST NOT exibir a chave depois de guardada. Consequência aceita (dec-014): o assistente só funciona enquanto o app entregou a chave e a stack está de pé.
- **FR-029**: A API em container MUST alcançar o Ollama pelo endereço de host de cada runtime Docker suportado (Docker Desktop, OrbStack e colima), e o `plan` MUST registrar a fonte oficial do endereço de cada runtime (esta spec não presume nenhum endereço). Quando um runtime não alcançar o loopback do Mac, o modo local MUST ficar indisponível nesse runtime, com mensagem clara em português e sem contorno que exponha o Ollama fora do loopback (FR-022).
- **FR-030**: O sistema MUST permitir ao usuário informar a porta do Ollama em um campo em Configurações, só a porta: inteiro de 1 a 65535, padrão 11434. O host MUST ser sempre `127.0.0.1` no Mac (e `host.docker.internal` a partir do container da API, FR-029) e MUST NOT ser aceito como entrada em nenhuma camada (app, API, `compose.yaml`, `up.sh`). A porta MUST ser validada no app e na API, persistida em `stack/.env` (`ARTIGO2MD_OLLAMA_PORT`, ausente ou vazia = 11434) e repassada pelo `compose.yaml` à API, que chama o Ollama na mesma porta; a API a lê ao iniciar, então a mudança vale para a API após reiniciar a infraestrutura (dec-047).

> Decisões de infraestrutura: N/A para agendamento, rotação de chaves de criptografia própria, renovação de token externo, exclusão mútua entre processos, backup e idempotência — a camada é sem estado de conversa, não agenda trabalho e não renova credenciais; a chave do usuário é substituível e removível (FR-004). A entrega da chave pelo app à API (FR-028) pode ser concorrente com pedidos em andamento (troca ou remoção durante uma geração): o `plan` define o comportamento (por exemplo, a geração em curso termina com a chave com que começou) e o testa.

**Pontos em aberto** (todos os marcadores resolvidos; restam obrigações de fonte oficial para o `plan`):

- (FR-003, FR-004 e FR-028) Resolvido pelo operador (block-001, dec-014): Keychain no app nativo; entrega à API por loopback ao subir a stack ou ao mudar a chave; a API guarda só em memória.
- (FR-019, FR-022 e FR-029) Resolvido pelo operador (block-002, dec-015): diagnóstico e guia no app; a API em container chama o Ollama pelo endereço de host de cada runtime Docker, com fonte oficial por runtime registrada no `plan`; sem alcance, o modo local fica indisponível nesse runtime, sem contorno.
- (FR-006) Resolvido na clarify (dec-009): aceite único por instalação, só para a Exceção A; a Exceção B terá aviso próprio.

### Key Entities

- **Provedor**: origem das respostas do LLM; tem identificador, tipo (remoto ou local), modelo selecionado e capacidades por modelo (ferramentas, streaming).
- **Pedido de geração**: mensagens de texto com papéis, definições de ferramentas, resultados de ferramentas da rodada anterior e parâmetros de geração; nunca contém anexos.
- **Evento de resposta**: pedaço de texto, pedido de chamada de ferramenta completo ou evento final (motivo de término, uso, custo ou erro tipificado).
- **Uso de tokens**: contagem por categoria devolvida pelo provedor para uma chamada, com marca de completo, parcial (só o que o provedor já informou antes da interrupção) ou ausente.
- **Custo da mensagem**: valor calculado, ou "desconhecido", "indisponível" ou "zero local", mais o detalhamento (tokens por categoria, preço aplicado, fonte e data do preço).
- **Entrada de preço**: preço por categoria de token de um modelo, com a fonte oficial e a data de registro.
- **Chave do usuário**: credencial do provedor remoto; vive no Keychain do app e, na API, só em memória; só presença e sufixo curto são visíveis.
- **Entrega da chave**: ato do app de enviar a chave à API por loopback (ao subir a stack e a cada mudança); a API informa "chave presente" ou "chave não entregue".
- **Aceite do aviso**: versão do texto aceito e data do aceite, local à instalação.
- **Diagnóstico do Ollama**: situação (não instalado, parado, sem modelos, pronto, não alcançável) e lista de modelos instalados com capacidades; produzido pelo app, com a indicação de alcance a partir do runtime Docker em uso.
- **Disponibilidade do assistente**: provedor ativo, estado e o que falta para ficar pronto.

## Success Criteria

### Measurable Outcomes

- **SC-001**: Em 100% dos pedidos remotos feitos sem chave ou sem aviso aceito (ou com aviso de versão antiga), a camada recusa o pedido e nenhuma conexão externa é aberta, verificado por um teste que bloqueia a rede.
- **SC-002**: Depois de um fluxo completo (guardar a chave, fazer pedidos com sucesso e com erro, substituir e remover a chave), uma busca pelo valor literal da chave no repositório, em um despejo do banco do projeto, nos arquivos de configuração do app e nos logs gerados encontra zero ocorrências.
- **SC-003**: Com um provedor simulado que emite os pedaços com pausas, o consumidor recebe o primeiro pedaço antes de o provedor emitir o último em 100% dos casos testados, e a concatenação dos pedaços é idêntica ao texto do modo sem streaming.
- **SC-004**: O custo devolvido coincide com o recálculo independente (uso de tokens da resposta multiplicado pelos preços da tabela) em 100% dos casos de uma massa de testes que cubra as categorias de token, o modelo fora da tabela, o uso ausente e o modo local; nenhum caso devolve zero ou estimativa onde o resultado correto é "desconhecido" ou "indisponível".
- **SC-005**: A mesma suíte de testes de contrato, escrita só contra a interface única, passa sem alteração para o provedor remoto simulado e para o provedor local simulado, nos cenários de resposta simples, streaming, cancelamento e uso de ferramentas.
- **SC-006**: O diagnóstico do Ollama classifica corretamente as cinco situações em 100% dos casos simulados e termina em até 5 segundos mesmo quando a porta não responde.
- **SC-007**: Uma pessoa não técnica consegue, só com o guia do app e sem sair dele para pedir ajuda, chegar de "Ollama não instalado" a "pronto" na primeira tentativa em pelo menos 4 de 5 usuários de teste (validado na `desktop-chat` ou em teste de usabilidade, com o operador).
- **SC-008**: A suíte completa da camada roda sem rede e sem chave real e passa; os testes que dependem da API real ou do Ollama real só executam com a variável de ambiente correspondente definida.
- **SC-009**: Com o assistente indisponível (sem chave e sem Ollama), as conversões, as buscas e o `artigo2md doctor` se comportam como antes da feature, sem erro novo, medido pela suíte existente passando sem alteração.

## Delta Requirements

**Skip**: feature puramente nova, sem comportamento ativo a alterar no corpus `docs/specs/current/` — orquestrador feature-00c, 2026-12-02
