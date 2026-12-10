# Feature Specification: Compartilhamento externo no app desktop (desktop-sharing)

**Feature**: `desktop-sharing`
**Created**: 2026-12-09
**Status**: Draft

> **Origem**: item 16 do roadmap da versão desktop macOS (fonte: `docs/roadmap.md`, entrada `desktop-sharing`): "Levar o controle do acesso externo para o app. O usuário liga e desliga o túnel depois de ver o aviso de que o operador do túnel enxerga o conteúdo trafegado, cria, lista e revoga tokens (o token aparece uma única vez), vê o registro de acessos e o custo por token, e tem um botão que corta todo acesso externo na hora." Depende de `chat-gateway` (gateway externo, gestão local de tokens e perfil `tunnel` do compose; já entregue) e de `desktop-stack-control` (ciclo de vida da infraestrutura pelo app). Herda o app de `desktop-shell` (faixa de ícones, abas, painéis e barra de status, estilo JetBrains), os projetos de `desktop-projects` e as conversas de `desktop-chat`. Atende a Exceção B do Princípio I da constitution 2.0.0: o acesso externo vem desligado, o usuário liga e desliga pelo app, desligar corta o acesso na hora, e antes de ligar o usuário é avisado de que o operador do túnel vê o conteúdo trafegado (fonte: `docs/constitution.md`, Princípio I, Exceção B).
>
> **Regra de veracidade (Constitution V e regra global "jamais inventar dados")**: nesta spec, rotas, campos, estados, códigos de erro, variáveis e limites de qualquer serviço só aparecem quando vêm dos contratos publicados da `chat-gateway` (`docs/specs/chat-gateway/contracts/gateway-local-http.md`, `gateway-external-http.md`, `gateway-engine-http.md`, `docs/specs/chat-engine/contracts/chat-http.md`), do código deste repositório (`stack/compose.yaml`, `stack/up.sh`, `stack/down.sh`, `src/artigo2md/api/`, `desktop/`) ou do README; a seção "Contratos que esta feature consome" cita a fonte de cada um. O que a feature precisaria e as fontes **não** expõem está em "Lacunas conhecidas", sem suposição. Nomes de comandos Tauri, componentes, telas internas e bibliotecas são decisão do `plan`, não desta spec. Valores marcados `[PROPOSTA — a validar no plan]` são metas de projeto, não dado de sistema externo.
>
> **Escopo**:
> - **Entra nesta feature**: a área "Compartilhamento" do app, com (a) ligar e desligar o túnel (perfil `tunnel` do compose) depois do aviso obrigatório; (b) criar, listar e revogar tokens, com o valor visível uma única vez; (c) registro de acessos e custo por token; (d) a ação que corta todo acesso externo na hora; (e) indicador do estado do compartilhamento visível em qualquer tela; (f) identificação das conversas externas na lista do assistente; (g) os quatro avisos obrigatórios do roadmap.
> - **Fica fora**: mudar o gateway, os contratos ou o compose da `chat-gateway` (qualquer lacuna que exija isso vira pendência registrada, não alteração escondida); editar token já emitido (o contrato não tem rota de edição); listar registros de acesso sem token reconhecido; editar limites de requisições, de gerações simultâneas ou a lista de origens de navegador; criar ou gerenciar a conta, o túnel e o endereço público na Cloudflare; contas, login e multiusuário (os tokens não são contas; fonte: `docs/briefing.md`, "Fora de Escopo"); abrir o navegador ou testar o endereço público a partir do app.

## Clarifications

### Session 2026-12-09

- Q: Quem vê o aviso e quando? → A: o aviso do operador do túnel aparece **a cada vez** que o usuário liga o túnel, com confirmação explícita; não há opção de "não mostrar de novo". Derivado da Exceção B ("antes de ligar, o usuário é avisado", fonte: `docs/constitution.md`) e do fato de o contrato não trazer nenhuma noção de aceite persistente do túnel. A fonte sustenta o aviso antes de ligar, mas não diz que ele se repete a cada vez; a repetição foi proposta pelo agente e **validada pelo dono do produto** (block-002, item 4, dec-032, 2026-12-10), deixando de ser premissa do agente. Aplicada em FR-002.
- Q: O que o botão "Cortar todo acesso externo" faz? → A: desliga o túnel **e** revoga todos os tokens ativos; as duas partes são tentadas independentemente e o resultado de cada uma é mostrado. Premissa do agente **confirmada por fonte** quanto ao que cada parte faz: "desligar corta o acesso na hora" (`docs/constitution.md`, Exceção B) e a rota que revoga todos os tokens ativos e cancela as gerações em andamento, idempotente, com resposta `revoked_tokens` e `cancelled_generations` (`docs/specs/chat-gateway/contracts/gateway-local-http.md`, "revoke-all"; `docs/specs/chat-gateway/spec.md`, FR-014). Que um único botão faça as duas coisas é composição do app (decisão do roadmap, `docs/roadmap.md`, "botão que corta todo acesso externo na hora"). Aplicada em FR-014 a FR-017.
- Q: O que o app mostra como "endereço do túnel"? → A: nada que o app descubra sozinho: o contrato da `chat-gateway` não expõe o endereço público, que é configurado na conta Cloudflare do usuário (fonte: `stack/compose.yaml`, comentário do serviço `cloudflared`; `docs/specs/chat-gateway/spec.md`, FR-024). O app oferece um campo opcional em que o usuário digita o endereço para consulta e cópia; ele nunca é verificado nem acessado pelo app (FR-037 de `desktop-stack-control`, só loopback). Premissa **confirmada por fonte** (ausência do endereço nas rotas e no compose). Aplicada em FR-008.
- Q: Ao fechar o app com o túnel ligado, o que acontece? → A: o app **pergunta a cada vez**, com "Desligar e sair" como opção padrão (as outras: "Sair sem desligar" e "Cancelar"). (block-001, Q1=C; dec-013) Aplicado em FR-013 e nos casos de borda.
- Q: Qual o escopo dessa política de saída? → A: fechar a janela e encerrar o app pelos caminhos normais; o encerramento forçado (kill, queda de energia, falha do processo) **não é tratado**: o túnel pode continuar ligado e o app, ao reabrir, mostra o estado real (FR-001, US2 cenário 5). (block-001, Q2=A; dec-013) Aplicado em FR-013.
- Q: O usuário pode guardar a escolha de saída? → A: sim, em Configurações, o usuário pode guardar a preferência de saída ("sempre desligar e sair" ou "sair sem desligar"); enquanto nenhuma preferência estiver guardada, vale "perguntar a cada vez". (block-001, Q3=B; dec-013) Aplicado em FR-013.
- Q: E se a saída não conseguir desligar o túnel? → A: o app avisa, mostra o comando documentado para desligar à mão e oferece "Tentar de novo" ou "Sair assim mesmo". (dec-011, Q4=A) O comando vem do `README.md` (seção "Gateway externo do chat") e do comentário "Desligar" de `stack/compose.yaml`: `docker compose ... --profile tunnel stop cloudflared`; o texto exato e o caminho do projeto Compose são definidos no `plan` a partir dessas fontes. Aplicado em FR-013.

### Session 2026-12-10 (resposta do dono do produto ao block-002; dec-032)

- Q: Qual o critério de contraste (FR-036)? → A: o da própria interface do app desktop: a área "Compartilhamento" segue os tokens de cor e de contraste já usados no restante do app, **sem limiar numérico próprio** nesta feature. (block-002, item 1)
- Q: As metas de 2 minutos (SC-001) e de 10 segundos (SC-003) valem? → A: **confirmadas** pelo dono do produto; deixam de ser `[PROPOSTA]`. (block-002, item 2)
- Q: O valor do token copiado na área de transferência vira requisito? → A: **não**; é risco residual **aceito** (o app não limpa a área de transferência). Registrado em "Riscos residuais aceitos". (block-002, item 3)
- Q: Os riscos residuais do plan são aceitos? → A: **sim**: valor do token na área de transferência, TOCTOU do arquivo do token do túnel, token do túnel da Cloudflare não invalidado pelo corte e R7 (`COMPOSE_PROFILES`, tratado pela recusa de iniciar de FR-043). (block-002, item 5)

## User Scenarios & Testing

### User Story 1 - Criar, listar e revogar tokens de acesso (Priority: P1)

O dono do acervo abre a área "Compartilhamento" e emite um token informando um rótulo, os projetos liberados, a validade e o teto de custo. O valor do token aparece uma única vez, numa janela própria, com ação de copiar e a advertência de que não poderá ser visto de novo. A lista mostra cada token com rótulo, projetos, estado (ativo, expirado, revogado), validade, último uso, custo calculado contra o teto e, quando houver, o motivo de bloqueio. O dono revoga um token com uma ação e confirmação, e o app informa quantas gerações em andamento foram encerradas.

**Why this priority**: sem token não há acesso externo utilizável nem como conter um acesso já dado; e a área funciona sem o túnel ligado (o gateway já é testável localmente), por isso é um MVP isolado e a base das demais stories.

**Independent Test**: com a infraestrutura no ar e sem túnel, emitir um token com dois projetos, validade e teto; conferir que o valor aparece uma vez e some ao fechar a janela; listar e ver o token sem valor; revogar e ver o estado "revogado" e a contagem de gerações encerradas.

**Acceptance Scenarios**:

1. **Given** a infraestrutura no ar e ao menos um projeto ativo, **When** o usuário preenche rótulo, projetos, validade e teto de custo e confirma, **Then** o app mostra o valor do token uma única vez, com ação de copiar, e a lista passa a incluir o token novo sem o valor.
2. **Given** a janela do valor aberta, **When** o usuário a fecha, **Then** o valor deixa de estar disponível em qualquer parte do app (lista, detalhe, configurações) e não há como recuperá-lo; para ter outro acesso é preciso emitir novo token.
3. **Given** um pedido de emissão recusado pela API (validade no passado, acima do máximo, sem projeto, projeto inexistente ou arquivado, teto zero, negativo, acima do máximo ou fora do formato), **When** o usuário envia, **Then** nenhum token é criado, o app mostra a recusa em português citando só o nome do campo e mantém o formulário preenchido para correção.
4. **Given** um token ativo, **When** o usuário o revoga e confirma, **Then** o app mostra o token como "revogado" e informa quantas gerações em andamento foram encerradas.
5. **Given** um token já revogado, **When** o usuário pede revogação de novo (por exemplo de outra janela ou instância do app), **Then** o app trata como sucesso sem efeito novo e mostra o estado atual.
6. **Given** um token ativo bloqueado por teto de custo ou por limite de respostas sem custo calculado, **When** o usuário vê a lista, **Then** o motivo do bloqueio aparece em português, com a explicação de como reabilitar: emitir outro token ou apagar conversas externas do token, o que devolve orçamento a ele.
7. **Given** mais tokens do que cabem numa página, **When** o usuário aciona "Carregar mais" ao fim da lista (mecanismo único de páginas, FR-044), **Then** todos os tokens são alcançáveis, do mais recente ao mais antigo, e a ação some quando não há mais páginas.
8. **Given** a infraestrutura no ar e **nenhum projeto ativo**, **When** o usuário abre "Novo token", **Then** o app diz em português que não há projeto ativo para liberar, oferece o atalho "Abrir Projetos" e não permite enviar a emissão (nenhuma chamada à API é feita), coerente com FR-018 ("só projetos ativos") e FR-041.
9. **Given** nenhum token emitido, **When** o usuário abre a lista, **Then** vê o estado vazio de FR-041 com a ação "Novo token".

---

### User Story 2 - Ligar e desligar o túnel depois do aviso (Priority: P1)

O usuário que quer compartilhar liga o túnel pela área "Compartilhamento". Antes de ligar, o app mostra o aviso obrigatório: o operador do túnel (Cloudflare) enxerga o conteúdo trafegado (perguntas, respostas e trechos citados), a confidencialidade em trânsito depende da borda da Cloudflare, e o trecho entre o `cloudflared` e o gateway usa HTTP na rede interna do compose. Só depois de uma confirmação explícita o túnel é ligado. O estado (desligado, ligando, ligado, com problema) é mostrado em texto, e o túnel é desligado com uma ação. O túnel nunca está ligado ao abrir o app a menos que já estivesse ligado antes (o app mostra o estado real, não presume).

**Why this priority**: é o ato central da Exceção B da constitution (acesso externo ligado pelo usuário, com aviso) e o motivo de o app existir como controle; depende de token (US1) para ser útil, mas é testável sozinho (ligar, ver o estado, desligar).

**Independent Test**: com a infraestrutura no ar e um arquivo de token de túnel fornecido pelo usuário, ligar o túnel (com a conta Cloudflare real, conferência manual do operador; nos testes automatizados, com o Compose e o runtime simulados), conferir que o aviso apareceu antes e exigiu confirmação, ver o estado "ligado" e desligar, conferindo "desligado".

**Acceptance Scenarios**:

1. **Given** o túnel desligado e as condições atendidas, **When** o usuário pede para ligar, **Then** o app mostra o aviso do operador do túnel e só liga depois da confirmação explícita; cancelar o aviso não liga nada.
2. **Given** o túnel ligado, **When** o usuário pede para desligar, **Then** o túnel é desligado, o estado passa a "desligado" e nenhum pedido externo chega mais ao gateway.
3. **Given** a infraestrutura parada ou o gateway não saudável, **When** o usuário pede para ligar, **Then** o app recusa em português, explica que o túnel depende do gateway no ar e leva ao painel de infraestrutura, sem executar nada.
4. **Given** ainda não há arquivo de token do túnel configurado, **When** o usuário abre a área ou pede para ligar, **Then** o app mostra o passo de configuração (US6) e não liga nada.
5. **Given** o túnel ligado por uma sessão anterior do app ou fora dele, **When** o app abre, **Then** o estado mostrado é o real (ligado) e o aviso de privacidade fica visível na área, com a ação de desligar e a de cortar tudo à mão.
6. **Given** o usuário pede "Parar infraestrutura" com o túnel ligado, **When** a operação termina, **Then** o túnel também foi desligado (o script de derrubar da stack não o derruba, fonte: `stack/down.sh` e README), e nenhum `cloudflared` resta em execução.
7. **Given** o túnel ligado, **When** o usuário vê qualquer outra tela do app, **Then** a barra de status mostra, em texto (nunca só cor), que o acesso externo está ligado.
8. **Given** o túnel ligado e nenhuma preferência de saída guardada, **When** o usuário fecha o app, **Then** o app pergunta com "Desligar e sair" como padrão; escolhendo-o, o túnel é desligado antes de o app encerrar, e se o desligamento falhar o app avisa, mostra o comando manual e oferece "Tentar de novo" ou "Sair assim mesmo" (cobre FR-013).
9. **Given** uma preferência de saída guardada em Configurações, **When** o usuário fecha o app com o túnel ligado, **Then** o app aplica a preferência sem perguntar; sem túnel ligado, o app fecha sem pergunta alguma.

---

### User Story 3 - Cortar todo acesso externo na hora (Priority: P1)

Num único botão à mão (a partir de qualquer tela enquanto o túnel está ligado; com o túnel desligado, a partir da área "Compartilhamento", FR-014), o usuário corta todo acesso externo: o túnel é desligado e todos os tokens ativos são revogados, com as gerações em andamento encerradas. Uma confirmação curta descreve o efeito (inclusive que a revogação não se desfaz) e o resultado mostra, separadamente, o estado do túnel, quantos tokens foram revogados e quantas gerações foram encerradas. Se uma das partes falhar, a outra ainda é feita e o app diz claramente o que falta.

**Why this priority**: é o requisito de segurança do roadmap ("botão que corta todo acesso externo na hora") e da Exceção B; o usuário precisa dele nos momentos em que algo parece errado, por isso fica P1 mesmo com custo de implementação pequeno.

**Independent Test**: com túnel ligado e dois tokens ativos (um com geração em andamento, em ambiente de teste), acionar o corte e conferir túnel desligado, ambos revogados, geração encerrada, resultado por parte; repetir sem nada ligado e sem tokens e conferir sucesso idempotente.

**Acceptance Scenarios**:

1. **Given** túnel ligado e tokens ativos, **When** o usuário aciona o corte e confirma, **Then** o túnel passa a desligado, todos os tokens ativos passam a revogados e o resultado informa a quantidade de tokens revogados e de gerações encerradas.
2. **Given** a API fora do ar mas o Docker disponível, **When** o usuário aciona o corte, **Then** o túnel é desligado e o app informa que os tokens não puderam ser revogados agora, com o próximo passo (tentar de novo quando a API voltar), sem marcar o corte como completo.
3. **Given** o Docker indisponível mas a API no ar, **When** o usuário aciona o corte, **Then** os tokens são revogados e o app informa que não conseguiu desligar o túnel, com o comando documentado para fazê-lo à mão e a orientação de que, sem o gateway alcançável por ele, nenhum token vale.
4. **Given** nenhum túnel ligado e nenhum token ativo, **When** o usuário aciona o corte, **Then** o app responde sucesso sem efeito novo (idempotente) e diz que já não havia acesso externo.
5. **Given** o túnel ligado e o app em qualquer tela, **When** o usuário quer cortar o acesso, **Then** a ação está a no máximo dois passos de interação, contada a confirmação: (1) acionar o indicador da barra de status, (2) confirmar (definição de "passo" em FR-014), sem navegar por menus.
6. **Given** o túnel desligado (com ou sem token ativo), **When** o usuário quer cortar o acesso, **Then** a ação "Cortar todo acesso externo" está visível no cabeçalho da área "Compartilhamento", em todas as abas; a partir de outra tela o caminho é a entrada da faixa de ícones, a ação e a confirmação (FR-014).
7. **Given** o diálogo de confirmação do corte aberto, **When** o usuário o fecha sem escolher (Esc, clique fora ou botão de fechar), **Then** nada é desligado nem revogado, como em "Cancelar" (FR-042).

---

### User Story 4 - Ver o registro de acessos e o custo por token (Priority: P2)

Para cada token, o usuário abre o registro de acessos (quando, método, rota, resultado traduzido, status, origem, quantas vezes se repetiu e se o registro veio da API ou do gateway) e vê o custo calculado contra o teto, as respostas sem custo calculado contra o limite e o último uso. O usuário pode apagar o registro do token, depois de aviso de que ele guarda o IP de quem acessa (dado pessoal de terceiros) e de que apagar o registro é definitivo.

**Why this priority**: a Exceção B exige que todo acesso externo fique registrado no histórico local; ver esse histórico e o custo é o que permite ao dono decidir revogar. Não bloqueia emitir nem cortar, por isso P2.

**Independent Test**: com um token usado algumas vezes (algumas recusas incluídas, em ambiente de teste), abrir o registro e conferir campos, tradução do resultado e paginação; apagar o registro e conferir que fica vazio, que o token permanece e que o custo do token não muda.

**Acceptance Scenarios**:

1. **Given** um token com acessos, **When** o usuário abre o registro, **Then** os acessos aparecem do mais recente ao mais antigo com data e hora, método, rota (modelo, sem valores), status, resultado em português, origem (IP, quando existir), repetições e canal de origem do registro.
2. **Given** um resultado ou campo desconhecido do app (valor novo e aditivo do contrato), **When** o registro é exibido, **Then** o app mostra o valor original sem quebrar e não esconde o acesso.
3. **Given** o registro aberto, **When** o usuário pede para apagá-lo, **Then** o app avisa que o registro guarda o IP de quem acessa e que a ação é definitiva, e só apaga após confirmação; o token e o custo acumulado dele não mudam.
4. **Given** um token, **When** a tela dele é aberta, **Then** ela mostra o custo calculado, o teto, a contagem de respostas sem custo calculado e o limite dela, e deixa claro que o custo calculado não inclui as respostas sem custo calculado.
5. **Given** registros demais para uma página, **When** o usuário aciona "Carregar mais" (o mesmo mecanismo da lista de tokens, FR-044), **Then** todos os registros do token são alcançáveis, do mais recente ao mais antigo.
6. **Given** um token sem nenhum registro de acesso (ou depois de apagar o registro), **When** o usuário abre o registro, **Then** vê o estado vazio de FR-041, sem erro, e o aviso do IP (FR-027) continua visível.
7. **Given** o diálogo de apagar o registro aberto, **When** o usuário o fecha sem escolher (Esc, clique fora ou botão de fechar), **Then** nada é apagado, como em "Cancelar" (FR-042).

---

### User Story 5 - Identificar e tratar as conversas externas na lista do assistente (Priority: P3)

Conversas criadas por clientes externos aparecem na lista do assistente identificadas como externas, com o rótulo do token que as criou, e podem ser filtradas (só do app, só externas, de um token). Ao apagar uma conversa externa, o app avisa que isso devolve orçamento ao token (reduz o custo calculado e a contagem de respostas sem custo calculado).

**Why this priority**: o contrato entrega só o campo que as identifica e deixa para esta feature agrupar, avisar e filtrar (fonte: `docs/specs/chat-gateway/contracts/gateway-local-http.md`, "Conversas externas no app"); sem isso a lista mistura conversas do usuário com as de terceiros, mas nada de segurança depende dela.

**Independent Test**: com uma conversa do app e duas externas de tokens diferentes (simuladas na API de teste), conferir os rótulos, os filtros e o aviso ao apagar.

**Acceptance Scenarios**:

1. **Given** conversas do app e externas, **When** o usuário abre a lista do assistente, **Then** as externas trazem uma marca textual "externa" e o rótulo do token; as do app não trazem marca.
2. **Given** a lista de conversas, **When** o usuário filtra por "só do app", "só externas" ou por um token, **Then** só as conversas correspondentes aparecem, considerando **todas** as conversas (não só as já carregadas): ao ativar um filtro diferente de "todas" o app carrega as páginas restantes e mostra o andamento (FR-029).
3. **Given** uma conversa externa, **When** o usuário pede para apagá-la, **Then** o app avisa que isso devolve orçamento ao token antes de confirmar.
4. **Given** uma conversa externa de token já revogado ou cujo rótulo não pode ser resolvido, **When** a lista é exibida, **Then** ela continua marcada como externa, sem inventar rótulo.

---

### User Story 6 - Configurar o túnel pela primeira vez (Priority: P2)

Quem nunca ligou o túnel é guiado, em português e sem terminal, pelo que precisa: ter um túnel nomeado na própria conta Cloudflare, com o destino público apontando para o gateway, e um arquivo com o token do túnel guardado fora do repositório; o app registra qual é esse arquivo, confere que ele existe e é utilizável, sem nunca abrir, mostrar nem copiar o conteúdo.

**Why this priority**: sem a configuração a US2 não liga; mas ela é feita uma vez, e o gateway e os tokens funcionam localmente sem ela, por isso P2.

**Independent Test**: sem arquivo configurado, ligar é recusado com o guia; indicar um caminho inexistente, vazio ou dentro do repositório é recusado com motivo; indicar um arquivo válido libera a ação "Ligar"; nenhum teste, log ou configuração contém o conteúdo do arquivo.

**Acceptance Scenarios**:

1. **Given** nenhuma configuração do túnel, **When** o usuário abre a área, **Then** vê o passo "Configurar o túnel" com o que é necessário e onde obter cada coisa, com fonte oficial registrada no `plan` (o app não presume nomes de menus nem endereços da Cloudflare).
2. **Given** um caminho indicado, **When** o caminho não é absoluto, não existe, não é um arquivo comum (inclui link simbólico, que é recusado), está vazio, não é legível, está dentro da pasta do repositório ou contém caracteres que o `.env` não comporta (FR-009), **Then** o app recusa com o motivo específico em português e não grava a indicação; permissão de leitura ampla (grupo ou outros) gera só um aviso, sem recusa.
3. **Given** um caminho válido, **When** o usuário confirma, **Then** o app o registra, mostra o caminho (nunca o conteúdo) e libera a ação de ligar.
4. **Given** o arquivo configurado removido ou trocado por fora do app, **When** o usuário vai ligar o túnel, **Then** o app percebe antes de chamar o Docker, informa em português e leva de volta ao passo de configuração.
5. **Given** o túnel ligado ou ligando, **When** o usuário tenta indicar outro arquivo de token, **Then** o app recusa em português ("desligue o túnel antes de trocar o arquivo do token"), sem gravar nada: a troca só valeria a partir da próxima ligação (FR-009).

---

### Edge Cases

- Infraestrutura parada ou API fora do ar ao abrir "Compartilhamento": a lista e o registro não carregam; o app mostra o motivo em português e leva ao painel de infraestrutura; o botão de corte continua oferecido e executa o que for possível (US3).
- Token do app ausente ou recusado pela API (`app_token_invalid`, `assistant_not_configured`): o app trata como "assistente/gestão não configurado" com o próximo passo, nunca mostra o token do app.
- Gerações simultâneas em andamento ao revogar ou cortar: o app mostra quantas foram encerradas (valor devolvido pela API), sem deduzi-lo.
- Duas operações de ciclo de vida ao mesmo tempo (ligar, desligar, parar infraestrutura, cortar): uma só por vez, a outra é recusada com aviso, inclusive vinda de segunda instância do app (mesma regra de `desktop-stack-control`, FR-015).
- Janela do valor do token aberta e o app fechado, minimizado ou a tela trocada: o valor deixa de existir ao fechar a janela; nada o guarda em disco, estado do app ou registro; o usuário é avisado antes de fechar sem ter copiado.
- Usuário digita rótulo longo, vazio ou com caracteres de controle: validação antes de enviar quando possível; a recusa da API (rótulo fora de 1 a 200 caracteres) é traduzida.
- Token expira com o app aberto: a lista passa a "expirado" na próxima leitura sem ação do usuário.
- Projeto do escopo do token arquivado ou excluído depois: o app mostra o token como existe, com o projeto indicado como indisponível, sem inventar o nome; não há edição de escopo.
- Muitos tokens ativos: a listagem é paginada; o contrato não impõe limite global de tokens nem de gerações simultâneas (risco aceito pelo operador da `chat-gateway`, fonte: `docs/specs/chat-gateway/spec.md`, FR-018, nota de risco).
- Assistente indisponível (sem chave, aviso do LLM não aceito, Ollama fora): o app informa que clientes externos receberão recusa, pois o gateway usa o mesmo motor (fonte: `docs/specs/chat-gateway/spec.md`, US1 cenário 5), e leva às configurações do assistente.
- Túnel ligado e Docker parado depois (por fora do app): o app mostra o estado real, "com problema" ou "desligado", e nunca "ligado" por inércia.
- Runtime de containers em estado `dockerUntrusted` ou ausente: o túnel não liga e o app mostra o diagnóstico existente de `desktop-stack-control`.
- Falha parcial do corte (túnel desligado e revogação falhou, ou o contrário): resultado por parte, sem marcar sucesso total (US3).
- App fechado com o túnel ligado: o app pergunta a cada vez ("Desligar e sair" padrão), salvo preferência guardada em Configurações; falha ao desligar na saída leva a "Tentar de novo" ou "Sair assim mesmo" com o comando manual (FR-013). Encerramento forçado do app (kill, queda de energia, falha do processo) não é tratado: o túnel pode seguir ligado e o app, ao reabrir, mostra o estado real.
- Texto vindo do servidor (rótulo digitado pelo usuário, rota, origem) pode conter qualquer caractere: é exibido como texto puro, nunca interpretado como marcação.
- Estados vazios (nenhum token, registro vazio, nenhuma conversa externa, nenhum projeto ativo para emitir) e fechar diálogos sem escolher (Esc, clique fora, botão de fechar): FR-041 e FR-042.
- Falha de transporte ao emitir um token (tempo esgotado ou conexão perdida depois do envio): emitir não é idempotente e o app não sabe se o token foi criado; o app não repete o pedido sozinho e orienta conferir a lista de tokens antes de emitir de novo (fonte: `contracts/tauri-commands.md`, "Tokens e registros").

## Requirements

### Functional Requirements

**Túnel (US2, US6)**

- **FR-001**: O sistema MUST oferecer, na área "Compartilhamento", as ações "Ligar túnel" e "Desligar túnel", e MUST mostrar o estado do túnel em texto entre "desligado", "ligando", "ligado" e "com problema", com o horário da última verificação. O estado MUST ser lido da situação real da infraestrutura a cada abertura do app e a cada verificação periódica, nunca presumido.
- **FR-002**: Antes de **cada** vez que ligar o túnel, o sistema MUST mostrar o aviso de privacidade obrigatório com os seguintes pontos (fonte: `docs/roadmap.md`, "Avisos obrigatórios", itens (a) e (d); `docs/constitution.md`, Exceção B): (i) o operador do túnel (Cloudflare) enxerga o conteúdo trafegado, isto é, perguntas, respostas e trechos citados; (ii) a confidencialidade em trânsito depende da borda da Cloudflare e o trecho entre o `cloudflared` e o gateway usa HTTP na rede interna do compose; (iii) o arquivo com o token do túnel fica fora do repositório e é montado só para leitura. O sistema MUST ligar o túnel somente após confirmação explícita; cancelar ou fechar o aviso MUST NOT ligar nada. O aviso MUST NOT oferecer opção de nunca mais mostrar.
- **FR-003**: O túnel MUST vir desligado: o app MUST NOT ligá-lo ao abrir, ao iniciar a infraestrutura, ao reabrir nem em qualquer ação que não seja o pedido explícito do usuário (fonte: `docs/constitution.md`, Exceção B; `stack/compose.yaml`, perfil `tunnel`).
- **FR-004**: O sistema MUST ligar o túnel somente com o gateway saudável (fonte: `stack/compose.yaml`, `cloudflared` depende de `gateway` saudável) e com a configuração do túnel válida (FR-009); caso contrário MUST recusar em português, explicar o que falta e levar à tela que resolve, sem executar nenhuma operação. Desligar MUST funcionar sempre que o Docker estiver disponível, inclusive com a API fora do ar.
- **FR-005**: Desligar o túnel MUST encerrar o `cloudflared` de modo que nenhum pedido externo chegue ao gateway (fonte: `docs/specs/chat-gateway/spec.md`, US6 cenário 3). Ligar e desligar MUST ser idempotentes, mostrando "já estava ligado" ou "já estava desligado" em vez de erro.
- **FR-006**: A ação "Parar infraestrutura" de `desktop-stack-control` MUST também desligar o túnel quando ele estiver ligado, porque o script de derrubar da stack não leva o perfil `tunnel` e não derruba o `cloudflared` (fonte: `README.md`, seção "Gateway externo do chat"; `stack/compose.yaml`, comentário "Desligar"). Ao fim da parada MUST NOT restar `cloudflared` em execução.
- **FR-007**: O sistema MUST mostrar, enquanto o túnel estiver ligado, um indicador em texto na barra de status, visível em qualquer tela, com acesso direto à ação de cortar todo acesso externo (FR-014). Com o túnel desligado o indicador não é exibido (o corte segue acessível pela área "Compartilhamento", FR-014). O indicador MUST NOT depender só de cor (mesma regra de acessibilidade de `desktop-stack-control`, FR-042).
- **FR-008**: O sistema MUST permitir ao usuário registrar, opcionalmente, o endereço público do túnel como texto livre, para consulta e cópia na área "Compartilhamento". O sistema MUST NOT verificar, acessar nem abrir esse endereço, MUST NOT afirmar que ele está funcionando e MUST rotulá-lo como "informado por você". Sem fonte no contrato para o endereço, o app nunca o preenche sozinho.
- **FR-009**: O sistema MUST permitir indicar o arquivo que contém o token do túnel, validar o caminho (existe, é arquivo comum, não vazio, legível, fora da pasta do repositório) e registrá-lo para uso pelo compose (fonte: `stack/compose.yaml`, `ARTIGO2MD_TUNNEL_TOKEN_FILE`; README). O sistema MUST NOT ler o conteúdo do arquivo além do necessário para a verificação de que não está vazio, MUST NOT exibi-lo, copiá-lo, registrá-lo em log nem incluí-lo em mensagem de erro, relatório ou configuração do app, e MUST NOT passar o token do túnel pela linha de comando nem por variável de ambiente de nenhum processo (fonte: `docs/specs/chat-gateway/spec.md`, FR-022). Como o caminho vai para uma linha do `<repo>/stack/.env` (fonte: `research.md`, Decision 6), a validação MUST também recusar, cada uma com motivo próprio em português (os motivos de `TunnelConfig.status`, `data-model.md`): caminho não absoluto; link simbólico (o caminho é avaliado sem seguir o link, e um link é "não é arquivo comum"); caractere de controle, `$`, aspas ou `#` no caminho e espaço nas pontas, que o formato do `.env` não comporta com segurança (proteção contra injeção de linha no `.env`). Arquivo legível por grupo ou outros gera aviso, não recusa. A validação MUST ser refeita a cada "Ligar". A aceitação de espaço interno no caminho depende da verificação opt-in de `research.md`, Decision 6 (risco R2); até lá o requisito não a afirma. O sistema MUST recusar trocar o arquivo registrado enquanto o túnel estiver ligado ou ligando (`tunnelRunning`): a troca só teria efeito na próxima ligação e deixaria o estado mostrado ambíguo; o usuário desliga antes.
- **FR-010**: O sistema MUST oferecer um guia curto de configuração do túnel (US6), em português e para pessoas não técnicas, cujo conteúdo sobre a Cloudflare (criar o túnel nomeado, apontar o destino público para o gateway, obter o token) MUST se basear na documentação oficial da Cloudflare, conferida na etapa `plan` com a fonte registrada; esta spec não presume nenhum nome de menu, passo ou endereço da Cloudflare. O guia MUST funcionar sem internet, mostrar endereços como texto copiável e MUST NOT abrir o navegador nem baixar nada. O guia MUST incluir um passo final de segurança, com a mesma fonte oficial registrada no `plan` (`research.md`, Decision 3, página de permissões de túnel remoto): quem tem o token do túnel pode rodar o túnel e, na suspeita de vazamento, o token deve ser trocado na Cloudflare ("Rotate token", o que desconecta as réplicas existentes) e o arquivo indicado no app atualizado, porque o corte do app (FR-014) não invalida esse token.
- **FR-011**: O sistema MUST mostrar, sempre que a área exibir o estado "ligado", um lembrete resumido do aviso de privacidade (FR-002) com a ação de desligar e a de cortar tudo.
- **FR-012**: Se o assistente estiver indisponível (sem chave, aviso do provedor não aceito, Ollama fora), o sistema MUST avisar na área "Compartilhamento" que clientes externos serão recusados por esse motivo e MUST levar às configurações do assistente (fonte: `docs/specs/chat-gateway/spec.md`, US1 cenário 5; `docs/specs/llm-providers/contracts/assistant-http.md`).
- **FR-013**: Ao fechar a janela e encerrar o app com o túnel ligado (fechar o app não derruba a infraestrutura, fonte: `docs/specs/desktop-stack-control/spec.md`, FR-024; logo o acesso externo continuaria sem o app aberto), o sistema MUST seguir a política abaixo, visível ao usuário:
  - **(a) Pergunta a cada vez**: enquanto nenhuma preferência de saída estiver guardada, o sistema MUST perguntar, com as opções "Desligar e sair" (padrão, com o foco inicial), "Sair sem desligar" e "Cancelar" (volta ao app, nada é desligado nem encerrado). A pergunta MUST dizer em texto que, saindo sem desligar, o acesso externo continua ligado sem o app aberto.
  - **(b) Preferência guardada**: o usuário MUST poder guardar, em Configurações, a preferência de saída ("sempre desligar e sair" ou "sair sem desligar") e MUST poder voltar a "perguntar a cada vez". Com preferência guardada, o sistema MUST NOT perguntar e MUST mostrar a preferência vigente na área "Compartilhamento" e em Configurações. Só o valor da preferência é persistido.
  - **(c) Falha ao desligar na saída**: se "Desligar e sair" (ou a preferência "sempre desligar e sair") não conseguir desligar o túnel, o sistema MUST NOT encerrar em silêncio: MUST avisar em português, mostrar o comando documentado para desligar à mão (fonte: `README.md`, seção "Gateway externo do chat"; `stack/compose.yaml`, comentário "Desligar"; texto exato definido no `plan` a partir dessas fontes) e oferecer "Tentar de novo" ou "Sair assim mesmo".
  - **(d) Escopo**: a política cobre apenas o fechamento normal da janela e o encerramento do app; o encerramento forçado (kill, queda de energia, falha do processo) NÃO é tratado, e o estado ao reabrir é o real (FR-001). Sem túnel ligado, a saída segue o comportamento já existente, sem pergunta. **Estado não confirmado** (decisão do operador, dec-054 e dec-077): se a sondagem do estado do túnel na saída falhar ou vier ilegível com o runtime pronto, o sistema MUST tratá-lo como "possivelmente ligado" e MUST NOT fechar sem perguntar, respeitando a preferência de (b): com "perguntar a cada vez" mostra o diálogo de (a) com texto que diz, sem afirmar que o túnel está ligado, que o estado não pôde ser confirmado; com "sempre desligar e sair" tenta desligar (falha segue (c)); com "sair sem desligar" sai. A segunda instância do app (somente leitura, sem como desligar) e a saída sem runtime pronto ou sem repositório válido seguem o comportamento existente, sem pergunta.
  - **(e) Concorrência**: a saída que desliga o túnel é uma operação de ciclo de vida e obedece FR-033.

**Corte de todo acesso externo (US3)**

- **FR-014**: O sistema MUST oferecer a ação "Cortar todo acesso externo", acessível em no máximo dois passos de interação de qualquer tela (FR-007), que (a) desliga o túnel, (b) revoga todos os tokens ativos e (c) encerra as gerações em andamento dos tokens (fonte: `docs/specs/chat-gateway/contracts/gateway-local-http.md`, "revoke-all"). A ação MUST pedir uma confirmação curta que diga que a revogação não se desfaz e MUST NOT exigir mais que essa confirmação. **Passo de interação** é uma ação deliberada do usuário (clique ou ativação por teclado) que avança rumo ao corte; trocar de tela, acionar o indicador, acionar a ação e confirmar contam um passo cada, e **a confirmação entra na conta**. Alcance: (a) com o túnel ligado, a ação MUST estar a no máximo dois passos de qualquer tela: acionar o indicador de FR-007 (1) e confirmar (2); (b) com o túnel desligado (haja ou não token ativo, inclusive com a API fora do ar), não há indicador, e a ação MUST ficar visível no cabeçalho da área "Compartilhamento", em todas as abas (dois passos a partir de dentro da área: acionar e confirmar; a partir de outra tela, mais o passo de abrir a área pela faixa de ícones). A garantia de "no máximo dois passos de qualquer tela" vale, portanto, enquanto o túnel está ligado, que é quando existe caminho externo até o gateway; sem túnel, nenhum token vale (US3 cenário 3). Estender o indicador da barra de status para o caso "túnel desligado e tokens ativos" exigiria que a barra consultasse a API periodicamente, o que esta spec não prevê. O corte MUST NOT invalidar o token do túnel da Cloudflare, que pertence à conta do usuário e está fora do alcance do app; o guia (FR-010) orienta como rotacioná-lo em suspeita de vazamento (fonte: `research.md`, Decision 3).
- **FR-015**: As partes do corte MUST ser tentadas independentemente: a falha de uma MUST NOT impedir a outra. O resultado MUST mostrar separadamente o estado do túnel, a quantidade de tokens revogados e a de gerações encerradas (valores devolvidos pela API, nunca estimados), e MUST dizer em português o que ficou por fazer e o próximo passo quando alguma parte falhar, sem marcar sucesso total.
- **FR-016**: O corte MUST ser idempotente: sem túnel ligado e sem token ativo, MUST responder sucesso informando que não havia acesso externo.
- **FR-017**: Depois de um corte completo, o sistema MUST mostrar o estado "sem acesso externo" (túnel desligado e nenhum token ativo) e MUST NOT religar nada automaticamente.

**Tokens (US1)**

- **FR-018**: O sistema MUST permitir emitir um token informando rótulo, projetos liberados (ao menos um, só projetos ativos, sem repetição), validade (data e hora futuras com fuso) e teto de custo em dólares, todos obrigatórios (entrada: validade como data e hora no fuso local do sistema, com o fuso mostrado no formulário, enviada em ISO-8601 com o deslocamento desse fuso; teto digitado com vírgula ou ponto como separador decimal, de 1 a 6 casas depois dele e sem separador de milhar, enviado como texto no formato do contrato, trocando a vírgula por ponto como texto, sem conversão numérica), sem valores pré-preenchidos para validade e teto (o teto é dinheiro e a validade é exposição: a escolha é do dono). O formulário MUST validar o que for possível antes de enviar e MUST traduzir as recusas da API para português, citando só o nome do campo, mantendo o formulário preenchido (fonte: `docs/specs/chat-gateway/contracts/gateway-local-http.md`, `POST /v1/gateway/tokens`).
- **FR-019**: O app MUST NOT fixar no código os limites superiores de validade e de teto (a API os define por configuração e o contrato os apresenta como padrões de política do operador, não como dado descobrível); MUST mostrar dicas genéricas e depender da recusa da API para o limite em vigor.
- **FR-020**: O valor do token emitido MUST ser mostrado uma única vez, numa janela própria com ação de copiar e advertência clara de que não poderá ser visto de novo (fonte: `docs/specs/chat-gateway/spec.md`, FR-008). O sistema MUST NOT guardar o valor em disco, em estado persistente, em configurações, em log, em relatório, em mensagem de erro nem em teste-fixture; MUST mantê-lo só na memória enquanto a janela estiver aberta e descartá-lo ao fechá-la. Ao fechar a janela sem ter usado a ação de copiar, o sistema MUST avisar antes. O valor copiado permanece na área de transferência do sistema até o usuário copiar outra coisa; o app não a limpa. Esse é um risco residual **aceito pelo dono do produto** (block-002, item 3, dec-032), não um requisito adicional (ver "Riscos residuais aceitos").
- **FR-021**: O sistema MUST listar os tokens, do mais recente ao mais antigo, com paginação que alcance todos (mecanismo e detecção do fim em FR-044), mostrando rótulo, projetos, estado (ativo, expirado, revogado), criação, validade, revogação (quando houver) e último uso, e MUST NOT mostrar o valor do token em lugar algum depois da emissão (fonte: `docs/specs/chat-gateway/contracts/gateway-local-http.md`, `GET /v1/gateway/tokens`).
- **FR-022**: O sistema MUST permitir revogar um token individual, após confirmação, e MUST mostrar o token com estado atualizado e a quantidade de gerações encerradas devolvida pela API. Revogar token já revogado MUST resultar em sucesso sem efeito novo.
- **FR-023**: O sistema MUST mostrar, por token, o custo calculado contra o teto, a contagem de respostas sem custo calculado contra o limite em vigor, a contagem de respostas de custo zero em modelo local quando o contrato a trouxer e, para token ativo bloqueado, o motivo (teto de custo atingido ou limite de respostas sem custo calculado atingido) com a explicação de como reabilitar: emitir outro token ou apagar conversas externas dele (fonte: `docs/specs/chat-gateway/contracts/gateway-local-http.md`, `GatewayToken`). O sistema MUST mostrar valores decimais **devolvidos pela API** exatamente como recebidos (texto, sem reformatar nem converter; isso vale para a exibição, não para a digitação do teto, FR-018) e MUST deixar claro que o custo calculado não soma as respostas sem custo calculado.
- **FR-024**: Todo texto livre vindo do servidor ou do usuário (rótulo, rota, origem) MUST ser exibido como texto puro, nunca interpretado como marcação ou comando.

**Registro de acessos (US4)**

- **FR-025**: O sistema MUST mostrar, por token, o registro de acessos paginado, do mais recente ao mais antigo, com data e hora, método, rota (modelo), status, resultado traduzido para português, origem (IP, quando houver), repetições e canal de origem (API ou gateway), com a paginação de FR-044 (fonte: `docs/specs/chat-gateway/contracts/gateway-local-http.md`, `GET /v1/gateway/tokens/{token_id}/access-records`; `docs/specs/chat-gateway/data-model.md`, AccessRecord). Resultado, método ou canal fora do conjunto que o app conhece MUST ser mostrado pelo valor original, nunca omitido nem causar falha (o contrato só evolui por acréscimos).
- **FR-026**: O sistema MUST permitir apagar o registro de acessos de um token, após aviso de que ele guarda o IP de quem acessa (dado pessoal de terceiros) e de que a ação é definitiva, e MUST deixar claro que o token e o custo dele não são afetados (fonte: `docs/specs/chat-gateway/contracts/gateway-local-http.md`, `DELETE .../access-records`; `docs/roadmap.md`, aviso (b)). Registros sem token reconhecido MUST NOT ser apresentados como alcançados por essa ação (o contrato não os lista nem os apaga).
- **FR-027**: O sistema MUST mostrar o aviso (b) do roadmap, de que o registro guarda o IP de quem acessa, na tela do registro de acessos, de modo visível sem ação do usuário.

**Conversas externas (US5)**

- **FR-028**: O sistema MUST marcar na lista do assistente, em texto, as conversas externas (as que trazem identificador de token do gateway) com o rótulo do token correspondente, e MUST NOT inventar rótulo quando o token não puder ser resolvido (fonte: `docs/specs/chat-engine/contracts/chat-http.md`, campo `gateway_token_id`).
- **FR-029**: O sistema MUST permitir filtrar a lista do assistente por origem (todas, só do app, só externas, por token). O filtro MUST considerar **todas** as conversas, não só as já carregadas: como a API não filtra conversas por token (fonte: `src/artigo2md/api/routes/conversations.py`, parâmetros `project_id`, `limit`, `offset`), ao ativar um filtro diferente de "todas" o app MUST carregar as páginas restantes da lista (mesma regra de fim de FR-044), mostrar em texto que está carregando (com anúncio acessível) e só então apresentar o resultado; sem correspondência, mostra o estado vazio de FR-041.
- **FR-030**: Antes de apagar uma conversa externa, o sistema MUST avisar que isso devolve orçamento ao token (reduz o custo calculado e a contagem de respostas sem custo calculado) (fonte: `docs/roadmap.md`, aviso (c); `docs/specs/chat-gateway/contracts/gateway-local-http.md`, "Como o dono reabilita"). O aviso MUST também estar na tela do token (FR-023).

**Transversais**

- **FR-031**: O app MUST continuar conectando-se somente a `127.0.0.1` (fonte: `docs/specs/desktop-stack-control/spec.md`, FR-037): MUST NOT contatar a Cloudflare, o endereço público do túnel nem qualquer serviço externo, MUST NOT enviar telemetria. Só o contêiner `cloudflared`, iniciado a pedido do usuário, faz tráfego de saída (Exceção B).
- **FR-032**: O app MUST usar para a gestão de tokens apenas as rotas de gestão local do contrato e MUST NOT usar a credencial interna do gateway nem enviar o token do app ao gateway; chamar a gestão por canal externo ou apresentar um token do gateway à API são recusas esperadas do contrato, e o app trata as recusas da API (`app_token_invalid`, `assistant_not_configured`, `origin_not_allowed`, `database_unavailable`, `internal_error`) com mensagem em português e próximo passo.
- **FR-033**: O sistema MUST permitir uma só operação de ciclo de vida por vez entre ligar túnel, desligar túnel, cortar acesso, iniciar e parar infraestrutura e workers, recusando a segunda com aviso em português, inclusive vinda de outra instância do app (mesma regra de `desktop-stack-control`, FR-015). **Exceção, para cumprir FR-015**: no corte, se outra operação de ciclo de vida estiver em andamento, apenas a parte "desligar o túnel" é recusada (relatada como "outra operação em andamento; tente de novo") e a revogação dos tokens é tentada assim mesmo, porque a revogação não é operação de ciclo de vida. A gestão de tokens (emitir, listar, revogar um token, ler e apagar registros) não passa por essa regra (fonte: `research.md`, Decision 8).
- **FR-034**: Operações longas MUST NOT congelar a interface e MUST mostrar a etapa atual; o usuário MUST poder fechar a área "Compartilhamento" sem cancelar uma operação em andamento.
- **FR-035**: Todo texto visível desta feature (telas, avisos, estados, mensagens traduzidas, guia) MUST estar em português do Brasil (Princípio III). Nomes técnicos (rotas, campos, códigos) MUST ficar em inglês no código e nos contratos, e MUST NOT ser a mensagem principal ao usuário.
- **FR-036**: A área "Compartilhamento" MUST ser uma entrada própria da faixa de ícones do app, no padrão de disposição já usado (faixa de ícones, abas, painéis e barra de status, estilo JetBrains), e MUST herdar o padrão de acessibilidade de `desktop-shell` e `desktop-stack-control` (FR-042): operação integral pelo teclado, rótulos acessíveis em português para cada controle, estado e aviso, estado do túnel e do corte comunicados também por texto e por região de anúncio, foco visível, nunca só por cor. Contraste: a área segue os tokens de cor e de contraste já usados no restante do app desktop, sem limiar numérico próprio nesta feature (decisão do dono do produto, block-002, item 1, dec-032).
- **FR-037**: As telas MUST funcionar com a infraestrutura parada no que não depende dela: "Arquivos", "Projetos", "Configurações" e o painel de infraestrutura MUST continuar integralmente utilizáveis; a área "Compartilhamento" MUST abrir e mostrar o motivo em português (FR-004) em vez de falhar.
- **FR-038**: Esta feature MUST NOT alterar o comportamento de `convert`, `doctor`, `serve` nem do worker, e MUST NOT alterar contratos, gateway nem compose da `chat-gateway`. O que ela precisar e o contrato não expuser MUST ser registrado como pendência em "Lacunas conhecidas" ou em bloqueio, nunca contornado por suposição.
- **FR-039**: Toda dependência de código nova e obrigatória MUST se enquadrar no Princípio II da constitution, com a licença conferida em fonte oficial e registrada no `plan`.
- **FR-040**: A feature MUST ser coberta por testes automatizados (`uv run pytest`, `cargo test` e testes npm) que rodam sem Docker, sem rede e sem conta Cloudflare; os que dependem do compose no ar MUST ficar atrás de variável de ambiente, em projeto Compose isolado e sem nunca subir o perfil `tunnel` de verdade (Princípio IV; fonte: `CLAUDE.md`, "Regras do projeto"). Ligar o túnel real é conferência manual do operador (fonte: `README.md`, seção do gateway).

**Estados vazios, diálogos e proteção do aviso (fechamento dos gaps dos checklists)**

- **FR-041**: Os estados vazios MUST ter texto em português e uma ação sugerida (os textos são rascunho de interface, revisão final na implementação): (a) nenhum token emitido: "Nenhum token emitido ainda. Emita um token para liberar projetos do seu acervo a um acesso externo." com a ação "Novo token"; (b) registro de acessos vazio (token sem acessos, ou registro apagado): "Este token ainda não teve acessos registrados." sem erro, com o aviso do IP de FR-027 mantido; (c) nenhuma conversa externa (filtro "só externas" ou "por token" sem correspondência): "Nenhuma conversa externa." com a ação "Mostrar todas"; (d) nenhum projeto ativo na emissão: "Nenhum projeto ativo para liberar. Crie um projeto antes de emitir um token." com o atalho "Abrir Projetos", emissão desabilitada e nenhuma chamada à API (coerente com FR-018).
- **FR-042**: Fechar um diálogo desta feature sem escolher (tecla Esc, clique fora ou botão de fechar) MUST ter o mesmo efeito de "Cancelar": nada é executado, desligado, revogado nem apagado, e o estado anterior permanece. Vale para o aviso do túnel (FR-002), a confirmação do corte (FR-014), a confirmação de revogar um token (FR-022), a confirmação de apagar o registro de acessos (FR-026), o aviso de apagar conversa externa (FR-030) e o diálogo de saída (FR-013, em que fechar equivale a "Cancelar", mantendo o app aberto e o túnel como estava, inclusive no diálogo de falha de FR-013(c)). Exceção declarada: a janela do valor do token (FR-020), cujo fechamento descarta o valor, com o aviso prévio quando não foi copiado.
- **FR-043**: O sistema MUST NOT permitir que o `cloudflared` suba sem o aviso de FR-002 por outro caminho. Se a verificação da tarefa 3.5 (`tasks.md`; risco R7 de `plan.md`) mostrar que uma linha `COMPOSE_PROFILES` em `<repo>/stack/.env` faz o serviço `cloudflared` entrar nos serviços do Compose, o núcleo MUST recusar iniciar a infraestrutura e ligar o túnel enquanto essa linha existir, com mensagem em português que explique como removê-la; se o serviço não entrar, o requisito é dispensado e a evidência fica registrada em Decisão. O resultado da verificação não é presumido por esta spec.
- **FR-044**: A lista de tokens e o registro de acessos MUST usar um único mecanismo de páginas: páginas de 100 (padrão do contrato, faixa 1 a 500) a partir do deslocamento 0, com a ação "Carregar mais" ao fim da lista (operável por teclado, com `aria-busy` enquanto carrega) que anexa a próxima página mantendo a ordem do mais recente ao mais antigo. Como as respostas trazem `limit` e `offset` e **não** trazem total (fonte: `docs/specs/chat-gateway/contracts/gateway-local-http.md`, `GET /v1/gateway/tokens` e `.../access-records`), o fim MUST ser detectado assim: página com menos itens que o `limit` pedido é a última; página cheia não prova que há mais, então "Carregar mais" continua oferecida e, se a página seguinte vier vazia, a ação some e o fim é declarado sem erro (mesma regra da lista de conversas de `desktop-chat`, `research.md` daquela feature, Decision 13). Como novos itens deslocam as páginas por `offset`, o app MUST deduplicar por `id`.

> Decisões de infraestrutura: N/A (a feature não introduz agendador, rotação de chave, política de refresh, serialização entre processos nem armazenamento de dados críticos novo; reutiliza a sondagem periódica do estado da infraestrutura, o registro de uma única operação de ciclo de vida por vez e as configurações do app já existentes. Os únicos dados novos persistidos são o caminho do arquivo do token do túnel, o endereço opcional informado pelo usuário e a preferência de saída (FR-013), nunca o token do túnel nem o valor de token do gateway).

### Key Entities

- **Túnel**: estado do compartilhamento externo (desligado, ligando, ligado, com problema), horário da última verificação, arquivo de token configurado (só o caminho e a validação, nunca o conteúdo) e endereço público opcional informado pelo usuário.
- **Token de acesso externo** (visão do app de `GatewayToken`): identificador, rótulo, projetos liberados, validade, teto de custo, estado, custo calculado, respostas sem custo calculado e limite, motivo de bloqueio, datas de criação, revogação e último uso; o valor existe só no momento da emissão.
- **Registro de acesso**: ocorrência de um acesso associada a um token (instante, método, rota-modelo, status, resultado, origem, repetições, canal).
- **Conversa externa**: conversa do assistente criada por um token, identificada por um identificador de token; sem token = conversa do app.
- **Resultado do corte**: estado do túnel após o corte, tokens revogados, gerações encerradas e o que ficou pendente.

## Contratos que esta feature consome

Cada item cita a fonte; nada fora dela é afirmado por esta spec.

| O app usa | Fonte |
|-----------|-------|
| Emitir, listar e revogar tokens, revogar todos, ler e apagar registros de acesso; representação `GatewayToken`; autorização por token do app em loopback; códigos de erro reutilizados | `docs/specs/chat-gateway/contracts/gateway-local-http.md` |
| Campo `gateway_token_id` em `Conversation` | `docs/specs/chat-engine/contracts/chat-http.md` (emenda da `chat-gateway`) |
| Perfil `tunnel`, serviço `cloudflared`, dependência do `gateway` saudável, arquivo do token do túnel por `ARTIGO2MD_TUNNEL_TOKEN_FILE`, comandos de ligar e desligar com perfil, `down.sh` não derruba o `cloudflared` | `stack/compose.yaml`, `stack/down.sh`, `README.md` (seção "Gateway externo do chat") |
| Lista fechada de `outcome` e campos de AccessRecord | `docs/specs/chat-gateway/data-model.md` |
| Avisos obrigatórios (a) a (d) | `docs/roadmap.md`, entrada `desktop-sharing` |
| Ciclo de vida da stack, estado dos serviços, regra de uma operação por vez, só loopback, acessibilidade | `docs/specs/desktop-stack-control/spec.md` (FR-015, FR-024, FR-025 a FR-027, FR-037, FR-042) |

## Lacunas conhecidas

Coisas que esta feature gostaria de mostrar ou fazer e as fontes **não** sustentam; nenhuma é presumida.

- **Endereço público do túnel**: não é exposto por nenhuma rota; é configurado na conta Cloudflare do usuário (`stack/compose.yaml`; `docs/specs/chat-gateway/spec.md`, FR-024). Tratado em FR-008 como texto informado pelo usuário.
- **Conectividade real do túnel com a Cloudflare**: nenhuma fonte deste repositório expõe se o `cloudflared` está de fato conectado à borda da Cloudflare; o app só pode afirmar o que o Compose e o runtime reportam sobre o contêiner (e a saúde do gateway). O plan define o critério de "ligado" e "com problema" a partir do que o Compose expõe de fato e registra a fonte; o app não afirma "acessível pela internet".
- **Registros de acesso sem token reconhecido**: o contrato não os lista nem os apaga e deixa "listagem global" como decisão futura da `desktop-sharing` (`gateway-local-http.md`); ficam fora desta feature e exigiriam rota nova na `chat-gateway`.
- **Limites vigentes de validade e de teto** e demais variáveis `ARTIGO2MD_GATEWAY_*`: o contrato não os expõe ao cliente (README: o compose ainda não as repassa); tratados em FR-019.
- **Como o `cloudflared` reage ao caminho de arquivo ausente ou ao token inválido**: não há fonte além do comentário do compose (recusa de subida com mensagem de caminho ausente, `create_host_path: false`). A tradução de falhas de subida do túnel para mensagens em português parte do que o Compose realmente devolve, conferido no `plan`.
- **Edição de token** (teto, escopo, validade): o contrato não tem rota; o único caminho é emitir outro token.

## Riscos residuais aceitos

Aceitos pelo dono do produto em 2026-12-10 (block-002, itens 3 e 5, dec-032); não geram requisito novo. Origem: `plan.md`, "Segurança" e "Riscos".

- **Área de transferência**: o valor do token copiado fica na área de transferência do sistema até o usuário copiar outra coisa; o app não a limpa (FR-020).
- **TOCTOU do arquivo do token do túnel**: o caminho é revalidado antes de cada "Ligar", mas o bind do Docker resolve o caminho de novo; o arquivo é do próprio usuário.
- **Token do túnel da Cloudflare não invalidado pelo corte**: quem o tiver pode rodar o túnel; o guia orienta a rotacioná-lo (FR-010, FR-014).
- **R7 (`COMPOSE_PROFILES` no `stack/.env`)**: tratado pela recusa de iniciar de FR-043, condicionada à verificação da tarefa 3.5.

## Success Criteria

### Measurable Outcomes

- **SC-001**: Uma pessoa sem experiência técnica emite um token e copia o valor em até 2 minutos, sem terminal, em teste manual com roteiro do `quickstart` do `plan`, executado pelo operador e não simulado pelo agente (meta confirmada pelo dono do produto, block-002, item 2, dec-032).
- **SC-002**: Em 100% das tentativas de ligar o túnel, o aviso de privacidade completo é exibido antes e a ação só ocorre após a confirmação; zero ligações sem o aviso (verificável por teste automatizado do fluxo e do estado inicial).
- **SC-003**: Com túnel ligado e tokens ativos, o corte total conclui, mostrando o resultado por parte, em até 10 segundos com a infraestrutura saudável (meta confirmada pelo dono do produto, block-002, item 2, dec-032), e logo após 0 tokens ativos e túnel desligado; repetir o corte não gera erro.
- **SC-004**: O valor de um token emitido aparece exatamente em um lugar (a janela de exibição única): 0 ocorrências em configurações do app, logs, mensagens de erro, relatórios e fixtures de teste, verificável por busca após os testes; o mesmo vale para o conteúdo do arquivo do token do túnel e o token do app (0 ocorrências).
- **SC-005**: Depois de "Parar infraestrutura" com o túnel ligado, 0 contêineres do `cloudflared` em execução (verificável no teste de ciclo de vida com runtime simulado).
- **SC-006**: Em 100% das aberturas do app, o estado do túnel mostrado coincide com o estado reportado pelo runtime no mesmo ciclo de verificação; nenhuma abertura mostra "ligado" sem confirmação do runtime.
- **SC-007**: 100% dos textos visíveis desta feature estão em português; todas as ações (emitir, copiar, revogar, ligar, desligar, cortar, apagar registro, filtrar) são operáveis só pelo teclado, e cada estado (túnel, token, corte) tem texto equivalente à cor, verificável por teste e por checklist manual.
- **SC-008**: `uv run pytest`, `cargo test --locked` em `desktop/src-tauri` e `npm test` em `desktop/` passam sem Docker, rede nem conta Cloudflare; nenhum teste automatizado sobe o perfil `tunnel` real.
- **SC-009**: Para qualquer valor de `outcome`, método ou canal desconhecido ao app, 100% dos registros continuam visíveis pelo valor original, sem erro de tela (verificável com fixture de valor desconhecido).

## Delta Requirements

**Skip**: o corpus canônico `docs/specs/current/` não existe neste projeto, então não há capacidade ativa documentada a alterar por delta; a modificação do comportamento de "Parar infraestrutura" (FR-006) e da lista do assistente (FR-028, FR-029) está descrita nos requisitos e será refletida na documentação de `desktop-stack-control` e `desktop-chat` pela reconciliação de docs quando houver código — feature-00c, 2026-12-09.
