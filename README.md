# NavePro — Sistema de Projeção Profissional

Aplicativo desktop (Python/Tkinter) para **projeção multimídia em vários
monitores**: o monitor do operador controla tudo e um ou mais monitores de
projeção (telões) exibem o mesmo conteúdo em tela cheia — letras de hinos,
Bíblia, mídias, vídeos e apresentações — para a congregação.

Disponível para **Windows** (`NavePro.exe`) e **Linux** (AppImage ou Flatpak),
com atualização automática.

---

## ✨ Funcionalidades

| Área | Descrição |
|---|---|
| **📺 Projeção** | Letras, versículos e mídias em um ou mais monitores de projeção (telões), com fonte, cor e tamanho configuráveis. |
| **🖥️ Vários monitores** | Escolha de vários monitores de projeção em **Configurar Monitores** ou pelo controle remoto (aba **Monitores**); o telão Tk é espelhado em todos e vídeos/apresentações são sincronizados entre eles. |
| **🕐 Relógio por monitor** | Oculte o relógio e a temperatura globalmente ou individualmente em cada monitor de projeção pela aba **Relógio** de **Configura Relógio** ou pelo controle remoto. |
| **📱 Controle remoto** | Aba **Monitores** para ver e aplicar os monitores de operador/projeção, **Relógio** com controle individual por telão e acesso a hinos, Bíblia, serviço, mídias e YouTube pelo celular. |
| **📖 Hinos / Letras** | CRUD de hinos (artista, CCLI, categoria, letra completa), importação XML/TXT (OpenLyrics), busca e projeção por slides. |
| **✝️ Bíblia** | Importação em XML (Zefania), TXT e JSON (4 formatos), seleção versão/livro/capítulo/versículo com carga automática, busca e projeção sincronizada com o telão. |
| **📢 Anúncios** | Texto, imagem (com ou sem texto por cima), vídeo e áudio; importação TXT/PDF/mídia; editor de imagem + texto; redimensionamento ao vivo. |
| **📋 Ordem de Serviço** | Roteiro de culto com itens (hinos, mídias, sermão e YouTube), letras em snapshot, duração estimada/real e contagem regressiva; reordenação por arrastar e janela responsiva/maximizável. |
| **🔄 Transferir** | Exporta/importa anúncios e ordens de serviço num arquivo `.navepro` para levar a outro computador (inclui ou não as mídias). |
| **🎨 Tema claro/escuro** | Painel do operador alterna com o menu **Visualizar** ou **Ctrl+T**; o telão não é afetado. |
| **📦 Gerenciar Banco de Mídia** | Organização das mídias do acervo com busca. |
| **🔄 Atualização automática** | Verifica o release mais recente no GitHub e se atualiza sozinho conforme o formato instalado (`.exe`, `.AppImage` ou `flatpak update`). |

---

## 🚀 Instalação

### Windows (.exe)

1. Baixe o **`NavePro.exe`** na página [Releases](https://github.com/edes-neves/NavePro/releases).
2. Dê dois cliques. O app é **portátil**: não usa instalador nem registro e pode
   ficar em qualquer pasta (ou pen drive). Os dados ficam em `%USERPROFILE%\.navepro`.

> Para **pausar/continuar** vídeos pelo painel, instale o mpv uma vez por máquina
> (detalhes na seção "[Player de mídia no Windows](#player-de-mídia-no-windows-mpv)").

### Linux — AppImage

1. Baixe o **`NavePro-<versão>.AppImage`** na página [Releases](https://github.com/edes-neves/NavePro/releases).
2. Dê permissão de execução e rode:

   ```bash
   chmod +x NavePro-2.3.8.AppImage
   ./NavePro-2.3.8.AppImage
   ```

O AppImage é **autocontido** (Python, Tk 8.6 e dependências embutidos), então
funciona em qualquer distro sem instalar nada. Os dados ficam em `~/.navepro`.

### Linux — Flatpak (recomendado)

O Flatpak isola o app do sistema, instala pelo repositório oficial do NavePro
(hospedado no GitHub Pages `edes-neves.github.io/NavePro` e atualizado a cada
release pelo CI) e se atualiza com `flatpak update` — sem baixar arquivo manual.

**1) Instale o Flatpak** (se ainda não tiver):

```bash
# Debian / Ubuntu
sudo apt install flatpak

# Fedora
sudo dnf install flatpak

# Arch / Manjaro / BigLinux
sudo pacman -S flatpak
```

**2) Adicione o repositório oficial do NavePro** (uma vez, por usuário):

```bash
flatpak remote-add --user --if-not-exists --no-gpg-verify navepro https://edes-neves.github.io/NavePro/
```

**3) Instale o NavePro:**

```bash
flatpak install --user navepro io.github.edes_neves.NavePro
```

A primeira instalação baixa também o runtime do Flatpak automaticamente. Ao
final, o NavePro aparece no menu de aplicativos.

**4) Execute:**

```bash
flatpak run io.github.edes_neves.NavePro
```

**Atualizar:**

```bash
flatpak update --user
```

**Desinstalar:**

```bash
flatpak uninstall --user io.github.edes_neves.NavePro
```

> **Instalação manual a partir do release:** se preferir baixar o bundle na
> página de Releases, use o `NavePro-x86_64.flatpak` (ou `-aarch64.flatpak`) e:
>
> ```bash
> flatpak install --user --assumeyes NavePro-x86_64.flatpak
> flatpak run io.github.edes_neves.NavePro
> ```
>
> Este método exige repetir a instalação a cada versão; o **repositório** dos
> passos 1–3 é o que mantém o app atualizado sozinho.

Para instalar como administrador do sistema (sem `--user`, pede senha), remova
`--user` dos comandos acima.

---

## 🔄 Atualização automática (GitHub Releases)

Ao iniciar, ~20 s depois (e também pelo menu **Ajuda ▸ Verificar atualizações…**),
o app consulta o release mais recente de `edes-neves/NavePro` em segundo plano
(sem travar a interface). Se houver versão maior que a instalada, ele mostra as
novidades e pergunta se você quer atualizar.

O **passo seguinte depende de como o NavePro foi instalado** — o app se detecta
sozinho (Flatpak > Windows > AppImage; sem sinal de instalação, vale o AppImage):

| Instalação | O que acontece ao confirmar a atualização |
|---|---|
| **Windows** | Baixa o novo `NavePro.exe` para **`~/Downloads`** com barra de progresso; feche o app e substitua o arquivo antigo pelo baixado. |
| **AppImage** | Baixa o novo `NavePro-<versão>.AppImage` para **`~/Downloads`**; feche o app, troque o AppImage antigo pelo baixado e abra de novo. |
| **Flatpak** | Não baixa arquivo: roda `flatpak update --user` no host (via `flatpak-spawn --host`) e mostra a saída na tela. A atualização vem do repositório oficial configurado na instalação. |
| Código-fonte (`python NavePro.py`) | Baixa o AppImage do release como cópia de uso avulso (o aviso informa que não substitui nada). |

> A opção **Verificar atualizações…** mostra uma mensagem mesmo quando já está
> atualizado ou quando o GitHub está inacessível.

---

## 🖥 Guia de uso

### Janela Hinos / Letras

- **Busca** (`Buscar por número, título, artista ou letra...`):
  - Placeholder real: cinza quando vazio, some ao focar e volta ao sair sem digitar.
  - **Número** → busca pelo número do hino **no início do título** (ex.: `11`
    encontra `"11 - Maior Que Tudo"`), não pelo ID interno.
  - **Texto** → busca por fragmento em título, artista e letra completa.
- **➕ Novo Hino / ✏️ Editar**: formulário com título, artista, compositor, CCLI,
  categoria e letra.
- **🗑️ Excluir**: exclusão física (`DELETE FROM letras`) — o ID sai do banco.
- **📥 Importar (XML/TXT)**: seletor no home, sem pastas ocultas, só `*.xml`/`*.txt`;
  importa coleções OpenLyrics (como `NHA/` e `HASD/`).
- **📺 Projetar**: slides no telão com **◀ Anterior / ▶ Próximo / ⏹ Parar (Esc)**,
  ajuste **A−/A+** e navegação por **setas do teclado**.

> O número da primeira coluna é o ID interno; o número real do hinário está no
> título (`"13 - ..."`). Por isso a busca numérica lê o número inicial do título.

### Janela Bíblia

- **Versão padrão**: **"Almeida Revista e Corrigida"** se existir no banco (senão,
  a primeira versão disponível).
- **📥 Importar Bíblia**: `*.xml` / `*.txt` / `*.json`, no home, sem pastas ocultas.
- **Navegação**: Livro + Capítulo + Versículo + **Ir**.
- **Carga automática**: trocar versão/livro/capítulo recarrega o texto sozinho em
  500 ms (não há botão "Carregar"; se nada mudar, use **Ir**).
- **Campo "V:"** — o que projetar:
  - vazio → capítulo inteiro;
  - `16` → somente o versículo 16;
  - `9-16` → faixa **inclusiva** (9 a 16), um versículo por slide. Quando o
    texto não couber, o campo mostra a faixa válida (`9 a 16`).
- **Busca por texto**: LIKE no texto da versão selecionada.
- **📺 Projetar**: destaca o versículo atual (fundo `#6e40c9`) e projeta cada
  versículo no telão. Faixa parcial (`9-16`) começa no início, encerra sozinha
  (⏹ vira "⏹ Encerrar") e o painel mostra `faixa 9-16`.
- **Sincronização Monitor 1 ↔ Monitor 2**: navegar (◀ ▶ ou setas) avança o
  versículo junto no telão e na janela (campo V: acompanha, destaque se move,
  tela rola). **⏹ / Esc** encerra.

### Vários monitores (telões espelhados)

- Em **Configurar Monitores** (ou **Ctrl+M**), marque um ou mais monitores de
  projeção; o monitor do operador não pode ser escolhido junto com a projeção.
- O conteúdo do telão Tk (hinos, Bíblia, anúncios, relógio, cronômetro e
  contagem) é repetido em todos os monitores escolhidos. A navegação por teclado
  em qualquer telão avança todos juntos.
- Para espelhar **vídeos** (locais, YouTube e mídias da Ordem) em vários
  monitores é necessário ter o **mpv** instalado. Cada monitor recebe um player
  sincronizado em posição, pausa e volume; o primeiro toca o áudio e os demais
  ficam mudos. Sem mpv, o app avisa e mantém a reprodução em um monitor.
- **Apresentações externas** (PowerPoint/Impress/PDF) são capturadas e
  espelhadas nos monitores extras: no Linux/Wayland/XWayland via XComposite e,
  nos demais casos, pelos backends disponíveis (Pillow, ffmpeg ou ferramentas de
  captura do sistema).
- Na aba **Relógio** de **Configura Relógio**, o botão global continua
  ocultando/mostrando o relógio em todos os telões; os botões **individuais**
  por monitor permitem ocultar somente um telão sem afetar os demais. O estado
  individual vale para a sessão e é reaplicado se o telão for recriado.
- Pelo **controle remoto**, a aba **Monitores** lista os monitores detectados e
  permite salvar/aplicar o monitor do operador e a lista de projeção na hora,
  recriando os telões. A API equivalente é `GET /api/remoto/monitores` e
  `POST /api/remoto/monitores/configurar` com `monitor_operador` e
  `monitores_projecao` (lista 1-based; também aceita os aliases `operador` e
  `projecao`).
- O relógio individual também pode ser controlado pelo celular:
  `GET /api/remoto/relogio` devolve `monitores` com `indice`, `nome` e `oculto`;
  `POST /api/remoto/relogio` aceita `acao` `alternar_relogio_monitor` ou
  `ocultar_relogio_monitor`, `indice_monitor` e `oculto` opcional. Os botões e
  ações globais continuam funcionando como antes.

### Janela Anúncios

- Os anúncios ficam na tabela `anuncios` do `~/.navepro/midia.db` (o `anuncios.json`
  legado é migrado **uma única vez**; IDs são reaproveitados quando excluídos).
- **Tipos**: `slide` (texto), `imagem` (pode ter texto por cima) e `vídeo`/`áudio`.
- **📥 Importar Mídia**: TXT/PDF viram anúncios de texto; vídeo/áudio/imagem são
  copiados para `~/.navepro/uploads` e registrados no banco.
- **📺 Projetar**: texto → slides respeitando a digitação (slide 0 = título);
  imagem+texto → compõe e projeta uma única imagem; imagem → imagem pura;
  vídeo/áudio → player (com opção de repetir).
- No painel **🎬 Controle da Projeção**: **A−/A+** ajusta a fonte e **🖼️ Imagem: −/+**
  redimensiona a imagem **ao vivo**, sem parar a projeção.

#### Editor de anúncio (imagem + texto)

- Pré-visualização **unificada**: o texto é desenhado na base e a imagem ajustada
  por cima, no mesmo canvas, com **arrastar para mover** e **alças** para redimensionar.
- Espaço virtual de **1440×1080**, independente da resolução do telão; ao salvar,
  a posição/tamanho (`w/h/x/y`) fica em `config_midia`.
- Configurações antigas (320×250, sem posição) são migradas automaticamente.
- A projeção compõe imagem + texto na proporção do telão, mantendo exatamente a
  posição ajustada no editor.

### Janela Ordem de Serviço

- Monte o roteiro do culto com itens (hinos, mídias, sermão/PDF, anúncios), com
  letras em snapshot e tempo estimado. Salva em `~/.navepro/servicos.json`
  (migração automática do banco legado; IDs de hinos/versículos referenciados
  ficam preservados da reutilização).
- **➕ Adicionar / ✏️ Editar item**: janela que abre **centralizada sobre a Ordem
  de Serviço** e mantém a posição ao trocar o tipo ou arrastar.
- A execução do serviço começa no item selecionado e avança item a item
  (Executar Serviço); item com **Sermão** abre o PDF no visualizador em tela cheia.

### ▶️ Reproduzir vídeos do YouTube (yt-dlp)

Para tocar um vídeo do **YouTube** dentro do app (itens **YouTube** da Ordem de
Serviço), o **mpv** exibe o telão e o **yt-dlp** baixa o stream. O NavePro baixa
e usa automaticamente o binário oficial atualizado do **yt-dlp** e, quando o
YouTube exige um runtime JavaScript, o **Deno** em `~/.navepro/bin`. Se o
YouTube recusar um vídeo por versão antiga, o app atualiza o yt-dlp e tenta de
novo. As instalações do sistema continuam funcionando como alternativa.

**Debian / Ubuntu e derivados** (recomendado usar o binário oficial, sempre o
mais recente — o pacote do repositório costuma ficar para trás e falhar no YouTube):

```bash
sudo apt remove yt-dlp
sudo wget https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp -O /usr/local/bin/yt-dlp
sudo chmod a+rx /usr/local/bin/yt-dlp
```

**Fedora e derivados:**

```bash
sudo dnf install yt-dlp
```

**Arch Linux / Manjaro / BigLinux e derivados:**

```bash
sudo pacman -S yt-dlp
```

**Windows** — abra o **Prompt de Comando (CMD)** e digite o comando abaixo,
seguido da tecla **Enter**:

```bat
winget install yt-dlp.yt-dlp
```

> O yt-dlp muda com frequência para acompanhar as mudanças do YouTube. O NavePro
> tenta renovar o yt-dlp oficial em `~/.navepro/bin` sozinho; se o vídeo ainda
> falhar, atualize também a cópia do sistema (`sudo yt-dlp -U` no binário
> oficial, `sudo dnf upgrade yt-dlp` no Fedora, `sudo pacman -Syu yt-dlp` no Arch
> e `winget upgrade yt-dlp.yt-dlp` no Windows) ou limpe `~/.navepro/bin`.

### 🔄 Transferir anúncios e Ordem de Serviço

O botão **🔄 Transferir** usa o mesmo seletor de arquivos do app, mas o escopo
depende da janela:

- Pela janela **Anúncios** (**🔄 Transferir (PC↔PC)**): exporta/importa somente os
  anúncios (textos, slides, imagens etc.) e as mídias deles, sem incluir nem
  alterar as ordens de serviço da Ordem de Projeção.
- Pela janela **Ordem de Projeção** (**🔄 Transferir**): exporta/importa a
  programação completa — anúncios, ordens de serviço e apresentações usadas
  nas ordens.
- **Transferir…** grava um arquivo `.navepro` (nome sugerido
  `NavePro-Transferencia-<data>.navepro`). Se o nome digitado for uma pasta, o
  seletor **entra** nela; se já existir, pergunta antes de sobrescrever.
- **Importar…** lê o `.navepro` (ou `.zip`) e pergunta se quer incluir as mídias;
  arquivos que não existirem mais no outro PC são avisados e ignorados.
- O seletor **não mostra arquivos/pastas ocultos** (`.`) e não usa o diálogo do sistema.

---

## 🗄 Banco de dados

Localização: **`~/.navepro/midia.db`** (SQLite).

| Tabela | Uso |
|---|---|
| `letras` | Hinos: `id`, `titulo`, `artista`, `compositor`, `ccli_numero`, `categoria`, `idioma`, `letra_completa`, `ativo` |
| `versiculos` | Bíblia: `id`, `versao`, `livro`, `capitulo`, `versiculo`, `texto` |
| `anuncios` | Anúncios: `id`, `titulo`, `categoria`, `texto`, `tipo_midia`, `arquivo_midia`, `nome_arquivo_midia`, `config_midia`, `ativo` |
| `midia` | Mídias do acervo (FTS em `midia_fts` para busca) |

Notas:

- A exclusão de hinos é **física**; não há chave estrangeira para `letras.id`. Os IDs
  de `letras`/`versiculos` são reaproveitados (lacunas preenchidas), exceto os
  ainda referenciados por itens de ordem de serviço. A Ordem de Serviço guarda
  também a cópia da letra (snapshot).
- A Ordem de Serviço migrou para **`~/.navepro/servicos.json`** (as tabelas legadas
  `servicos`/`itens_servico` só existem para migração).
- O `anuncios.json` legado é migrado uma vez para `anuncios` e deixa de ser usado.
- SQLite não suporta `COUNT(DISTINCT a, b)` — contagens compostas usam concatenação.

---

## 🛠 Para desenvolvedores

### Rodar a partir do código-fonte

Requisitos: **Python 3.10+** com **Tk 8.6** (o Tk 9.0 não resolve aliases de fonte
e gera textos minúsculos/quadradinhos) e as dependências do `requirements.txt`:

```bash
python -m pip install -r requirements.txt
python NavePro.py
```

O Tk do Windows não é DPI-aware; o `NavePro.py` chama `_tornar_dpi_aware()` antes
de abrir janelas (ver `navepro/core/ambiente.py`).

Para conferir a qualidade do código (lint do projeto):

```bash
python -m pip install ruff
ruff check .
```

A configuração vive em `pyproject.toml` (seleto conservador `E,F,I,UP,B`, sem
E501/E701/E702) e o CI roda o ruff em todo push/PR. O ruff **0.17+ ligou um
conjunto de regras muito maior por padrão** (YTT/ASYNC/S/BLE…), por isso o
`pyproject.toml` é obrigatório — sem ele o `ruff check` aponta centenas de
violações que não são do projeto.

### Gerar o NavePro.exe (Windows)

```bat
build-windows.bat
```

O script confere o Tk 8.6, instala as dependências e empacota com o `NavePro.spec`
(a **fonte única** do empacotamento, mesma usada no Linux). O `.exe` sai sem
console; para ver o log no console, gere com console e suba o nível para `INFO`:

```bat
set NAVEPRO_CONSOLE=1 && set NAVEPRO_LOG=INFO && build-windows.bat
```

O ícone do executável vem de `img\Icon.ico` (variável `NAVEPRO_ICON`); sem ele o
`.exe` sai sem ícone próprio, mas as janelas continuam com ícone.

O `.exe` também é gerado automaticamente pelo GitHub Actions a cada tag `v*`.

### Gerar o AppImage (Linux)

```bash
./build.sh 2.3.8          # gera NavePro-2.3.8.AppImage
```

O `build.sh` usa o **mesmo `NavePro.spec`** do `.exe`, monta o `AppDir/` e comprime
com o `appimagetool` da raiz (variável `APPIMAGE_TOOL` para outro). Usa o `.venv`
do projeto quando existe e exige Tk 8.6. Passo a passo detalhado: `Gerar.AppImage`.

### Build e instalação local do Flatpak (Linux)

```bash
# pré-requisito: flatpak + flatpak-builder + runtime 25.08 (ver build-flatpak.sh)
./build-flatpak.sh            # gera io.github.edes_neves.NavePro.<arch>.flatpak
./build-flatpak.sh --install  # também instala no usuário
```

O CI publica o repositório oficial no `gh-pages` (branche `master` do repositório
ostree) a cada release — é o repositório que os usuários adicionam ao instalar.

### Publicar uma versão nova

1. Grave a versão em `navepro/config.py` (`APP_VERSION`) — é o que o app exibe e
   compara. Não pule a versão: um release `v2.2.0` com binário em `2.1.1` faz o
   app oferecer "atualizar" baixando a si mesmo.
2. Gere o **AppImage** no Linux (o `.exe` e os bundles `.flatpak` são construídos
   pelo GitHub Actions a partir da tag):

   ```bash
   ./build.sh 2.3.8
   ```

3. Comite, crie a tag e empurre. O push da tag `v*` dispara os workflows
   `NavePro.exe` (runner Windows) e `Flatpak` (x86_64 + aarch64), que constroem e
   **anexam os artefatos ao release** e publicam o repositório Flatpak no
   `gh-pages`:

   ```bash
   git add -A && git commit -m "NavePro 2.3.8: ..."
   git tag v2.3.8
   git push origin main v2.3.8
   ```

4. Crie o release com o AppImage (o workflow anexa o `.exe` e os `.flatpak` ao
   mesmo release):

   ```bash
   gh release create v2.3.8 NavePro-2.3.8.AppImage \
     --title "NavePro 2.3.8" --notes "O que mudou nesta versão..."
   ```

O app usa o `tag_name` do release mais recente como versão a oferecer; o primeiro
`*.exe` atende o Windows e o primeiro `*.AppImage`, o Linux. Releases precisam
carregar **os dois** — sem o do formato instalado, o aviso diz isso em vez de quebrar.

### Estrutura do projeto

```
NavePro.py            # Aplicativo principal: AppInterface herda os mixins de navepro/ui/
navepro/
  config.py           # APP_VERSION e constantes de configuração
  remoto_web.py       # Página do controle remoto (HTML/CSS/JS)
  ui/                 # Janelas e apoio do painel (mixins herdados pela AppInterface)
    painel.py         #   painel do operador: busca, lista, relógio, medidor, controles
    navegacao.py      #   navegação de slides, indicador, A−/A+ e busca com debounce (compartilhados)
    apoio.py          #   menu de contexto e seletor de arquivos
    janela_*.py       #   Hinos, Bíblia, Anúncios, Ordem de Serviço, Transferência
    gerenciador_midias.py config_relogio.py tema_painel.py
    remoto.py execucao_servico.py atualizacao.py
  core/               # Infraestrutura fora do shell: banco, slides, players, servidor HTTP,
                      # atualização, anúncios, clima, fontes, ícones, tema, textos,
                      # transferência, SSL e inicialização
  sorteio/            # Subsistema de sorteio embutido (janela, sons e shim do ctk)
pyproject.toml        # Configuração do ruff (lint) — necessário para `ruff check`
NavePro.spec          # Configuração do PyInstaller (fonte única do empacotamento)
build-windows.bat     # Gera o dist\NavePro.exe
build.sh              # Gera o AppImage do Linux (usa o mesmo NavePro.spec)
build-flatpak.sh      # Gera/instala o bundle Flatpak localmente
Gerar.AppImage        # Passo a passo do empacotamento do AppImage
flatpak/              # Manifestos e metainfo do Flatpak (local e Flathub)
README.md             # Este documento
AGENTS.md             # Guia para agentes de IA (testes, build, release, convenções)
LICENSE               # GPLv3
requirements.txt      # Dependências (runtime + pyinstaller)
Biblias/              # Bíblias para importar (XML do Zefania e TXT): AS21, ARC, ACF, ARA…
NHA/                  # Hinário (OpenLyrics XML) — Novo Hinário Adventista
HASD/                 # Hinário (OpenLyrics XML)
tests/                # Suítes de teste headless (ver "Testes")
img/                  # Ícones do app (Icon.png, Icon.xbm, Icon.ico…)
.github/workflows/    # CI: testes e release (.exe, AppImage e Flatpak)
.gitignore            # Arquivos locais/artefatos de build ignorados
```

### Player de mídia no Windows (mpv)

No Windows o NavePro abre o vídeo em um player externo; o **mpv** é o responsável
pelo **pausar/continuar** pelo painel, por aceitar comando remoto (IPC JSON). Ele
**não** vem embutido no `.exe` (seriam +56 MB) e precisa ser instalado **uma vez
por máquina**:

```bat
winget install mpv-player.mpv-CI.MSVC
```

Sem o mpv, o NavePro continua funcionando: detecta e usa **VLC** ou **SMPlayer**
se estiverem instalados, o vídeo abre no telão e o **parar** funciona. Só o
pausar/continuar fica indisponível — o app avisa na tela com o comando de
instalação, em vez de falhar calado.

#### Como o player é colocado no monitor do telão

| Player | Como entra no telão |
|---|---|
| **VLC** | `--fullscreen` + `--qt-fullscreen-screennumber=<n>` (o VLC se posiciona; o NavePro só esconde o painel que abre na tela principal). |
| **mpv**, **SMPlayer** | Abertos sem `--fullscreen`; a janela é colocada sobre o telão via Win32 (`posicionar_janela_player`), sem moldura e por cima das outras. |

- **VLC não pode ser reposicionado por código**: redimensionar o vout do
  VLC 3.0.24 (`direct3d11`) faz a janela crescer sem parar (medido: 1920×1080 →
  5328×9368 → 10240×21341 → 12864×27737), travando o telão. Deixando o VLC se
  posicionar, o vídeo entra no monitor certo e fica estável.
- **mpv e SMPlayer não usam `--fullscreen`**: mpv 0.41 ignora `--screen` e
  `--geometry` em tela cheia e abre no monitor primário (mesmo caso do relógio do
  telão em `TelaoWindow._aplicar_tela_cheia`).

### Testes

As suítes ficam em `tests/` e rodam **sem tela e sem servidor** — quando precisam
de interface, recriam um `Tk` falso e extraem via `ast` só o trecho testado, do
`NavePro.py` ou do módulo de `navepro/ui/` (ou `navepro/core/`) onde a função
mora hoje.

```bat
set PYTHONUTF8=1
python tests\test_logica.py          :: uma suíte
for %f in (tests\test_*.py) do @python %f || echo FALHOU: %f   :: todas
```

> `PYTHONUTF8=1` importa no console antigo do Windows (cmd com cp1252): sem ele,
> o print dos emojis da suíte (✅, ◀, 📁) estoura `UnicodeEncodeError`. No GitHub
> Actions o workflow já força o modo UTF-8.

No GitHub Actions (`.github/workflows/testes.yml`) a suíte roda nos **dois**
sistemas a cada push e pull request — `ubuntu-latest` e `windows-latest` — para
que uma mudança de um lado não quebre o outro sem ninguém perceber. As suítes de
bíblia/projeção apontam para `tests/fixture_biblia.py`, que monta um banco
temporário com o schema real (`init_db`, em `navepro/core/inicializacao.py`).

| Suíte | O que cobre |
|---|---|
| `test_logica.py` | Regras de texto, versículos, mídia e banco |
| `test_gui.py` | Widgets e callbacks da interface (Tk falso) |
| `test_gui_reload.py` | Carga automática da Bíblia: debounce de 500 ms, timer cancelado ao fechar, recarga ignorada com a janela morta |
| `test_projecao.py` | Projeção de versículo e de hino no telão |
| `test_projecao_faixa.py` | Faixa de versículos (`9-16`): começa no 9, encerra no 16, rótulo `faixa 9-16`, entradas inválidas (`abc`, `9-3`, `1-`, `0`) |
| `test_indicador.py` | Indicador de progresso |
| `test_seletor.py` | Seletor de arquivos do app (filtros e pastas ocultas) |
| `test_imagens.py` | Imagens de fundo e transferência entre janelas |
| `test_monitores.py` | Escolha do monitor do painel e do telão: nunca os dois no mesmo monitor |
| `test_player_windows.py` | Player no Windows: descoberta de executáveis, pipe do mpv, flags (mpv sem `--fullscreen`; VLC com `--fullscreen`), posicionamento da janela, fim de faixa, aviso de pausa |
| `test_atualizacao.py` | Detecção de instalação e escolha do asset do release |
| `test_busca_like.py` | Busca com curingas (`%`, `_`) e barra invertida escapados no `LIKE` |
| `test_espaco_busca.py` | Espaço no campo de busca: digitar não toca; só Enter/clique reproduzem |
| `test_navegacao_slides.py` | Navegação de slides compartilhada entre as janelas (indicador, A−/A+) |
| `test_remoto_despacho.py` | Despacho do controle remoto por tabela (um handler por ação) |
| `test_remoto_monitores.py` | Controle remoto/API de monitores: listar, validar e salvar operador e projeção |
| `test_remoto_relogio_monitor.py` | Controle remoto do relógio individual por monitor |
| `test_video_sobre_relogio.py` | Vídeo permanece acima do relógio durante a reprodução e ao encerrar |
| `test_seguranca_http.py` | Servidor HTTP: token, Host local (DNS rebinding), CORS e limites de corpo |
| `test_transferencia.py` | Exportação/importação `.navepro` (zip-slip, backup e migração) |
| `test_servicos_json.py` | Ordens de Serviço em `servicos.json` (migração e backup do corrompido) |
| `test_tema_widget.py` | Tema claro/escuro do painel (mapa de cores em runtime) |
| `test_espelhamento.py` | Vários monitores: grupo de telões, vídeo mpv sincronizado, captura XComposite, espelhamento de apresentação e navegação por teclado |
| `test_relogio_individual.py` | Relógio individual por monitor: botões na configuração, estado global × individual e recriação do telão |
| `test_flatpak_compat.py` | Flatpak 2.5.0: xrandr no host, IPC/pidfiles do mpv espelhado, apresentação sem `/proc` do host e manifesto/metainfo da release |

Duas suítes de verificação ligam o código à máquina e servem quando o problema só
aparece na tela:

```bat
python tests\validar_vlc_telao.py   :: toca o MP4 no telão e confere por captura de tela
python tests\validar_aviso.py        :: roda o aviso de pausa com Tk real e caça exceção
```

> Detalhe que já custou tempo: o `after()` do Tk devolve o id do timer como
> **`str`**; guardar o timer sob chave `int` num Tk falso faz o `after_cancel`
> não encontrar nada — o debounce parece quebrado quando não está.

> Outro: toda leitura de arquivo de teste precisa de `encoding="utf-8"`. Sem isso,
> o `open()` usa `cp1252` no Windows e estoura `UnicodeDecodeError` em qualquer
> acento — a suíte passa no Linux e quebra no Windows.

---

## 💾 Dados locais (`~/.navepro/`)

No Windows esta pasta é `%USERPROFILE%\.navepro`.

| Arquivo/pasta | Conteúdo |
|---|---|
| `midia.db` | Banco SQLite: hinos, versículos, anúncios e mídias |
| `servicos.json` | Ordens de Serviço (após migração) |
| `anuncios.json` | Legado — migrado uma vez para `midia.db` e não é mais lido |
| `uploads/` | Cópias das mídias importadas nos anúncios |
| `config.json` | Configuração local (cidade/estado, monitores de projeção em `monitores_projecao`, player) — ignorado do git |
| `navepro.log` | Log da aplicação (rotativo, 1 MB × 3) |

## 🔧 Ajustes comuns

- **Tamanho das janelas**: `janela.geometry("LARGURAxALTURA")` em `janela_hinos`
  (Hinos), `janela_biblia` (Bíblia) e na janela de Anúncios.
- **Tamanho inicial da Prévia da projeção**: `_VISOR_LARGURA`, `_VISOR_ALTURA` e
  `_VISOR_MARGEM` em `navepro/ui/visor_midia.py`.
- **Configuração local** (`~/.navepro/config.json`, ignorado do git): cidade/estado,
  monitores de projeção (`monitores_projecao`) e player.
- **Logs**: a aplicação registra em `~/.navepro/navepro.log` (rotativo). O nível vem
  de `NAVEPRO_LOG` (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`; padrão
  `WARNING`); `NAVEPRO_LOG_FILE` troca o arquivo (defina vazio para desligar) e
  `NAVEPRO_LOG_STDERR=0` silencia o console.

---

## 📜 Histórico recente

### 2.5.2

- **Relógio analógico opcional**: a aba **Relógio** de **Configurar Relógio**
  ganhou o estilo **Digital** (padrão) e **Analógico**, aplicado imediatamente
  ao salvar e preservado no `config.json` e no controle remoto.
- **Mostrador analógico completo**: relógio com marcações, números, ponteiros
  de hora/minuto e centro; ocupa os 3/4 esquerdos da tela (incluindo a faixa
  central) e fica centralizado no meio da área, maior e mais próximo do
  termômetro. A coluna direita (1/4) recebe um termômetro analógico com escala
  de -10 °C a 50 °C, mercúrio, leitura numérica em **Digital-7** e mensagens
  de erro em fonte de texto legível.
- **Controles aplicados ao modo analógico**: **Tamanho do relógio**, **Tamanho
  da temperatura** e **Espaçamento (hora ↔ temperatura)** redimensionam e
  espaçam os elementos analógicos mantendo-os centralizados nas colunas.
- **Cores e visibilidade**: as cores do relógio/temperatura, o fundo opaco ou
  com imagem e a ocultação global ou individual por monitor continuam valendo
  no modo analógico, sem interferir em projeções e medidores.
- **Pacotes**: as novidades estão disponíveis também no AppImage, no `.exe` e
  no Flatpak.

### 2.5.1

- **Desempenho — sincronia de mídia sem travar a interface**: a consulta
  D-Bus/MPRIS do tempo e estado do player (Linux/Flatpak) agora roda em segundo
  plano, uma por vez; o painel não congela mais por até 2 s a cada segundo
  quando o player ou o barramento demora a responder.
- **Desempenho — espelhamento de apresentações**: a captura XComposite e o
  redimensionamento dos quadros saem da thread do Tk e passam para a thread de
  captura; a janela do operador continua responsiva durante a apresentação
  espelhada em vários monitores.
- **X11**: troca e restauração do handler de erros do X11 serializadas entre a
  enumeração de janelas e a captura XComposite.
- **Pacotes**: mesmas correções no AppImage, no .exe e no Flatpak.

### 2.5.0

- **Vários monitores de projeção**: escolha o monitor do operador e um ou mais
  monitores de projeção (3+ telas) em **Configurar Monitores** ou pelo controle
  remoto; o telão Tk é espelhado em todos os monitores escolhidos e a mudança
  é aplicada na hora, sem reiniciar. A navegação por teclado em qualquer telão
  avança todos juntos.
- **Espelhamento de vídeo**: com 2+ monitores de projeção e o **mpv** instalado,
  cada telão recebe um player sincronizado em posição, pausa e volume; o
  primeiro toca o áudio e os demais ficam mudos. Sem mpv, o app avisa e mantém
  a reprodução em um monitor.
- **Espelhamento de apresentações e PDF**: apresentações externas abertas pela
  Ordem de Serviço são capturadas e repetidas nos telões extras, com backend
  XComposite no GNOME/Wayland/XWayland e fallbacks para X11/Windows.
- **Relógio individual por monitor**: a aba **Relógio** de **Configurar Relógio**
  ganhou botões individuais por telão, mantendo o botão global existente.
- **Controle remoto — monitores e relógio por monitor**: nova aba **Monitores**
  e endpoints `GET /api/remoto/monitores` / `POST /api/remoto/monitores/configurar`
  para listar e aplicar operador/projeção. `GET /api/remoto/relogio` informa o
  estado de cada telão e `POST /api/remoto/relogio` aceita
  `alternar_relogio_monitor`/`ocultar_relogio_monitor` para ocultar ou mostrar
  somente um monitor.
- **Projeção — vídeo acima do relógio**: durante a reprodução de um vídeo o
  relógio e o medidor não cobrem mais o telão; o relógio só volta ao encerrar
  ou restaurar a tela.
- **YouTube — Deno e atualização automática do yt-dlp**: o app baixa e usa o
  runtime **Deno** e o **yt-dlp** oficial atual em `~/.navepro/bin`; quando o
  YouTube recusa um vídeo por versão antiga, o yt-dlp é atualizado e a
  reprodução é tentada de novo automaticamente.
- **Prévia do vídeo**: a janela abre maximizada no monitor do operador e o
  botão **Restaurar** volta ao tamanho pequeno anterior (400×300).
- **Flatpak**: espelhamento de vídeo (instâncias mpv no host com IPC/pidfiles
  compartilhados em `~/.navepro`) e de apresentações (XComposite), detecção de
  monitores com fallback de `xrandr` no host, além do yt-dlp/Deno no host.

### 2.4.9

- **Prévia da projeção na busca do painel**: a janela de prévia do vídeo
  agora abre também para mídias tocadas pela busca do painel principal, sem
  depender da Ordem de Projeção aberta.
- **Ocultar janela do vídeo no painel**: a caixa está no painel principal e
  na Ordem, compartilhando o mesmo estado entre as duas janelas.
- **Prévia no Flatpak**: corrige a sincronia e a propagação de pausa quando
  o mpv roda no host, usando o IPC em `~/.navepro` e um pidfile próprio
  (sem conflitar com o mpv do telão).
- **Licença/teste de 30 dias**: o período de teste não reinicia mais quando
  o ID da máquina muda entre pacotes, runtime ou atualização.

### 2.4.8

- **Prévia da projeção no PC — janela independente**: ao reproduzir um vídeo
  com a Ordem de Projeção aberta, uma janela separada (400x300, no canto
  inferior direito do monitor do operador) mostra o vídeo mudo, com
  Play/Pause, Parar, maximizar, minimizar e tela cheia (F11 ou duplo clique;
  Esc/F11 saem). A caixa **Ocultar janela do vídeo** na Ordem controla a
  exibição.
- **Prévia da projeção — sincronia com o telão**: a prévia confere a posição
  do player a cada ~0,5 s, compensa a latência da consulta e corrige desvios
  pequenos ajustando a velocidade (sem “pulos”) ou buscando a posição exata.
- **Prévia da projeção — sempre visível**: a janela é reerguida acima das
  demais janelas do NavePro a cada clique/foco, inclusive em WMs que ignoram
  o `-topmost` do Tk (como o Ubuntu 26.04).

### 2.4.7

- **Controle remoto — prévia de vídeo/música**: ao executar uma mídia pelo
  celular, o painel inferior mostra o vídeo em reprodução (mudo para não
  ecoar o telão) ou uma animação para música, com Play/Pause e Parar.
- **Controle remoto — sincronização da prévia**: o visor acompanha a posição
  real do computador e corrige pequenos desvios, sem ficar atrasado ao abrir
  no meio do vídeo.
- **Controle remoto — confirmação ao executar**: o botão **▶ Executar** de um
  item da Ordem de Projeção agora pede confirmação antes de projetar, evitando
  toques acidentais.
- **Ordem de Projeção — marcações em sincronia**: itens marcados como
  reproduzidos são atualizados automaticamente entre o computador e o
  celular, nos dois sentidos.

### 2.4.6

- **Apresentações — foco após vídeo**: ao terminar um vídeo (ou áudio)
  durante uma apresentação do PowerPoint/Impress aberta pela Ordem de
  Projeção, o foco volta sozinho para a apresentação, que continua
  respondendo ao controle/passador sem precisar clicar no computador. Vale
  também para vários vídeos em sequência e para a parada manual do player.
- **Painel no GNOME 51**: no Linux, o painel do operador abre com uma folga
  em relação à área útil do monitor, evitando que o mutter 51 mova a janela
  para o telão; no Windows o tamanho pedido continua exato.
- **Licença/teste no Flatpak**: o ID da máquina deixa de mudar a cada
  abertura no sandbox (usa o `/etc/machine-id` quando o `uuid.getnode` é
  aleatório). Assim o teste de 30 dias passa a contar de verdade e a licença
  reconhece a máquina nas próximas execuções.

### 2.4.5

- **Ordem de Projeção — abertura mais leve**: os cartões são montados sem
  piscar, as durações das mídias rodam com no máximo duas consultas
  simultâneas e os cartões deixam de consultar o banco item a item.
- **Ordem de Projeção — arrastar e selecionar**: a geometria dos cartões é
  calculada uma vez ao arrastar e a seleção/marcação de "reproduzido"
  atualiza só o cartão afetado.
- **Marcar reproduzidos**: cliques seguidos são gravados num único
  salvamento; a janela relê o `servicos.json` antes de gravar e não
  sobrescreve uma marcação feita pelo controle remoto ou pela execução.
- **YouTube ao colar a URL**: título e duração são consultados quase de
  imediato (o atraso maior fica só para quem digita) e o salvamento
  reaproveita a consulta já em andamento, sem chamar o yt-dlp duas vezes.

### 2.4.4

- **Espaço em campos de texto**: apertar espaço em Cidade, UF ou na busca não
  reativa mais a última música/vídeo da Ordem de Projeção. O timer de foco
  também não rouba mais o cursor de Cidade/UF no meio da digitação.
- **Clima — estados parecidos**: PR e PA não se confundem mais. Cidades,
  ruas/lojas e distritos homônimos não geram temperatura; o aviso de cidade
  fora do estado aparece corretamente.

### 2.4.3

- **Tema automático**: o painel passa a seguir o tema claro/escuro do sistema,
  conferindo a mudança periodicamente. O modo pode ser fixado em claro ou
  escuro pelo menu Visualizar.
- **Atalhos de teclado**: Ctrl+B/L/A/S/G/F/T, F11 e Espaço, além de uma janela
  de dicas no arranque (reabrível em Visualizar > Ver Atalhos do Sistema).
- **Temperatura no telão**: mensagens de erro/rede usam fonte de texto legível
  e se ajustam à largura; falha de rede mostra **Verifique a rede!** e o aviso
  de cidade em outro estado usa o artigo correto (de/da/do).

### 2.4.2

- **YouTube — verificação anti-bot**: quando o YouTube pede “confirme que você
  não é um robô”, o NavePro tenta novamente com o cliente `android` e, se
  necessário, usa os cookies exportados em `~/.navepro/youtube_cookies.txt`.
  A mensagem de erro agora explica como exportar os cookies do navegador.
- **YouTube — progresso e vídeos mantidos**: a barra considera vídeo + áudio
  separadamente (sem chegar a 100% antes do fim) e os vídeos marcados para
  manter são preservados entre sessões em `~/.navepro/youtube_preservados`.
- **Tema claro**: janelas sem piscar, centralizadas e com faixas de seção finas.
- **Ordem de Serviço**: o campo **Programação:** mostra apenas o nome digitado,
  sem o número automático à frente.

### 2.4.1

- **YouTube — Ubuntu 26.04**: corrige o erro `403`/`Requested format is not
  available` baixando e usando automaticamente o **yt-dlp oficial atualizado**
  e, quando necessário, o runtime **Deno**. O binário oficial fica em
  `~/.navepro/bin` e se renova sozinho depois de 120 dias.
- **YouTube — progresso**: barra com porcentagem, velocidade e tempo restante;
  fragmentos baixados em paralelo e limite de 1080p para downloads mais rápidos.
- **Ordem de Projeção — dias**: programações separadas por dia da semana
  (Domingo a Sábado), campo **Programação:** e botão **+ Nova Projeção**;
  várias programações podem coexistir no mesmo dia.
- **Itens reproduzidos**: ao terminar a mídia (ou quando o próximo item começa),
  o item fica **tachado e apagado**, com a caixa da primeira coluna marcada.
  A opção **Marcar reproduzidos** no topo liga/desliga a marcação automática.
- **Controle remoto**: mesmos dias da semana, opção **Marcar reproduzidos** e
  caixa por item, refletindo o estado gravado pelo computador.
- **Anúncios no modo demonstração**: a janela **Anúncios** projeta todos os
  slides, mantendo a marca d'água.
- **Licença**: o período de teste passa de 10 para **30 dias**.

### 2.4.0

- **Build protegido**: o licenciamento é ofuscado com **PyArmor** no `.exe` e no
  AppImage (o Flatpak continua compilado do código-fonte, como exige o Flathub).
- **Licença**: o `licenca.key` é lido/gravado em uma pasta gravável do usuário
  (`~/.config/NavePro` no Linux e `%APPDATA%\NavePro` no Windows), com fallback
  para a pasta do aplicativo e `~/.navepro`.
- **Release automatizado**: um único workflow gera e anexa `.exe`, AppImage e
  Flatpak (x86_64/aarch64) à Release da tag.
- **YouTube**: o vídeo é baixado para um arquivo temporário e reproduzido do
  computador; os arquivos são apagados ao fechar o NavePro.
- **Licença**: o seletor de arquivo oculta pastas/arquivos com ponto.

### 2.3.8

- **Ordem de Serviço — renomear**: clique na caixa **Serviço** e o nome fica
  editável; o novo texto é salvo automaticamente ao clicar em qualquer outro
  ponto da janela (ou `Enter`/`Tab`). `Esc` cancela e restaura o nome anterior.
- **Ordem de Serviço — excluir**: enquanto o nome está em edição, o botão
  **+ Novo Serviço** vira **Del Serviço** (vermelho) e exclui o serviço — e os
  itens dele — somente depois da confirmação do operador. Fora da edição o botão
  volta a criar serviços normalmente.
- **Banco**: abertura mais rápida; o `quick_check` completo só roda quando o
  banco não foi fechado corretamente na sessão anterior.

### 2.3.7

- **Janelas**: Anúncios, Hinos/Letras, Gerenciar Banco, Configurações e
  Aparência da Projeção agora maximizam pelo botão do meio da barra de título e
  voltam ao tamanho anterior. A janela **Configura Relógio / Cronômetro /
  Contagem** não bloqueia mais as outras janelas.
- **Ordem de Serviço**: o botão **Restaurar** volta ao tamanho original (antes
  não fazia nada no Linux) e a janela também maximiza pela barra de título.
- **Ordem de Serviço**: cartões com botão para alternar entre cartões e linhas,
  seleção múltipla (Ctrl/Shift), arrastar para reordenar, apagar em lote e prévia
  automática de hino/vídeo.
- **Controle remoto**: botão **Cartões** na aba Serviço, configuração completa da
  Aparência da Projeção pelo celular e folga lateral nos botões **Buscar** e
  **+ Adicionar item**.
- **Bíblia**: botão para ligar/desligar a caixa do versículo no painel, na grade
  e no controle remoto.
- **Desempenho e segurança**: busca FTS5 com fallback, streaming de
  downloads/uploads, proteções CSRF/Origin/CSP e dependências mais seguras.

### 2.3.6

- **Bíblia — janela em grade**: abre maximizada no monitor do operador, sem
  entrar em tela cheia e mantendo a barra de título.
- **Bíblia — projeção**: opções de caixa (normal/maiúsculas/minúsculas) e
  alinhamento (esquerda/centro/direita) do versículo; a referência fica sempre
  dentro do cartão e a fonte se ajusta sozinha nos versículos grandes.
- **Controle remoto — Bíblia**: novo botão **Projeção** para abrir no computador
  a janela **Aparência da Projeção**, com todas as opções da Bíblia.
- **Transferência**: o pacote `.navepro` leva os caminhos das mídias da Ordem de
  Serviço de forma portátil (`{{HOME}}`), funcionando em outra máquina.

### 2.3.5

- **Controle remoto — YouTube**: aceita links sem `https://` e busca o título
  pelo oEmbed quando o yt-dlp não responde; itens de vídeo com URL do YouTube
  são normalizados ao salvar.
- **Controle remoto — Relógio**: nova aba para configurar cores, fundo opaco,
  tamanhos e espaçamento, além de mostrar/ocultar o relógio e a temperatura no
  telão e voltar a ele com um toque.
- **Controle remoto — Serviço**: botões **Play/Pause** e **Parar** também na aba
  Serviço.

### 2.3.4

- **Ordem de Serviço — persistência**: o serviço selecionado fica fixo ao
  fechar/reabrir a janela e ao reiniciar o aplicativo; ao criar um serviço novo,
  ele já é selecionado.
- **Bíblia em grade**: botões e letras dos livros cerca de 30% maiores,
  aproveitando o espaço disponível no painel.

### 2.3.3

- **Bíblia em grade**: nova janela com livros, capítulos e versículos na mesma
  tela, no estilo do Holyrics, e abertura mais rápida (a janela aparece antes
  de consultar e desenhar a grade).
- **Controle remoto — Bíblia**: aba em grade com livros, capítulos e versículos,
  além do botão **Encerrar (relógio)** para fechar a projeção sem trocar de aba.
- **Importação de Bíblia**: leitura XML/TXT/JSON movida para um módulo próprio,
  compartilhada pelas duas janelas.
- **Estável**: o NavePro passa oficialmente da fase beta para a estável.

### 2.3.2

- **Flatpak — YouTube**: corrigido o salvamento de vídeos por URL no Flatpak.
  O yt-dlp do sistema agora é executado fora do sandbox (`flatpak-spawn --host`),
  então o título e a duração voltam a ser capturados.
- **Título editável**: no editor da Ordem de Serviço e no controle remoto, o
  título do YouTube voltou a ser digitável. O texto manual prevalece e não é
  sobrescrito pela captura automática.
- **Salvamento sem metadados**: se o yt-dlp falhar, o item ainda pode ser salvo
  com o título digitado (ou com a URL como rótulo).
- **Windows**: yt-dlp, ffprobe e as consultas de versão do mpv não abrem mais
  janelas de console extras.

### 2.3.1

- **Ordem de Serviço — YouTube**: a URL agora é validada (somente domínios do
  YouTube), o título e a duração são capturados pelo **yt-dlp** e o título não é
  mais digitável. A URL aparece abaixo do título no editor, na lista do app e no
  controle remoto; salvar só é liberado depois da captura.
- **Duração e contagem**: a coluna **Duração** mostra o tempo real formatado
  (`m:ss`/`h:mm:ss`) e, durante a reprodução, vira uma contagem regressiva com
  pausa/continuar. Itens antigos consultam a duração em segundo plano e a
  guardam para as próximas aberturas.
- **Ordem de Serviço — janela**: layout responsivo que mantém os botões sempre
  visíveis, reorganiza a barra em uma ou duas linhas, permite **maximizar/
  restaurar** (botão e **F11**) e reordenar itens por **arrastar e soltar** com
  indicador animado. Corrigido também o seletor de serviço que podia ficar em
  branco.
- **Telão — temperatura**: nova opção em **Configurações → Relógio** para ocultar
  **somente a temperatura**, mantendo a hora no telão. Vale só na sessão e não
  interrompe projeções nem a contagem/cronômetro.
- **Tema claro**: ajuste de contraste e hierarquia das superfícies, faixas de
  seção, menu e textos secundários; o campo de título readonly do YouTube e a
  lista de resultados agora acompanham o tema corretamente.

### 2.3.0

- **Segurança — controle remoto e servidor local**: validação do `Host` (bloqueia
  DNS rebinding), token fora do log com `config.json` restrito, abertura de
  arquivos sem injeção de comando e download de atualização verificado (nome de
  arquivo/URL e `.sha256` quando publicado).
- **Proteção de dados**: JSON e banco corrompidos são preservados
  (`.corrompido`) e recuperados, backup diário do banco e gravação da Ordem de
  Serviço com `fsync`.
- **Importação/exportação**: bloqueio de zip-slip no `.navepro` e limites de
  tamanho/tempo no servidor contra conexões maliciosas.
- **Busca**: o espaço no campo de busca não toca mais o primeiro resultado no
  meio da digitação — a reprodução acontece só no Enter ou no clique no hino.
- **Correções**: curingas (`%`, `_`) e `\` escapados na busca por texto; falhas
  registradas no log em vez de `print_exc`.
- **Interno**: `NavePro.py` dividido em módulos (`navepro/ui/` e
  `navepro/core/`), sem mudança de comportamento; documentação atualizada.

### 2.2.12

- **Controle remoto — aba Serviço**: os itens da Ordem de Serviço agora aparecem
  em cartões legíveis no celular, com título, tipo, duração, detalhe e uma
  prévia da letra. Os botões de ação ficam em uma linha própria, abaixo do
  conteúdo.
- **Executar item**: o botão **▶ Executar** de cada item usa o mesmo fluxo do
  **Executar** geral, começando pelo item tocado, e destaca na lista o item que
  está em execução.
- **Windows — ícones**: os botões **Bíblia** e **Configurações** não são mais
  cortados no canto esquerdo; o ícone recebe uma margem transparente no Windows.
- **Windows — YouTube**: vídeos por URL esperam o yt-dlp resolver e estabilizam
  a janela no telão, entrando em tela cheia como no Linux.

### 2.1.11

- **Controle remoto — Bíblia no celular**: ao digitar o versículo no campo
  **V:**, a projeção agora aguarda **600 ms** após a última tecla. Se o número
  ainda puder crescer (ex.: `1` → `10`/`16`), a espera é de **1,2 s**, evitando
  projetar o versículo errado no meio da digitação. Ao sair do campo/Enter, a
  projeção sai em 600 ms. A interface do computador não mudou.

### 2.1.10

- **Apresentações na Ordem de Serviço**: itens de apresentação abrem o
  PowerPoint/Impress no telão e devolvem o foco ao programa ao terminar uma
  projeção, inclusive no Flatpak.
- **Vídeo do YouTube em tela cheia no Windows**: a URL agora passa pelo mesmo
  posicionamento do vídeo local, cobrindo o monitor do telão sem moldura.
- **Janelas no monitor do operador**: diálogos da Ordem de Serviço, Relógio e
  Gerenciador de Mídia são centralizados no monitor principal; os avisos do
  editor de item aparecem por cima dele.
- **Desempenho**: o Gerenciador de Mídia consulta o SQLite em background (sem a
  API HTTP), a lista de hinos não carrega mais a letra inteira e a sincronização
  de uploads deixou de travar a abertura da janela principal.

### 2.1.9

- **YouTube no telão corrigido**: ao executar o **2º vídeo** da Ordem de Serviço
  com o 1º tocando, o vídeo agora abre sempre no **monitor 2**. O mpv passa a
  receber `--fs-screen` (X11) ou o **nome da saída** (`--fs-screen-name`, no
  Wayland) — antes só recebia `--screen`, que posiciona a janela mas deixa a
  tela cheia seguir o foco do gerenciador de janelas.
- **Contagem regressiva permanece no telão**: ao terminar um **slide** (ou
  letra/anúncio), com a contagem regressiva ativa a **frase/número voltam** ao
  telão, em vez de a temperatura tomar o lugar do nome/frase. Vale também para o
  fim de música/vídeo com uma projeção na tela: o medidor ativo é retomado com o
  tempo real.
- **Aba Relógio — botão Salvar**: agora apenas **aplica** as configurações e
  **mantém a janela aberta** (antes fechava, obrigando a reabrir a cada ajuste).
  Salvar as cores do relógio também **preserva o nome/frase da contagem**.
- Botão **"Ocultar relógio do telão"**: esconde a hora e a temperatura mantendo
  o fundo (cor ou imagem) configurado, **sem afetar projeções nem a
  contagem/cronômetro**. Vale só na sessão (não é gravado no `config.json`).

### 2.1.8

- **Controle remoto pelo celular ganhou mais abas**: **YouTube** e **Sorteio**,
  com botão **Fechar** no sorteio e **combos** (livros/capítulos/versículos) na
  Bíblia.
- **Aba Bíblia projeta sozinha**: ao escolher livro e capítulo e preencher o
  **V:**, o versículo já vai para o telão (sem botão) e navega com
  **◀ Anterior** / **▶ Próximo** — o ▶ Próximo encerra e volta ao relógio ao
  passar do último versículo, como nos Slides.
- **Campo "V:" com um número** (ex.: `17`) projeta **somente** aquele versículo;
  faixas (`9-16`) seguem inclusivas e o campo vazio projeta o capítulo inteiro.
- **Flatpak**: o **fade de áudio** (play/pausar/parar) passa a funcionar
  **também dentro do sandbox** (o volume é controlado no player do host) e o
  runtime foi atualizado para **25.08** — fim do aviso *"parou de receber
  atualizações"* nos gerenciadores de programas.
- Correções: leitura de respostas HTTP maiores no servidor embutido,
  endurecimento do servidor e versionamento do esquema do banco (evita perda de
  dados em migração que falha).

### 2.1.7

- **Tema claro do Sorteio** e hierarquia de cores mais clara no painel do
  NavePro (janelas, cartões e campos com tons distintos).
- **Janelas responsivas**: os diálogos grandes se ajustam à tela (resolução
  mínima suportada `1024x768`) em vez de abrir maiores que o monitor.
- **Fade de áudio** no play/pausar/parar e **menu de clique direito** na lista
  de mídias.
- Correções: campos **Cidade/UF** e da **busca** não ficavam mais claros no
  tema escuro; o **título do item YouTube** do operador é mantido ao salvar; e
  `_eh_arquivo_de_video` voltou a retornar `bool` (um áudio não é mais tratado
  como vídeo).

### 2.1.6

- **Sorteio Profissional integrado ao NavePro**: sorteio de **números** e de
  **nomes** (modo Nomes), com **janela pública** para o telão, animação,
  **histórico**, atalhos de teclado e temas próprios.
- **Botões e campos de digitação com cantos arredondados** em todo o app
  (painel e Sorteio).
- **Tema claro do painel em cinza**, deixando clara apenas a barra de menu
  superior (`Arquivo`, `Configurações`, `Editar`, `Exibir`…).
- **Som do Sorteio** reproduzido por **players nativos** (sem depender do
  `pygame`): `winsound` no Windows e `paplay`/`aplay`/`ffplay`/`mpv`/`vlc` no
  Linux/Flatpak. Os arquivos de áudio agora vão embutidos no `.exe` e no
  AppImage.

### 2.1.5

- **Item "YouTube" na Ordem de Serviço**: na janela **Ad. Item**, marque a
  caixinha **YouTube**, cole a URL do vídeo e ele toca no **telão pelo mpv**
  (transmitido pelo **yt-dlp**), com **pausa/continuar/parar** no painel.
- O app **avisa o operador** quando falta o **mpv** ou o **yt-dlp**, e quando o
  **yt-dlp está desatualizado** — com a instrução de atualização do sistema
  (`pipx upgrade yt-dlp` ou gerenciador de pacotes). O NavePro **não** atualiza
  o yt-dlp sozinho (é pacote do sistema).
- **Vídeo/YouTube no monitor certo também no Linux**: o player agora mira o
  **mesmo monitor do telão Tk** (o não-primário) e, em sessão **Wayland**, o
  mpv roda como janela X11 (`--vo=x11`) — corrige os mpv 0.41 que, no Wayland,
  abriam o vídeo no monitor **focado pelo compositor**, ignorando o configurado
  (validado em BigLinux e Ubuntu 26.04/GNOME).
- **...e sem `--geometry` no Linux**: o `--geometry=WxH+X+Y` do mpv fazia o
  XWayland "clampiar" a janela de volta para o monitor do operador antes do
  tela cheia (validado no BigLinux — mesmo vídeo abria no operador **com**
  `--geometry` e no telão **sem**). Em tela cheia o tamanho é o do monitor, então
  a geometria era redundante.
- Na janela **Ad. Item**, a caixinha/URL do **YouTube** só aparece com o tipo
  **Vídeo** marcado.

### 2.1.4

- **Janela de adicionar/editar item da Ordem de Serviço não abre mais no canto
  superior esquerdo**: passa a se **centralizar sobre a janela da Ordem de Serviço**
  e a **manter a posição** ao clicar nos campos ou arrastar (AppImage, `.exe` e
  Flatpak).
- **Anúncios com texto + imagem deixam de sair minúsculos** e o **A−/A+ volta a
  funcionar** em distros sem DejaVu/Liberation (ex.: **BigLinux/GNOME**): o app
  procura qualquer TTF/OTF instalado e usa o tamanho real no Pillow.
- **Janela de Anúncios mais larga (1000 px)** para o conteúdo caber sem cortes.

### 2.1.1

- **Atualização corrigida para quem instalou como Flatpak**: o NavePro detecta que
  está num Flatpak e roda `flatpak update --user`, em vez de baixar um `.AppImage`
  que não funcionaria. Era o defeito mais relatado.
- A janela de atualização do Flatpak mostra a saída em tempo real (com o comando
  exato no alto), avisa para reiniciar o app e, se falhar, mostra o comando para
  rodar no terminal.
- Textos por tipo de instalação: pergunta, rótulo e instruções certas para Flatpak,
  AppImage, Windows ou código-fonte.
- Bíblias extras (`AS21.xml`, `biblia-em-txt.txt`) no Flatpak, alinhado ao repositório.
- Suítes de teste no repositório (pasta `tests/`).

### 2.1.0

- Bíblia carrega sozinha (500 ms ao trocar versão/livro/capítulo).
- Faixa de versículos no **V:** (`9-16` inclusiva; `16` até o fim; vazio/`1` = capítulo).
- Projeção acompanha a faixa: encerra sozinha no último versículo (⏹ vira "⏹ Encerrar").
- Janela do operador sempre no monitor 1.
- Seletor de arquivos do app em tudo (transferência, imagem de fundo), sem pasta oculta e sem piscar.

### 2.0.0 e anteriores

- Anúncios no banco de dados (tabela `anuncios`, migração automática).
- Ordem de Serviço em `servicos.json` (migração automática).
- Editor de anúncio unificado (imagem + texto) em espaço 1440×1080.
- Redimensionamento ao vivo da imagem e da fonte no telão.
- Tema claro/escuro (menu Visualizar ou Ctrl+T).
- Modo Repetir para mídias.
- Atualização automática via GitHub Releases.
- Importação de Bíblia em XML/TXT e JSON (4 formatos, BOM UTF-8).
- Projeção sincronizada na Janela Bíblia.
- Busca de hinos: numérica e por texto; placeholder real; exclusão física.

---

## 📄 Licença

Distribuído sob a **GPLv3** (veja `LICENSE`).