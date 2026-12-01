# AGENTS.md — NavePro

Guia para agentes de IA que trabalham neste repositório. Idioma do projeto:
**português** (mensagens de commit, comentários, textos da interface).

## Sobre o projeto

- **O que é:** aplicativo desktop (Python/Tkinter) de projeção multimídia em **dois
  monitores** para igrejas — monitor 1 controla, monitor 2 é o telão.
- **Repositório:** `github.com/edes-neves/NavePro` · Licença GPLv3.
- **Principal:** `NavePro.py` (interface + projeção + importadores, ~2,4 mil linhas
  após a extração das janelas e dos blocos de tema/remoto/atualização).
  Infraestrutura em `navepro/` e as janelas grandes do painel em `navepro/ui/`
  (mixins herdados pela `AppInterface`).
- **Distribuição:** `NavePro.exe` (Windows), `NavePro-<versão>.AppImage` (Linux) e
  Flatpak (`io.github.edes_neves.NavePro`). Versão atual em `navepro/config.py` → `APP_VERSION`.
- **Idioma do app:** português, com emojis na interface.

## Requisitos / Tk 8.6 (IMPORTANTE)

- Python **3.10+** com **Tk 8.6**. O **Tk 9.0 quebra as fontes** (aliases de fonte
  do fontconfig não são resolvidos: textos minúsculos/quadradinhos). Sempre
  empacote com um Python de Tk 8.6 (o `.venv` do projeto serve).
- Dependências (`requirements.txt`): `screeninfo`, `Pillow>=10.0.0`, `pypdf>=4.0.0`
  e `pyinstaller>=6.22.0` (só build).

## Rodar / testar

```bash
python3 -m pip install -r requirements.txt   # (ou use o .venv/)
python3 NavePro.py                           # roda o app (fonte)

# Suíte headless (NÃO é pytest): um comando por arquivo
for f in tests/test_*.py; do python3 "$f"; done

# Lint (ruff, config em pyproject.toml) — roda no CI a cada push/PR
python3 -m pip install 'ruff==0.17.0'   # ou use o .venv/
ruff check .
```

- As suítes rodam **sem tela/servidor**; quando precisam da interface, recriam um
  `Tk` falso e extraem o trecho via `ast` — do `NavePro.py` ou do módulo de
  `navepro/ui/` (ou `navepro/core/`) onde a função mora hoje.
- **Windows:** prefixar os testes com `set PYTHONUTF8=1` (emojis quebram no cp1252).
- CI (`.github/workflows/testes.yml`) roda a suíte em `ubuntu-latest` **e**
  `windows-latest` **e** o ruff (só em `ubuntu-latest`) a cada push/PR.
- O ruff 0.17 mudou o default para um seleto gigante (YTT/ASYNC/S/BLE...); o
  `pyproject.toml` fixa as regras do projeto (`E,F,I,UP,B`, sem E501/E701/E702) —
  **não** rode `ruff check` sem esse arquivo e não mexa nele sem rodar a suíte e
  o repositório ficar limpo.

## Build e release

| Artefato | Comando | Obs. |
|---|---|---|
| Build protegido (Linux) | `./packaging/linux/build_appimage.sh [versão]` | PyArmor + PyInstaller + appimagetool; ofusca `license_manager.py` |
| Build protegido (.exe) | `python build_release.py --target windows` (só Windows) | PyArmor + `NavePro.spec`; usa `secrets.PYARMOR_LICENSE_B64` no CI |
| AppImage (sem ofuscar) | `./build.sh 2.3.7` | usa o `.venv`; exige Tk 8.6; gera `NavePro-2.3.7.AppImage` |
| .exe (sem ofuscar) | `build-windows.bat` (só Windows) | usa o `NavePro.spec` |
| Flatpak (bundle local) | `./packaging/linux/build_flatpak.sh` | manifest: `flatpak/io.github.edes_neves.NavePro.yaml` (do fonte, sem PyArmor) |

- `NavePro.spec` é a **fonte única** do PyInstaller para Linux e Windows.
  `NAVEPRO_CONSOLE=0/1` controla a janela de console; `NAVEPRO_ICON=img\Icon.ico` o ícone.
  `NAVEPRO_ARMORED=1`/`NAVEPRO_PATHEX`/`NAVEPRO_ENTRY` ativam o modo PyArmor
  (`build_release.py`); o trial do PyArmor não ofusca o `NavePro.py` grande,
  então nesse caso só o `license_manager.py` é ofuscado.
- **Release 2.4.0+ (fluxo atual):** bump de `APP_VERSION` → commit + push de
  `main` → `git tag -a v<versão>` → push da tag. O `build.yml` gera e anexa
  `.exe`, AppImage e `.flatpak` (x86_64 + aarch64) ao release e publica o
  repositório Flatpak no `gh-pages`. `exe.yml` e `flatpak.yml` ficam só para
  `workflow_dispatch` (não duplicar anexos).
- Os workflows de release usam `softprops/action-gh-release` com `overwrite_files: true`.
  O corpo da Release vem da seção `### <versão>` do "Histórico recente" do
  `README.md`, extraída por `packaging/linux/notas_release.py` (o
  `generate_release_notes` do GitHub só lista Pull Requests e deixava a página
  só com o link do changelog).
- **Não mude de versão sem o usuário pedir** (não pule para a próxima release por conta própria).

## Estrutura

```
NavePro.py          # shell da interface: AppInterface herda os mixins de navepro/ui/
                    # (projeção, relógio, player, busca do painel, importadores)
navepro/
  __init__.py
  config.py         # APP_VERSION, GITHUB_USER/REPO, BACKEND_PORT=5897, APP_ID_FLATPAK, EXTENSOES_*
  remoto_web.py     # página do controle remoto (HTML/CSS/JS servidos pelo servidor HTTP)
  ui/               # janelas grandes do painel (mixins herdados pela AppInterface)
    apoio.py        # helpers de UI compartilhados (menu de contexto, seletor de arquivos)
    navegacao.py    # closures compartilhadas: navegação de slides, indicador, A−/A+, busca com debounce
    painel.py       # widgets do painel do operador (busca, lista, relógio, medidor, controles)
    config_relogio.py    # configuração (cidade/estado, monitor do telão, player)
    tema_painel.py       # tema claro/escuro do painel
    janela_hinos.py janela_biblia.py janela_anuncios.py
    biblia_grade.py      # Bíblia em grade (livros → capítulos → versículos), tela cheia
    janela_ordem_servico.py janela_transferencia.py gerenciador_midias.py
    remoto.py       # controle remoto (token, despacho e handlers do celular)
    execucao_servico.py  # execução do próximo item da Ordem de Serviço
    visor_midia.py  # prévia do vídeo no PC (mpv embutido, janela topmost, sincronia)
    atualizacao.py  # janelas/flow de atualização (download, flatpak, instruções)
  core/ambiente.py  # _eh_windows(), _tornar_dpi_aware()
  core/anuncios.py  # anúncios: JSON legado + CRUD SQLite, uploads, migração
  core/biblia_import.py  # importação de Bíblias (XML/TXT/JSON) para `versiculos`
  core/apresentacao.py  # abertura de apresentações/PDF no app do sistema (PowerPoint/Impress)
  core/atualizacao.py  # verificação e atualização via GitHub Releases / Flatpak
  core/banco.py     # DatabaseManager (SQLite + cache), db_query/db_execute, reuso de IDs
  core/busca.py     # SearchWorker: busca assíncrona (fila única) do campo de busca
  core/clima.py     # geolocalização (Nominatim) e temperatura
  core/foco_apresentacao.py  # devolve o foco à apresentação em curso após projetar
  core/fontes_pil.py  # localização de fonte, caixas de texto e medição PIL (anúncios)
  core/icones.py    # emoji→PNG dos botões (fonte colorida + fallback icones/*.png)
  core/inicializacao.py  # init_db, inicializar_banco/config, uploads, _sincronizar_uploads_midia
  core/log.py       # logging central (nível por NAVEPRO_LOG), usado por NavePro.py e navepro/
  core/mediaplayer.py  # MediaPlayer: mpv IPC, VLC/SMPlayer, pausa, MPRIS
  core/monitores.py  # MonitorInfo, get_monitors_config (screeninfo)
  core/paths.py     # _caminho_base/_caminho_recurso (suporta PyInstaller), DATA_USER_DIR, DB_PATH
  core/player.py    # player no Windows (mpv IPC JSON, VLC/SMPlayer detectados, posiciona janela)
  core/rede.py      # _eh_loopback, _ip_da_rede
  core/servidor_http.py  # ServidorAsyncHTTP: API de mídia + controle remoto (asyncio)
  core/servicos.py  # Ordens de Serviço (servicos.json), migração e helpers de itens
  core/slides.py    # montagem de slides (letra/anúncio) e busca por termo
  core/ssl_context.py  # contexto SSL com as CAs do sistema + helper _baixar()
  core/telao.py     # TelaoWindow: janela de projeção (monitor secundário)
  core/tema.py      # mapa de cores do tema claro (conversão em runtime; telão intocado)
  core/textos.py    # detecção de tipo de arquivo, acentos/normalização, _termo_like
  core/transferencia.py  # exportação/importação portátil (.navepro, ZIP) com backup
  core/util_tk.py   # _centralizar_sobre, _normalizar_escala_tk
  core/widgets_arredondados.py  # BotaoArredondado/CampoArredondado + TkArredondado
  core/youtube.py   # validação de URL e metadados (título/duração) via yt-dlp
  sorteio/          # subsistema de sorteio vendorado (janela embutida, sons, shim ctk)
Biblias/, NHA/, HASD/     # bíblias XML/TXT e hinários OpenLyrics para importação
tests/                     # suítes headless (ver acima)
flatpak/                   # manifests (local + flathub/) e metainfo
img/                       # ícones (Icon.png, Icon.xbm, Icon.ico)
icones/                    # PNGs dos botões (fallback; gerados por gerar_icones.py)
.github/workflows/         # testes.yml, build.yml (release), exe.yml, flatpak.yml
```

## Dados locais (`~/.navepro/`; no Windows `%USERPROFILE%\.navepro`)

- `midia.db` — SQLite: tabelas `letras`, `versiculos`, `anuncios`, `midia` (+ `midia_fts`).
- `servicos.json` — Ordem de Serviço (migrada do banco legado).
- `config.json` — config local (cidade/estado, monitor do telão, player) — **ignorado do git**.
- `uploads/` — cópias das mídias importadas em anúncios.
- `anuncios.json` — legado, migrado uma vez para `midia.db`.
- `navepro.log` — log da aplicação (rotativo, 1 MB × 3); nível por `NAVEPRO_LOG`.

## Convenções e gotchas

- **Tk `after()` devolve o id do timer como `str`.** Guardar sob chave `int` num Tk
  falso faz o `after_cancel` falhar em silêncio (bug de debounce da Bíblia).
- **`StringVar` de `Combobox`/`Entry` precisa de referência viva.** Se a variável
  só existir na closure de montagem, o garbage collector apaga a variável Tcl e o
  campo aparece vazio; guarde-a no widget (ex.: `combo._navepro_var = var`).
- **Toda leitura de arquivo em teste precisa de `encoding="utf-8"`** (senão usa
  cp1252 no Windows e quebra em qualquer acento).
- **Logging:** use `navepro.core.log.get_logger()` (o app expõe `log` no nível do
  módulo em `NavePro.py`); **não** use `print` em código de produção. Nível por
  `NAVEPRO_LOG` (padrão `WARNING`), arquivo `~/.navepro/navepro.log`. Trechos
  extraídos via AST nos testes referenciam `log`: injete o stub de `tests/fixture_log.py`.
- **Início rápido do banco:** `init_db` só roda `PRAGMA quick_check` completo
  quando `~/.navepro/midia.db.saudavel` não existe (encerramento sujo/crash); o
  `fechar()` recria o marcador. Com FTS5 o quick_check varre o índice inteiro
  (centenas de ms a segundos), então não o torne incondicional.
- **Janelas secundárias maximizáveis:** use
  `_habilitar_maximizar_janela(janela, area=self._area_monitor_operador())` de
  `navepro/core/util_tk.py`. No Linux, `transient()` faz o gerenciador tratar a
  janela como diálogo e **desabilitar o botão nativo de maximizar**; o helper
  aplica `-type normal`, então não remova o `transient` sem testar. O helper
  restaura a geometria anterior e, com `ao_mudar_estado`, atualiza rótulos
  Maximizar/Restaurar (caso da Ordem de Serviço). Não use `grab_set` em janelas
  que precisam conviver com as demais (ex.: Configura Relógio).
- **Janela do editor da Ordem de Serviço:** ao alterar a geometria, aplique **só o
  tamanho** (`geometry("WxH")`, nunca coordenadas) e use `_centralizar_sobre(...)`;
  coordenadas fixas fazem a janela pular para o canto superior esquerdo
  (GNOME/mutter aplica offset de moldura no pedido de geometria).
- **Fontes (PIL):** o texto dos anúncios é medido/desenhado com o Pillow e o tamanho
  reage ao A−/A+. `_localizar_fonte_ttf()` procura DejaVu/Liberation/FreeSans e, se
  nada existir, aceita **qualquer** `.ttf/.otf` do sistema (caso de distros sem
  DejaVu, ex. BigLinux) — evite voltar ao `load_default()` sem `size`.
- **Temperatura no telão:** números (`25°C`) continuam em Digital-7; mensagens de
  erro/indisponibilidade (`Verifique a rede!`, cidade fora do estado) usam uma fonte
  de texto (Adventist Sans, com fallback DejaVu/Liberation/Noto) e se ajustam à
  largura. Em `obter_temperatura`, "A cidade não pertence ao estado de/da/do ..." só
  aparece quando o servidor respondeu e a cidade está mesmo em outra UF; falha de
  rede vira `Verifique a rede!`.
- **Ícones dos botões (emoji):** o Tk 8.6 **não** desenha emoji sozinho (depende do
  fallback do sistema, que varia demais). Por isso o emoji é renderizado para PNG
  pela Pillow (`navepro/core/icones.py`) e vira imagem do botão; sem fonte de emoji
  **colorida** no sistema, cai nos PNGs de `icones/`. Todo botão-pílula passa
  `icone_png="..."` e o nome precisa existir em `icones/` **e** em `gerar_icones.py`
  (`tests/test_icones.py` cobre esse invariante). Fonte monocromática é recusada de
  propósito: desenharia preto sobre o botão escuro.
- **Prévia da projeção no PC (`navepro/ui/visor_midia.py`):** usa uma segunda
  instância do mpv embutida por `--wid` (muda, IPC próprio) e acompanha a posição
  do player do telão; a janela abre em `_VISOR_LARGURA`×`_VISOR_ALTURA` no canto
  inferior direito e deve ficar acima das demais janelas do NavePro. O
  acompanhamento é do **aplicativo inteiro** (`iniciar_visor_midia(None)` no
  `NavePro.py`, chamada idempotente): a prévia abre para vídeos vindos da Ordem
  ou da busca do painel e **não** fecha ao fechar a Ordem. Só vídeos têm prévia
  (áudio não tem imagem). A caixa **“Ocultar janela do vídeo”** existe no painel
  principal e na Ordem; as duas usam a mesma `BooleanVar` via
  `_var_oculto_visor()`. Como o Ubuntu 26.04 ignora o `-topmost` do Tk, há um
  fallback por `bind_all` + `wm stackorder` enquanto o app está ativo. F11/duplo
  clique alternam a tela cheia; `_habilitar_maximizar_janela(...,
  atalho_f11=False)` deixa o F11 livre. `tests/test_visor_midia.py` cobre
  geometria, comando do mpv e integração.
- **Players no Windows:** o **VLC não pode** ser reposicionado/redimensionado por
  código (`direct3d11` faz a janela crescer sem parar); usar `--fullscreen --qt-fullscreen-screennumber=<n>`.
  mpv/SMPlayer abrem sem `--fullscreen` e são posicionados via Win32.
- **Flatpak:** manifest com `finish-args` que dão acesso a `~/.navepro`, players do
  host (`--filesystem=host-os`, `flatpak-spawn`) e D-Bus MPRIS (mpv/smplayer/vlc.
  Runtime `org.freedesktop.Platform//25.08` — o Tcl/Tk é construído no build (8.6.15).
- **Repositório Flatpak oficial** é auto-hospedado (GitHub Pages) e **não assinado**:
  os usuários adicionam com `flatpak remote-add --user --no-gpg-verify navepro https://edes-neves.github.io/NavePro/`.

## Fontes de verdade

- Documentação e instruções de instalação: `README.md` (atualizado, inclui Flatpak).
- Passo a passo do AppImage: `Gerar.AppImage`.
- Histórico de releases: seção "Histórico recente" do `README.md` e `flatpak/io.github.edes_neves.NavePro.metainfo.xml`.