# Research: Fechamento da versão desktop (desktop-release)

**Feature**: `desktop-release` · **Etapa**: plan, Phase 0 · **Data**: 2026-12-01
**Spec**: [spec.md](./spec.md) (Status: Clarified)

> **Estado deste documento**: Phase 0 do `plan` executada na onda-004 da feature-00c e revista na onda-005. A verificação de licenças do ambiente embutido (então FR-033) encontrou **conflito com a Constitution II** (R1) e abriu o block-003. O operador respondeu **opção C** (2026-12-01, dec-022): o `.dmg` contém só o `.app`; repositório clonado, `uv` e Docker voltam a ser pré-requisitos documentados (FR-013 revisto; FR-030 a FR-037 removidos da spec).
>
> **Mapa após a revisão block-003**:
>
> | Seção | Situação |
> |---|---|
> | R1 a R7 | **Descartadas pela revisão block-003** — registro histórico; a evidência fica preservada abaixo, sem efeito sobre o plano. Decisões dec-015 a dec-019 invalidadas (dec-026 a dec-030). |
> | R8 | Fontes sobre assinatura ad hoc e TN2206 reaproveitadas em R11; a parte do payload embutido (H-4, H-5) descartada. |
> | R9 | Substituída por R11. |
> | R10 | **Válida** (texto do aviso do `serve`, dec-020). |
> | R11 a R15 | Novas na onda-005: `.dmg` só com o `.app`, Gatekeeper e SHA-256, teste ponta a ponta, CI, documentação e licenças. |
>
> **Regra de veracidade (Constitution V)**: cada afirmação cita a fonte. O que não foi observado está marcado como **hipótese a validar no execute-task** (H-n), nunca como fato.

## R1. Inventário de licenças do ambiente embutido (então FR-033, SC-010) — DESCARTADO pela revisão block-003 (registro histórico)

> Registro histórico. Sem ambiente embutido não há redistribuição pelo projeto; os binários nativos abaixo continuam sendo instalados por `uv sync` na máquina da pessoa, como antes desta feature (fonte: `pyproject.toml`, `docling` em `dependencies`). Essa situação não é alterada nem decidida aqui.

### Método

1. Conjunto embutido = `dependencies` + extra `queue` (dec-012), resolvido de `uv.lock` com `uv export --frozen --no-dev --extra queue --no-hashes --no-emit-project` e filtrado pelos marcadores de ambiente de macOS arm64 com CPython 3.12.16 (`packaging.markers`). Resultado: **126 distribuições**. `pymupdf4llm`, `pymupdf`, `pytest`, `fpdf2`, `asyncpg` e o MinerU **não** aparecem. `httpx` e `pyyaml`, que também estão no grupo `dev`, aparecem porque são transitivos de dependências obrigatórias (`httpx` via `huggingface-hub` e `docling-slim[standard]`, `uv tree --frozen --invert`).
2. Licença lida dos metadados instalados (`importlib.metadata`: `License-Expression`, senão `License`, senão classificador `License ::`) no ambiente de desenvolvimento `/Users/jot/Projects/_lab/artigo2md/.venv` (CPython 3.12.16). **As 126 versões instaladas coincidem com as de `uv.lock`** (0 divergências, 0 ausentes).
3. Bibliotecas nativas embutidas nas wheels listadas com `find <site-packages> -name '*.dylib'` e conferidas nos arquivos de licença das próprias wheels (`*.dist-info/licenses/`, `cv2/LICENSE-3RD-PARTY.txt`, `METADATA`).

### Resultado no nível do pacote Python

Todas as 126 distribuições declaram licença permissiva, com duas de copyleft fraco no nível de arquivo, ambas transitivas e sem modificação (permitidas pela Constitution II, emenda 1.2.0, e registradas aqui como ela exige):

- `certifi` 2026.10.23 — MPL-2.0 (transitiva de `docling-slim`, `httpcore`, `httpx`, `markitdown` e `requests`).
- `tqdm` 4.70.1 — MPL-2.0 AND MIT (transitiva de `docling-slim`, `huggingface-hub`, `mpire`, `rapidocr`, `semchunk` e `transformers`).

`regex` declara `Apache-2.0 AND CNRI-Python` (CNRI-Python é permissiva, sem copyleft). `pika` 1.5.0 (BSD-3-Clause) já tinha licença verificada em `docs/specs/conversion-queue/research.md` (L15/L16). Tabela completa no fim deste documento.

### Resultado no nível das bibliotecas nativas embutidas nas wheels — CONFLITO

Três distribuições permissivas no nível do pacote trazem, dentro da wheel, binários nativos com copyleft que vai além do nível de arquivo:

| Distribuição | Binários embutidos (observados) | Licença declarada pela própria wheel | Cadeia de dependência (`uv tree --frozen --invert`) |
|---|---|---|---|
| `opencv-python-headless` 5.1.0.95 | `cv2/.dylibs/libavcodec`, `libavformat`, `libavutil`, `libavfilter`, `libavdevice`, `libswscale`, `libswresample` (FFmpeg) | `cv2/LICENSE-3RD-PARTY.txt`: "FFmpeg is redistributed within all opencv-python packages." seguido do texto da **GNU LGPL 2.1** | `rapidocr` 3.10.0 → `docling-slim[standard]` → `docling[standard]` → `artigo2md` |
| `shapely` 2.2.0 | `shapely/.dylibs/libgeos.3.14.1.dylib`, `libgeos_c.1.20.5.dylib` (GEOS) | `shapely-2.2.0.dist-info/licenses/LICENSE_GEOS`: "Name: Geometry Engine Open Source (GEOS) … License: LGPLv2.1" | `rapidocr` → `docling-slim[standard]` → `docling[standard]` → `artigo2md` |
| `scipy` 1.18.1 | `scipy/.dylibs/libgfortran.5.dylib`, `libgcc_s.1.1.dylib`, `libquadmath.0.dylib` | `scipy-1.18.1.dist-info/METADATA`: libgfortran/libgcc sob GPL-3 com "GCC Runtime Library Exception"; libquadmath sob GNU LGPL (linhas 917-925) | `docling-slim[standard]` → `docling[standard]` → `artigo2md` |

**Por que é conflito**: a Constitution II (1.2.0) diz "MUST NOT: Nenhuma dependência ou serviço GPL ou AGPL entra como obrigatório" e "Nenhuma dependência de código … com copyleft fraco que vá além do nível de arquivo (ex.: LGPL)". FFmpeg, GEOS e libquadmath são LGPL em biblioteca inteira; libgfortran/libgcc são GPL-3 com exceção de runtime. O `.dmg` distribui esses binários a toda pessoa que o instala, então eles deixam de ser opcionais (mesmo raciocínio de dec-012).

**Observação para o operador**: esses binários já são instalados hoje por qualquer `uv sync` do projeto, porque vêm de `docling>=2.40` em `dependencies` (fonte: `pyproject.toml`). O empacotamento não cria a dependência; ele faz do projeto quem a **redistribui**. Nenhuma spec anterior registrou esses binários (busca por `geos`, `ffmpeg`, `gfortran`, `quadmath` e `opencv` em `docs/specs/*/research.md` e `plan.md`: 0 ocorrências).

**Encaminhamento**: Exceção a princípio exige decisão registrada do stakeholder (Constitution, Governance). Bloqueio humano aberto nesta onda. Opções no próprio bloqueio.

Outros binários nativos observados, sem copyleft declarado: `torch/lib` (`libomp`, `libtorch*`, `libc10`; `License-Expression` do torch: Apache-2.0, Apache-2.0 WITH LLVM-exception, BSD-2/3-Clause, BSL-1.0, ISC, MIT, Zlib), `torchvision/.dylibs` (libjpeg, libpng, libwebp, zlib, libc++), `PIL/.dylibs` (freetype, harfbuzz, lcms2, libjpeg, openjp2, libtiff, libwebp, libavif, brotli, xcb/Xau, zlib-ng; Pillow `MIT-CMU`), `pypdfium2_raw/libpdfium.dylib` (`BUILD_LICENSES/`: pdfium, freetype, harfbuzz, icu, lcms, libjpeg_turbo, libopenjpeg, libpng, libtiff, zlib, abseil, agg23, fast_float, highway, simdutf, dragonbox), `rtree/lib` (libspatialindex), `onnxruntime/capi` (MIT). A FreeType é distribuída sob escolha FTL ou GPL-2; o projeto usa a opção FTL. **Pendência registrada**: a licença de cada um desses binários será transcrita, arquivo por arquivo, no inventário gerado pelo build (R8) — não se escreve aqui licença que não foi lida.

### Interpretador embutido (CPython 3.12 de python-build-standalone)

- CPython: "Python software and documentation are licensed under the Python Software Foundation License Version 2"; "All Python licenses, unlike the GPL, let you distribute a modified version without making your changes open source" (fonte: https://docs.python.org/3/license.html). Permissiva.
- python-build-standalone: "We build CPython against libedit - as opposed to readline - to avoid this GPL dependency"; "We globally disable the `_gdbm` extension module"; "the archive contains copies of license texts" (fonte: https://gregoryszorc.com/docs/python-build-standalone/main/running.html). O repositório do projeto de build é MPL-2.0 (fonte: https://github.com/astral-sh/python-build-standalone, barra lateral), o que vale para os scripts de build, não para os binários distribuídos.
- **Pendência registrada (H-7)**: a licença de cada componente do interpretador (OpenSSL, SQLite, libffi, xz, bzip2, zlib, mpdecimal, Tcl/Tk, ncurses etc.) é lida dos textos de licença que vêm no próprio arquivo da distribuição, no build, e entra no inventário (R8). Componente GPL/AGPL/LGPL reprova o build.

### `uv`

Não entra no pacote (R3). Usado só na máquina de build; nenhuma licença do `uv` precisa entrar no inventário do `.dmg`.

## R2. Interpretador embutido: CPython 3.12 de python-build-standalone — DESCARTADO pela revisão block-003 (registro histórico; dec-015 invalidada)

- **Decisão**: embutir CPython 3.12 na distribuição gerenciada pelo `uv` (python-build-standalone), instalada no build com `uv python install 3.12` num diretório de staging.
- **Fonte da versão**: o CI testa com `python-version: "3.12"` (fonte: `.github/workflows/tests.yml`) e o ambiente de desenvolvimento usa 3.12.16 (fonte: `pyvenv.cfg` do `.venv` do repositório principal). `requires-python = ">=3.10"` (fonte: `pyproject.toml`). Embutir a versão já testada no CI não introduz runtime novo.
- **Fonte da origem**: "uv instead uses pre-built distributions"; "The uv Python distributions are self-contained, highly-portable" (fonte: https://docs.astral.sh/uv/concepts/python-versions/); "Portable, can be installed into any path" (fonte: README de https://github.com/astral-sh/python-build-standalone). O Python do Homebrew usado hoje no desenvolvimento (`home = /opt/homebrew/opt/python@3.12/bin`) não é relocável por construção, então não serve.
- **Alternativas rejeitadas**: Python do Homebrew (caminho absoluto de `/opt/homebrew`); `/usr/bin/python3` do sistema (3.9.6 observado nesta máquina, abaixo do testado no CI); outra versão (não testada no CI).
- **Hipótese H-1**: a distribuição `install_only` continua funcionando depois de copiada para outro diretório (a fonte diz "can be installed into any path", não diz "pode ser movida depois de instalada"). Validação: teste de relocação de R4.

## R3. Sem `uv` no pacote: worker iniciado pelo interpretador embutido — DESCARTADO pela revisão block-003 (registro histórico; dec-016 invalidada)

- **Decisão**: o app embutido inicia o worker e o `models` com `<payload>/python/bin/python3 -m artigo2md.cli worker …` e `… -m artigo2md.cli models …`, sem `uv`.
- **Fonte**: `cli.py` tem `if __name__ == "__main__": raise SystemExit(main())` (`src/artigo2md/cli.py:288-289`); o console script é `artigo2md = "artigo2md.cli:main"` (`pyproject.toml`). O worker usa `mp.get_context("spawn")` (`src/artigo2md/worker.py:10,73`), que reinicia pelo mesmo interpretador. FR-031 proíbe exigir `uv` no Mac; FR-032 proíbe sincronizar dependências em execução.
- **Alternativa rejeitada**: embutir o binário `uv` e manter `uv run --no-sync` — acrescenta um executável e uma licença ao pacote sem função em execução.
- **Consequência**: o modo "repositório" (R5) continua chamando `uv run --no-sync --project <repo>` como hoje (`stack/pool.rs:368-381`, `stack/models.rs:52-60`).

## R4. Relocabilidade do ambiente (então FR-034) — DESCARTADO pela revisão block-003 (registro histórico; dec-017 invalidada)

- **Decisão**: sem `venv`. As dependências são instaladas **dentro do prefixo do próprio interpretador embutido** (`uv pip install --python <staging>/python/bin/python3 --no-deps -r <requirements exportado de uv.lock>`), e o pacote `artigo2md` entra pelo mesmo caminho. Um `venv` guarda o caminho absoluto do interpretador em `pyvenv.cfg` (`home = …`, observado no `.venv` atual), o que quebra ao mover o app.
- **Hipótese H-2**: `uv pip install` aceita instalar no interpretador gerenciado (pode exigir `--break-system-packages` se a distribuição estiver marcada como externamente gerenciada). Validação no execute-task; se não aceitar, alternativa: `--target <payload>/site-packages` mais `PYTHONPATH` no ambiente do processo, como o `stack/api/Dockerfile` já faz com `PYTHONPATH=/app/src`.
- **Validação (teste)**: copiar o app gerado para um diretório temporário diferente do de build e rodar `python3 -m artigo2md.cli --version` e `worker --help` a partir da cópia; o teste também procura o caminho de build em `*.pth`, `RECORD` e shebangs do payload e reprova se achar.

## R5. Destino da "Pasta do repositório" (então FR-031, FR-036) — DESCARTADO pela revisão block-003 (registro histórico; dec-017 invalidada): a configuração continua obrigatória, como hoje

- **Fatos**: `repoPath` fica em `stack-settings.json` em `app_config_dir` (`stack/stack_settings.rs:4,24,76,89`) e só muda pelo seletor nativo (`set_repo_path`, `stack/stack_settings.rs:222`; `stack/config.rs:206-217`). É consumido por `up.sh`/`down.sh`, compose, pool, `models` e pela leitura/edição de `stack/.env` (`stack/runtime.rs:350,367-369`, `stack/lifecycle.rs:218-224`, `stack/pool.rs:368-381`, `stack/models.rs:52-60`, `stack/config.rs:116-121,187-189,245-255`).
- **Decisão**: introduzir a **origem da stack** com duas variantes: `Embedded` (padrão; arquivos e interpretador do pacote) e `Repository` (o comportamento atual, mantido como **alternativa opcional** em configuração avançada, para quem desenvolve o projeto e para o teste com o repositório). Nada é apagado de `stack-settings.json`; o app só deixa de exigir `repoPath`.
- **Por que manter e não retirar**: retirar obrigaria quem desenvolve a gerar o `.dmg` a cada mudança para testar a stack; manter não muda o comportamento de quem já a usa (FR-036) e mantém os testes atuais de `repo.rs` válidos.
- **Migração (FR-036)**: na primeira vez em que o app usa a origem `Embedded`, se não existe o `.env` próprio do app (R6) e `repoPath` aponta para um repositório com `stack/.env`, o app **copia** esse arquivo (sem movê-lo nem alterá-lo) para o local do R6, com as mesmas garantias de gravação de `env_file.rs` (0600, temporário + link, sem sobrescrever). Como as credenciais são as mesmas e o nome do projeto do compose é fixo (`name: artigo2md`, `stack/compose.yaml:7`; o `name:` de topo vale quando não há `-p` nem `COMPOSE_PROJECT_NAME`, fonte: https://docs.docker.com/compose/how-tos/project-name/), os volumes `pgdata` e `rabbitmqdata` (`stack/compose.yaml:98-100`) continuam os mesmos e a stack no ar não precisa ser derrubada.
- **Risco coberto**: sem `.env` importável (repositório apagado ou nunca usado) **e** volume `pgdata` do projeto `artigo2md` já existente, o app **não** gera credenciais novas em silêncio: mostra aviso em português e para antes de subir a stack. **Hipótese H-3**: o nome do volume no Docker é `artigo2md_pgdata`; validação no execute-task com `docker volume ls` numa stack real antes de fixar a sonda.

## R6. Local do `stack/.env` fora do pacote (então FR-035) — DESCARTADO pela revisão block-003 (registro histórico; dec-018 invalidada): o arquivo continua em `<repo>/stack/.env`

- **Fatos**: hoje o arquivo é `<repo>/stack/.env` (`stack/env_file.rs:51-52`), passado ao compose por `--env-file` (`stack/runtime.rs:379-392`); `up.sh` e `down.sh` resolvem `$STACK_DIR/.env` a partir do próprio diretório (`stack/up.sh:18-21`, `stack/down.sh:18-24`), e `up.sh` não grava arquivos (`stack/up.sh:57-92`).
- **Decisão**: na origem `Embedded`, o arquivo fica em `app_config_dir` do app (diretório 0700, `lib.rs:124-141`), com o nome `stack.env`. `up.sh` e `down.sh` passam a aceitar o caminho do arquivo por uma variável de ambiente nova, `ARTIGO2MD_ENV_FILE`; sem ela, o comportamento atual (`$STACK_DIR/.env`) fica igual, o que preserva o modo `Repository` e o uso direto pelo terminal. O app passa `--env-file` e `--project-directory` explicitamente, como já faz.
- **Contexto de build da API**: `stack/compose.yaml:50-52` usa `context: ..`. O payload replica o layout do repositório (`stack/` ao lado de `pyproject.toml`, `uv.lock`, `src/artigo2md/` e `.dockerignore`), então o caminho relativo continua valendo e o Docker só **lê** o diretório.

## R7. Nada gravado dentro do pacote (então FR-035) e bytecode — DESCARTADO pela revisão block-003 (registro histórico; dec-018 invalidada)

- **Fonte**: "Code signatures made in Mavericks and later always seal all files in a bundle"; "Bundles should be treated as read-only once they have been signed" (fonte: https://developer.apple.com/library/archive/technotes/tn2206/_index.html).
- **Risco observado**: o Python grava `.pyc` em `__pycache__` ao importar (a opção `-B` existe justamente para "won't try to write `.pyc` files", fonte: https://docs.python.org/3/using/cmdline.html). Sem medida, o primeiro `worker` gravaria dentro do app e quebraria a assinatura.
- **Decisão**: (a) o build pré-compila o payload (`compileall`) antes de assinar; (b) todo processo Python iniciado pelo app na origem `Embedded` recebe `PYTHONDONTWRITEBYTECODE=1` no ambiente (lista de variáveis de `stack/exec.rs`); (c) o teste do FR-035 roda `worker --help` e `models status --json` a partir do app e depois `codesign --verify --deep --strict`.
- **Pendência**: o texto literal da descrição de `PYTHONDONTWRITEBYTECODE` veio de resumo da página, não de leitura literal; conferir no execute-task.

## R8. Assinatura ad hoc com binários nativos embutidos (FR-010) — PARCIALMENTE DESCARTADO (registro histórico; dec-019 invalidada; fontes reaproveitadas em R11)

- **Fontes**: `signingIdentity: "-"` (`desktop/src-tauri/tauri.conf.json`); "To configure an ad-hoc signature, provide the pseudo-identity `-`" e "Ad-hoc code signing does not prevent MacOS from requiring users to whitelist the installation" (fonte: https://v2.tauri.app/distribute/sign/macos/). TN2206: código aninhado fica em `Contents/MacOS`, `Contents/Frameworks`, `Contents/PlugIns`, `Contents/XPCServices`, `Contents/Helpers`; "Putting code into other places will cause it to be sealed as data (resource) files"; `codesign --verify --deep --strict --verbose=2` "mimics what Gatekeeper does".
- **Decisão**: o payload vai em recursos do bundle (`bundle.resources` em forma de mapa, "To fine control where the files will get copied to, use a map instead", fonte: https://v2.tauri.app/develop/resources/), resolvido em execução por `app.path().resolve(…, BaseDirectory::Resource)` (mesma fonte). O build passa a reprovar se `npm run verify:app` (`desktop/package.json`) falhar, como já faz, e acrescenta a conferência do conteúdo (FR-030) e o inventário de licenças gerado a partir dos arquivos de licença do payload.
- **Hipótese H-4**: Mach-O em `Contents/Resources` selado como dado passa em `codesign --verify --deep --strict` e o Python consegue carregar essas `.dylib`/`.so` com a assinatura ad hoc. Validação no execute-task. **Se falhar**: alternativa dentro de FR-010 é assinar ad hoc cada Mach-O do payload antes de o Tauri assinar o app; se nenhuma passar, bloqueio humano (spec, bordas), nunca relaxar FR-010.
- **Hipótese H-5**: arquivos com ponto inicial (`.dockerignore`, `stack/.env.example`) entram pelo `bundle.resources`. Validação pela conferência de conteúdo do FR-030.
- **Segurança**: o payload é montado por **lista explícita** de arquivos; `stack/.env` (credenciais do desenvolvedor, ignorado pelo git em `.gitignore:11`) **nunca** entra, e a conferência de conteúdo reprova o build se achar qualquer `.env` que não seja `.env.example`.

## R9. `.dmg` (FR-009, FR-012) — SUBSTITUÍDO por R11 (registro histórico)

- **Fonte**: "`npm run tauri build -- --bundles dmg`"; opções em `bundle > macOS > dmg` (fonte: https://v2.tauri.app/distribute/dmg/). O caminho de saída não está na página: **hipótese H-6**, conferida no primeiro build e documentada pelo valor observado.
- **Decisão**: script novo `build:dmg` em `desktop/package.json`, que (1) confere Apple Silicon e ferramentas, com erro em português; (2) monta o payload; (3) roda `tauri build --bundles app,dmg --target aarch64-apple-darwin`; (4) `verify:app`; (5) conferência de conteúdo e inventário; (6) imprime a SHA-256 do `.dmg` (`shasum -a 256`, já usado em `desktop/README.md` para o `.app`).

## R10. Texto do aviso do `serve` (FR-023)

- **Fonte do estilo**: os avisos de `cmd_serve` vão para `sys.stderr` e começam com "Atenção:" (`src/artigo2md/cli.py:111-112`).
- **Decisão (texto exato)**:
  `Atenção: o comando artigo2md serve (interface web) é legado. O caminho recomendado é o app desktop do artigo2md; veja a seção "App desktop" do README.md.`
- O texto não promete remoção, data nem função nova; a seção "App desktop" é criada por FR-018 nesta mesma feature. Teste novo confere presença, idioma e saída de erro; a saída padrão conferida por `tests/test_cli.py` não muda.

## R11. `.dmg` só com o `.app` (FR-009, FR-010, FR-013) — onda-005

- **Fontes observadas**:
  - O build atual gera só o `.app` (`"targets": ["app"]`, `tauri.conf.json:29-45`), assinado ad hoc (`"signingIdentity": "-"`), e `build:app` já reprova se `verify:app` (`codesign --verify --deep --strict --verbose=2 …/bundle/macos/artigo2md.app`) falhar (`desktop/package.json`). O `desktop/README.md` (linhas 96-106) registra que a assinatura ad hoc do bundle sela o pacote inteiro (`Signature=adhoc`, `Sealed Resources version=2`) e que sem ela o macOS recusa o app como "danificado".
  - O Tauri gera `.dmg` com `tauri build --bundles dmg` e configura-o em `bundle > macOS > dmg` (fonte: https://v2.tauri.app/distribute/dmg/; R9). O CLI instalado (`@tauri-apps/cli` 2.12.6, `package.json` do pacote no checkout principal) traz `tauri-bundler/2.10.6` e o script `bundle_dmg.sh` com o comentário "forked from https://github.com/create-dmg/create-dmg", as opções `--app-drop-link <x> <y>` e `--codesign <signature>`, formato padrão `UDZO`, e o caminho relativo `bundle/dmg` (observado com `strings` no binário `cli-darwin-arm64`, 2026-12-01). O esquema de configuração do CLI (`config.schema.json`, `DmgConfig`) aceita `appPosition`, `applicationFolderPosition`, `background`, `windowPosition` e `windowSize`.
  - TN2206: `codesign --verify --deep --strict --verbose=2` "mimics what Gatekeeper does"; bundles assinados devem ser tratados como somente leitura (fonte: https://developer.apple.com/library/archive/technotes/tn2206/_index.html; R8).
- **Decisão**:
  1. Novo script `build:dmg` em `desktop/package.json`: (a) confere Apple Silicon (`uname -m` = `arm64`) e as ferramentas (`npm`, `cargo`, `codesign`, `hdiutil`), com erro em português; (b) roda `tauri build --bundles app,dmg --target aarch64-apple-darwin`; (c) roda `verify:app` no `.app` de `bundle/macos/`; (d) monta o `.dmg` gerado só para leitura (`hdiutil attach -readonly -nobrowse`), roda `codesign --verify --deep --strict --verbose=2` no app **de dentro do `.dmg`**, confere que a raiz do volume tem só o app e o atalho de destino (FR-013, SC-009) e desmonta; (e) imprime a SHA-256 do `.dmg` (`shasum -a 256`, já usado no `desktop/README.md`) e o commit de origem (`git rev-parse HEAD`). Qualquer passo que falhar termina o comando com código diferente de zero e mensagem em português (FR-009, FR-010, SC-003).
  2. `bundle.targets` continua `["app"]` no `tauri.conf.json`: o `.dmg` só é gerado pelo comando novo, e `build:app` segue igual.
  3. A lógica de (a), (d) e (e) fica num script de shell versionado em `desktop/scripts/` (diretório novo), chamado por `build:dmg`, para ser testável e legível; o `package.json` só encadeia.
- **Hipóteses a validar no execute-task**:
  - **H-6**: o `.dmg` sai em `desktop/src-tauri/target/aarch64-apple-darwin/release/bundle/dmg/` com nome derivado de `productName`, versão e arquitetura. O diretório `bundle/dmg` aparece no binário, o nome do arquivo não foi observado; o valor observado no primeiro build é o que entra na documentação.
  - **H-8**: o app dentro do `.dmg` é a cópia do `.app` já assinado ad hoc e passa em `codesign --verify --deep --strict`. Se não passar, o build reprova (FR-010) e a correção é investigada; nunca se relaxa a verificação.
  - **H-9**: o `bundle_dmg.sh` cria o atalho de destino (`--app-drop-link`) por padrão quando chamado pelo Tauri. Conferido no conteúdo do volume montado (passo d).
  - **H-10**: o passo do Finder/AppleScript do `bundle_dmg.sh` (opção `--skip-jenkins` existe no script) roda sem interação na máquina do operador; se pedir permissão de automação, o pedido é registrado na documentação com o texto observado.
- **Alternativas rejeitadas**: `hdiutil create` manual (repetiria o que o bundler já faz); `create-dmg` instalado à parte (dependência nova sem ganho); acrescentar `"dmg"` a `bundle.targets` (mudaria `build:app` e o tempo de todo build).

## R12. Gatekeeper, SHA-256 e pré-requisitos documentados (FR-011, FR-012, FR-013)

- **Fontes**: `desktop/README.md:108-123` já documenta a abertura de um `.app` em quarentena por **Ajustes do Sistema > Privacidade e Segurança > Abrir Mesmo Assim**, com observação real do operador (`AppTranslocation`) e a ressalva de que os nomes variam por versão do macOS; `desktop/README.md:125-147` documenta a SHA-256 do `.app` e diz que o build não é reprodutível bit a bit entre pastas; `desktop/README.md:40-41` lista os pré-requisitos da tela "Infraestrutura" (repositório clonado indicado em **Configurações > Pasta do repositório**, `uv` e Docker com `docker compose`).
- **Decisão**: (a) as instruções do `.dmg` reutilizam o caminho já observado para o `.app` e acrescentam os dois passos do `.dmg` (abrir o arquivo e arrastar o app para o destino); nenhum nome de botão novo é escrito antes de o operador observá-lo numa execução real com quarentena aplicada (FR-011) — tarefa manual do roteiro, com campo de registro; (b) a documentação de publicação traz a SHA-256 do `.dmg`, o commit de origem e o comando `shasum -a 256 <arquivo>.dmg` (FR-012); (c) os pré-requisitos aparecem na seção de instalação do `README.md` e do `desktop/README.md` antes do primeiro uso, com o mesmo texto já usado na seção "Infraestrutura" (FR-013).
- **Hipótese H-11**: o atributo de quarentena de um `.dmg` baixado passa para o app copiado do volume. Validação: aplicar `xattr -w com.apple.quarantine …` no `.dmg` (ou baixá-lo de verdade), copiar o app e conferir `xattr -l` antes de seguir o roteiro; o valor exato do atributo é o observado, não um suposto.

## R13. Teste ponta a ponta (FR-001 a FR-008)

- **Fontes observadas**:
  - Núcleo do app acessível a teste de integração Rust: `pub mod stack;` (`desktop/src-tauri/src/lib.rs:30`), `pub mod lifecycle`, `pool`, `runtime` (`stack/mod.rs:14,18,21`). `lifecycle::start_stack(env: &DockerEnv, data_dir, reporter)` (`lifecycle.rs:240`) e `stop_stack` (`:321`) rodam `/bin/sh <repo>/stack/up.sh` com `current_dir(repo)` (`:213-226`), chamam `env_file::ensure`/`validate` e falham com `ImagesMissing` se faltar imagem (`:260-274`). `runtime::DockerEnv { docker, context, path_dirs, repo }` (`runtime.rs:346-351`); o compose é chamado com `--project-directory <repo>/stack --env-file <repo>/stack/.env -f <repo>/stack/compose.yaml` (`runtime.rs:382-393`; `stack/up.sh:33-35`). Processos filhos recebem ambiente limpo (só `HOME`, `USER`, `LOGNAME`, `TMPDIR`, `LANG` e `LC_*`; `exec.rs:49-52`).
  - Pool: `pool::worker_spec(&StartParams)` monta `<uv> run --no-sync --project <repo> artigo2md worker --data-dir … --workers … --min-free-memory … --shutdown-timeout 30` com `HF_HUB_OFFLINE=1` (`pool.rs:368-388`; `exec.rs:55-58`); `PoolManager::new`, `.start`, `.stop` são públicos (`pool.rs:460,522,611`).
  - API e visualizador: `api_client::ApiClient` (`create_project`, `add_source`, `enqueue_project`, `list_documents`; `api_client.rs:254,293-302`), `processing` (`get_job`, `job_attempts`, `document_result`, `document_history`, `open_events_with_read_timeout`) e `read_project_markdown_with(&ApiClient, document_id)` (`project_commands.rs:98-112`), a mesma função que o comando `read_project_markdown` do visualizador usa (`project_commands.rs:237`; `desktop/src/lib/api.ts:157-158`; `Viewer.svelte:80`).
  - Contratos: `POST /v1/projects`, `POST /v1/projects/{project_id}/sources`, `POST /v1/projects/{project_id}/jobs`, `GET /v1/documents/{document_id}/markdown` ("bytes exatos do arquivo do `last_result`"), histórico em `GET /v1/projects/{id}/history` e `GET /v1/documents/{id}/history` (`docs/specs/project-api/contracts/http-api.md:82,109,135,154-156`); fluxo `GET /v1/projects/{project_id}/events` com eventos `job_state` de `status` `running`/`succeeded`/`failed` (`live-events.md:9,15-21`).
  - Banco: `jobs`, `job_attempts` (`engine`, `position`, `error`), `job_results` (`markdown_path`, `engine`) e `history_events` (`event_type` com `job_started`, `job_succeeded`, `job_failed` etc.) (`src/artigo2md/store/migrations/0001_initial.sql:73-191`).
  - Isolamento já praticado: `tests/test_stack_integration.py:176-239` copia `stack/` (sem `.env`), `pyproject.toml`, `uv.lock`, `.dockerignore` e `src/artigo2md` para pasta temporária, usa portas livres, senha `secrets.token_urlsafe(24)`, `COMPOSE_PROJECT_NAME` próprio e encerra com `down --volumes --remove-orphans`, conferindo que não restam containers nem volumes. O `stack/compose.yaml:7` fixa `name: artigo2md`, e o `start_stack` do app não repassa `COMPOSE_PROJECT_NAME` (ambiente limpo).
  - PDFs: `tests/conftest.py:19-37` (`_article`, com `fpdf2`); `artigo2md models status --json` confere modelos sem rede (`cli.py:276-282`; `stack/models.rs:4,57,239`).
  - Testes Rust opt-in atuais pulam com `return` silencioso sem `ARTIGO2MD_STACK=1` (`api_roundtrip.rs:58-60`).
- **Decisão**:
  1. **Onde**: teste de integração Rust novo, `desktop/src-tauri/tests/e2e_flow.rs`, porque só ele consegue usar o mesmo ciclo de vida (`lifecycle::start_stack`/`stop_stack`, `PoolManager`) e as mesmas operações do núcleo (`ApiClient`, `read_project_markdown_with`) que o app usa (FR-002). Nenhuma dependência nova de cargo.
  2. **Isolamento (FR-006)**: o teste monta uma "pasta do repositório" temporária com a mesma cópia que `tests/test_stack_integration.py` faz, troca na **cópia** o `name:` do `compose.yaml` por um nome próprio (`artigo2md-e2e-<aleatório>`) e grava a **cópia** do `stack/.env` com portas livres, credenciais aleatórias e `ARTIGO2MD_DATA_DIR` numa pasta temporária. O `DockerEnv` aponta para essa pasta; o pool usa o checkout real como `repo` (é onde está o ambiente `uv` do worker) e a mesma pasta de dados temporária. Os scripts e o código do app não mudam; o que muda são só arquivos da cópia.
  3. **Sem rede (SC-008, FR-007)**: o teste não baixa imagens nem modelos. Antes de subir, confere as imagens (o próprio `start_stack` devolve `ImagesMissing`) e os modelos (`models status --json`, via `check_models`); se faltar algo, falha cedo dizendo em português o que preparar (`stack/up.sh`/`docker compose pull` e "Preparar modelos").
  4. **PDFs (FR-001)**: gerados no início do teste por um script auxiliar novo em `tests/` que reutiliza `_article` de `tests/conftest.py` e é executado com `uv run --no-sync --project <repo> python …` (exige o grupo `dev`, como o resto da suíte); vários PDFs válidos e um arquivo inválido de propósito (borda "Um dos PDFs falha"). Quantidade (tarefa 1.4, CHK002): com 2 workers, observar sobreposição exige no mínimo 3 PDFs válidos (mais do que o número de workers) mais 1 inválido de propósito; o valor exato N é a constante única de `tests/make_e2e_pdfs.py` e é registrado no quickstart (cenário 1.1). Risco: PDFs curtos podem não se sobrepor no tempo; contingência: aumentar o conteúdo gerado (avaliar na tarefa 5.5).
  5. **Etapas e veredito (FR-001, FR-007, SC-001)**: seis etapas nomeadas (subir a stack; criar o projeto; adicionar a pasta; processar em paralelo; conferir o histórico; abrir o Markdown), cada uma envolvida por uma função que, ao falhar, encerra com "Etapa N (<nome>) falhou: <motivo>. Confira: <o que conferir>". Nenhuma mensagem de etapa, log nem saída contém a senha nem a URL de conexão da stack do teste (S-3); critério de aceite (tarefa 2.6): teste unitário da formatação de falha injeta uma senha conhecida e afirma que ela não aparece, e os cenários 1.4, 1.5 e 1.7 do quickstart conferem a ausência.
  6. **Paralelismo (FR-003)**: pool com 2 workers; o teste lê o fluxo `GET /v1/projects/{id}/events` e conta quantos jobs estão em `running` ao mesmo tempo; precisa ver mais de um, e todos os válidos terminam em `succeeded`. Como segunda evidência, os intervalos `started_at`/`finished_at` da tabela `jobs` se sobrepõem.
  7. **Histórico (FR-004)**: consulta o Postgres da stack do teste com `docker compose … exec -T postgres psql` (mesma técnica de `tests/test_stack_integration.py:135-139`) e compara, por documento, tentativas (`job_attempts.engine`), resultado (`job_results.engine`, `markdown_path`) e eventos (`history_events`) com `document_result` e `document_history` da API.
  8. **Visualizador (FR-005)**: `read_project_markdown_with` devolve o conteúdo; o teste confere que não é vazio e que é idêntico, byte a byte, ao arquivo em `<pasta de dados>/<markdown_path>`. A renderização segue coberta pelos testes do renderizador (`desktop/tests/markdown.test.ts`, `render.test.ts`, `sanitize.test.ts`, `viewer-project.test.ts`) e pelo roteiro manual (decisão Q1 da spec).
  9. **Limpeza (FR-006, SC-002)**: um guarda que roda também em pânico para o pool (`PoolManager::stop`), chama `stop_stack`, roda `docker compose … down --volumes --remove-orphans` no projeto do teste — só depois de conferir que o projeto alvo é o nome gerado pelo teste, nunca `artigo2md` (plan.md, Segurança, S-1) — e apaga a pasta temporária; no fim, confere que não restam containers nem volumes do projeto do teste nem processos de worker. Escopo do guarda: cobre pânico; interrupção externa (`Ctrl-C`, `kill`) pode deixar projeto `artigo2md-e2e-*`, volumes e pasta temporária, e a execução seguinte detecta e remove esses resíduos no início, só os que casam com o padrão gerado pelo teste e passam pela guarda de nome (tarefas 2.3 e 2.5). Verificação de "dados reais intactos" (tarefa 2.4, CHK010): antes e depois do teste, comparar (a) containers e volumes do projeto real `artigo2md` (nomes e ids não mudam), (b) `git status --porcelain` do checkout (H-16) e (c) a listagem da pasta de dados real quando existir, com o caminho lido da configuração do app e nunca suposto; e conferir que a pasta temporária do teste foi removida.
  10. **Opt-in visível (FR-007, FR-016)**: o teste leva `#[ignore = "usa Docker e a stack: rode com ARTIGO2MD_STACK=1 cargo test --test e2e_flow -- --ignored"]`, para aparecer como ignorado (com o motivo) em `cargo test` e no CI; dentro dele, sem `ARTIGO2MD_STACK=1`, termina na hora com mensagem em português, sem tocar Docker nem rede.
- **Hipóteses a validar no execute-task**:
  - **H-15**: trocar o `name:` na cópia do `compose.yaml` basta para isolar containers, volumes e rede do projeto do teste quando o compose é chamado por `up.sh`/`runtime.rs` com `--project-directory` e sem `-p`. Validação: `docker compose ls` e `docker volume ls` durante o teste mostram só o nome do teste; a stack real, se estiver no ar, não é tocada.
  - **H-16**: `uv run --no-sync --project <checkout>` com `--data-dir` temporário não grava nada no checkout além do que já grava hoje. Validação: `git status` limpo depois do teste.
  - **H-17**: 2 workers com `--min-free-memory` padrão cabem na máquina de teste; se a proteção de RAM recusar, o teste usa `--min-free-memory 0` como `tests/test_desktop_stack_integration.py:92-99` e registra isso.
  - **H-18**: o motor escolhido por `engine: "auto"` (corpo fixo de `enqueue_project`) converte os PDFs gerados com os modelos já presentes, sem rede (`HF_HUB_OFFLINE=1`).
- **Roteiro manual (FR-008)**: em `quickstart.md`, com passo, resultado esperado e campo "Resultado observado" por etapa de janela; o resultado é registrado pelo operador antes da conclusão.

## R14. Testes do desktop no CI (FR-014 a FR-017)

- **Fontes**: `.github/workflows/tests.yml` tem um job `pytest` (matriz `ubuntu-latest` e `macos-latest`, `timeout-minutes: 30`, `actions/checkout@v7.0.1`, `astral-sh/setup-uv@v10.4.0`, `uv sync --locked --extra dev --extra queue --extra pymupdf`, `uv run pytest`), disparado em `pull_request` e em `push` no `main`, `permissions: contents: read`. `desktop/README.md:22-24` pede Rust ≥ 1.90 (testado com 1.100.0) e Node `^20.19.0 || >=22.12.0` para o `vite` 8 (testado com Node 24.22.2), e `npm ci`; `desktop/README.md:66-69`: `cargo test` grava `src-tauri/target/contract-samples.json` (`src/commands.rs:503`), lido por `tests/contract.test.ts:28`; sem o arquivo, esse teste é pulado. Lockfiles: `desktop/src-tauri/Cargo.lock` e `desktop/package-lock.json`. Não há `rust-toolchain`, `.nvmrc` nem `engines`.
- **Fontes da imagem do runner** (https://github.com/actions/runner-images): a imagem `macos-15` arm64 (`Image Version: 20261123.0558.1`) lista "Rust 1.100.0", "Cargo 1.100.0", "Rustup 1.29.3" e "Node.js 22.23.5" pré-instalados (página `images/macos/macos-15-arm64-Readme.md`); `macos-latest` aponta para macOS 26 arm64 (README do runner-images), cuja página não pôde ser lida (HTTP 503).
- **Código só de macOS**: `desktop/src-tauri/src/stack/procinfo.rs` tem `cfg(target_os = "macos")` (linhas 20, 70, 196, 216 e 269; a 269 restringe o módulo de teste `system`) e há caminhos fixos de macOS (`/Applications`, `stack/runtime.rs:30`). O app só é distribuído para macOS Apple Silicon (`desktop/README.md`, "Pré-requisitos").
- **Decisão**:
  1. Novo job `desktop` no mesmo `tests.yml`, sem mudar o job `pytest` (FR-015): `runs-on: macos-15` (imagem cujas versões de Rust e Node foram lidas; Rust 1.100.0 é a versão já testada no `desktop/README.md` e Node 22.23.5 atende ao requisito do `vite`), `timeout-minutes` próprio, passos `actions/checkout@v7.0.1` (já usado), `cd desktop && npm ci`, `cd desktop/src-tauri && cargo test --locked`, `cd desktop && npm test` — nessa ordem (FR-017). Nenhuma action nova: Rust e Node vêm da imagem, então não entra dependência nova de CI (Constitution II).
  2. Linux fica fora do job `desktop`: o app não é distribuído para Linux (fora de escopo da spec) e há testes restritos a macOS; rodar no Ubuntu exigiria bibliotecas de sistema não verificadas nesta fase.
  3. Tempo máximo: `timeout-minutes: 30`, o mesmo do job atual (valor com fonte), ajustado depois da primeira execução observada; a duração observada entra na nota do PR. Sem cache de compilação nesta feature: `actions/cache` exigiria verificar a licença (a página do `LICENSE` retornou HTTP 503 na tentativa desta onda); fica como melhoria opcional, só com licença verificada.
  4. Testes opt-in com stack real (`ARTIGO2MD_STACK=1`) continuam pulados no CI e aparecem como pulados no relatório do `pytest` (`-rs`) e do `cargo test` (FR-016).
- **Hipóteses**: **H-12** — `npm ci` com o npm que acompanha o Node 22.23.5 aceita o `package-lock.json` atual (gerado com npm 11.19.1); se não aceitar, o job passa a usar o Node 24 já em cache na imagem, sem action nova se possível, e a escolha é registrada. **H-13** — `cargo test` no runner não precisa de Docker nem de rede além do download de crates pelo `Cargo.lock`; confirmado pela primeira execução do job. **H-14** — um teste quebrado de propósito reprova o PR (SC-005), conferido no PR da feature.

## R15. Documentação e licenças (FR-018 a FR-021, FR-025 a FR-028)

- **Fontes**: `README.md:49` traz "**Interface web** (recomendado):"; o `README.md` não tem seção do app desktop (títulos nas linhas 1, 11, 32, 47, 85, 99, 120, 210, 227, 278, 288); `CLAUDE.md:24-38` traz o roteiro "Quando o usuário pedir para instalar", com `uv run artigo2md serve --open` no passo 6 (linha 35); `desktop/README.md:1` tem o título "artigo2md desktop (esqueleto)" e a linha 101 diz "Não há notarização nem `.dmg`".
- **Decisão**: seção nova "App desktop" no `README.md` (após "Uso"), com o que é, pré-requisitos (R12), instalação pelo `.dmg`, Gatekeeper, testes e `build:dmg`, e link para `desktop/README.md`; `CLAUDE.md` ganha `desktop/`, `stack/`, `src/artigo2md/api/` e `src/artigo2md/store/` no mapa do código, troca o passo 6 pelo caminho do app desktop e alinha "Regras do projeto" à constitution 1.2.0 (FR-019); `desktop/README.md` corrige o título e a linha 101 e documenta `build:dmg`. Cada comando citado é executado ou conferido (FR-021); o que não for verificável fica marcado como pendente.
- **Licenças (Constitution II, FR-028)**: o plano não acrescenta dependência de código (pip, npm, cargo) nem action de CI. As ferramentas usadas pelo `.dmg` (`codesign`, `hdiutil`, `shasum`, `uname`) são do próprio macOS e só rodam na máquina de build; o `bundle_dmg.sh` vem dentro do `@tauri-apps/cli` 2.12.6, que já é `devDependency` (`desktop/package.json`) e cujo pacote traz `LICENSE-APACHE-2.0` e `LICENSE-MIT` (listagem do diretório do pacote). Nada disso vai para dentro do `.dmg` além do app que já existe. Se o execute-task precisar de qualquer dependência nova, a licença é verificada em fonte oficial antes, e item GPL/AGPL/LGPL vira bloqueio humano.

## Tabela completa de licenças (pacotes Python do então ambiente embutido, 126) — registro histórico de R1

Fonte de cada linha: metadados da distribuição instalada (versão idêntica a `uv.lock`), campo indicado na última coluna.

| Distribuição | Versão | Licença declarada | Campo |
|---|---|---|---|
| `accelerate` | 1.16.0 | Apache | METADATA `License` |
| `annotated-doc` | 0.0.7 | MIT | METADATA `License-Expression` |
| `annotated-types` | 0.8.0 | MIT | METADATA `License-Expression` |
| `anyio` | 4.16.0 | MIT | METADATA `License-Expression` |
| `attrs` | 26.1.0 | MIT | METADATA `License-Expression` |
| `beautifulsoup4` | 4.15.0 | MIT License | METADATA `License` |
| `certifi` | 2026.10.23 | MPL-2.0 | METADATA `License` |
| `cffi` | 2.1.1 | MIT-0 | METADATA `License-Expression` |
| `charset-normalizer` | 3.5.2 | MIT | METADATA `License` |
| `click` | 8.5.1 | BSD-3-Clause | METADATA `License-Expression` |
| `colorlog` | 6.12.0 | MIT License | METADATA `License` |
| `cryptography` | 50.0.2 | Apache-2.0 OR BSD-3-Clause | METADATA `License-Expression` |
| `defusedxml` | 0.7.1 | PSFL | METADATA `License` |
| `dill` | 0.4.1 | BSD-3-Clause | METADATA `License` |
| `doclang` | 0.10.1 | Apache-2.0 | METADATA `License-Expression` |
| `docling` | 2.151.1 | MIT | METADATA `License-Expression` |
| `docling-core` | 2.108.0 | MIT | METADATA `License-Expression` |
| `docling-ibm-models` | 4.0.4 | MIT | METADATA `License-Expression` |
| `docling-parse` | 7.27.0 | MIT | METADATA `License-Expression` |
| `docling-slim` | 2.151.1 | MIT | METADATA `License-Expression` |
| `et-xmlfile` | 2.0.0 | MIT | METADATA `License` |
| `faker` | 40.63.0 | MIT License | METADATA `License` |
| `fastapi` | 0.165.0 | MIT | METADATA `License-Expression` |
| `filelock` | 4.2.12 | MIT | METADATA `License-Expression` |
| `filetype` | 1.2.0 | MIT | METADATA `License` |
| `flatbuffers` | 25.12.19 | Apache 2.0 | METADATA `License` |
| `fsspec` | 2026.9.0 | BSD-3-Clause | METADATA `License-Expression` |
| `h11` | 0.16.0 | MIT | METADATA `License` |
| `hf-xet` | 1.8.0 | Apache-2.0 | METADATA `License-Expression` |
| `httpcore` | 1.0.9 | BSD-3-Clause | METADATA `License-Expression` |
| `httpx` | 0.28.1 | BSD-3-Clause | METADATA `License` |
| `huggingface-hub` | 1.33.0 | Apache-2.0 | METADATA `License` |
| `idna` | 3.20 | BSD-3-Clause | METADATA `License-Expression` |
| `jinja2` | 3.1.6 | BSD License | METADATA `Classifier` |
| `jsonref` | 1.1.0 | MIT | METADATA `License` |
| `jsonschema` | 4.26.0 | MIT | METADATA `License-Expression` |
| `jsonschema-specifications` | 2025.9.1 | MIT | METADATA `License-Expression` |
| `langcodes` | 3.5.1 | MIT License | METADATA `Classifier` |
| `latex2mathml` | 3.81.1 | MIT | METADATA `License` |
| `lxml` | 6.1.3 | BSD-3-Clause | METADATA `License` |
| `magika` | 1.0.3 | Apache-2.0 | METADATA `License` |
| `mail-parser` | 4.11.0 | Apache-2.0 | METADATA `License-Expression` |
| `markdown-it-py` | 4.3.0 | MIT License | METADATA `Classifier` |
| `markdownify` | 1.2.4 | MIT License | METADATA `Classifier` |
| `markitdown` | 0.1.9 | MIT | METADATA `License-Expression` |
| `marko` | 2.2.5 | MIT | METADATA `License` |
| `markupsafe` | 3.0.4 | BSD-3-Clause | METADATA `License-Expression` |
| `mdurl` | 0.1.2 | MIT License | METADATA `Classifier` |
| `mpire` | 2.10.2 | MIT | METADATA `License` |
| `mpmath` | 1.3.0 | BSD | METADATA `License` |
| `multiprocess` | 0.70.19 | BSD-3-Clause | METADATA `License` |
| `networkx` | 3.7 | BSD-3-Clause | METADATA `License-Expression` |
| `numpy` | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | METADATA `License-Expression` |
| `ocrmac` | 1.0.1 | MIT license | METADATA `License` |
| `olefile` | 0.47 | BSD | METADATA `License` |
| `omegaconf` | 2.4.0 | BSD License | METADATA `Classifier` |
| `onnxruntime` | 1.32.0 | MIT License | METADATA `License` |
| `opencv-python-headless` | 5.1.0.95 | Apache 2.0 | METADATA `License` |
| `openpyxl` | 3.1.5 | MIT | METADATA `License` |
| `opentelemetry-api` | 1.45.2 | Apache-2.0 | METADATA `License-Expression` |
| `packaging` | 26.3 | Apache-2.0 OR BSD-2-Clause | METADATA `License-Expression` |
| `pandas` | 3.1.1 | BSD-3-Clause | METADATA `License-Expression` |
| `pdfminer-six` | 20260107 | MIT | METADATA `License-Expression` |
| `pdfplumber` | 0.11.10 | MIT License | METADATA `Classifier` |
| `pika` | 1.5.0 | BSD-3-Clause | METADATA `License` |
| `pillow` | 13.0.0 | MIT-CMU | METADATA `License-Expression` |
| `pluggy` | 1.7.0 | MIT | METADATA `License` |
| `polyfactory` | 3.5.0 | MIT | METADATA `License` |
| `protobuf` | 7.36.2 | 3-Clause BSD License | METADATA `License` |
| `psutil` | 7.2.2 | BSD-3-Clause | METADATA `License` |
| `pyclipper` | 1.4.0 | MIT | METADATA `License` |
| `pycparser` | 3.12 | BSD-3-Clause | METADATA `License-Expression` |
| `pydantic` | 2.14.4 | MIT | METADATA `License-Expression` |
| `pydantic-core` | 2.50.5 | MIT | METADATA `License-Expression` |
| `pydantic-settings` | 2.16.3 | MIT | METADATA `License-Expression` |
| `pygments` | 2.21.0 | BSD-2-Clause | METADATA `License-Expression` |
| `pylatexenc` | 2.11 | MIT | METADATA `License` |
| `pyobjc-core` | 13.0 | MIT | METADATA `License` |
| `pyobjc-framework-cocoa` | 13.0 | MIT | METADATA `License` |
| `pyobjc-framework-coreml` | 13.0 | MIT | METADATA `License` |
| `pyobjc-framework-quartz` | 13.0 | MIT | METADATA `License` |
| `pyobjc-framework-vision` | 13.0 | MIT | METADATA `License` |
| `pypdfium2` | 5.15.2 | BSD-3-Clause, Apache-2.0, dependency licenses | METADATA `License` |
| `python-dateutil` | 4.0.0 | BSD-3-Clause | METADATA `License-Expression` |
| `python-docx` | 1.2.0 | MIT | METADATA `License` |
| `python-dotenv` | 1.2.4 | BSD-3-Clause | METADATA `License` |
| `python-multipart` | 0.0.34 | Apache-2.0 | METADATA `License-Expression` |
| `python-oxmsg` | 0.0.2 | MIT | METADATA `License` |
| `python-pptx` | 1.0.2 | MIT | METADATA `License` |
| `pyyaml` | 6.0.3 | MIT | METADATA `License` |
| `rapidocr` | 3.10.0 | Apache-2.0 | METADATA `License-Expression` |
| `referencing` | 0.37.0 | MIT | METADATA `License-Expression` |
| `regex` | 2026.11.19 | Apache-2.0 AND CNRI-Python | METADATA `License-Expression` |
| `requests` | 2.34.2 | Apache-2.0 | METADATA `License` |
| `rich` | 15.0.0 | MIT | METADATA `License` |
| `rpds-py` | 2026.9.1 | MIT | METADATA `License-Expression` |
| `rtree` | 1.4.1 | MIT | METADATA `License-Expression` |
| `safetensors` | 0.8.0 | Apache Software License | METADATA `Classifier` |
| `scipy` | 1.18.1 | BSD License (pacote; ver nativos embutidos abaixo) | METADATA `Classifier` |
| `semchunk` | 3.2.5 | MIT | METADATA `License` |
| `setuptools` | 84.2.1 | MIT | METADATA `License-Expression` |
| `shapely` | 2.2.0 | BSD-3-Clause | METADATA `License-Expression` |
| `shellingham` | 1.5.4 | ISC License | METADATA `License` |
| `six` | 1.17.0 | MIT | METADATA `License` |
| `soupsieve` | 4.1.3 | MIT | METADATA `License-Expression` |
| `starlette` | 1.10.0 | BSD-3-Clause | METADATA `License-Expression` |
| `sympy` | 1.14.0 | BSD | METADATA `License` |
| `tabulate` | 0.10.0 | MIT | METADATA `License-Expression` |
| `tokenizers` | 0.23.3 | Apache Software License | METADATA `Classifier` |
| `torch` | 2.15.0 | Apache-2.0 AND Apache-2.0 WITH LLVM-exception AND BSD-2-Clause AND BSD-3-Clause AND BSL-1.0 AND ISC AND MIT AND Zlib | METADATA `License-Expression` |
| `torchvision` | 0.29.2 | BSD | METADATA `License` |
| `tqdm` | 4.70.1 | MPL-2.0 AND MIT | METADATA `License` |
| `transformers` | 5.23.0 | Apache 2.0 License | METADATA `License` |
| `tree-sitter` | 0.26.1 | MIT License | METADATA `Classifier` |
| `tree-sitter-c` | 0.24.2 | MIT | METADATA `License` |
| `tree-sitter-javascript` | 0.25.0 | MIT | METADATA `License` |
| `tree-sitter-python` | 0.25.0 | MIT | METADATA `License` |
| `tree-sitter-typescript` | 0.23.2 | MIT | METADATA `License` |
| `typer` | 0.27.3 | MIT | METADATA `License-Expression` |
| `typing-extensions` | 4.16.0 | PSF-2.0 | METADATA `License-Expression` |
| `typing-inspection` | 0.4.5 | MIT | METADATA `License-Expression` |
| `tzdata` | 2026.6 | Apache-2.0 | METADATA `License` |
| `urllib3` | 2.8.0 | MIT | METADATA `License-Expression` |
| `uvicorn` | 0.54.0 | BSD-3-Clause | METADATA `License-Expression` |
| `websockets` | 17.4 | BSD-3-Clause | METADATA `License-Expression` |
| `xlsxwriter` | 3.3.3 | BSD-2-Clause | METADATA `License-Expression` |

## Resultados observados (feature desktop-release, onda-009, 2026-12-01)

Observações reais do primeiro build do `.dmg`, na máquina do operador (macOS arm64, `sw_vers` 27.2.1, Rust 1.100.0 pelo PATH, Node 24.22.2/npm 11.19.1). Nada aqui é suposição; tudo vem da saída dos comandos citados. O build rodou a partir do commit `1f4e1ed06a12448305817fb35c92c995fd3c7ce3` com mudanças não commitadas (o próprio script avisa que o commit não descreve o pacote).

| Hipótese | Resultado observado |
|----------|---------------------|
| **H-6** (caminho e nome do `.dmg`) | O Tauri imprime `Bundling artigo2md_0.1.0_aarch64.dmg (…/desktop/src-tauri/target/aarch64-apple-darwin/release/bundle/dmg/artigo2md_0.1.0_aarch64.dmg)`; o script imprime o mesmo caminho absoluto. Nome: `artigo2md_<versão>_aarch64.dmg`. Tamanho observado: 7 070 258 bytes (6,74 MiB). O `.app` fica em `…/bundle/macos/artigo2md.app` (16,66 MiB). |
| **H-8** (`codesign` do app de dentro) | `codesign --verify --deep --strict --verbose=2 <volume>/artigo2md.app` → `valid on disk` e `satisfies its Designated Requirement`. O `verify:app` do `.app` fora do volume deu o mesmo resultado. |
| **H-9** (atalho de destino e conteúdo do volume) | Volume montado (`hdiutil attach -readonly -nobrowse`): `.VolumeIcon.icns` (oculta, 893 743 bytes), `Applications -> /Applications` e `artigo2md.app`. Nenhuma entrada de `stack`, worker ou ambiente Python. O script listou `Entrada oculta no volume: .VolumeIcon.icns` e passou. Lista de tolerância fechada (tarefa 7.3.2): `.VolumeIcon.icns`. Um `.DS_Store` não apareceu porque o passo do Finder não rodou (ver H-10); se rodar num build futuro, ele será listado pelo script e só então registrado. |
| **H-10** (passo do Finder sem interação) | **Falsa em sessão não interativa.** O build sem `CI` falhou em `bundle_dmg.sh`: `execution error: Finder obteve um erro: Esgotou-se o tempo limite do AppleEvent. (-1712)` / `Failed running AppleScript` (exit 1 do `npm run build:dmg`); o `osascript` ficou parado por cerca de 1 minuto esperando o Finder, o que é o comportamento de uma permissão de automação (Terminal/app que executa o comando controlando o Finder) ainda não concedida. O texto exato do pedido do macOS não foi observado (a sessão não tinha quem respondesse a ele). Com `CI=true` o `tauri build` passa `--skip-jenkins` ao `bundle_dmg.sh` (`Will skip running AppleScript to configure DMG aesthetics`): o `.dmg` sai igual em conteúdo (app + atalho `Applications`), sem a posição estética dos ícones; exit 0. |
| **H-11** (quarentena do `.dmg` passa ao app copiado) | Com `xattr -w com.apple.quarantine "0083;<epoch hex>;Safari;"` num `.dmg` (valor **sintético**, no formato de um download de navegador; não veio de um download real): o app dentro do volume montado só mostrou `com.apple.provenance`; as cópias para fora do volume (`cp -R` e `ditto`) ganharam `com.apple.quarantine: 0083;00000000;;` além de `com.apple.provenance`. Conclusão: a quarentena chega ao app copiado (com o valor `0083;00000000;;`), mas isto NÃO substitui a conferência do Gatekeeper no segundo Mac (tarefa 9.3). |

**Scripts do cenário 3** (tarefa 6.2.3): 3.4 — com `hdiutil` fora do `PATH`: `Erro: a ferramenta 'hdiutil' não está no PATH. Veja os pré-requisitos em desktop/README.md (o cargo fica em ~/.cargo/bin: inclua-o no PATH).`, exit 1, nenhum `.dmg` gerado; sem `cargo` no PATH a mensagem é análoga. Observação: a dica final sobre `cargo` aparece para qualquer ferramenta ausente (texto genérico; melhoria possível, fora desta tarefa). Com `PATH` totalmente vazio o script falha antes (`dirname: command not found`, exit 127) — fora do cenário. 3.5 — um `antigo_velho.dmg` em `bundle/dmg/` foi removido e a SHA-256 impressa (`0df3142a…787b`) é a do arquivo novo (`shasum -a 256` confere); o build anterior (`e9ac356e…01d8`) tinha outra SHA com o mesmo código, o que confirma o aviso de que o build não é reprodutível entre execuções. 3.6 — `verify_signature` sobre um `.app` com `Contents/Info.plist` alterado: `Erro: a verificação de assinatura do app falhou (codesign --verify --deep --strict). O build foi reprovado…`, exit 1, sem caminho nem SHA-256. `git status` depois dos builds: nenhum artefato de build (`target/` e `node_modules/` ignorados).

## Resultados observados (E2E, onda-010, 2026-12-01)

Fonte: execução de `ARTIGO2MD_STACK=1 cargo test --locked --test e2e_flow -- --ignored --nocapture` em `desktop/src-tauri` (15:44:04Z a 15:44:34Z), registrada na linha 9.1 da seção 7 de `quickstart.md`; log bruto em `/private/tmp/claude-502/-Users-jot-Projects--lab-artigo2md-desktop-release/faae79f9-0cf2-4610-a036-8cd047afa61f/scratchpad/e2e-run.log` (área temporária, pode ser apagada; o resumo literal está no `quickstart.md`). Resultado: `1 passed; 0 failed; 0 ignored; 14 filtered out; finished in 29.81s`, seis etapas `ok`, linha final `fluxo completo: seis etapas ok; limpeza e dados reais conferidos`.

| Hipótese | Resultado observado | O que o E2E não comprova |
|----------|---------------------|--------------------------|
| **H-15** (`name:` na cópia isola o projeto) | Confirmada no nível do teste: o projeto `artigo2md-e2e-*` subiu e foi removido; antes e depois, os containers e volumes do projeto real foram iguais (`compare_snapshots`); depois, o command pai viu os três containers reais `Up (healthy)`, os dois volumes reais e nenhum `artigo2md-e2e-*`. Método: `rewrite_compose_name` troca a linha `name:` na cópia do `compose.yaml`; nenhum `-p` no app. | A saída de `docker compose ls` e `docker volume ls` durante a execução não foi capturada. |
| **H-16** (worker com `--project <checkout>` não suja o checkout) | `git status --porcelain` antes e depois iguais (`compare_snapshots`, `RealSnapshot.git_status`). | O checkout não estava limpo (alterações da feature não commitadas); a prova é de igualdade, não de árvore limpa. |
| **H-17** (2 workers cabem na RAM com o padrão) | Sem `ARTIGO2MD_E2E_MIN_FREE_MEMORY_MB`, o teste usou `DEFAULT_MIN_FREE_MEMORY_MB`; a etapa 4 saiu `ok` com todos os jobs em estado terminal. | A memória livre da máquina na hora não foi medida nem registrada; vale para esta máquina e momento. |
| **H-18** (`engine: "auto"` converte offline com modelos presentes) | `HF_HUB_OFFLINE=1` é definido no ambiente dos workers (`pool.rs:387`); os documentos válidos terminaram `succeeded` e o de falha propositada `failed` (etapa 4 e veredito `ok`). Motor escolhido (nova execução do E2E em 2026-12-06, árvore de trabalho sobre o commit 7f5831c, 1 passed em 28,72 s, com o log do motor lido de `job_results` e `job_attempts` do banco do teste): os quatro documentos válidos (ids 1 a 4) saíram com `docling`, numa única tentativa cada. | A máquina tinha rede: o offline vem da variável, não de desconexão. O motor observado vale para os PDFs gerados pelo teste; outros PDFs podem levar o `auto` a outro motor. |

H-12 a H-14 (CI) tiveram resultado registrado depois; ver "Resultados observados (CI, 2026-12-06)" abaixo.

## Resultados observados (CI, 2026-12-06)

Fonte: execuções do workflow `tests` lidas com `gh run view` em 2026-12-06. Versões do runner lidas do README da imagem
na tag correspondente do repositório actions/runner-images (`images/macos/macos-15-arm64-Readme.md`), porque o log do job
não imprime `node --version` nem `npm --version`.

- **PR da feature (#32, run 46693284747, 2026-12-01)**: os jobs `pytest (ubuntu-latest)` e `pytest (macos-latest)`
  passaram; o job `desktop (macos-15)` foi cancelado depois de 15 minutos na fila, sem executar nenhum passo. Anotação do
  GitHub: "The job was not acquired by Runner of type hosted even after multiple attempts" e "Due to capacity constraints,
  jobs targeting macOS arm64 runners may experience longer queue times". O PR foi mergeado assim.
- **Primeira execução real do job `desktop`**: run 46703039986 (push no `main`, commit `2d7338d`, merge do PR #32), job
  das 00:34:47Z às 00:37:21Z de 2026-12-02, verde. Imagem `macos-15-arm64`, versão `20261123.0558.1`, cujo README lista
  Node.js 22.23.5, NPM 10.9.9, Rust 1.100.0 e Cargo 1.100.0 e não lista Docker. Passos, nessa ordem:
  `npm ci` (00:34:52Z a 00:34:55Z, `added 105 packages, and audited 106 packages in 3s`), `cargo test --locked`
  (00:34:55Z a 00:36:51Z; compilação `Finished ... in 1m 33s`, biblioteca `556 passed; 0 failed`) e `npm test`
  (00:36:51Z a 00:37:17Z, `Test Files 27 passed (27)`).
- **Duração**: nas 19 execuções verdes do job `desktop` de 2026-12-01 a 2026-12-06, o job levou de 137 s a 224 s.
  `timeout-minutes: 30` mantido; reduzir o limite fica a critério do operador.
- **Falha proposital (cenário 4.2, PR #43, 2026-12-07)**: PR temporário em rascunho, fechado sem merge. O commit
  `dac1fa3` acrescentou o teste `project_model::tests::purposeful_ci_failure_scenario_4_2`, que falha de propósito. Na run
  47745721507, o job `desktop (macos-15)` (03:56:07Z a 03:58:49Z, 162 s) reprovou no passo "Testes do Rust", e o log mostra
  `test project_model::tests::purposeful_ci_failure_scenario_4_2 ... FAILED`, a mensagem
  `falha proposital do cenário 4.2` e `test result: FAILED. 638 passed; 1 failed`. O passo "Testes do front-end" ficou
  `skipped`, e os dois `pytest` passaram. `gh pr checks 43` listou `desktop (macos-15) fail`. O commit de revert `7203a41`
  deixou o código igual ao `main`. Na run 47746243502, o job `desktop` (04:01:00Z a 04:04:20Z, 200 s) voltou a passar, com
  `638 passed; 0 failed` no Rust e `Test Files 30 passed (30)` no front-end. O `main` não tem proteção de branch:
  `gh api repos/JotJunior/artigo2md/branches/main/protection` respondeu `Branch not protected` (HTTP 404), e o PR com o
  check vermelho ficou `MERGEABLE` com estado `UNSTABLE`: a reprovação aparecia no PR, mas não impedia o merge.
  Em 2026-12-07, o operador decidiu tornar o check obrigatório, e a proteção do `main` foi ligada com `gh api -X PUT repos/JotJunior/artigo2md/branches/main/protection`: `required_status_checks.contexts` = `["desktop (macos-15)"]` (app 15368, GitHub Actions), `strict: false`, `enforce_admins: false`, sem revisão obrigatória e sem restrição de push. Depois disso, `gh pr view 42` mostrou `MERGEABLE CLEAN` com os três checks verdes. Os jobs `pytest` não são obrigatórios. Administradores ainda podem fazer merge com o check vermelho. Se o job `desktop` for cancelado por falta de runner macOS arm64, como no PR #32, o PR fica travado até rodar o job de novo ou até um administrador fazer o merge.

| Hipótese | Resultado observado |
|----------|---------------------|
| **H-12** (`npm ci` do Node 22.23.5 aceita o lockfile) | Confirmada: com NPM 10.9.9 da imagem, `npm ci` passou na primeira execução e em todas as seguintes; o lockfile gerado com npm 11.19.1 foi aceito. O plano B (Node 24) não foi necessário. |
| **H-13** (`cargo test` sem Docker nem rede além dos crates) | Confirmada no runner: o README da imagem não lista Docker e `cargo test --locked` passou; o log do passo mostra acesso à rede só para o índice e o download de crates (`Updating crates.io index`, `Downloading crates ...`). |
| **H-14** (teste quebrado reprova o PR) | Confirmada no PR #43: o job `desktop` reprovou com o nome do teste no log e no check do PR, e voltou a passar após o revert. O job não precisou de correção. Na hora do teste, o `main` não tinha proteção de branch e o check vermelho não bloqueava o merge. Desde 2026-12-07, o job `desktop` é obrigatório no `main`, mas administradores podem contornar. |
