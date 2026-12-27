"""MediaPlayer - reprodução de mídia no telão.

Extraído de NavePro.py sem alterar o comportamento (ver AGENTS.md).
"""
from __future__ import annotations

import datetime
import os
import re
import signal
import subprocess
import tempfile
import threading
import time
import tkinter as tk
from collections.abc import Callable

from navepro.config import EXTENSOES_VIDEO, PLAYER_PADRAO
from navepro.core import telao as telao_mod
from navepro.core.ambiente import (
    _ambiente_sem_appimage,
    _eh_flatpak,
    _eh_linux,
    _eh_wayland,
    _eh_windows,
)
from navepro.core.log import get_logger
from navepro.core.monitores import (
    MonitorInfo,
    _escolher_monitor_telao,
    _monitor_por_indice,
    get_monitors_config,
)
from navepro.core.paths import DATA_USER_DIR
from navepro.core.player import (
    MPRIS_DESTS,
    ClienteMpvIpc,
    ClienteMpvIpcUnix,
    _arquivo_para_cmd_start,
    destino_mpris,
    encerrar_arvore,
    esconder_janelas_auxiliares,
    localizar_executavel,
    mpris_ativo,
    mpris_definir_volume,
    mpris_obter_volume,
    mpris_status,
    nome_pipe_mpv,
    posicionar_janela_player,
)
from navepro.core.telao_grupo import TelaoGrupo

log = get_logger("mediaplayer")

# ── Fade de áudio (Play/Pausar/Parar) ────────────────────────────────
# Ao começar/retomar, o som sobe de 0 até o volume devagar; ao pausar/parar,
# desce de volta a 0. É "best-effort": só age onde já controlamos o player
# (IPC do mpv no Windows e D-Bus/MPRIS no Linux — direto no AppImage e pelo
# host no Flatpak). Sem esse controle, nada muda — o comportamento antigo
# (parar/pausar na hora) segue.
_FADE_AUDIO_SEGUNDOS = 1.2
_FADE_AUDIO_PASSOS = 30
# Ao iniciar uma faixa, o player leva um instante para aparecer no barramento
# (ou abrir o pipe), então o fade-in tenta algumas vezes, sem prender a tela.
_FADE_ENTRADA_ESPERA_MS = 120
_FADE_ENTRADA_TENTATIVAS = 10
_FADE_VOLUME_PADRAO = 0.9

# ── Espelhamento de vídeo em vários monitores ──────────────────────
# Com 2+ monitores de projeção, cada um recebe uma instância do mpv. A do
# primeiro monitor é a mestre (som e fonte da verdade do tempo); as demais
# ficam mudas e são sincronizadas periodicamente pelo IPC.
_ESPELHO_SYNC_INTERVALO = 0.35
_ESPELHO_DESVIO_SEEK = 0.35
_ESPELHO_DESVIO_FINO = 0.12
_ESPELHO_VEL_LENTA = 0.92
_ESPELHO_VEL_RAPIDA = 1.08
_ESPELHO_IPC_TIMEOUT = 0.35


def _caminho_ipc_mpv_espelhado(indice: int) -> str:
    """Caminho do canal IPC de uma instância do mpv espelhada."""
    if _eh_windows():
        return nome_pipe_mpv(indice)
    if _eh_flatpak():
        pasta = DATA_USER_DIR
        try:
            os.makedirs(pasta, exist_ok=True)
        except OSError:
            pass
    else:
        pasta = tempfile.gettempdir()
    return os.path.join(pasta, f"navepro-mpv-{os.getpid()}-{indice}.sock")


def _eh_url(arquivo: str) -> bool:
    """True se `arquivo` for uma URL http(s) em vez de um caminho em disco.

    Usado pelo item "YouTube" da Ordem de Serviço: a URL é entregue ao mpv,
    que transmite pelo yt-dlp em vez de abrir um arquivo local.
    """
    return (arquivo or "").strip().lower().startswith(("http://", "https://"))


# Opções que o mpv repassa ao yt-dlp para URLs do YouTube.
#
# Medido aqui (yt-dlp 2025.09.26): o cliente padrão ("web") devolve
# "The page needs to be reloaded" e o mpv encerra na hora — sem janela, sem
# aviso (o `--really-quiet` engole o erro). Forçando o cliente "android" o
# yt-dlp resolve e o vídeo toca. Sem isto, o item YouTube fica mudo no telão.
_MPV_YTDL_OPCOES = [
    "--ytdl-raw-options=extractor-args=youtube:player_client=android",
]

# URL do YouTube demora mais para o mpv abrir a janela (o yt-dlp resolve antes)
# e pode redimensioná-la quando o vídeo começa. Espera até 30 s e continua
# reposicionando por 3 s depois do primeiro acerto para não perder a tela
# cheia. Arquivos locais seguem com os 4 s de sempre.
_POSICIONAR_URL_TENTATIVAS = 300
_POSICIONAR_URL_ESTABILIZAR = 3.0

# Idade (em dias) a partir da qual o yt-dlp instalado é considerado velho. O
# yt-dlp acompanha as mudanças do YouTube e costuma ser atualizado com
# frequência; passando disso, é bem provável que a URL pare de resolver. O
# app NÃO atualiza o yt-dlp sozinho (é pacote do sistema: apt/pipx/binário) —
# só avisa o operador (ver _aviso_ytdlp_desatualizado).
_YTDLP_IDADE_MAX_DIAS = 120

# Versão do mpv instalado, cacheada (None = não descobriu). Usada para saber
# se o mpv conhece o `--screen-name` (Wayland) sem um subprocess por vídeo.
_MPV_VERSAO_CACHE: tuple[int, int] | None = None


def _versao_mpv_cacheada() -> tuple[int, int] | None:
    """Versão (maior, menor) do mpv instalado, ou None se não der para saber."""
    global _MPV_VERSAO_CACHE
    if _MPV_VERSAO_CACHE is not None:
        return _MPV_VERSAO_CACHE
    try:
        exe = localizar_executavel("mpv") or "mpv"
        resp = subprocess.run(
            [exe, '--version'], timeout=5, capture_output=True, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env=_ambiente_sem_appimage())
        m = re.search(r'mpv\s+v?(\d+)\.(\d+)', resp.stdout or '')
        if m:
            _MPV_VERSAO_CACHE = (int(m.group(1)), int(m.group(2)))
    except Exception:
        _MPV_VERSAO_CACHE = None
    return _MPV_VERSAO_CACHE


def _opcoes_telao_mpv(nome_monitor: str, indice: int) -> list[str]:
    """Opções do mpv (Linux) para abrir em tela cheia no monitor do telão.

    São DUAS escolhas no mpv e elas não se substituem:

      - `--screen` decide onde a JANELA nasce (só isso);
      - `--fs-screen` decide onde ela entra em TELA CHEIA. O padrão é
        `current` (o monitor em que a janela estiver), então sem ele o
        fullscreen segue o foco do compositor. Era o bug: ao executar o 2º
        vídeo com outro player ainda em foco, a janela nova nascia no
        monitor do operador e o mpv entrava em tela cheia lá.

    Em sessão X11 usamos os dois índices (o Xinerama acompanha o xrandr).

    Em sessão Wayland o caminho é o MESMO do telão Tk: forçar uma janela
    X11 (via XWayland), porque o mpv Wayland nativo ignora o índice e
    obedece ao foco. Usamos o VO GPU sobre X11 (`--vo=gpu,x11` com
    `--gpu-context=x11egl`): renderiza na GPU e, se o GPU falhar, cai no VO
    x11 sozinho. Lá escolhemos a saída PELO NOME (`--screen-name`/
    `--fs-screen-name`, mpv >= 0.34), que é estável entre inicializações; o
    índice pode mudar de ordem.

    Importante: o mpv IGNORA `--screen-name`/`--fs-screen-name` quando o
    índice correspondente (`--screen`/`--fs-screen`) está setado — no
    x11_common.c o índice preenche a tela antes da busca por nome. Por isso
    no Wayland passamos SÓ os nomes, nunca os dois.

    Devolve opções equivalentes para qualquer sessão (nunca vazio).
    """
    if not _eh_wayland():
        return [f"--screen={indice}", f"--fs-screen={indice}"]
    opcoes = ["--vo=gpu,x11", "--gpu-context=x11egl"]
    nome = (nome_monitor or "").strip()
    versao = _versao_mpv_cacheada()
    if nome and (versao is None or versao >= (0, 34)):
        opcoes.append(f"--screen-name={nome}")
        opcoes.append(f"--fs-screen-name={nome}")
    else:
        # mpv antigo (sem opções por nome): volta ao índice, como antes.
        opcoes.append(f"--screen={indice}")
        opcoes.append(f"--fs-screen={indice}")
    return opcoes


class MediaPlayer:
    """Gerencia a reprodução de mídia no telão.

    Otimizações:
    - Cache de duração de arquivos (evita ffprobe repetido)
    - Sem sleep() no _tocar_arquivo (usa wait pid + timeout)
    - Sem pkill() (mata apenas o processo conhecido, sem força bruta)
    - Sincronização via D-Bus unificada
    - Monitoramento via after() sem polling agressivo
    - Transições mais rápidas entre faixas
    """

    # Cache global de duração para evitar ffprobe repetido (LRU limitado)
    _duracao_cache: dict[str, float] = {}
    _duracao_cache_lock = threading.Lock()
    _DURACAO_CACHE_MAX: int = 256
    # Mapeamento player -> D-Bus (fonte única em navepro/core/player.py)
    _MPRIS_DESTS: dict[str, str] = dict(MPRIS_DESTS)

    def __init__(self, monitor_index: int | None = None,
                 player_cmd: str = PLAYER_PADRAO,
                 telao: TelaoWindow | None = None,  # noqa: F821
                 projection_monitors: list[int] | None = None) -> None:
        self.playlist: list[str] = []
        self.index: int = 0
        self.is_playing: bool = False
        self.is_paused: bool = False
        self._process: subprocess.Popen | None = None
        self._process_lock: threading.Lock = threading.Lock()
        self.monitor_index: int | None = monitor_index
        # Monitores de projeção (1-based). Com 2+ itens, o telão é espelhado
        # nesses monitores (fachada TelaoGrupo); com 1 (ou vazio), o
        # comportamento é exatamente o de sempre (um TelaoWindow).
        self.projection_monitors: list[int] = list(projection_monitors or [])
        if self.projection_monitors and monitor_index is None:
            # O player de vídeo mira o primeiro monitor de projeção.
            self.monitor_index = self.projection_monitors[0]
        self.player_cmd: str = player_cmd
        self.tempo_inicio: float | None = None
        self.tempo_acumulado: float = 0.0
        self.duracao_total: float | None = None
        self._player_pid: int | None = None
        # Player realmente usado na última reprodução. Pode diferir de
        # player_cmd quando o configurado não existe e caiu no fallback.
        self._player_em_uso: str = player_cmd
        # Flag para evitar que _monitorar dispare "ended" quando matamos
        # o processo intencionalmente (via stop, próximo, anterior, tocar_indice)
        self._killed_intentionally: bool = False
        # ── Controle remoto do player (só Windows) ───────────────────
        # No Linux o controle vem por D-Bus/MPRIS (ver _pausar_player). No
        # Windows o mpv expõe o IPC JSON dele, que é o equivalente. Guardamos
        # o pipe/ipc por reprodução: o nome muda a cada faixa para não
        # reaproveitar a conversa de um mpv anterior.
        self._ipc: ClienteMpvIpc | None = None
        self._pipe_mpv: str = ""
        self._contador_pipe: int = 0
        # True quando o lançamento foi via "aplicativo padrão" (cmd /c start):
        # nesse caso o cmd.exe morre na hora e não sobra handle para o player,
        # então o fim não pode ser detectado pelo poll() do processo.
        self._lancamento_desanexado: bool = False
        # ── Espelhamento de vídeo (2+ monitores) ───────────────────
        # `_players_extras` guarda os mpv mudos dos monitores adicionais;
        # `_player_mestre_espelho` identifica o mpv do primeiro monitor (com
        # áudio), que também fala por IPC próprio para sincronizar os demais.
        self._players_extras: list[dict] = []
        self._player_mestre_espelho: dict | None = None
        self._espelho_round: int = 0
        self._extras_ultima_sync: float = 0.0
        self._ja_avisou_sem_mpv_espelho: bool = False

        # Dependency Injection: 'TelaoWindow'  # noqa: F821
        # para testes ou uso compartilhado. Fallback: cria internamente.
        self.telao = telao if telao is not None else None  # noqa: F821
        self.on_state_change: Callable[[str], None] | None = None
        self.on_track_change: Callable[[int, str], None] | None = None
        # Aviso não-bloqueante para o painel (AppInterface escreve no
        # status_label). O NavePro.exe é gerado sem console, então um `print`
        # de aviso não chegaria a quem opera o NavePro — precisa ser visual.
        self.on_aviso: Callable[[str], None] | None = None
        # Só avisa uma vez por sessão sobre falta de controle remoto, para
        # não repetir o mesmo aviso a cada clique em pausar.
        self._ja_avisou_sem_controle: bool = False
        # Versão do yt-dlp (cacheada) e trava para avisar só uma vez por
        # sessão que ela está velha. None = ainda não checada.
        self._ytdlp_versao: str | None = None
        self._ja_avisou_ytdlp: bool = False
        # Referência para o root da janela principal (setado externamente)
        self._root_after: tk.Misc | None = None
        # ── Fade de áudio ────────────────────────────────────────────
        # `_volume_alvo` é o volume "de referência" (o que se restaura ao
        # retomar); `_fade_geracao`/`_fade_timer` controlam o fade em
        # andamento — só o mais recente age (os antigos se invalidam).
        self._volume_alvo: float | None = None
        self._fade_geracao: int = 0
        self._fade_timer = None
        # Garante existência do telão antes de monitorar
        self._garantir_telao()
        # Inicia monitoramento assíncrono
        self._monitorar()
        # Garante que o telão fique com alpha e lower desde o início
        t = self._garantir_telao()
        try:
            t.root.lower()
        except Exception:
            pass

    @property
    def process(self) -> subprocess.Popen | None:
        """Retorna o processo do player (somente leitura)."""
        return self._process

    def _criar_teloes(self):
        """Cria o(s) telão(ões) conforme os monitores de projeção.

        Com 1 monitor (ou nenhum configurado), devolve um ``TelaoWindow``
        comum — idêntico ao comportamento de sempre. Com 2+, cria um telão por
        monitor e devolve um ``TelaoGrupo`` que espelha o conteúdo em todos.
        """
        indices = list(getattr(self, "projection_monitors", []) or [])
        if not indices:
            indices = [self.monitor_index]
        prim_index = indices[0]
        teloes = [telao_mod.TelaoWindow(prim_index)]
        for indice in indices[1:]:
            if indice == prim_index:
                # Dois monitores iguais não fazem sentido para espelhar.
                continue
            try:
                extra = telao_mod.TelaoWindow(indice)
            except Exception as e:
                log.warning("⚠️ Falha ao criar telão extra (monitor %s): %s",
                            indice, e)
                continue
            try:
                extra.root.lower()
            except Exception:
                pass
            teloes.append(extra)
        if len(teloes) == 1:
            return teloes[0]
        log.info("🖥️ Projeção espelhada em %d monitores.", len(teloes))
        return TelaoGrupo(teloes)

    def _garantir_telao(self):  # noqa: F821
        """Garante que o(s) telão(ões) existe(m); recria se fechado(s).

        O telão é um tk.Tk() separado e pode ser destruído em execução
        normal (Esc fora de projeção, Ctrl+Q ou X na janela TELÃO). Sem
        recuperação, a próxima reprodução estourava com "can't invoke wm
        command: application has been destroyed".
        """
        telao = getattr(self, "telao", None)
        if telao is not None and getattr(telao, "_raiz_viva", lambda: False)():
            return telao
        log.info("🖥️ Telão fechado — recriando automaticamente...")
        try:
            novo = self._criar_teloes()
        except Exception as e:
            log.warning(f"⚠️ Falha ao recriar telão: {e}")
            return telao if telao is not None else None
        try:
            novo.root.lower()
        except Exception:
            pass
        self.telao = novo
        cb = getattr(self, "on_telao_recriado", None)
        if cb:
            try:
                cb(novo)
            except Exception as e:
                log.warning(f"⚠️ Falha ao reaplicar config no telão recriado: {e}")
        return novo

    def _monitorar(self) -> None:
        """Verifica se o player terminou (sem polling, via after)."""
        processo_terminou = False
        # Um lançamento "desanexado" (cmd /c start) morre na hora que sai,
        # mas o player que ele abriu continua tocando. Nesse caso o fim não
        # pode ser deduzido do poll() — senão o NavePro pulava de faixa
        # sozinho logo depois de começar a tocar.
        ignora_processo = self._lancamento_desanexado
        with self._process_lock:
            if self._process is not None and not ignora_processo:
                rc = self._process.poll()
                if rc is not None:
                    # rc não-None significa que o processo morreu (qualquer código)
                    # SMPlayer pode retornar 0, 1, -15, etc. Todos indicam fim.
                    self.is_playing = False
                    self.is_paused = False
                    processo_terminou = True
                    self._process = None
                    self._player_pid = None

        if processo_terminou:
            if getattr(self, "_players_extras", None):
                encerrar_extras = getattr(self, "_encerrar_players_extras", None)
                if encerrar_extras is not None:
                    try:
                        encerrar_extras()
                    except Exception:
                        pass
            fechar_ipc = getattr(self, "_fechar_ipc", None)
            if fechar_ipc is not None:
                try:
                    fechar_ipc()
                except Exception:
                    pass
            self.telao = self._garantir_telao()
            t2 = self.telao
            if t2 is not None:
                try:
                    t2.restaurar_tela()
                except Exception:
                    pass
            # Só dispara "ended" se o processo NÃO foi morto intencionalmente
            # (stop, próximo, anterior, tocar_indice já tratam a transição)
            if self.on_state_change and not self._killed_intentionally:
                self.on_state_change("ended")
            self._killed_intentionally = False  # Reset para próxima execução

        if getattr(self, "_players_extras", None) and self.is_playing:
            sincronizar = getattr(self, "_sincronizar_espelhamento", None)
            if sincronizar is not None:
                try:
                    sincronizar()
                except Exception:
                    pass

        t = self._garantir_telao()
        if t is not None and t.rodando:
            # Aguarda 500ms entre verificações (usa try para ser seguro)
            # Usa o after da janela principal (AppInterface.root) se disponível,
            # senão usa o do telão
            try:
                if hasattr(self, '_root_after') and self._root_after:
                    self._root_after.after(500, self._monitorar)
                else:
                    t.root.after(500, self._monitorar)
            except tk.TclError:
                pass

    def carregar_playlist(self, arquivos: list[str]) -> None:
        """Define a playlist de arquivos."""
        self.playlist = list(arquivos) if arquivos else []
        self.index = 0

    def _monitor_alvo(self):
        """Devolve o MonitorInfo do monitor do telão.

        Prioridade:
        1. `monitor_index` explícito (config.json "monitor") — escolha manual
           do operador, 1-based na ordem de `get_monitors_config()`.
        2. Sem config explícita: o monitor NÃO primário, exatamente a regra
           do TelaoWindow (`_escolher_monitor_telao`). Antes o padrão era "o
           segundo da lista"; quando o xrandr/screeninfo enumerava o telão
           primeiro (ex.: [HDMI-1, DP-1]), o "segundo" virava o monitor do
           operador e o mpv abria vídeo/YouTube lá, mesmo com o
           `--screen-name` certo — o telão da projeção Tk seguia certo.
        3. O único/primeiro monitor (fallback).
        """
        try:
            monitors = get_monitors_config()
            if monitors:
                if self.monitor_index is not None and self.monitor_index > 0:
                    if len(monitors) >= self.monitor_index:
                        return monitors[self.monitor_index - 1]
                m = _escolher_monitor_telao(monitors)
                if m is not None:
                    return m
                return monitors[0]
        except Exception:
            pass
        return MonitorInfo(1920, 0, 1920, 1080, "Telão")

    def _get_monitor_geometry(self) -> tuple[int, int, int, int]:
        """Retorna (x, y, width, height) do monitor alvo."""
        try:
            m = self._monitor_alvo()
            return m.x, m.y, m.width, m.height
        except Exception:
            return 1920, 0, 1920, 1080

    def _indice_screennumber(self) -> int:
        """Índice 0-based do telão para o `--qt-fullscreen-screennumber` do VLC.

        O VLC numera os monitores na ordem em que o Windows os enumera
        (primário primeiro), e é a mesma ordem de `get_monitors_config()`.
        Confere pela geometria: se dois monitores tivessem a mesma origem,
        o índice da lista ainda seria o certo.
        """
        try:
            m = self._monitor_alvo()
            for indice, outro in enumerate(get_monitors_config()):
                if (outro.x, outro.y, outro.width, outro.height) == (
                        m.x, m.y, m.width, m.height):
                    return indice
        except Exception:
            pass
        return 0

    # ── Espelhamento de vídeo em vários monitores ────────────────────
    def _indices_projecao_espelho(self) -> list[int]:
        indices: list[int] = []
        for bruto in list(getattr(self, "projection_monitors", None) or []):
            try:
                indice = int(bruto)
            except (TypeError, ValueError):
                continue
            if indice > 0 and indice not in indices:
                indices.append(indice)
        return indices

    def _config_monitores_espelho(self) -> list[tuple[int, object, int]]:
        """Monitores (config 1-based, MonitorInfo, índice 0-based) do espelho."""
        indices = self._indices_projecao_espelho()
        if len(indices) < 2:
            return []
        try:
            monitors = get_monitors_config()
        except Exception:
            return []
        configs: list[tuple[int, object, int]] = []
        vistos: set[tuple[int, int, int, int]] = set()
        for indice in indices:
            monitor = _monitor_por_indice(monitors, indice)
            if monitor is None:
                continue
            chave = (monitor.x, monitor.y, monitor.width, monitor.height)
            if chave in vistos:
                continue
            vistos.add(chave)
            indice_zero = indice - 1
            for pos, candidato in enumerate(monitors):
                if (candidato.x, candidato.y, candidato.width,
                        candidato.height) == chave:
                    indice_zero = pos
                    break
            configs.append((indice, monitor, indice_zero))
        return configs

    def _deve_espelhar_video(self, arquivo: str) -> bool:
        if not (_eh_url(arquivo) or self._eh_arquivo_de_video(arquivo)):
            return False
        if len(self._config_monitores_espelho()) < 2:
            return False
        if localizar_executavel("mpv") is None:
            if not getattr(self, "_ja_avisou_sem_mpv_espelho", False):
                self._ja_avisou_sem_mpv_espelho = True
                self._avisar("⚠️ Para espelhar vídeo em vários monitores é "
                             "preciso instalar o mpv. Instale-o para ativar "
                             "o espelhamento.")
            return False
        return True

    def _montar_comando_mpv_espelhado(self, arquivo: str, monitor,
                                      indice_zero: int, ipc_caminho: str,
                                      mudo: bool,
                                      posicao_inicial: float = 0.0,
                                      iniciar_pausado: bool = False) -> list[str]:
        exe = localizar_executavel("mpv") or "mpv"
        _pos = max(0.0, float(posicao_inicial or 0.0))
        if _eh_windows():
            cmd = [
                exe, '--no-border', '--really-quiet', '--no-terminal',
                '--hwdec=auto-safe',
                f'--input-ipc-server={ipc_caminho}', '--keep-open=no',
                f'--geometry={monitor.width}x{monitor.height}+{monitor.x}+{monitor.y}',
            ]
        else:
            cmd = [
                exe, '--fullscreen',
                *_opcoes_telao_mpv(getattr(monitor, "name", ""), indice_zero),
                '--hwdec=auto-safe',
                '--really-quiet', '--no-terminal',
                f'--input-ipc-server={ipc_caminho}', '--keep-open=no',
            ]
        if _pos > 0:
            cmd.append(f'--start={_pos:.3f}')
        if iniciar_pausado:
            cmd.append('--pause')
        if mudo:
            cmd += ['--mute=yes', '--ao=null', '--aid=no']
        if _eh_url(arquivo):
            cmd += list(_MPV_YTDL_OPCOES)
        cmd += ['--', arquivo]
        return cmd

    def _ambiente_mpv_espelhado(self, mestre: bool,
                                posicao: int) -> tuple[dict, str | None]:
        env = dict(_ambiente_sem_appimage())
        pidfile: str | None = None
        if _eh_flatpak():
            if mestre:
                nome = "mpv-host.pid"
            else:
                nome = (f"mpv-host-espelho-{os.getpid()}-"
                        f"{self._espelho_round}-{posicao}.pid")
            pidfile = os.path.join(DATA_USER_DIR, nome)
            env["NAVEPRO_MPV_PIDFILE"] = pidfile
        return env, pidfile

    def _cliente_ipc_mpv(self, caminho: str):
        if _eh_windows():
            return ClienteMpvIpc(caminho)
        return ClienteMpvIpcUnix(caminho)

    def _conectar_ipc_mpv_espelhado(self, entrada: dict) -> None:
        cliente = None
        try:
            cliente = self._cliente_ipc_mpv(entrada["ipc_caminho"])
            if not cliente.conectar():
                return
        except Exception:
            if cliente is not None:
                try:
                    cliente.fechar()
                except Exception:
                    pass
            return
        if not entrada.get("ativo"):
            try:
                cliente.fechar()
            except Exception:
                pass
            return
        entrada["ipc"] = cliente
        if entrada.get("pausado"):
            try:
                cliente.definir_pausa(True, timeout=0.5)
            except Exception:
                pass
        if entrada.get("mestre"):
            if not entrada.get("ativo"):
                entrada["ipc"] = None
                try:
                    cliente.fechar()
                except Exception:
                    pass
                return
            self._ipc = cliente
            log.info("🎛️ IPC do mpv mestre do espelhamento conectado")
        else:
            log.info("🎛️ IPC do mpv extra (monitor %s) conectado",
                     entrada.get("monitor_nome") or entrada.get("indice"))

    def _posicionar_player_espelhado_windows(self, entrada: dict) -> None:
        proc = entrada.get("processo")
        monitor = entrada.get("monitor")
        if proc is None or monitor is None or not entrada.get("ativo"):
            return
        arquivo = entrada.get("arquivo", "")
        try:
            if _eh_url(arquivo):
                ok = posicionar_janela_player(
                    proc.pid, monitor.x, monitor.y, monitor.width,
                    monitor.height,
                    tentativas=_POSICIONAR_URL_TENTATIVAS,
                    estabilizar=_POSICIONAR_URL_ESTABILIZAR)
            else:
                ok = posicionar_janela_player(
                    proc.pid, monitor.x, monitor.y,
                    monitor.width, monitor.height)
            if not ok and entrada.get("ativo"):
                log.warning("⚠️ Não consegui posicionar o mpv espelhado "
                            "(monitor %s) no telão",
                            entrada.get("monitor_nome") or entrada.get("indice"))
        except Exception as e:
            log.warning("⚠️ Erro ao posicionar mpv espelhado: %s", e)

    def _encerrar_entrada_espelhada(self, entrada: dict) -> None:
        if not isinstance(entrada, dict):
            return
        entrada["ativo"] = False
        ipc = entrada.get("ipc")
        entrada["ipc"] = None
        if ipc is not None:
            try:
                ipc.comandar(["quit"], timeout=0.2)
            except Exception:
                pass
            try:
                ipc.fechar()
            except Exception:
                pass
        proc = entrada.get("processo")
        if proc is not None:
            try:
                if proc.poll() is None:
                    if _eh_windows():
                        encerrar_arvore(proc.pid)
                        try:
                            proc.wait(timeout=1.0)
                        except subprocess.TimeoutExpired:
                            try:
                                proc.kill()
                            except Exception:
                                pass
                    else:
                        try:
                            pgid = os.getpgid(proc.pid)
                        except ProcessLookupError:
                            pgid = None
                        if pgid is not None:
                            try:
                                os.killpg(pgid, signal.SIGCONT)
                            except OSError:
                                pass
                            try:
                                os.killpg(pgid, signal.SIGTERM)
                            except OSError:
                                pass
                        try:
                            # No Flatpak o wrapper mpv-host repassa o TERM ao
                            # player do host via flatpak-spawn antes de sair;
                            # 2s dá folga para esse encerramento limpo.
                            proc.wait(timeout=2.0)
                        except subprocess.TimeoutExpired:
                            if pgid is not None:
                                try:
                                    os.killpg(pgid, signal.SIGKILL)
                                except OSError:
                                    pass
                            try:
                                proc.kill()
                            except Exception:
                                pass
            except Exception:
                pass
        pidfile = entrada.get("pidfile")
        if pidfile:
            try:
                os.remove(pidfile)
            except OSError:
                pass
        caminho = entrada.get("ipc_caminho")
        if caminho and not _eh_windows():
            try:
                os.remove(caminho)
            except OSError:
                pass
        entrada["processo"] = None

    def _encerrar_players_extras(self) -> None:
        extras = getattr(self, "_players_extras", None) or []
        self._players_extras = []
        for entrada in extras:
            self._encerrar_entrada_espelhada(entrada)

    def _lancar_entrada_espelhada(self, arquivo: str, indice_config: int,
                                  monitor, indice_zero: int, mestre: bool,
                                  posicao_inicial: float = 0.0,
                                  iniciar_pausado: bool = False) -> dict:
        """Lança uma instância do mpv (mestre ou extra) e liga o IPC."""
        self._contador_pipe += 1
        ipc_caminho = _caminho_ipc_mpv_espelhado(self._contador_pipe)
        if not _eh_windows():
            try:
                os.remove(ipc_caminho)
            except OSError:
                pass
        cmd = self._montar_comando_mpv_espelhado(
            arquivo, monitor, indice_zero, ipc_caminho,
            mudo=not mestre, posicao_inicial=posicao_inicial,
            iniciar_pausado=iniciar_pausado)
        env, pidfile = self._ambiente_mpv_espelhado(mestre, indice_config)
        log.info("🎬 Executando (espelho %s): %s",
                 "mestre" if mestre else f"monitor {indice_config}",
                 ' '.join(cmd))
        creationflags = 0
        if _eh_windows():
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            cmd, start_new_session=True, env=env,
            creationflags=creationflags)
        entrada = {
            "indice": indice_config,
            "monitor": monitor,
            "monitor_nome": getattr(monitor, "name", ""),
            "arquivo": arquivo,
            "processo": proc,
            "ipc": None,
            "ipc_caminho": ipc_caminho,
            "pidfile": pidfile,
            "ativo": True,
            "mestre": mestre,
            "pausado": bool(iniciar_pausado),
            "velocidade": 1.0,
        }
        if mestre:
            with self._process_lock:
                self._process = proc
                self._player_pid = proc.pid
            self._pipe_mpv = ipc_caminho
            self._player_mestre_espelho = entrada
        threading.Thread(
            target=self._conectar_ipc_mpv_espelhado,
            args=(entrada,), daemon=True,
            name=f"navepro-ipc-espelho-{indice_config}").start()
        if _eh_windows():
            threading.Thread(
                target=self._posicionar_player_espelhado_windows,
                args=(entrada,), daemon=True,
                name=f"navepro-pos-espelho-{indice_config}").start()
        return entrada

    def _iniciar_reproducao_espelhada(self, arquivo: str, mx: int, my: int,
                                      mw: int, mh: int,
                                      posicao_inicial: float = 0.0,
                                      iniciar_pausado: bool = False) -> bool:
        configs = self._config_monitores_espelho()
        if len(configs) < 2:
            return False
        self._espelho_round += 1
        self._players_extras = []
        self._player_mestre_espelho = None
        self._player_em_uso = "mpv"
        self._lancamento_desanexado = False
        self._extras_ultima_sync = 0.0
        lancados: list[dict] = []
        try:
            for posicao, (indice_config, monitor, indice_zero) in enumerate(configs):
                mestre = posicao == 0
                entrada = self._lancar_entrada_espelhada(
                    arquivo, indice_config, monitor, indice_zero, mestre,
                    posicao_inicial=posicao_inicial,
                    iniciar_pausado=iniciar_pausado)
                lancados.append(entrada)
                if not mestre:
                    self._players_extras.append(entrada)
        except Exception as e:
            log.exception("❌ Erro ao iniciar player espelhado: %s", e)
            for entrada in lancados:
                entrada["ativo"] = False
            self._players_extras = []
            self._player_mestre_espelho = None
            self._fechar_ipc()
            with self._process_lock:
                self._process = None
                self._player_pid = None
            for entrada in lancados:
                self._encerrar_entrada_espelhada(entrada)
            self._pipe_mpv = ""
            return False
        self.is_playing = True
        self.is_paused = bool(iniciar_pausado)
        self._killed_intentionally = False
        if not self.is_paused:
            self._iniciar_fade_entrada()
        return True

    def _arquivo_atual_reproducao(self) -> str:
        """Caminho/URL da faixa em reprodução (ou string vazia)."""
        playlist = list(getattr(self, "playlist", None) or [])
        try:
            indice = int(getattr(self, "index", 0) or 0)
        except (TypeError, ValueError):
            return ""
        if 0 <= indice < len(playlist):
            return playlist[indice]
        return ""

    def _ajustar_extras_espelho(self, arquivo: str, configs, manter_indice,
                                posicao_inicial: float = 0.0,
                                iniciar_pausado: bool = False) -> None:
        """Adiciona/remove mpvs extras mantendo o mestre (ou player único)."""
        try:
            manter = int(manter_indice)
        except (TypeError, ValueError):
            manter = None
        desejados = [c for c in configs if int(c[0]) != manter]
        desejados_idx = {int(c[0]) for c in desejados}
        extras = list(getattr(self, "_players_extras", None) or [])
        mantidos = []
        for entrada in extras:
            try:
                idx = int(entrada.get("indice"))
            except (TypeError, ValueError):
                idx = None
            if idx is not None and idx in desejados_idx:
                mantidos.append(entrada)
                continue
            try:
                self._encerrar_entrada_espelhada(entrada)
            except Exception:
                pass
        self._players_extras = mantidos
        ocupados = set()
        for entrada in mantidos:
            try:
                ocupados.add(int(entrada.get("indice")))
            except (TypeError, ValueError):
                pass
        for indice_config, monitor, indice_zero in desejados:
            if int(indice_config) in ocupados:
                continue
            try:
                entrada = self._lancar_entrada_espelhada(
                    arquivo, indice_config, monitor, indice_zero,
                    mestre=False, posicao_inicial=posicao_inicial,
                    iniciar_pausado=iniciar_pausado)
            except Exception as e:
                log.warning("⚠️ Falha ao adicionar mpv espelhado no monitor %s: %s",
                            indice_config, e)
                continue
            self._players_extras.append(entrada)

    def _retarget_video_monitores(self, arquivo: str, pos: float,
                                  pausado: bool) -> bool:
        """Reabre o vídeo no novo monitor principal mantendo a posição."""
        if not arquivo:
            return False
        log.info("🎬 Reaplicando vídeo no novo monitor a partir de %.1fs", pos)
        ok = self._tocar_arquivo(arquivo, posicao_inicial=pos,
                                 iniciar_pausado=pausado)
        if ok:
            self._extras_ultima_sync = 0.0
        return ok

    def _reconfigurar_video_para_monitores(self, arquivo: str, proj: list[int],
                                           monitor_anterior, pos: float,
                                           pausado: bool) -> None:
        configs = self._config_monitores_espelho()
        indices_desejados = [int(c[0]) for c in configs]
        if not indices_desejados:
            indices_desejados = list(proj)
        mestre = getattr(self, "_player_mestre_espelho", None)
        if mestre is not None:
            try:
                idx_mestre = int(mestre.get("indice"))
            except (TypeError, ValueError):
                idx_mestre = None
            if len(configs) >= 2:
                if idx_mestre in indices_desejados:
                    self._ajustar_extras_espelho(
                        arquivo, configs, idx_mestre, pos, pausado)
                    return
                self._retarget_video_monitores(arquivo, pos, pausado)
                return
            if idx_mestre is not None and idx_mestre in indices_desejados:
                self._encerrar_players_extras()
                return
            self._retarget_video_monitores(arquivo, pos, pausado)
            return

        try:
            idx_atual = (int(monitor_anterior)
                         if monitor_anterior is not None else None)
        except (TypeError, ValueError):
            idx_atual = None
        if len(configs) >= 2:
            if idx_atual is not None and idx_atual in indices_desejados:
                self._ajustar_extras_espelho(
                    arquivo, configs, idx_atual, pos, pausado)
                return
            self._retarget_video_monitores(arquivo, pos, pausado)
            return
        if idx_atual is not None and idx_atual in indices_desejados:
            self._encerrar_players_extras()
            return
        self._retarget_video_monitores(arquivo, pos, pausado)

    def reconfigurar_monitores(self, proj_lista: list[int]) -> None:
        """Aplica nova lista de monitores de projeção SEM parar a mídia.

        Atualiza o telão e o player para os novos monitores. Música/áudio
        continua sem interrupção; no vídeo o espelhamento ganha/perde extras
        conforme os monitores escolhidos e, se o monitor principal mudar, o
        vídeo é reaberto na mesma posição (pausado se estava pausado).
        """
        proj: list[int] = []
        for bruto in proj_lista or []:
            try:
                indice = int(bruto)
            except (TypeError, ValueError):
                continue
            if indice > 0 and indice not in proj:
                proj.append(indice)
        if not proj:
            return
        tocando = bool(getattr(self, "is_playing", False)
                       or getattr(self, "is_paused", False))
        arquivo = self._arquivo_atual_reproducao() if tocando else ""
        video = bool(tocando and arquivo and (
            _eh_url(arquivo) or self._eh_arquivo_de_video(arquivo)))
        posicao = self.obter_tempo_decorrido() if tocando else 0.0
        pausado = bool(getattr(self, "is_paused", False))
        monitor_anterior = getattr(self, "monitor_index", None)

        self.projection_monitors = list(proj)
        self.monitor_index = proj[0]

        telao_antigo = getattr(self, "telao", None)
        if telao_antigo is not None:
            try:
                telao_antigo.fechar()
            except Exception:
                pass
        self.telao = None
        novo_telao = self._garantir_telao()
        if tocando and novo_telao is not None:
            try:
                novo_telao.preparar_video()
            except Exception:
                pass

        if video:
            try:
                self._reconfigurar_video_para_monitores(
                    arquivo, proj, monitor_anterior, posicao, pausado)
            except Exception as e:
                log.exception(
                    "⚠️ Falha ao reconfigurar o vídeo em execução: %s", e)
        elif tocando:
            try:
                self._encerrar_players_extras()
            except Exception:
                pass

    def _definir_pausa_espelhada(self, pausado: bool) -> bool:
        resultado = False
        ipc_mestre = getattr(self, "_ipc", None)
        if ipc_mestre is not None:
            try:
                if ipc_mestre.vivo():
                    resultado = bool(ipc_mestre.definir_pausa(
                        pausado, timeout=0.8))
            except Exception:
                resultado = False
        for entrada in list(getattr(self, "_players_extras", None) or []):
            ipc = entrada.get("ipc") if isinstance(entrada, dict) else None
            if ipc is None:
                continue
            try:
                if ipc.vivo():
                    ipc.definir_pausa(pausado, timeout=0.3)
                    entrada["pausado"] = pausado
            except Exception:
                pass
        return resultado

    def _definir_velocidade_extra(self, entrada: dict, ipc,
                                  velocidade: float) -> None:
        alvo = float(velocidade)
        try:
            if abs(float(entrada.get("velocidade", 1.0)) - alvo) < 0.005:
                return
        except (TypeError, ValueError):
            pass
        try:
            ok, _ = ipc.comandar(["set_property", "speed", alvo],
                                 timeout=_ESPELHO_IPC_TIMEOUT)
        except Exception:
            return
        if ok:
            entrada["velocidade"] = alvo

    def _sincronizar_players_extras(self) -> None:
        if not getattr(self, "is_playing", False):
            return
        extras = list(getattr(self, "_players_extras", None) or [])
        if not extras:
            return
        if self.is_paused:
            for entrada in extras:
                ipc = entrada.get("ipc") if isinstance(entrada, dict) else None
                if ipc is None:
                    continue
                try:
                    if ipc.vivo():
                        ipc.definir_pausa(True, timeout=0.3)
                        entrada["pausado"] = True
                except Exception:
                    pass
            return
        pos_mestre = self.obter_tempo_decorrido()
        for entrada in extras:
            ipc = entrada.get("ipc") if isinstance(entrada, dict) else None
            if ipc is None:
                continue
            try:
                if not ipc.vivo():
                    continue
                if entrada.get("pausado"):
                    ipc.definir_pausa(False, timeout=0.3)
                    entrada["pausado"] = False
                pos = ipc.propriedade("time-pos", timeout=_ESPELHO_IPC_TIMEOUT)
                if not isinstance(pos, (int, float)):
                    continue
                desvio = pos_mestre - float(pos)
                if abs(desvio) >= _ESPELHO_DESVIO_SEEK:
                    ok, _ = ipc.comandar(
                        ["seek", round(float(pos_mestre), 3), "absolute"],
                        timeout=_ESPELHO_IPC_TIMEOUT)
                    if ok:
                        self._definir_velocidade_extra(entrada, ipc, 1.0)
                elif abs(desvio) >= _ESPELHO_DESVIO_FINO:
                    velocidade = (_ESPELHO_VEL_LENTA if desvio > 0
                                  else _ESPELHO_VEL_RAPIDA)
                    self._definir_velocidade_extra(entrada, ipc, velocidade)
                else:
                    self._definir_velocidade_extra(entrada, ipc, 1.0)
            except Exception:
                pass

    def _sincronizar_espelhamento(self, forcar: bool = False) -> None:
        extras = getattr(self, "_players_extras", None)
        if not extras or not self.is_playing:
            return
        agora = time.monotonic()
        ultima = getattr(self, "_extras_ultima_sync", 0.0)
        if not forcar and (agora - ultima) < _ESPELHO_SYNC_INTERVALO:
            return
        self._extras_ultima_sync = agora
        if not self.is_paused and getattr(self, "_ipc", None) is not None:
            if self._ipc_mpv_disponivel():
                self._sincronizar_ipc_mpv()
        self._sincronizar_players_extras()

    def _matar_processo(self) -> None:
        """Mata o processo atual e TODOS os seus filhos (grupo de processos).
        
        Como usamos start_new_session=True ao criar o processo, o SMPlayer
        e o mplayer filho pertencem ao mesmo grupo (PGID = PID do pai).
        Matar o grupo inteiro garante que o áudio pare.
        """
        self._encerrar_players_extras()
        self._fechar_ipc()

        with self._process_lock:
            proc = self._process
            self._process = None
            self._player_pid = None

        if proc is None:
            return

        self._killed_intentionally = True
        pid = proc.pid
        log.info(f"🛑 Encerrando processo {pid} (grupo)...")

        if _eh_windows():
            # Windows: não existem grupos de processo nem os sinais POSIX.
            # `taskkill /T` é o equivalente: sem o /T, um player que abre
            # processo auxiliar sobrevive ao terminate() e continua tocando.
            encerrar_arvore(pid)
            try:
                proc.wait(timeout=2.0)
                return
            except subprocess.TimeoutExpired:
                pass
            try:
                proc.terminate()
            except Exception:
                pass
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=1.0)
                except Exception:
                    pass
            return

        try:
            pgid = os.getpgid(pid)
            # Wake-up se o pause congelou o grupo (SIGSTOP): processo parado
            # ignora SIGTERM (fica pendurado); CONT acorda e o TERM mata.
            try:
                os.killpg(pgid, signal.SIGCONT)
            except OSError:
                pass
            # SIGTERM no grupo inteiro (mata smplayer + mplayer filho)
            os.killpg(pgid, signal.SIGTERM)
            
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                # Se timeout, SIGKILL no grupo
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait(timeout=1.0)
        except ProcessLookupError:
            pass  # Já morreu naturalmente
        except Exception as e:
            log.exception(f"Erro ao encerrar processo {pid}: {e}")
            try:
                os.kill(pid, signal.SIGKILL)
            except (OSError, PermissionError):
                pass

    def _obter_duracao_arquivo(self, arquivo: str) -> float | None:
        """Obtém duração do arquivo via ffprobe com cache (evita chamadas repetidas)."""
        if not arquivo or not os.path.exists(arquivo):
            return None

        # Verifica cache primeiro
        with self._duracao_cache_lock:
            if arquivo in self._duracao_cache:
                return self._duracao_cache[arquivo]

        try:
            resultado = subprocess.run(
                ['ffprobe', '-v', 'error', '-show_entries',
                 'format=duration', '-of',
                 'default=noprint_wrappers=1:nokey=1', arquivo],
                capture_output=True, text=True, timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                env=_ambiente_sem_appimage()
            )
            if resultado.returncode == 0 and resultado.stdout.strip():
                duracao = float(resultado.stdout.strip())
                with self._duracao_cache_lock:
                    # LRU: remove mais antigo se exceder limite
                    if len(self._duracao_cache) >= self._DURACAO_CACHE_MAX:
                        self._duracao_cache.pop(next(iter(self._duracao_cache)))
                    self._duracao_cache[arquivo] = duracao
                return duracao
        except (subprocess.TimeoutExpired, ValueError, OSError):
            pass
        return None

    def _tocar_arquivo(self, arquivo: str,
                       posicao_inicial: float = 0.0,
                       iniciar_pausado: bool = False) -> bool:
        """Inicia a reprodução de um arquivo no player externo (sem sleep).

        Aceita também uma URL (http/https, ex.: YouTube): nesse caso a
        transmissão vai pelo mpv + yt-dlp, então os requisitos são checados
        antes de encerrar a reprodução atual. ``posicao_inicial`` e
        ``iniciar_pausado`` permitem reabrir o vídeo na mesma posição ao
        aplicar uma nova configuração de monitores.
        """
        _pos = max(0.0, float(posicao_inicial or 0.0))
        _pausado = bool(iniciar_pausado)
        _url = _eh_url(arquivo)
        if _url:
            _falta = self._checar_requisitos_url()
            if _falta:
                self._avisar(_falta)
                return False
            # yt-dlp velho não impede a tentativa, mas costuma ser a causa
            # do vídeo não abrir: avisa (uma vez por sessão) e segue.
            if not self._ja_avisou_ytdlp:
                self._ja_avisou_ytdlp = True
                _aviso_ytdlp = self._aviso_ytdlp_desatualizado()
                if _aviso_ytdlp:
                    self._avisar(_aviso_ytdlp)
        # Mata processo anterior
        self._matar_processo()

        if not _url and not os.path.exists(arquivo):
            log.error(f"❌ Arquivo não encontrado: {arquivo}")
            return False

        log.info(f"🎵 Tocando: {os.path.basename(arquivo)}")
        self.telao = self._garantir_telao()
        self.telao.preparar_video()
        self.tempo_acumulado = _pos
        self.tempo_inicio = None if _pausado else time.time()
        self.duracao_total = self._obter_duracao_arquivo(arquivo)

        mx, my, mw, mh = self._get_monitor_geometry()

        # Cada reprodução começa sem controle remoto e sem sendo "desanexada";
        # _montar_comando_player reaciona se for o caso do app padrão.
        self._fechar_ipc()
        self._pipe_mpv = ""
        self._lancamento_desanexado = False

        try:
            if self._deve_espelhar_video(arquivo):
                if self._iniciar_reproducao_espelhada(
                        arquivo, mx, my, mw, mh,
                        posicao_inicial=_pos, iniciar_pausado=_pausado):
                    return True
                log.warning("⚠️ Não foi possível iniciar o vídeo espelhado; "
                            "usando um único player.")
                self._lancamento_desanexado = False
                self._pipe_mpv = ""
            cmd = self._montar_comando_player(
                arquivo, mx, my, mw, mh,
                posicao_inicial=_pos, iniciar_pausado=_pausado)

            log.info(f"🎬 Executando: {' '.join(cmd)}")
            creationflags = 0
            if _eh_windows():
                # Não deixa a janela de console "piscar" ao lançar o player.
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.Popen(
                cmd, start_new_session=True, env=_ambiente_sem_appimage(),
                creationflags=creationflags
            )

            with self._process_lock:
                self._process = proc
                self._player_pid = proc.pid

            self.is_playing = True
            self.is_paused = _pausado
            self._killed_intentionally = False
            if _eh_windows():
                self._preparar_controle_windows(proc.pid, arquivo, mx, my, mw, mh)
            if not _pausado:
                self._iniciar_fade_entrada()
            return True
        except Exception as e:
            log.exception(f"❌ Erro ao iniciar player: {e}")
            return False

    def _fechar_ipc(self) -> None:
        """Fecha o cliente IPC da reprodução anterior, se houver."""
        mestre = getattr(self, "_player_mestre_espelho", None)
        if mestre is not None:
            mestre["ativo"] = False
            mestre["ipc"] = None
            self._player_mestre_espelho = None
        if self._ipc is not None:
            try:
                self._ipc.fechar()
            except Exception:
                pass
            self._ipc = None

    def _player_se_posiciona_sozinho(self) -> bool:
        """True se o player em uso já entra no telão sem ajuda do Win32.

        Só o VLC: ele aceita `--fullscreen` com `--qt-fullscreen-screennumber`
        e cumpre o monitor pedido (medido aqui no VLC 3.0.24, estável por
        46 s de reprodução). O mpv ignora `--screen`/`--geometry` em tela
        cheia, então para ele o NavePro continua movendo a janela.

        O VLC não pode ser reposicionado por `posicionar_janela_player`: o
        redimensionamento quebra o vout `direct3d11` e a janela cresce sem
        parar. Por isso ele entra EXCLUSIVAMENTE por este caminho.
        """
        return self._player_em_uso == "vlc"

    def _preparar_controle_windows(
        self, pid: int, arquivo: str, mx: int, my: int, mw: int, mh: int
    ) -> None:
        """Liga o canal de comando e joga a janela do player no telão.

        Duas coisas separadas, porque uma depende da outra:

        1. **Janela no telão** — reposiciona em uma thread de fundo, para não
           travar a interface enquanto espera a janela do player aparecer. Só
           para vídeo: arquivo de áudio não tem janela para cobrir. URL
           (YouTube) também é vídeo: o mpv abre a janela pelo yt-dlp e precisa
           do mesmo posicionamento para ficar em tela cheia no telão.

        2. **Comando remoto** — se o player for o mpv, conecta no IPC dele. É
           o que dá pausa/continuar/parar e o tempo exato, e só precisa do
           pipe: não bloqueia.
        """
        if _eh_url(arquivo) or self._eh_arquivo_de_video(arquivo):
            # O VLC já entra em tela cheia no monitor certo por conta própria
            # (--fullscreen + --qt-fullscreen-screennumber), e redimensionar a
            # janela de vídeo dele quebra o vout (ver _montar_comando_player).
            # Então só escondemos o painel de controle que ele abre na tela
            # primária; nenhum SetWindowPos é feito.
            if self._player_se_posiciona_sozinho():
                def _limpar() -> None:
                    n = esconder_janelas_auxiliares(pid)
                    log.info(f"   🖥️ Vídeo no telão (player se posicionou)"
                          f"{f', {n} painel(is) escondido(s)' if n else ''}")

                threading.Thread(target=_limpar, daemon=True,
                                 name="navepro-limpa-vlc").start()
            else:
                def _posicionar() -> None:
                    if _eh_url(arquivo):
                        ok = posicionar_janela_player(
                            pid, mx, my, mw, mh,
                            tentativas=_POSICIONAR_URL_TENTATIVAS,
                            estabilizar=_POSICIONAR_URL_ESTABILIZAR)
                    else:
                        ok = posicionar_janela_player(pid, mx, my, mw, mh)
                    if ok:
                        log.info("   🖥️ Player posicionado no telão")
                    else:
                        log.warning("   ⚠️ Não consegui posicionar o player no telão")

                threading.Thread(target=_posicionar, daemon=True,
                                 name="navepro-pos-player").start()

        if self._pipe_mpv:
            cliente = ClienteMpvIpc(self._pipe_mpv)
            if cliente.conectar():
                self._ipc = cliente
                log.info("🎛️ Controle remoto do mpv ligado (IPC)")

    def _checar_requisitos_url(self) -> str:
        """Mensagem de aviso se faltar mpv/yt-dlp para tocar uma URL.

        Devolve "" quando dá para transmitir. O mpv é quem toca e o yt-dlp
        é quem resolve a URL do YouTube; sem um dos dois o operador recebe
        uma instrução de instalação em vez de uma falha silenciosa.
        """
        if localizar_executavel("mpv") is None:
            if _eh_windows():
                return ("⚠️ Para reproduzir YouTube é preciso o mpv. "
                        "Instale com: winget install mpv-player.mpv-CI.MSVC")
            return ("⚠️ Para reproduzir YouTube é preciso o mpv. "
                    "Instale com: sudo apt install mpv (ou equivalente).")
        if (localizar_executavel("yt-dlp") is None
                and localizar_executavel("youtube-dl") is None):
            if _eh_windows():
                return ("⚠️ Para reproduzir YouTube é preciso o yt-dlp. "
                        "Instale com: winget install yt-dlp.yt-dlp")
            return ("⚠️ Para reproduzir YouTube é preciso o yt-dlp. "
                    "Instale com: sudo apt install yt-dlp (ou pipx install yt-dlp).")
        return ""

    def _versao_ytdlp(self) -> str:
        """Versão do yt-dlp instalado ("" se não houver/der para descobrir).

        Fica em cache por instância: é um processo a menos a cada item. Aceita
        o yt-dlp ou o antigo youtube-dl como nome do executável.
        """
        if self._ytdlp_versao is not None:
            return self._ytdlp_versao
        exe = localizar_executavel("yt-dlp") or localizar_executavel("youtube-dl")
        if not exe:
            self._ytdlp_versao = ""
            return ""
        try:
            r = subprocess.run(
                [exe, "--version"], capture_output=True, text=True,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                env=_ambiente_sem_appimage())
            saida = (r.stdout or "").strip().splitlines()
            self._ytdlp_versao = saida[0].strip() if saida else ""
        except (subprocess.SubprocessError, OSError):
            self._ytdlp_versao = ""
        return self._ytdlp_versao

    def _aviso_ytdlp_desatualizado(self) -> str:
        """Aviso se o yt-dlp estiver velho demais para o YouTube (senão "").

        NÃO bloqueia a reprodução: só alerta que o pacote do sistema está
        desatualizado. O app não atualiza o yt-dlp por conta própria — quem
        instala é o sistema (apt/pipx/binário), então a mensagem diz como.
        """
        versao = self._versao_ytdlp()
        if not versao:
            return ""
        # yt-dlp é versionado por data (ex.: 2025.09.26). Nightly/fora do
        # padrão não dá para medir: não avisa para não gerar falso positivo.
        m = re.match(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", versao)
        if not m:
            return ""
        try:
            lancamento = datetime.date(
                int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return ""
        idade = (datetime.date.today() - lancamento).days
        if idade <= _YTDLP_IDADE_MAX_DIAS:
            return ""
        return (f"⚠️ yt-dlp desatualizado ({versao}, há {idade} dias). "
                "Atualize com 'pipx upgrade yt-dlp' ou pelo gerenciador de "
                "pacotes para o YouTube voltar a funcionar.")

    def _montar_comando_player(
        self, arquivo: str, mx: int, my: int, mw: int, mh: int,
        posicao_inicial: float = 0.0, iniciar_pausado: bool = False
    ) -> list[str]:
        """Monta o comando do player conforme o tipo configurado.

        ANTES de montar, verifica se o player existe no sistema (PATH +
        diretórios de instalação padrão). Se o configurado não existir, tenta
        alternativas — no Windows o mpv vem primeiro por ser o único com canal
        de comando; no Linux a ordem é a de sempre (smplayer, que expõe MPRIS).

        No Windows, como o monitor é escolhido:

        - **VLC** — aberto em `--fullscreen` + `--qt-fullscreen-screennumber`,
          então ele mesmo entra no monitor pedido. Não usamos
          `posicionar_janela_player` nele: redimensionar a janela de vídeo do
          VLC quebra o vout (medido aqui nos comentários do comando).
        - **mpv / SMPlayer** — abertos SEM `--fullscreen`, porque nenhum dos
          dois respeita o monitor pedido nesse modo (medido aqui: o mpv 0.41
          ignora `--screen` e `--geometry` e vai sempre para o primário). A
          janela é aberta normal e reposicionada sobre o telão por
          `posicionar_janela_player`.
        """
        player = self.player_cmd
        _pos = max(0.0, float(posicao_inicial or 0.0))
        _pausado = bool(iniciar_pausado)

        # URL (ex.: item YouTube da Ordem de Serviço): caminho dedicado.
        # Os requisitos (mpv/yt-dlp) já foram checados em _tocar_arquivo.
        if _eh_url(arquivo):
            if _pos > 0 or _pausado:
                return self._montar_comando_url(
                    arquivo, mx, my, mw, mh, _pos, _pausado)
            return self._montar_comando_url(arquivo, mx, my, mw, mh)

        # Verifica se o player configurado existe no sistema
        if not self._player_existe(player):
            log.warning(f"\u26a0\ufe0f Player '{player}' n\u00e3o encontrado no sistema!")
            # Tenta alternativas em ordem de prefer\u00eancia
            alternativas = (["mpv", "vlc", "smplayer"] if _eh_windows()
                            else ["smplayer", "mpv", "vlc"])
            for alt in alternativas:
                if self._player_existe(alt):
                    log.info(f"   \u27a1\ufe0f Usando '{alt}' como alternativa")
                    player = alt
                    break
            else:
                log.error("   ❌ Nenhum player encontrado! "
                      "Usando o aplicativo padrão")
                self._lancamento_desanexado = True
                if _eh_windows():
                    # Caminho citado: sem isso um nome com "&" viraria
                    # comando separado no cmd.exe (injeção de comando).
                    return ['cmd', '/c', 'start', '',
                            _arquivo_para_cmd_start(arquivo)]
                return ['xdg-open', arquivo]

        # Player realmente usado (pode ter mudado pelo fallback acima). É
        # daqui que _preparar_controle_windows descobre se precisa posicionar
        # a janela ou se o player já se posicionou sozinho.
        self._player_em_uso = player

        if player == "smplayer":
            opts: list[str] = []
            if _pos > 0:
                opts += ['-start', str(int(_pos))]
            if _pausado:
                opts += ['-actions', 'pause']
            if _eh_windows():
                exe = localizar_executavel("smplayer") or "smplayer"
                return [exe, '-close-at-end', '--no-embedded-video',
                        *opts, arquivo]
            return [
                'smplayer', '-close-at-end', '-fullscreen',
                *opts,
                arquivo,
            ]
        elif player == "vlc":
            opts = []
            if _pos > 0:
                opts.append(f'--start-time={_pos:.3f}')
            if _pausado:
                opts.append('--start-paused')
            if _eh_windows():
                exe = localizar_executavel("vlc") or "vlc"
                # Fullscreen pedido AO VLC, e não via SetWindowPos.
                # Medido aqui: redimensionar a janela de vídeo do VLC 3.0.24
                # (vout direct3d11) faz o vout renegociar o tamanho a cada
                # chamada — a janela cresce sem parar (1920x1080 → 5328x9368
                # → 10240x21341 → 12864x27737), o monitor do telão fica com
                # uma cor só (sem imagem) e a máquina trava. Deixando o VLC
                # se posicionar sozinho, o vídeo entra certo e fica estável.
                # `--qt-fullscreen-screennumber` é o que escolhe o monitor
                # (é 0-based, na ordem do Windows: primário primeiro).
                return [
                    exe, '--quiet', '--no-osd', '--no-video-title-show',
                    '--play-and-exit', '--fullscreen',
                    f'--qt-fullscreen-screennumber={self._indice_screennumber()}',
                    *opts,
                    arquivo,
                ]
            return [
                'vlc', '--quiet', '--no-osd', '--no-video-title-show',
                '--play-and-exit', '--fullscreen',
                '--no-embedded-video',
                f'--video-x={mx}', f'--video-y={my}',
                f'--width={mw}', f'--height={mh}',
                *opts,
                arquivo,
            ]
        elif player == "mpv":
            opts = []
            if _pos > 0:
                opts.append(f'--start={_pos:.3f}')
            if _pausado:
                opts.append('--pause')
            if _eh_windows():
                exe = localizar_executavel("mpv") or "mpv"
                self._contador_pipe += 1
                self._pipe_mpv = nome_pipe_mpv(self._contador_pipe)
                return [
                    exe, '--no-border',
                    '--hwdec=auto-safe',
                    '--really-quiet', '--no-terminal',
                    f'--input-ipc-server={self._pipe_mpv}',
                    '--keep-open=no',
                    f'--geometry={mw}x{mh}+{mx}+{my}',
                    *opts,
                    '--',
                    arquivo,
                ]
            # Sem --geometry no Linux: sob XWayland (GNOME/Wayland) um
            # --geometry cuja posição caia fora da saída é "clampado" de volta
            # para o monitor do operador ANTES do fullscreen (medido no
            # BigLinux: com --geometry o vídeo abria no primário; sem, no
            # telão). Em tela cheia o tamanho é o do monitor, então a
            # geometria era redundante mesmo.
            return [
                'mpv', '--fullscreen',
                *_opcoes_telao_mpv(self._monitor_alvo().name,
                                   self._indice_screennumber()),
                '--hwdec=auto-safe',
                '--really-quiet', '--no-terminal',
                *opts,
                '--',
                arquivo,
            ]
        else:
            self._lancamento_desanexado = True
            if _eh_windows():
                # Abre com o aplicativo padrão do Windows (sem console).
                # Caminho citado (ver o fallback acima): evita injeção de
                # comando via metacaracteres no nome do arquivo.
                return ['cmd', '/c', 'start', '',
                        _arquivo_para_cmd_start(arquivo)]
            return ['xdg-open', arquivo]

    def _montar_comando_url(self, url: str, mx: int, my: int,
                            mw: int, mh: int,
                            posicao_inicial: float = 0.0,
                            iniciar_pausado: bool = False) -> list[str]:
        """Comando do mpv para uma URL de vídeo (ex.: YouTube).

        O mpv resolve a URL pelo yt-dlp (já verificado por _tocar_arquivo),
        então este caminho força o mpv em vez de usar o player configurado.
        No Windows liga o IPC (dá pausa/continuar/parar, como um vídeo local);
        no Linux abre em tela cheia no telão pelo mesmo critério do vídeo
        local (ver `_opcoes_telao_mpv`): `--fs-screen`/nomes de saída, não o
        índice 1 nem o foco do compositor.
        """
        self._player_em_uso = "mpv"
        _pos = max(0.0, float(posicao_inicial or 0.0))
        opts = []
        if _pos > 0:
            opts.append(f'--start={_pos:.3f}')
        if iniciar_pausado:
            opts.append('--pause')
        if _eh_windows():
            exe = localizar_executavel("mpv") or "mpv"
            self._contador_pipe += 1
            self._pipe_mpv = nome_pipe_mpv(self._contador_pipe)
            return [
                exe, '--no-border',
                '--hwdec=auto-safe',
                '--really-quiet', '--no-terminal',
                f'--input-ipc-server={self._pipe_mpv}',
                '--keep-open=no',
                f'--geometry={mw}x{mh}+{mx}+{my}',
                *opts,
                *_MPV_YTDL_OPCOES,
                url,
            ]
        # Sem --geometry no Linux pelo mesmo motivo do mpv local (XWayland
        # clampia a posição fora da saída de volta para o operador).
        return [
            'mpv', '--fullscreen',
            *_opcoes_telao_mpv(self._monitor_alvo().name,
                               self._indice_screennumber()),
            '--hwdec=auto-safe',
            '--really-quiet', '--no-terminal',
            *opts,
            *_MPV_YTDL_OPCOES,
            url,
        ]

    def _eh_arquivo_de_video(self, arquivo: str) -> bool:
        """True para extensão de vídeo — só vídeo tem janela para posicionar."""
        return os.path.splitext(arquivo or "")[1].lower() in EXTENSOES_VIDEO

    @staticmethod
    def _player_existe(player: str) -> bool:
        """Verifica se um player está disponível no sistema.

        No Linux é o que sempre foi: PATH + /usr/bin, /usr/local/bin e
        /run/host/usr/bin (sandbox do AppImage).

        No Windows passou a olhar também os diretórios de instalação padrão
        (Program Files, WinGet, scoop, Chocolatey). Sem isso, o VLC instalado
        em "C:\\Program Files\\VideoLAN\\VLC" — que normalmente não está no
        PATH do processo — era dado como inexistente, o NavePro caía no
        "aplicativo padrão do sistema" e perdia o controle do player.
        """
        return localizar_executavel(player) is not None

    def _ipc_mpv_disponivel(self) -> bool:
        """True se há um mpv conectado e respondendo ao IPC.

        Exige as duas coisas: o pipe aberto E o processo vivo. O handle do
        pipe continua "válido" para o Windows mesmo depois de o mpv sair, então
        sozinho ele não serve de resposta — sem o poll(), o NavePro ficaria
        perguntando o tempo para um player que já terminou.
        """
        if self._ipc is None or not self._ipc.vivo():
            return False
        with self._process_lock:
            proc = self._process
        return proc is not None and proc.poll() is None

    # ── Volume e fade (Play/Pausar/Parar) ────────────────────────────
    def _candidatos_mpris(self) -> list[str]:
        """Nomes MPRIS dos players que o NavePro sabe controlar, sem repetir."""
        candidatos: list[str] = []
        for nome in (self._player_em_uso, self.player_cmd):
            dest = destino_mpris(nome or "")
            if dest and dest not in candidatos:
                candidatos.append(dest)
        for dest in MPRIS_DESTS.values():
            if dest not in candidatos:
                candidatos.append(dest)
        return candidatos

    def _canal_volume(self) -> tuple[str, str | None] | None:
        """(tipo, destino) para controlar o volume do player em uso, ou None.

        Só onde já controlamos o player: IPC do mpv no Windows e D-Bus/MPRIS
        no Linux. No Flatpak o player roda no HOST e, pausado, fica congelado
        (SIGSTOP); por isso o volume vai por `flatpak-spawn --host`
        ("mpris-host"), que fala com o barramento da sessão do host em vez do
        barramento filtrado do sandbox (ali os MÉTODOS não são confiáveis).
        """
        if _eh_windows():
            return ("mpv", None) if self._ipc_mpv_disponivel() else None
        if _eh_linux():
            if getattr(self, "_player_mestre_espelho", None) is not None:
                return ("mpv", None) if self._ipc_mpv_disponivel() else None
            dest = mpris_ativo(self._candidatos_mpris())
            if not dest:
                return None
            return ("mpris-host", dest) if _eh_flatpak() else ("mpris", dest)
        return None

    def _ler_volume(self, canal) -> float | None:
        """Volume atual do canal (0.0-1.0), ou None se não deu para ler."""
        tipo, dest = canal
        if tipo == "mpv":
            try:
                valor = self._ipc.propriedade("volume", timeout=0.6)
            except Exception:
                return None
            if isinstance(valor, (int, float)):
                return max(0.0, min(1.0, float(valor) / 100.0))
            return None
        if tipo == "mpris-host":
            return mpris_obter_volume(dest, timeout=0.6, host=True)
        return mpris_obter_volume(dest, timeout=0.6)

    def _escrever_volume(self, canal, valor: float) -> bool:
        """Aplica o volume (0.0-1.0) no canal. False se não deu."""
        tipo, dest = canal
        valor = max(0.0, min(1.0, float(valor)))
        if tipo == "mpv":
            try:
                ok, _ = self._ipc.comandar(
                    ["set_property", "volume", round(valor * 100)], timeout=0.6)
                return bool(ok)
            except Exception:
                return False
        if tipo == "mpris-host":
            return mpris_definir_volume(dest, valor, timeout=0.6, host=True)
        return mpris_definir_volume(dest, valor, timeout=0.6)

    def obter_volume(self) -> float | None:
        """Volume atual do player (0.0-1.0); None se não dá para saber."""
        canal = self._canal_volume()
        return None if canal is None else self._ler_volume(canal)

    def definir_volume(self, valor: float) -> bool:
        """Define o volume do player (0.0-1.0). True se conseguiu aplicar."""
        canal = self._canal_volume()
        return False if canal is None else self._escrever_volume(canal, valor)

    def _agendar_ui(self, ms: int, func):
        """Agenda `func` na thread do Tk (root do painel, senão o do telão)."""
        alvo = self._root_after
        if alvo is None:
            telao = self._garantir_telao()
            alvo = getattr(telao, "root", None) if telao is not None else None
        if alvo is None:
            return None
        try:
            return alvo.after(ms, func)
        except tk.TclError:
            return None

    def _cancelar_agendamento(self, timer) -> None:
        """Cancela um `after` agendado (silencioso se a janela já morreu)."""
        alvo = self._root_after
        if alvo is None:
            telao = self._garantir_telao()
            alvo = getattr(telao, "root", None) if telao is not None else None
        if alvo is None:
            return
        try:
            alvo.after_cancel(timer)
        except (tk.TclError, ValueError):
            pass

    def _cancelar_fade(self) -> int:
        """Invalida qualquer fade agendado e devolve a nova geração."""
        self._fade_geracao += 1
        if self._fade_timer is not None:
            self._cancelar_agendamento(self._fade_timer)
            self._fade_timer = None
        return self._fade_geracao

    def _fade_audio(self, alvo: float,
                    depois: Callable[[], None] | None = None,
                    duracao: float | None = None,
                    inicio: float | None = None, canal=None) -> None:
        """Anima o volume até `alvo` (0.0-1.0) sem travar a interface.

        Cada passo roda na thread do Tk (via `after`), então `depois` também
        roda nela. Um fade novo cancela o anterior — só o mais recente age.
        Sem controle de volume, apenas chama `depois` (comportamento antigo,
        sem qualquer atraso).
        """
        geracao = self._cancelar_fade()
        if canal is None:
            canal = self._canal_volume()
        if canal is None:
            if depois:
                depois()
            return
        if inicio is None:
            inicio = self._ler_volume(canal)
        if inicio is None:
            if depois:
                depois()
            return
        alvo = max(0.0, min(1.0, float(alvo)))
        passos = max(1, _FADE_AUDIO_PASSOS)
        duracao = _FADE_AUDIO_SEGUNDOS if duracao is None else max(0.0, duracao)
        intervalo_ms = max(1, int(duracao * 1000 / passos))
        estado = {"i": 0, "falhas": 0}

        def _passo() -> None:
            if geracao != self._fade_geracao:
                return
            estado["i"] += 1
            i = estado["i"]
            t0 = time.monotonic()
            ok = self._escrever_volume(
                canal, inicio + (alvo - inicio) * (i / passos))
            estado["falhas"] = 0 if ok else estado["falhas"] + 1
            if estado["falhas"] >= 3:
                # Player sumiu/parou de responder: não insiste (evita travar
                # a interface em uma sequência de timeouts).
                self._fade_timer = None
                if depois:
                    depois()
                return
            if i < passos:
                gasto = time.monotonic() - t0
                self._fade_timer = self._agendar_ui(
                    max(1, intervalo_ms - int(gasto * 1000)), _passo)
            else:
                self._fade_timer = None
                if depois:
                    depois()

        self._fade_timer = self._agendar_ui(intervalo_ms, _passo)

    def _iniciar_fade_entrada(self) -> None:
        """Fade-in ao começar uma faixa nova (só onde há controle de volume).

        O player leva um instante para aparecer no barramento/pipe, então
        tenta algumas vezes, sem prender a interface. Se não houver canal de
        volume, desiste em silêncio (o som segue no volume normal).
        """
        geracao = self._cancelar_fade()
        tentativas = {"n": 0}

        def _tentar() -> None:
            if geracao != self._fade_geracao:
                return
            if not self.is_playing or self.is_paused:
                return
            canal = self._canal_volume()
            if canal is None:
                tentativas["n"] += 1
                if tentativas["n"] <= _FADE_ENTRADA_TENTATIVAS:
                    self._fade_timer = self._agendar_ui(
                        _FADE_ENTRADA_ESPERA_MS, _tentar)
                return
            atual = self._ler_volume(canal)
            alvo = (atual if (atual and atual > 0.05)
                    else (self._volume_alvo or _FADE_VOLUME_PADRAO))
            self._volume_alvo = alvo
            self._escrever_volume(canal, 0.0)
            self._fade_audio(alvo, inicio=0.0, canal=canal)

        self._fade_timer = self._agendar_ui(_FADE_ENTRADA_ESPERA_MS, _tentar)

    def _avisar(self, mensagem: str) -> None:
        """Manda um aviso para o painel (sem travar a interface)."""
        log.warning(f"⚠️ {mensagem}")
        if self.on_aviso:
            try:
                self.on_aviso(mensagem)
            except Exception:
                pass  # Nunca deixar o aviso derrubar o playback

    def _sem_controle_remoto(self) -> bool:
        """True se o player em uso não aceita comando de pause/continuar.

        Só o mpv expõe um canal de comando no Windows (IPC JSON). VLC e
        SMPlayer abrem o vídeo, são posicionados no telão e param pelo
        `taskkill`, mas ignoram pausa — medido aqui: o VLC 3.0.24 não responde
        nem pela interface HTTP dele nem por `WM_APPCOMMAND`. No Linux quem
        atende é o D-Bus/MPRIS, presente no smplayer.
        """
        if _eh_windows():
            return self._ipc is None
        if _eh_linux():
            return False  # D-Bus/MPRIS: o painel assume que dá
        return True

    def _explicar_sem_controle(self) -> str:
        """Mensagem actionable sobre a falta de controle remoto."""
        if _eh_windows():
            if self.player_cmd and self.player_cmd != "mpv":
                return (f"⚠️ Pausar/continuar não funciona com "
                        f"'{self.player_cmd}' — ele não aceita comando remoto. "
                        f"Em Configurações, troque o player para 'mpv'.")
            return ("⚠️ Pausar/continuar precisa do mpv, que não está instalado. "
                    "Instale com: winget install mpv-player.mpv-CI.MSVC "
                    "(vídeo e parar funcionam mesmo sem ele)")
        return ("⚠️ Este player não aceita comando remoto; "
                "use um player com D-Bus/MPRIS (smplayer) no Linux.")

    def _avisar_sem_controle_se_precisar(self) -> None:
        """Chamado quando um pause/continuar não surtiu efeito."""
        if not self._sem_controle_remoto() or self._ja_avisou_sem_controle:
            return
        self._ja_avisou_sem_controle = True
        self._avisar(self._explicar_sem_controle())

    def _pausar_player(self) -> bool:
        """Pausa/continua o player externo.

        No Linux usa D-Bus (MPRIS) ou SIGSTOP/SIGCONT (fallback). No Windows
        usa o IPC JSON do mpv — o equivalente ao MPRIS. Sem nenhum dos dois
        (macOS, ou player que não expõe canal) devolve False e o chamador
        mantém o estado interno como estava.

        No Flatpak o SIGSTOP direto não serve: o player roda no HOST
        (flatpak-spawn) e o processo na mão é só o proxy do smplayer-host —
        ali o sinal vai pelo pidfile do shim, no grupo do player real.
        Além disso, dentro do sandbox os MÉTODOS MPRIS (PlayPause/Pause/
        Play) não pausam o smplayer de forma consistente — só a leitura de
        propriedade funciona — por isso o caminho Flatpak tenta o pidfile
        PRIMEIRO e só cai no MPRIS se o sinal falhar, e o MPRIS só afirma
        sucesso se o PlaybackStatus realmente mudar.
        """
        if getattr(self, "_player_mestre_espelho", None) is not None:
            if self._definir_pausa_espelhada(not self.is_paused):
                return True
            if _eh_windows():
                return False
        if _eh_windows():
            if not self._ipc_mpv_disponivel():
                return False
            try:
                # These runs on the Tk main thread (tecla de pause/continuar),
                # so the timeout is tight: the named pipe is local and answers
                # in milliseconds. If mpv is hung, we don't want to freeze the
                # interface waiting for it.
                return self._ipc.definir_pausa(not self.is_paused, timeout=1.0)
            except Exception:
                return False
        if not _eh_linux():
            return False

        candidatos: list[str] = []
        for nome in (self._player_em_uso, self.player_cmd):
            dest = destino_mpris(nome or "")
            if dest and dest not in candidatos:
                candidatos.append(dest)
        for dest in MPRIS_DESTS.values():
            if dest not in candidatos:
                candidatos.append(dest)

        # Flatpak: sinal no player do HOST pelo pidfile do shim — caminho
        # confiável (mpv congela junto com o smplayer, mesmo grupo).
        if _eh_flatpak():
            if self._pausar_player_flatpak():
                return True
            # Se o pidfile falhou, tenta MPRIS com verificação de status.
            dest = mpris_ativo(candidatos)
            if dest and self._mpris_alternar(dest):
                return True
            return False

        # AppImage/código-fonte: MPRIS com verificação — o nome no
        # barramento não basta; o PlaybackStatus precisa ter mudado.
        dest = mpris_ativo(candidatos)
        if dest and self._mpris_alternar(dest):
            return True

        # Fallback direto: o player é filho nosso.
        with self._process_lock:
            proc = self._process
        if proc is None:
            return False
        try:
            sig = signal.SIGCONT if self.is_paused else signal.SIGSTOP
            os.kill(proc.pid, sig)
            return True
        except (OSError, PermissionError):
            return False

    def _mpris_alternar(self, dest: str) -> bool:
        """PlayPause via MPRIS; True só se o PlaybackStatus mudou.

        O dbus-send devolve exit 0 mesmo quando o nome não existe, e dentro
        do Flatpak o método chega ao barramento mas não pausa o smplayer.
        Ler o status antes e depois é o que garante que o painel não mostre
        'pausado' com o vídeo tocando.
        """
        antes = mpris_status(dest)
        try:
            subprocess.run(
                ['dbus-send', '--type=method_call',
                 f'--dest={dest}',
                 '/org/mpris/MediaPlayer2',
                 'org.mpris.MediaPlayer2.Player.PlayPause'],
                timeout=1, capture_output=True, env=_ambiente_sem_appimage()
            )
        except Exception:
            return False
        depois = mpris_status(dest)
        return bool(antes and depois and depois != antes)

    def _pausar_player_flatpak(self) -> bool:
        """Pausa/continua o player do HOST (Flatpak) pelo pidfile do shim.

        Os shims `smplayer-host`/`mpv-host` gravam o PID real do player em
        ~/.navepro/<player>-host.pid — mesmo caminho dentro e fora do sandbox.
        O sinal vai por `flatpak-spawn --host` no GRUPO de processos, o mesmo
        mecanismo que o shim usa para repassar o TERM: smplayer e mpv param
        juntos. SIGSTOP no proxy (o processo que o NavePro tem na mão) não
        pausava nada — é por isso que o pause não funcionava no Flatpak.

        O mpv tem shim próprio (mpv-host) porque o sandbox não traz mpv: sem
        ele o item YouTube e o vídeo local com o player mpv nem abriam. Só o
        pidfile do player em uso é consultado — um `mpv-host.pid` velho (de
        outra sessão) nunca deve receber sinal de pause do smplayer, nem
        vice-versa. VLC não tem shim no Flatpak: sem pidfile, cai no MPRIS.
        """
        if self._player_em_uso == "mpv":
            nome = "mpv-host.pid"
        elif self._player_em_uso == "smplayer":
            nome = "smplayer-host.pid"
        else:
            return False  # sem shim (ex.: vlc) → pause fica com o MPRIS
        pidfile = os.path.join(os.path.expanduser("~"), ".navepro", nome)
        sig = "CONT" if self.is_paused else "STOP"
        try:
            with open(pidfile, encoding="utf-8") as arq:
                pid = int(arq.read().strip())
        except (OSError, ValueError):
            return False
        if pid <= 0:
            return False
        # kill direto (util-linux), sem wrapper de sh: o /bin/sh do host é o
        # dash, cujo builtin kill rejeita pid negativo ("Illegal number: -")
        # e aí o mpv do grupo seguia tocando. Grupo primeiro (smplayer + mpv);
        # PID sozinho se o grupo não existir mais.
        for alvo in (f"-{pid}", str(pid)):
            try:
                resp = subprocess.run(
                    ['flatpak-spawn', '--host', 'kill', f'-{sig}', '--', alvo],
                    timeout=2, capture_output=True,
                    env=_ambiente_sem_appimage())
                if resp.returncode == 0:
                    return True
            except Exception:
                continue
        return False

    def obter_tempo_decorrido(self) -> float:
        """Retorna o tempo decorrido em segundos."""
        if self.tempo_inicio is not None:
            return self.tempo_acumulado + (time.time() - self.tempo_inicio)
        return self.tempo_acumulado

    def sincronizar_tempo_dbus(self, player: str = "") -> None:
        """Sincroniza tempo/estado com o player externo.

        O nome é herança do Linux, onde isso é D-Bus/MPRIS. No Windows a mesma
        função pergunta o IPC JSON do mpv (mesma ideia: o player é a fonte da
        verdade do que está tocando). Em qualquer outro SO fica só com o
        relógio local do NavePro.
        """
        if not self.is_playing:
            return

        if getattr(self, "_players_extras", None):
            return

        # No Linux o pause congela o player (SIGSTOP no grupo): o servidor
        # MPRIS dele para de responder e cada sync de D-Bus seguraria a
        # interface ~2 s no timeout. Com pausa, o estado interno já é a
        # fonte da verdade — não há o que sincronizar.
        if self.is_paused and _eh_linux():
            return

        if _eh_windows():
            self._sincronizar_ipc_mpv()
            return

        if not _eh_linux():
            return

        dest = player or self._player_em_uso or self.player_cmd
        mpris_dest = destino_mpris(dest)

        if mpris_dest is None:
            return

        # O dbus-send é um subprocesso com timeout de 2 s: rodá-lo na thread
        # do Tk segurava a interface a cada segundo e, se o player/D-Bus não
        # respondesse, congelava a janela até o timeout. A consulta vai para
        # uma thread daemon; uma por vez, sem acumular pedidos.
        if getattr(self, "_dbus_sync_em_andamento", False):
            return
        self._dbus_sync_em_andamento = True

        def _consultar_mpris() -> None:
            try:
                self._sincronizar_tempo_dbus_agora(mpris_dest)
            finally:
                self._dbus_sync_em_andamento = False

        try:
            threading.Thread(
                target=_consultar_mpris, daemon=True,
                name="navepro-mpris-sync").start()
        except Exception:
            self._dbus_sync_em_andamento = False

    def _sincronizar_tempo_dbus_agora(self, mpris_dest: str) -> None:
        """Consulta status/posição no MPRIS (roda fora da thread do Tk)."""
        try:
            # Obtém status e posição em uma única chamada D-Bus
            result = subprocess.run(
                ['dbus-send', '--print-reply',
                 f'--dest={mpris_dest}',
                 '/org/mpris/MediaPlayer2',
                 'org.freedesktop.DBus.Properties.GetAll',
                 'string:org.mpris.MediaPlayer2.Player'],
                capture_output=True, text=True, timeout=2,
                env=_ambiente_sem_appimage()
            )

            stdout = result.stdout
            status = None
            position_us: int | None = None

            for line in stdout.split('\n'):
                stripped = line.strip()
                if 'string "Playing"' in stripped:
                    status = 'Playing'
                elif 'string "Paused"' in stripped:
                    status = 'Paused'
                elif 'int64' in stripped:
                    try:
                        position_us = int(stripped.split()[-1])
                    except (ValueError, IndexError):
                        pass

            if not self.is_playing:
                return
            if position_us is not None:
                position_sec = position_us / 1_000_000
                if status == 'Playing':
                    self.is_paused = False
                    self.tempo_acumulado = position_sec
                    self.tempo_inicio = time.time()
                elif status == 'Paused':
                    self.is_paused = True
                    self.tempo_acumulado = position_sec
                    self.tempo_inicio = None
        except Exception:
            pass  # Mantém valores internos

    def _sincronizar_ipc_mpv(self) -> None:
        """Pergunta ao mpv (via IPC) o estado real da reprodução.

        Três propriedades por sincronização. O `duration` também substitui o
        ffprobe no Windows: ele quase nunca está instalado lá, e sem ele a
        barra de progresso ficava sem tempo total.

        O tratamento é idêntico ao do caminho D-Bus do Linux — `tempo_acumulado`
        vira a última posição conhecida e `tempo_inicio` reanima a contagem até
        a próxima sincronização, de modo que o tempo exibido não "pula".
        """
        if not self._ipc_mpv_disponivel():
            return
        ipc = self._ipc
        # Isso roda no `after` do Tk, na thread da interface: as três
        # propriedades compartilham UM prazo, para que um mpv travado não
        # trave a interface por 3x o timeout.
        limite = time.monotonic() + 1.2
        try:
            pausado = ipc.propriedade("pause", timeout=1.2)
            posicao = ipc.propriedade("time-pos",
                                      timeout=max(0.05, limite - time.monotonic()))
            duracao = ipc.propriedade("duration",
                                      timeout=max(0.05, limite - time.monotonic()))
        except Exception:
            return  # Mantém valores internos

        if isinstance(duracao, (int, float)) and duracao > 0:
            self.duracao_total = float(duracao)
        if isinstance(posicao, (int, float)) and posicao >= 0:
            self.is_paused = bool(pausado)
            self.tempo_acumulado = float(posicao)
            self.tempo_inicio = None if self.is_paused else time.time()

    # ── Controles principais ──────────────────────────────────────

    def play_pause(self) -> None:
        """Alterna entre play e pause (sem busy waiting)."""
        if self.is_playing and not self.is_paused:
            # Fade-out antes de pausar: o som desce até 0 e só então pausa.
            atual = self.obter_volume()

            def _pausar_depois() -> None:
                if self._pausar_player():
                    self.is_paused = True
                    if self.tempo_inicio is not None:
                        self.tempo_acumulado += time.time() - self.tempo_inicio
                        self.tempo_inicio = None
                else:
                    # O player não aceitou o comando: o estado interno não muda
                    # (senão o painel mentiria) e o operador é avisado do porquê.
                    self._avisar_sem_controle_se_precisar()
                # Devolve o volume: pausado já é silêncio, e assim o player
                # não fica salvo mudo (o smplayer grava o volume ao sair).
                self.definir_volume(self._volume_alvo or _FADE_VOLUME_PADRAO)

            if atual is None:
                _pausar_depois()
            else:
                # Não rebaixa o alvo quando o volume lido é de um fade em curso.
                if atual > 0 and self._fade_timer is None:
                    self._volume_alvo = atual
                self._fade_audio(0.0, depois=_pausar_depois, inicio=atual)
        elif self.is_paused:
            # Zera o volume, retoma e sobe até o alvo (fade-in ao continuar).
            alvo = (self._volume_alvo or self.obter_volume()
                    or _FADE_VOLUME_PADRAO)
            canal = self._canal_volume()
            if canal is not None:
                self._escrever_volume(canal, 0.0)
            if self._pausar_player():
                self.is_paused = False
                self.is_playing = True
                self.tempo_inicio = time.time()
                if canal is not None:
                    self._volume_alvo = alvo
                    self._fade_audio(alvo, inicio=0.0, canal=canal)
            else:
                if canal is not None:
                    self._escrever_volume(canal, alvo)
                self._avisar_sem_controle_se_precisar()
        else:
            if self.playlist and self.index < len(self.playlist):
                arquivo = self.playlist[self.index]
                if self._tocar_arquivo(arquivo):
                    if self.on_track_change:
                        self.on_track_change(self.index, arquivo)

    def stop(self) -> None:
        """Para o player com fade-out (o processo só morre após o fade)."""
        canal = self._canal_volume()
        if canal is None:
            self._parar_agora()
            return
        atual = self._ler_volume(canal)
        if atual and atual > 0:
            self._volume_alvo = atual
        # Marca o estado como parado JÁ: o painel e um novo play reagem na
        # hora; o processo segue tocando só até o fade terminar.
        self.is_playing = False
        self.is_paused = False
        self.tempo_inicio = None
        self.tempo_acumulado = 0.0
        self.duracao_total = None
        self._fade_audio(0.0, depois=self._parar_agora, canal=canal)

    def parar_agora(self) -> None:
        """Para o player IMEDIATAMENTE, sem fade (usado ao fechar o app).

        O fade é agendado na thread do Tk: no encerramento a janela é destruída
        logo em seguida e o agendamento não rodaria, deixando o player vivo.
        """
        self._cancelar_fade()
        self._parar_agora()

    def _parar_agora(self) -> None:
        """Encerra o player sem fade (IPC no Windows ou _matar_processo)."""
        # Pedir educadamente primeiro: o mpv sai pelo IPC, fechando o vídeo e
        # o áudio sem o piscar do /F. Se o IPC não responder, _matar_processo
        # cai no taskkill /T.
        if self._ipc_mpv_disponivel():
            try:
                if self._ipc.encerrar():
                    log.info("🛑 Player encerrado pelo IPC")
                    self._fechar_ipc()
                    self._encerrar_players_extras()
                    with self._process_lock:
                        proc = self._process
                        self._process = None
                        self._player_pid = None
                    if proc is not None:
                        try:
                            proc.wait(timeout=2.0)
                        except subprocess.TimeoutExpired:
                            pass
                    self.is_playing = False
                    self.is_paused = False
                    self.tempo_inicio = None
                    self.tempo_acumulado = 0.0
                    self.duracao_total = None
                    self.telao = self._garantir_telao()
                    self.telao.restaurar_tela()
                    log.info("✅ Player parado")
                    return
            except Exception:
                pass  # Cai para o encerramento forçado
        self._matar_processo()
        self.is_playing = False
        self.is_paused = False
        self.tempo_inicio = None
        self.tempo_acumulado = 0.0
        self.duracao_total = None
        self.telao = self._garantir_telao()
        self.telao.restaurar_tela()
        log.info("✅ Player parado")

    def proximo(self) -> bool:
        """Avança para o próximo item da playlist (sem sleep)."""
        if not self.playlist or self.index >= len(self.playlist) - 1:
            return False
        log.info("⏭ Indo para próximo...")
        self.index += 1
        arquivo = self.playlist[self.index]
        if self._tocar_arquivo(arquivo):
            if self.on_track_change:
                self.on_track_change(self.index, arquivo)
            return True
        return False

    def anterior(self) -> bool:
        """Volta para o item anterior da playlist (sem sleep)."""
        if not self.playlist or self.index <= 0:
            log.warning("⚠️ Não há item anterior")
            return False
        log.info("⏮ Voltando para anterior...")
        self.index -= 1
        arquivo = self.playlist[self.index]
        if self._tocar_arquivo(arquivo):
            if self.on_track_change:
                self.on_track_change(self.index, arquivo)
            return True
        return False

    def tocar_indice(self, indice: int) -> bool:
        """Toca um índice específico da playlist (sem sleep)."""
        if not self.playlist or indice < 0 or indice >= len(self.playlist):
            return False
        log.info(f"🎯 Tocando índice {indice}...")
        self.index = indice
        arquivo = self.playlist[self.index]
        if self._tocar_arquivo(arquivo):
            if self.on_track_change:
                self.on_track_change(self.index, arquivo)
            return True
        return False

    def mostrar_relogio(self, texto: str, temperatura: str = "") -> None:
        """Atualiza o relógio no telão (se estiver no modo relógio)."""
        if self.telao.mostrando_relogio and not self.is_playing:
            self.telao.mostrar_relogio(texto, temperatura)
