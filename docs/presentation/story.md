---
title: artigo2md
subtitle: Seus PDFs viram um acervo organizado, sem sair do seu computador
project: artigo2md
lang: pt-BR
generated: 2026-12-06
vocabulary: PDF, Markdown
---

<!-- slide: cover -->
# artigo2md
## Seus PDFs viram um acervo organizado, sem sair do seu computador
Artigos científicos, livros e diretrizes convertidos em texto estruturado, organizados em projetos num app para Mac e prontos para consulta, sem custo por página.
> Nada é enviado para a internet.
@source docs/briefing.md

<!-- slide: manifesto -->
## Por que este projeto existe
Quem converte artigos científicos conhece o problema: a conversão termina, mas a tabela que o texto cita não está lá. Um único conversor não acerta todo tipo de documento.

O artigo2md parte de uma convicção simples: cada PDF merece ser **examinado antes, encaminhado ao conversor mais adequado e conferido depois**. Agora essa conversão cuidadosa ganha escala: pastas inteiras processadas em paralelo, com histórico, num app que guarda tudo na própria máquina.
> Nada é enviado para a internet e não há custo por página.
@source docs/briefing.md

<!-- slide: briefing -->
## O ponto de partida
### Visão
Um conversor de PDFs para Markdown, um formato de texto simples e estruturado, que roda no computador de quem usa. Ele ganhou um app para Mac, onde a pessoa cria projetos, indica pastas e lê os resultados.
### Usuários
Pesquisadores e estudantes, profissionais de saúde e desenvolvedores, inclusive quem não é técnico: por isso o app guia a instalação do que precisa para funcionar.
### Escopo
- Exame do documento, escolha automática do conversor e nova tentativa quando o resultado fica ruim
- App para Mac com projetos, processamento em paralelo, histórico e leitor dos resultados
- Um assistente que responde a partir do próprio acervo, citando documento e página
### Restrições
Processamento local, componentes obrigatórios de licença aberta e permissiva, projeto comunitário sem prazo fixo e sem orçamento. O app é para Mac, por enquanto, e não tem login nem contas.
### Prioridades
Qualidade e robustez em primeiro lugar; experiência de quem usa em segundo.
@source docs/briefing.md

<!-- slide: constitution -->
## No que acreditamos
### I. Processamento Local, com Exceções Declaradas
Conversão, índice e busca acontecem na máquina de quem usa. Só o assistente pode consultar um modelo de linguagem externo, com a chave e o aceite da pessoa, e o acesso de fora vem desligado.
### II. Dependências com Licença Permissiva
O projeto segue livre para qualquer uso: nada obrigatório carrega licença restritiva.
### III. Mensagens ao Usuário em Português
Quem usa é atendido na própria língua, na linha de comando, na página web e no app.
### IV. Testes Antes do Commit
Nenhuma mudança entra no registro oficial do projeto sem que a verificação automática passe, inclusive a do app.
### V. Veracidade de Dados, Zero Fabricação (NON-NEGOTIABLE)
Nenhum documento do projeto contém dado inventado. Sem fonte rastreável, o trabalho para e uma pessoa decide.
@metric Princípios | principles
@metric Versão | constitution-version
@source docs/constitution.md

<!-- slide: chapter -->
## As origens
O conversor já existia e funcionava, pela linha de comando e por uma página no navegador. Cada peça foi documentada a partir do que ela realmente faz, questionada e conferida contra o combinado.

<!-- slide: spec key=pdf-inspection -->
## Entender o documento antes de converter
Antes de qualquer conversão, o produto lê o documento e descobre do que ele precisa.
### O que é
Um exame rápido que identifica páginas com texto, páginas digitalizadas que exigem reconhecimento de caracteres, citações de tabelas e sinais de fórmulas. Esse retrato orienta a escolha do conversor.
### Como foi pensada
Arquivos danificados ou protegidos por senha produziam um aviso técnico em inglês. A decisão foi interromper cedo, com uma mensagem clara em português, antes de acionar conversores pesados. O comportamento foi observado em execução real antes da escolha.
### Como foi enriquecida
As perguntas viraram garantias: falha clara para arquivo inválido ou protegido e exame sem acesso à rede. Ficou registrado ainda que não há meta de tempo e que decidir por palavras do texto é um risco aceito, pois um resultado fraco aciona nova tentativa.
### Como foi implementada
Entregue e conferida contra o combinado: arquivos danificados ou protegidos por senha recebem uma mensagem clara em português antes de qualquer conversor ser acionado, e cada comportamento do exame tem a sua verificação automática.
@metric Tarefas entregues | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@source docs/specs/pdf-inspection/spec.md
@source docs/specs/pdf-inspection/research.md
@source docs/specs/pdf-inspection/checklists/requirements.md

<!-- slide: spec key=conversion-engines -->
## Vários conversores, um só compromisso
Cada conversor tem um talento, e todos trabalham sob a mesma regra: o documento não sai da máquina.
### O que é
O produto reúne conversores com talentos diferentes: um principal para páginas em colunas, tabelas e páginas digitalizadas, um leve para texto corrido e opcionais para rapidez e para fórmulas. Ele sabe quais estão instalados e mostra a ficha de cada um.
### Como foi pensada
A garantia de privacidade estava declarada para apenas um dos conversores. A decisão foi estendê-la a todos: recursos remotos desligados de forma explícita e coleta de dados de uso desativada sempre que o conversor oferece essa opção.
### Como foi enriquecida
As perguntas tornaram a privacidade exigência de todos os conversores, mantiveram uma só linha de versões aceita no conversor de fórmulas e permitiram baixar os modelos na primeira conversão. Um teste real flagrou contato com a central de modelos mesmo com tudo baixado; evitá-lo virou requisito.
### Como foi implementada
Entregue e conferida contra o combinado: com os modelos já baixados, a conversão acontece sem contato com a central de modelos. Uma revisão posterior registrou outra proteção: quando a placa de vídeo fica sem memória, a conversão é refeita no processador em vez de falhar.
@metric Tarefas entregues | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@tag Docling
@tag MarkItDown
@tag MinerU
@source docs/specs/conversion-engines/spec.md
@source docs/specs/conversion-engines/research.md
@source docs/specs/conversion-engines/reconciliation.md

<!-- slide: spec key=engine-routing -->
## O conversor certo para cada documento
O produto escolhe o melhor caminho para cada PDF e não se contenta com um resultado ruim.
### O que é
Depois de examinar o documento, o produto monta a ordem de conversores a tentar, dá uma nota de qualidade ao resultado e, se a nota não basta ou algo falha, tenta o próximo. Fica o melhor resultado.
### Como foi pensada
A nota cai quando o documento cita tabelas e nenhuma aparece no resultado, quando o texto sai curto demais ou quando boa parte do conteúdo original se perde. É a resposta direta ao problema que deu origem ao projeto.
### Como foi enriquecida
As perguntas ratificaram os critérios da nota, dispensaram limite de tempo e fixaram que quem pede um conversor ausente recebe a orientação de instalação, sem troca da escolha. Um teste prático mostrou que isso valia para um só conversor, e a lacuna foi fechada.
### Como foi implementada
Entregue e conferida contra o combinado. Depois, um documento digitalizado terminou como concluído sem nenhum texto, e o dono do produto decidiu: resultado vazio é falha. O produto passa ao próximo conversor e, se nenhum devolver texto, avisa que a conversão falhou.
@metric Tarefas entregues | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@source docs/specs/engine-routing/spec.md
@source docs/specs/engine-routing/research.md

<!-- slide: spec key=command-line-interface -->
## Converter pastas inteiras com um comando
Quem tem muitos documentos não precisa abrir um por um: aponta a pasta e recebe tudo convertido.
### O que é
Um comando único para converter arquivos ou pastas inteiras e conferir se a instalação está saudável. Documentos já convertidos são pulados, o que permite repetir a operação sem retrabalho. O mesmo comando ainda abre a página de uso no navegador, hoje um caminho legado.
### Como foi pensada
O ponto frágil estava nos documentos de mesmo nome guardados em pastas diferentes: um deles ficava de fora. A escolha foi fazer a saída repetir a organização de pastas da entrada, um resultado que se mantém estável a cada nova execução.
### Como foi enriquecida
As perguntas definiram a prioridade, confirmaram que pular um documento já convertido não é erro e fecharam cuidados novos: avisar quando a página de uso fica visível para outras máquinas e recusar, com orientação, pedidos em que documentos diferentes disputariam o mesmo arquivo de saída.
### Como foi implementada
Entregue e conferida contra o combinado: a saída repete a organização de pastas da entrada e cada comportamento tem verificação automática. Com a chegada do app desktop, abrir a página de uso virou legado: continua funcionando, com um aviso em português que aponta o app.
@metric Tarefas entregues | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@tag Linha de comando
@source docs/specs/command-line-interface/spec.md
@source docs/specs/command-line-interface/research.md

<!-- slide: spec key=web-interface -->
## Arrastar, acompanhar e baixar
Converter documentos ficou tão simples quanto usar uma página no navegador, sem que nada saia do computador.
### O que é
Uma página local onde a pessoa envia um ou mais PDFs, acompanha a fila de conversão, lê o resultado e baixa um arquivo ou todos de uma vez. Hoje é um caminho legado: o recomendado passou a ser o app desktop.
### Como foi pensada
As conversões acontecem uma por vez, num processo à parte que se encerra quando fica ocioso e devolve a memória ao computador. Cada pedido guarda o documento original, o andamento e o resultado, e um pedido interrompido por reinício fica sinalizado em vez de sumir.
### Como foi enriquecida
As perguntas fecharam decisões de uso: a página não pede senha e atende só o próprio computador por padrão, não há limite de envio nem de fila e os arquivos ficam guardados até a pessoa apagar.
### Como foi implementada
Conferida contra o combinado: os casos de erro ganharam verificação automática, inclusive a queda inesperada do conversor. Com a chegada do app desktop, a página virou legado: continua funcionando, e o comando que a abre avisa, em português, que o app é o caminho recomendado.
@metric Tarefas entregues | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@source docs/specs/web-interface/spec.md
@source docs/specs/web-interface/research.md
@source docs/specs/web-interface/data-model.md

<!-- slide: chapter -->
## A fundação do app para Mac
Para converter pastas inteiras em paralelo e guardar o histórico, o produto ganhou uma base local completa: o lugar onde tudo fica guardado, a fila que distribui o trabalho e um app que cuida dessa estrutura por quem usa.

<!-- slide: spec key=container-stack -->
## A base do app, fechada na máquina
Banco de dados, fila de trabalho e serviço do app passam a subir e descer juntos, sem nada exposto além do próprio computador.
### O que é
Um conjunto de serviços locais que sustenta a versão desktop: um banco de dados que guarda o histórico, uma fila que distribui as conversões e o serviço que o app consulta. Tudo sobe e desce com um único comando, e os dados guardados sobrevivem ao desligamento.
### Como foi pensada
A promessa central do produto guiou cada escolha: nenhum serviço é alcançável de outra máquina da rede e nenhum envia dados para fora. Cada componente teve a licença confirmada em fonte oficial antes de ser adotado, para manter o projeto livre para qualquer uso.
### Como foi enriquecida
As decisões fecharam pontos sensíveis: a infraestrutura se recusa a subir com senha vazia ou de exemplo, o painel de gestão da fila deixou de ficar aberto por padrão e o diagnóstico só considera um serviço disponível quando ele de fato responde.
### Como foi implementada
Entregue e conferida contra o combinado: o diagnóstico da instalação mostra o estado de cada serviço, e a conversão de sempre funciona sem nada disso instalado. A revisão final exigiu provar que a conta padrão da fila não dá acesso pela rede, e a prova foi feita.
@metric Tarefas entregues | tasks
@metric Revisão final | converge
@tag Postgres
@tag RabbitMQ
@tag Docker
@source docs/specs/container-stack/spec.md
@source docs/specs/container-stack/research.md
@source docs/specs/container-stack/tasks.md

<!-- slide: spec key=desktop-shell -->
## Pastas e leitura num app de Mac
O produto ganha janela própria no Mac: a pessoa abre uma pasta, percorre os arquivos e lê o resultado das conversões já formatado.
### O que é
Um app para Mac com barra lateral, árvore de pastas somente para leitura e um visualizador que mostra títulos, listas, tabelas, fórmulas e imagens do texto convertido. A última pasta aberta volta sozinha na vez seguinte.
### Como foi pensada
A base escolhida usa as mesmas bibliotecas da web para desenhar tabelas e fórmulas, mantém o app leve e deixa outras plataformas possíveis no futuro. O visualizador não abre nenhuma conexão de rede e nunca lê nada fora da pasta escolhida.
### Como foi enriquecida
As perguntas definiram que o app é feito para Macs com chip Apple, que a barra lateral pode ser recolhida e lembra a largura, que links para outros textos da pasta abrem no próprio visualizador e que links externos ficam inativos, sem gerar conexão.
### Como foi implementada
Entregue e conferida contra o combinado. A validação de uma pessoa no app real revelou dois tropeços, documentos que caíam no aviso de falha em vez de aparecer formatados e um app recusado pelo sistema como danificado, e ambos foram corrigidos e ganharam verificação automática.
@metric Tarefas entregues | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@tag Tauri
@tag Svelte
@source docs/specs/desktop-shell/spec.md
@source docs/briefing.md
@source docs/specs/desktop-shell/tasks.md

<!-- slide: spec key=job-store -->
## Um histórico que guarda cada conversão
Projetos, documentos e cada tentativa de conversão passam a ficar registrados num banco de dados local, com a nota de qualidade de cada resultado.
### O que é
A memória da versão desktop: guarda os projetos de quem usa, as pastas e arquivos de cada um, os pedidos de conversão, as tentativas com cada conversor, o resultado vigente e uma linha do tempo dos acontecimentos que só cresce, nunca é reescrita.
### Como foi pensada
A estrutura do banco evolui por etapas que só avançam: uma etapa que falha não deixa nada pela metade, e um banco criado por versão mais nova do produto é recusado com aviso. Uma alternativa de acesso ao banco foi descartada por ter licença restritiva.
### Como foi enriquecida
As perguntas fixaram regras: um documento nunca tem dois pedidos em curso ao mesmo tempo, reprocessar sempre cria um pedido novo, arquivar ou excluir um projeto cancela o que estava pendente e um projeto arquivado pode voltar, desde que o nome não colida.
### Como foi implementada
Entregue e conferida contra o combinado. A revisão final pediu provas mais completas de que repetir a preparação do banco não altera nada, e elas foram acrescentadas. Nenhuma operação toca os arquivos do disco: excluir um projeto apaga só o histórico guardado.
@metric Tarefas entregues | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@tag Postgres
@source docs/specs/job-store/spec.md
@source docs/specs/job-store/research.md
@source docs/specs/job-store/tasks.md

<!-- slide: spec key=conversion-queue -->
## Pastas inteiras convertidas em paralelo
Em vez de um documento por vez, vários PDFs são convertidos ao mesmo tempo no Mac, sem que nenhum pedido se perca pelo caminho.
### O que é
Uma fila que distribui o trabalho entre vários conversores trabalhando ao mesmo tempo no próprio Mac. Falhas passageiras são tentadas de novo depois de um intervalo, falhas definitivas param de insistir e tudo o que falhou de vez fica guardado para inspeção.
### Como foi pensada
A conversão roda direto no Mac, e não dentro da infraestrutura local, para aproveitar a placa de vídeo e o reconhecimento de texto da Apple. Quantos conversores trabalham juntos não foi chutado: o padrão saiu de uma medição real de memória, e uma proteção evita esgotá-la.
### Como foi enriquecida
As perguntas fecharam garantias: o resultado só é gravado dentro da pasta de dados indicada, um pedido entregue em dobro nunca passa do limite de tentativas, a fila vazia não consome processamento à toa e o cancelamento ficou para uma etapa posterior.
### Como foi implementada
Entregue e conferida contra o combinado. A revisão final achou dois pontos, ambos corrigidos: um pedido de parada derrubava a conversão em curso, e agora o pedido termina ou volta para a fila; e um limite de tempo incompatível com a fila passou a ser recusado.
@metric Tarefas entregues | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@tag RabbitMQ
@source docs/specs/conversion-queue/spec.md
@source docs/specs/conversion-queue/research.md
@source docs/specs/conversion-queue/tasks.md

<!-- slide: spec key=desktop-stack-control -->
## Infraestrutura cuidada pelo app, sem comandos
Quem não é técnico deixa de lidar com a infraestrutura: o app verifica o que falta, guia a instalação e liga tudo com uma ação.
### O que é
Ao abrir, o app diz em português se o ambiente que roda os serviços locais está pronto e, se faltar, guia a instalação passo a passo. Depois, liga e desliga a infraestrutura e os conversores, mostra a saúde de cada serviço e acompanha os primeiros downloads.
### Como foi pensada
O ponto de partida foi esconder a infraestrutura de quem usa. Na primeira vez, o próprio app prepara os parâmetros e cria senhas que a pessoa não saberia escolher. A parte visível do app nunca ganha permissão para executar programas: isso fica restrito ao núcleo.
### Como foi enriquecida
As perguntas decidiram que, ao fechar o app, os conversores param com calma, devolvendo à fila o que não terminou, a infraestrutura continua no ar e o download dos modelos acontece num passo explícito, confirmado pela pessoa antes da primeira conversão.
### Como foi implementada
Entregue e conferida contra o combinado depois de várias rodadas de revisão. Uma delas flagrou um dado de teste registrado como observação real, corrigido em nome da veracidade; outra garantiu que um ambiente instalado com o app aberto seja reconhecido sem reiniciá-lo.
@metric Tarefas entregues | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@tag Docker Desktop
@tag OrbStack
@tag colima
@source docs/specs/desktop-stack-control/spec.md
@source docs/specs/desktop-stack-control/research.md
@source docs/specs/desktop-stack-control/tasks.md

<!-- slide: spec key=project-api -->
## Organizar projetos e acompanhar conversões ao vivo
O app ganha um serviço local que organiza projetos, envia documentos à fila e mostra cada conversão no momento em que acontece.
### O que é
Por ele, o app cria, renomeia, arquiva e exclui projetos, registra pastas e arquivos, pede a conversão de um documento ou de todos os pendentes, reprocessa com outro conversor, cancela o que não terminou e entrega o texto convertido, avulso ou num pacote.
### Como foi pensada
O serviço não enxerga o disco de quem usa: o app lista os PDFs e envia a lista pronta. Os conversores também não tocam no banco de dados; só este serviço grava o histórico, recebendo os avisos de progresso e repassando-os ao app em tempo real.
### Como foi enriquecida
As perguntas definiram que cancelar marca o pedido e descarta o resultado que chegar depois, que o serviço nunca recebe o conteúdo dos PDFs, que o texto convertido sai sem as imagens por enquanto e que páginas abertas no navegador não conseguem usá-lo.
### Como foi implementada
Entregue e conferida contra o combinado. A revisão final apontou ajustes, como recusas que respondiam em inglês e uma falha da fila sem orientação de como religar a infraestrutura, todos corrigidos. Uma opção que afrouxaria a proteção contra páginas da web foi removida.
@metric Tarefas entregues | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@tag FastAPI
@source docs/specs/project-api/spec.md
@source docs/specs/project-api/research.md
@source docs/specs/project-api/tasks.md

<!-- slide: chapter -->
## O app nas mãos de quem usa
Sobre essa base, o app ganhou a experiência do dia a dia: organizar projetos, acompanhar o processamento ao vivo e, por fim, chegar pronto a quem vai instalá-lo.

<!-- slide: spec key=desktop-projects -->
## Organizar documentos em projetos, sem mexer nos originais
No app para Mac, a pessoa reúne pastas e PDFs em projetos, vê o andamento de cada arquivo e abre o texto convertido.
### O que é
Uma área para criar, renomear e arquivar projetos. A pessoa indica pastas e PDFs onde estão, ou copia para o projeto, pelo seletor do Mac ou arrastando. Uma árvore mostra a situação de cada arquivo; dali se abre o resultado ou se pede o processamento.
### Como foi pensada
A tela que exibe os textos convertidos mostra conteúdo que não é de confiança. Por isso, a conversa com o serviço local e os caminhos dos arquivos ficam no núcleo do app, e a tela recebe só nomes. Originais nunca mudam; uma cópia nunca sobrescreve outra.
### Como foi enriquecida
As perguntas trouxeram a ação de processar por projeto ou por documento, uma pasta de dados única, a mesma da tela de infraestrutura, e o cancelamento de cópias em andamento, que o operador quis contra a recomendação. O registro interno ficou sem os caminhos dos documentos.
### Como foi implementada
Entregue e conferida contra o combinado. Na janela real, o operador descobriu que arrastar e soltar não funcionava; a falha foi corrigida e confirmada ali. O cancelamento de uma cópia também foi conferido: nada fica registrado. As revisões finais corrigiram uma situação exibida em inglês.
@metric Tarefas entregues | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@tag Tauri
@source docs/specs/desktop-projects/spec.md
@source docs/specs/desktop-projects/research.md
@source docs/specs/desktop-projects/tasks.md

<!-- slide: spec key=desktop-processing -->
## Acompanhar cada conversão ao vivo
Dentro de cada projeto, a pessoa vê a fila andar sozinha, corrige o que falhou e leva os textos convertidos de uma vez.
### O que é
Uma aba de processamento em cada projeto. A fila se atualiza sozinha, com a mensagem de andamento de cada documento. Dali a pessoa cancela, consulta o histórico com tentativas, conversor, nota e avisos, tenta de novo ou escolhe outro conversor e exporta os textos num arquivo compactado.
### Como foi pensada
O app mostra o andamento como o serviço local informa, sem inventar percentual nem previsão. Antes de tentar de novo, confere a situação atual, não a da tela. A exportação usa um arquivo provisório e só o efetiva no fim, sem deixar nada pela metade.
### Como foi enriquecida
As perguntas fixaram que a aba acompanha só o projeto aberto, mora dentro dele, sem item novo na barra lateral, e oferece todos os conversores ao reprocessar. A exportação abre na pasta padrão do Mac e termina mostrando o tamanho do arquivo.
### Como foi implementada
Entregue e conferida contra o combinado. Na janela real, com conversões de verdade, fila ao vivo, cancelamento, histórico, novas tentativas e exportação passaram. A sessão revelou um texto vazio aceito como sucesso, que passou a contar como falha. As metas de tempo seguem conferidas só pelos testes automáticos.
@metric Tarefas entregues | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@tag Eventos ao vivo (SSE)
@source docs/specs/desktop-processing/spec.md
@source docs/specs/desktop-processing/research.md
@source docs/specs/desktop-processing/tasks.md

<!-- slide: spec key=desktop-release -->
## Provar o fluxo inteiro e entregar o instalador
Cada peça do app foi testada sozinha; esta etapa as prova juntas e as empacota num instalador para Mac.
### O que é
Uma prova automática percorre o caminho de quem usa: ligar os serviços, criar um projeto, adicionar uma pasta, processar em paralelo, conferir o histórico e abrir o texto. Somam-se o instalador e a verificação do app a cada mudança proposta.
### Como foi pensada
A escolha inicial era embutir tudo no instalador. O levantamento mostrou que isso redistribuiria componentes de licença restritiva, vetados pelos princípios do projeto, e o operador reviu a decisão: o instalador leva só o app. A prova roda numa cópia isolada, sem tocar os dados reais.
### Como foi enriquecida
As perguntas dividiram o trabalho: a prova automática cobre tudo o que acontece por trás da janela, e um roteiro manual cobre cliques e aparência. A página antiga no navegador continua funcionando, com aviso em português apontando o app. A publicação do instalador ficou manual.
### Como foi implementada
Em andamento. A prova de ponta a ponta passou, e o instalador foi gerado e conferido. Faltam sobretudo conferências manuais do operador: a estreia da verificação automática num pedido de revisão, o roteiro na janela, a instalação em outro Mac e a publicação para download.
@metric Tarefas concluídas | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@tag Instalador .dmg
@tag Gatekeeper do macOS
@source docs/specs/desktop-release/spec.md
@source docs/specs/desktop-release/research.md
@source docs/specs/desktop-release/tasks.md

<!-- slide: chapter -->
## Rumo ao assistente do acervo
O passo seguinte é conversar com o próprio acervo. Antes do assistente, vieram as fundações: saber de que página veio cada trecho, encontrar o trecho certo e falar com o modelo de linguagem sem abrir mão da privacidade.

<!-- slide: spec key=page-provenance -->
## Cada trecho sabe de qual página veio
O texto convertido passa a carregar a página de origem de cada trecho, a base para citar documento e página.
### O que é
Cada conversão marca no texto onde começa cada página do PDF, com marcas que não aparecem na leitura, e guarda junto do resultado um mapa que liga cada trecho à sua página. Vale para todos os conversores e prepara o índice e as citações do assistente.
### Como foi pensada
Os conversores informam páginas de jeitos diferentes, e alguns nem informam. A escolha foi aproveitar o que cada um diz e, na falta, conferir o texto do PDF: página só com evidência. Uma citação com página errada é pior do que uma citação sem página.
### Como foi enriquecida
As perguntas alinharam a contagem de páginas à dos leitores de PDF, levaram as marcas a todas as formas de uso e decidiram que documentos antigos só ganham o mapa quando reprocessados. Quando marcar toda página exigiria adivinhar a posição, a regra de nunca inventar prevaleceu.
### Como foi implementada
Entregue e conferida contra o combinado. A revisão final revelou que uma página em branco derrubava o mapa, falha já corrigida. Numa medição com documentos de teste, nenhum trecho recebeu página errada. Se o mapa falhar, a conversão é entregue mesmo assim.
@metric Tarefas entregues | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@source docs/specs/page-provenance/spec.md
@source docs/specs/page-provenance/research.md
@source docs/specs/page-provenance/tasks.md

<!-- slide: spec key=document-index -->
## Encontrar no acervo por sentido ou palavra exata
Cada projeto ganha um índice próprio, montado no computador de quem usa, que devolve os melhores trechos com documento e página.
### O que é
Os documentos convertidos viram trechos página a página, pesquisáveis ao mesmo tempo pelo sentido da pergunta e pela palavra exata, como uma sigla ou uma dose. O índice informa com honestidade quantos documentos estão aptos, quantos já foram indexados e quais falharam, com o motivo.
### Como foi pensada
Só a busca por sentido perde siglas e números; só a busca por palavra perde paráfrases. Por isso as duas se combinam, e os melhores resultados são reordenados. O sentido é lido num processo próprio no Mac, com aceleração gráfica, e nenhum trecho sai do computador.
### Como foi enriquecida
As perguntas criaram uma trava que exige confirmação antes de remover parte grande do índice, tornaram obrigatória uma amostra antes da carga completa e deixaram de fora o documento sem mapa de páginas, listado para reprocessar, em vez de inventar a página.
### Como foi implementada
Entregue e conferida contra o combinado. Numa medição com respostas conhecidas, a busca combinada encontrou a página certa com mais frequência do que cada forma isolada. Conversas e citações no assistente ficam para as próximas etapas.
@metric Tarefas entregues | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@tag pgvector
@tag Modelos GTE multilíngues
@source docs/specs/document-index/spec.md
@source docs/specs/document-index/research.md
@source docs/specs/document-index/search-quality-measurement.md
@source docs/constitution.md

<!-- slide: spec key=llm-providers -->
## Remoto ou local, sob controle de quem usa
A base do futuro assistente conecta um modelo de linguagem com a chave e o consentimento de quem usa, mostrando o custo real.
### O que é
Uma camada única para o futuro assistente conversar com um modelo de linguagem: o remoto, com a chave da própria pessoa, ou um local opcional, em que nada sai da máquina. A resposta aparece enquanto é escrita, e cada mensagem traz o seu custo real.
### Como foi pensada
A privacidade ditou o desenho. O modelo remoto só é usado depois que a pessoa aceita um aviso sobre o que sai da máquina: pergunta, histórico e trechos recuperados, nunca o documento inteiro. A conexão evita bibliotecas que repetem pedidos sozinhas ou coletam dados de uso.
### Como foi enriquecida
As decisões puseram a chave no cofre de senhas do Mac, entregue ao serviço local só em memória, e fixaram que custo sem dado aparece como desconhecido ou indisponível, nunca estimado. O aceite do aviso volta a ser pedido sempre que o texto do aviso muda.
### Como foi implementada
Em andamento. A camada, o diagnóstico do modelo local e o guia de instalação em português estão prontos e verificados sem rede nem chave real. Falta uma conferência manual do operador, com a própria chave, no serviço remoto. A tela de conversa vem depois.
@metric Tarefas concluídas | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Revisão final | converge
@tag Claude Haiku
@tag Ollama
@tag Keychain do macOS
@source docs/specs/llm-providers/spec.md
@source docs/specs/llm-providers/research.md
@source docs/specs/llm-providers/tasks.md
@source docs/constitution.md

<!-- slide: timeline -->
## A jornada
O conversor veio primeiro. Depois, peça por peça, nasceu o app para Mac e começou a preparação do assistente do acervo, cada etapa documentada, questionada e conferida.
@timeline

<!-- slide: numbers -->
## O projeto em números
@metric Capacidades documentadas | specs
@metric Tarefas concluídas | tasks
@metric Dúvidas esclarecidas | clarify-questions
@metric Princípios | principles

<!-- slide: closing -->
## O que vem a seguir
Duas frentes seguem em andamento: o fechamento da versão para Mac, que depende agora de conferências feitas à mão, e a conexão com o modelo de linguagem. Depois vem o assistente do acervo, que responde citando documento e página, e, mais adiante, a opção de conversar com o acervo de fora do computador, sempre desligada por padrão e liberada só com autorização emitida pelo app.
> Qualidade e robustez em primeiro lugar.
@source docs/briefing.md
@source docs/roadmap.md
@source docs/specs/desktop-release/tasks.md
@source docs/specs/llm-providers/tasks.md

<!-- slide: sources -->
## Fontes
@sources
