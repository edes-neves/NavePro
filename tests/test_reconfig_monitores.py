#!/usr/bin/env python3
"""Testes: aplicar monitores sem parar a música/vídeo em execução."""

import os
import sys
import threading
import types

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
sys.path.insert(0, RAIZ)

from navepro.core import mediaplayer as mp  # noqa: E402
from navepro.core.monitores import MonitorInfo  # noqa: E402

falhas = []


def check(nome, cond, extra=""):
    print(f"{'OK ' if cond else 'FALHA'} {nome}"
          f"{(' -> ' + str(extra)) if extra else ''}")
    if not cond:
        falhas.append(nome)


MONS = [
    MonitorInfo(0, 0, 1920, 1080, "DP-1", True),
    MonitorInfo(1920, 0, 1920, 1080, "HDMI-1"),
    MonitorInfo(0, 1080, 1920, 1080, "HDMI-2"),
]


class _RootFake:
    def __init__(self):
        self.lowered = 0

    def lower(self):
        self.lowered += 1


class _TelaoFake:
    def __init__(self):
        self.root = _RootFake()
        self.rodando = True
        self.fechado = 0
        self.preparado = 0

    def _raiz_viva(self):
        return True

    def fechar(self):
        self.fechado += 1

    def preparar_video(self):
        self.preparado += 1


class _IpcFake:
    def __init__(self):
        self.cmd = []
        self.fechado = False
        self._vivo = True

    def vivo(self):
        return self._vivo

    def comandar(self, cmd, timeout=2.0):
        self.cmd.append((list(cmd), timeout))
        return True, None

    def definir_pausa(self, pausado, timeout=3.0):
        return True

    def fechar(self):
        self.fechado = True
        self._vivo = False


class _ProcFake:
    _prox = 3000

    def __init__(self, cmd, **kw):
        _ProcFake._prox += 1
        self.pid = _ProcFake._prox
        self.cmd = cmd
        self.returncode = 0

    def poll(self):
        return self.returncode

    def wait(self, timeout=1.0):
        return 0


def _novo_player():
    p = mp.MediaPlayer.__new__(mp.MediaPlayer)
    p.projection_monitors = [2]
    p.monitor_index = 2
    p.playlist = []
    p.index = 0
    p.is_playing = False
    p.is_paused = False
    p.tempo_acumulado = 0.0
    p.tempo_inicio = None
    p.duracao_total = None
    p._process = None
    p._player_pid = None
    p._process_lock = threading.Lock()
    p._players_extras = []
    p._player_mestre_espelho = None
    p._contador_pipe = 0
    p._espelho_round = 0
    p._extras_ultima_sync = 0.0
    p._ja_avisou_sem_mpv_espelho = False
    p._lancamento_desanexado = False
    p._ipc = None
    p._pipe_mpv = ""
    p._player_em_uso = "mpv"
    p.player_cmd = "mpv"
    p._killed_intentionally = False
    p._root_after = None
    p._iniciar_fade_entrada = lambda: None
    p.telao = None
    return p


_orig = {
    "get_monitors": mp.get_monitors_config,
    "win": mp._eh_windows,
    "lin": mp._eh_linux,
    "way": mp._eh_wayland,
    "flat": mp._eh_flatpak,
    "loc": mp.localizar_executavel,
    "popen": mp.subprocess.Popen,
}
try:
    mp.get_monitors_config = lambda: MONS
    mp._eh_windows = lambda: False
    mp._eh_linux = lambda: True
    mp._eh_wayland = lambda: False
    mp._eh_flatpak = lambda: False
    mp.localizar_executavel = lambda nome: (
        "/usr/bin/mpv" if nome == "mpv" else None)
    mp.subprocess.Popen = _ProcFake

    # ── 1) Música/áudio continua sem parar ───────────────────────────
    p = _novo_player()
    p.playlist = ["/tmp/musica.mp3"]
    p.is_playing = True
    p.tempo_acumulado = 12.0
    import time
    p.tempo_inicio = time.time() - 1.0
    paradas = []
    p.parar_agora = lambda: paradas.append("parar_agora")
    p._matar_processo = lambda: paradas.append("matar")
    velho = _TelaoFake()
    novo = _TelaoFake()
    p.telao = velho
    p._criar_teloes = lambda: novo
    p.projection_monitors = [2]
    p.monitor_index = 2

    p.reconfigurar_monitores([2, 3])
    check("música: atualiza monitores do player",
          p.projection_monitors == [2, 3] and p.monitor_index == 2)
    check("música: não para nem mata o player",
          paradas == [] and p.is_playing is True, paradas)
    check("música: telão antigo fechado e novo preparado para vídeo",
          velho.fechado == 1 and novo.preparado >= 1
          and p.telao is novo)
    check("música: tempo decorrido preservado",
          p.obter_tempo_decorrido() >= 12.5)

    # ── 2) Vídeo em um monitor -> adicionar espelho sem parar ────────
    p = _novo_player()
    p.playlist = ["/tmp/video.mp4"]
    p.is_playing = True
    p.tempo_acumulado = 12.5
    p.projection_monitors = [2]
    p.monitor_index = 2
    proc_mestre = _ProcFake(["player-unico"])
    p._process = proc_mestre
    p.parar_agora = lambda: (_ for _ in ()).throw(AssertionError("parou"))
    p._matar_processo = lambda: (_ for _ in ()).throw(
        AssertionError("matou processo"))
    p._cliente_ipc_mpv = lambda caminho: types.SimpleNamespace(
        conectar=lambda: False, fechar=lambda: None, vivo=lambda: False)
    velho = _TelaoFake()
    novo = _TelaoFake()
    p.telao = velho
    p._criar_teloes = lambda: novo

    p.reconfigurar_monitores([2, 3])
    check("vídeo 1->2 monitores: player principal intacto",
          p._process is proc_mestre and p.is_playing is True
          and p._player_mestre_espelho is None)
    check("vídeo 1->2 monitores: cria um extra mudo na posição atual",
          len(p._players_extras) == 1
          and "--mute=yes" in p._players_extras[0]["processo"].cmd
          and "--ao=null" in p._players_extras[0]["processo"].cmd
          and "--start=12.500" in p._players_extras[0]["processo"].cmd
          and "--screen=2" in p._players_extras[0]["processo"].cmd,
          p._players_extras[0]["processo"].cmd)
    check("vídeo 1->2 monitores: telão recriado oculto",
          velho.fechado == 1 and novo.preparado >= 1)

    # ── 3) Vídeo espelhado -> remover monitor extra sem parar ───────
    p = _novo_player()
    p.playlist = ["/tmp/video.mp4"]
    p.is_playing = True
    p.tempo_acumulado = 25.0
    p.projection_monitors = [2, 3]
    p.monitor_index = 2
    mestre = {
        "indice": 2, "ativo": True, "processo": _ProcFake(["mestre"]),
        "ipc": None, "ipc_caminho": "/tmp/inexistente-mestre.sock",
        "pidfile": None, "pausado": False, "mestre": True,
    }
    ipc_extra = _IpcFake()
    extra = {
        "indice": 3, "ativo": True, "processo": _ProcFake(["extra"]),
        "ipc": ipc_extra, "ipc_caminho": "/tmp/inexistente-extra.sock",
        "pidfile": None, "pausado": False, "mestre": False,
    }
    p._player_mestre_espelho = mestre
    p._players_extras = [extra]
    p._process = mestre["processo"]
    p.parar_agora = lambda: (_ for _ in ()).throw(AssertionError("parou"))
    p._matar_processo = lambda: (_ for _ in ()).throw(
        AssertionError("matou processo"))
    mp.subprocess.Popen = lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("não deveria lançar player"))
    velho = _TelaoFake()
    novo = _TelaoFake()
    p.telao = velho
    p._criar_teloes = lambda: novo

    p.reconfigurar_monitores([2])
    check("vídeo 2->1 monitores: mantém mestre e encerra extra",
          p._player_mestre_espelho is mestre
          and p._process is mestre["processo"]
          and p._players_extras == [] and extra["ativo"] is False
          and extra["processo"] is None)
    check("vídeo 2->1 monitores: não para a reprodução",
          p.is_playing is True and p.projection_monitors == [2])
    mp.subprocess.Popen = _ProcFake

    # ── 4) Troca do monitor principal reabre na mesma posição ────────
    for pausado in (False, True):
        p = _novo_player()
        p.playlist = ["/tmp/video.mp4"]
        p.is_playing = True
        p.is_paused = pausado
        p.tempo_acumulado = 42.25
        p.tempo_inicio = None
        p.projection_monitors = [2]
        p.monitor_index = 2
        chamadas = []

        def _tocar(arquivo, posicao_inicial=0.0, iniciar_pausado=False,
                   _chamadas=chamadas):
            _chamadas.append((arquivo, posicao_inicial, iniciar_pausado))
            return True

        p._tocar_arquivo = _tocar
        p.telao = _TelaoFake()
        p._criar_teloes = lambda: _TelaoFake()

        p.reconfigurar_monitores([3])
        check(f"troca de monitor (pausado={pausado}): reabre na mesma "
              f"posição e estado",
              chamadas == [("/tmp/video.mp4", 42.25, pausado)]
              and p.projection_monitors == [3]
              and p.monitor_index == 3, chamadas)

    # ── 5) Opções de posição/pausa nos comandos ──────────────────────
    cmd = mp.MediaPlayer._montar_comando_mpv_espelhado(
        _novo_player(), "/tmp/video.mp4", MONS[2], 2,
        "/tmp/ipc-teste.sock", mudo=True,
        posicao_inicial=7.5, iniciar_pausado=True)
    check("mpv espelhado aceita --start e --pause",
          "--start=7.500" in cmd and "--pause" in cmd
          and cmd[-2:] == ["--", "/tmp/video.mp4"], cmd)

    p = _novo_player()
    p.player_cmd = "mpv"
    cmd = p._montar_comando_player(
        "/tmp/video.mp4", 0, 0, 1920, 1080,
        posicao_inicial=33.2, iniciar_pausado=True)
    check("player único (mpv) aceita --start e --pause",
          "--start=33.200" in cmd and "--pause" in cmd
          and "--hwdec=auto-safe" in cmd
          and cmd[-2:] == ["--", "/tmp/video.mp4"], cmd)

    # ── 6) Fiação no NavePro ─────────────────────────────────────────
    src_app = open(os.path.join(RAIZ, "NavePro.py"),
                   encoding="utf-8").read()
    trecho_aplicar = src_app.split(
        "def aplicar_config_monitores_agora")[1].split("\n    def ")[0]
    check("aplicar_config_monitores_agora não para mais o player",
          "parar_agora" not in trecho_aplicar
          and "reconfigurar_monitores" in trecho_aplicar
          and "reconfigurar(proj_lista)" in trecho_aplicar)
    trecho_recriar = src_app.split(
        "def _reaplicar_telao_recriado")[1].split("\n        self.player.")[0]
    check("telão recriado durante mídia fica oculto (preparar_video)",
          "preparar_video()" in trecho_recriar
          and "is_playing" in trecho_recriar)

finally:
    mp.get_monitors_config = _orig["get_monitors"]
    mp._eh_windows = _orig["win"]
    mp._eh_linux = _orig["lin"]
    mp._eh_wayland = _orig["way"]
    mp._eh_flatpak = _orig["flat"]
    mp.localizar_executavel = _orig["loc"]
    mp.subprocess.Popen = _orig["popen"]

print("OK" if not falhas else f"\n{len(falhas)} falha(s)")
sys.exit(1 if falhas else 0)
