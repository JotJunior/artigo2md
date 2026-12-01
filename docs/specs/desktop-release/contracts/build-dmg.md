# Contrato: `npm run build:dmg`

> **[PROPOSTA — a validar na implementação]**. Interface nova desta feature (FR-009, FR-010, FR-012, FR-013). Nada aqui descreve comportamento existente, salvo onde a fonte é citada. Fontes e hipóteses: [research.md](../research.md), R11 e R12.

## Invocação

```sh
cd desktop
npm run build:dmg
```

`build:dmg` chama `scripts/build-dmg.sh` (sem argumentos). `build:app` e `verify:app` continuam como estão (`desktop/package.json`).

## Pré-requisitos verificados pelo comando

| Verificação | Falha → mensagem (português) |
|---|---|
| Arquitetura `arm64` (`uname -m`) | diz que o `.dmg` só é gerado em Mac Apple Silicon |
| `npm`, `cargo`, `codesign`, `hdiutil`, `shasum`, `git` no `PATH` | diz qual ferramenta falta e onde está o requisito (`desktop/README.md`, "Pré-requisitos") |

## Sequência

1. Verificações acima.
2. Remover os `.dmg` do diretório `bundle/dmg/` do alvo `aarch64-apple-darwin` (artefato de build, não versionado) e rodar `tauri build --bundles app,dmg --target aarch64-apple-darwin`; exigir exatamente um `.dmg` novo e, sem ele, reprovar com mensagem em português.
3. `npm run verify:app` (`codesign --verify --deep --strict --verbose=2` no `.app` de `bundle/macos/`).
4. Montar o `.dmg` só para leitura e sem abrir no Finder (`hdiutil attach -readonly -nobrowse`), rodar `codesign --verify --deep --strict --verbose=2` no app de dentro do volume e aplicar a regra de conteúdo: o script reprova se houver entrada visível além do app e do destino de arrastar, ou qualquer entrada (visível ou oculta) cujo nome aponte para `stack`, código do worker ou ambiente Python (os padrões de nome exatos são PROPOSTA a validar no primeiro build real; entradas ocultas do bundler são listadas na saída, registradas depois do primeiro build real e toleradas só as observadas; H-9). A verificação de assinatura é uma função isolável do script, para ser exercitada sem refazer o build completo (cenário 3.6 do quickstart). Desmontar sempre, mesmo em falha.
5. Imprimir o caminho do `.dmg`, a SHA-256 (`shasum -a 256`) e o commit de origem (`git rev-parse HEAD`; se houver mudança não commitada, avisar que o commit não descreve o pacote). O commit de origem é a saída de `git rev-parse HEAD` no momento do build; o commit que contém a documentação é posterior e diferente.

## Saída

- **Sucesso**: código 0; o `.dmg` fica em `desktop/src-tauri/target/aarch64-apple-darwin/release/bundle/dmg/` (diretório: hipótese H-6; o nome do arquivo é o observado no primeiro build e só então documentado); stdout com três linhas rotuladas: caminho, SHA-256 e commit. O arquivo montado, verificado e somado é sempre o gerado nesta execução (passo 2), nunca um `.dmg` de build anterior.
- **Falha**: código diferente de 0 e mensagem em português em stderr com a etapa que falhou. Os códigos específicos não são fixados neste contrato; o `execute-task` decide e documenta, sem reaproveitar os códigos de `stack/up.sh`.

## Invariantes

- Nenhuma identidade de desenvolvedor nem notarização (FR-010); a assinatura é a ad hoc já configurada (`"signingIdentity": "-"`, `tauri.conf.json`).
- O `.dmg` não contém `stack/`, código do worker nem ambiente Python (FR-013, SC-009).
- O comando não envia nada para a rede além do que `tauri build` já faz hoje (download de crates/pacotes travados quando ausentes do cache). Isso não se confunde com o FR-016, que vale para a execução dos testes do desktop: a instalação de dependências travadas (`npm ci`, crates do `Cargo.lock`) é permitida e fica fora daquele critério.

## Observado no primeiro build real (onda-009; ver `research.md`, "Resultados observados")

- Caminho e nome (H-6): `desktop/src-tauri/target/aarch64-apple-darwin/release/bundle/dmg/artigo2md_<versão>_aarch64.dmg`.
- Conteúdo do volume (H-9): `artigo2md.app`, o atalho `Applications -> /Applications` e a entrada oculta `.VolumeIcon.icns` (tolerada). Nada de `stack`, worker ou ambiente Python.
- Passo do Finder (H-10): sem permissão de automação do Finder o `bundle_dmg.sh` falha com `AppleEvent` expirado (-1712) e o script reprova o build; com `CI=true` o bundler pula o ajuste estético e o `.dmg` sai igual em conteúdo. Pré-requisito documentado em `desktop/README.md`.

