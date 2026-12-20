#!/usr/bin/env python3
"""Compatibilidade das novidades recentes no Flatpak.

O Flatpak vive num sandbox: não tem xrandr/ffmpeg de sistema para tudo,
o mpv/yt-dlp rodam no host via wrappers e o /proc não enxerga o processo
das apresentações abertas no host. Estes testes travam as pontes que fazem
os recursos novos (vários monitores, espelhamento e apresentações) terem
o mesmo comportamento do AppImage/.exe.
"""

import os
import shutil
import sys
import tempfile
import types

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
sys.path.insert(0, RAIZ)

from navepro import config  # noqa: E402
from navepro.core import foco_apresentacao as foco  # noqa: E402
from navepro.core import mediaplayer as mp  # noqa: E402
from navepro.core import monitores as mon  # noqa: E402
from navepro.core.monitores import MonitorInfo  # noqa: E402

falhas = 0


def checar(desc: str, cond: bool, extra: str = "") -> None:
    global falhas
    print(f"{'OK ' if cond else 'X  '} {desc}"
          f"{(' -> ' + extra) if extra else ''}")
    if not cond:
        falhas += 1


def _ler(rel: str) -> str:
    with open(os.path.join(RAIZ, rel), encoding="utf-8") as fh:
        return fh.read()


# ── 1. Detecção de monitores no Flatpak usa o xrandr do host ─────────
_orig_mon = {
    "has": mon._HAS_SCREENINFO,
    "get": mon._get_monitors,
    "which": mon.shutil.which,
    "flat": mon._eh_flatpak,
    "linux": mon._eh_linux,
    "run": mon.subprocess.run,
    "cache": mon._MONITORS_CACHE,
}
try:
    mon._HAS_SCREENINFO = False
    mon._eh_flatpak = lambda: True
    mon._eh_linux = lambda: True
    mon.shutil.which = lambda nome: (
        "/usr/bin/flatpak-spawn" if nome == "flatpak-spawn" else None)
    chamadas = []

    def _run_fake(cmd, **kw):
        chamadas.append(list(cmd))
        return types.SimpleNamespace(
            returncode=0, stderr="",
            stdout=("DP-1 connected primary 1920x1080+0+0 "
                    "(normal left inverted)\n"
                    "HDMI-1 connected 1280x720+1920+0 "
                    "(normal left inverted)\n"
                    "HDMI-2 connected 1920x1080+3200+0\n"))

    mon.subprocess.run = _run_fake
    mon._MONITORS_CACHE = None
    detectados = mon.get_monitors_config()
    checar("Flatpak chama xrandr no host via flatpak-spawn",
           chamadas == [["flatpak-spawn", "--host", "xrandr"]],
           str(chamadas))
    checar("xrandr do host devolve os 3 monitores com geometria real",
           [(m.name, m.width, m.height, m.x, m.y, m.primary)
            for m in detectados]
           == [("DP-1", 1920, 1080, 0, 0, True),
               ("HDMI-1", 1280, 720, 1920, 0, False),
               ("HDMI-2", 1920, 1080, 3200, 0, False)],
           str(detectados))
finally:
    mon._HAS_SCREENINFO = _orig_mon["has"]
    mon._get_monitors = _orig_mon["get"]
    mon.shutil.which = _orig_mon["which"]
    mon._eh_flatpak = _orig_mon["flat"]
    mon._eh_linux = _orig_mon["linux"]
    mon.subprocess.run = _orig_mon["run"]
    mon._MONITORS_CACHE = _orig_mon["cache"]


# ── 2. Espelhamento de vídeo no Flatpak: wrapper, IPC e pidfiles ─────
pasta_tmp = tempfile.mkdtemp(prefix="navepro-flatpak-")
_orig_mp = {
    "windows": mp._eh_windows,
    "wayland": mp._eh_wayland,
    "flat": mp._eh_flatpak,
    "loc": mp.localizar_executavel,
    "data": mp.DATA_USER_DIR,
}
try:
    mp._eh_windows = lambda: False
    mp._eh_wayland = lambda: False
    mp._eh_flatpak = lambda: True
    mp.DATA_USER_DIR = pasta_tmp

    ipc1 = mp._caminho_ipc_mpv_espelhado(1)
    ipc2 = mp._caminho_ipc_mpv_espelhado(2)
    checar("IPC do mpv espelhado fica em ~/.navepro (compartilhado com o host)",
           ipc1.startswith(pasta_tmp) and ipc2.startswith(pasta_tmp)
           and ipc1 != ipc2, f"{ipc1} | {ipc2}")

    p = mp.MediaPlayer.__new__(mp.MediaPlayer)
    p.projection_monitors = [2, 3]
    p._espelho_round = 7
    env_m, pid_m = p._ambiente_mpv_espelhado(mestre=True, posicao=0)
    env_e, pid_e = p._ambiente_mpv_espelhado(mestre=False, posicao=1)
    checar("mestre e extras do espelho têm pidfiles distintos em ~/.navepro",
           pid_m and pid_e and pid_m != pid_e
           and pid_m.startswith(pasta_tmp) and pid_e.startswith(pasta_tmp)
           and env_m.get("NAVEPRO_MPV_PIDFILE") == pid_m
           and env_e.get("NAVEPRO_MPV_PIDFILE") == pid_e,
           f"{pid_m} | {pid_e}")

    mp.localizar_executavel = lambda nome: (
        "/app/bin/mpv" if nome == "mpv" else None)
    mon_extra = MonitorInfo(1920, 0, 1280, 720, "HDMI-1")
    cmd_extra = p._montar_comando_mpv_espelhado(
        "/tmp/video.mp4", mon_extra, 1, ipc2, mudo=True)
    checar("extra espelhado no Flatpak usa o wrapper /app/bin/mpv",
           cmd_extra[0] == "/app/bin/mpv"
           and f"--input-ipc-server={ipc2}" in cmd_extra
           and "--fullscreen" in cmd_extra
           and "--mute=yes" in cmd_extra and "--ao=null" in cmd_extra,
           str(cmd_extra))
    checar("comando espelhado não aponta para binário do host em /run/host",
           not cmd_extra[0].startswith("/run/host/"), cmd_extra[0])
finally:
    mp._eh_windows = _orig_mp["windows"]
    mp._eh_wayland = _orig_mp["wayland"]
    mp._eh_flatpak = _orig_mp["flat"]
    mp.localizar_executavel = _orig_mp["loc"]
    mp.DATA_USER_DIR = _orig_mp["data"]
    shutil.rmtree(pasta_tmp, ignore_errors=True)


# ── 3. Apresentação no Flatpak: /proc do host não aparece, classe sim ─
alvo = foco._criar_alvo_apresentacao(
    "/apresentacoes/Culto.odp",
    monitor=(1920, 0, 1920, 1080),
    monitor_painel=(0, 0, 1920, 1080))
janela_flatpak = {
    "id": 101,
    "titulo": "Culto — Apresentação de slides",
    "classe": "libreoffice",
    "processo": "",  # no sandbox não dá para ler /proc/<pid> do host
    "pid": 0,
    "x": 1920, "y": 0, "largura": 1920, "altura": 1080,
}
checar("janela do Impress no Flatpak (sem processo em /proc) é reconhecida",
       foco._parece_apresentacao(janela_flatpak, alvo) is True,
       str(foco._pontuar_janela(janela_flatpak, alvo)))
console = dict(janela_flatpak, id=102,
               titulo="Presenter Console - Culto")
checar("console do apresentador no Flatpak continua descartado",
       foco._parece_apresentacao(console, alvo) is False,
       str(foco._pontuar_janela(console, alvo)))


# ── 4. Manifesto/versão: o update do Flatpak enxerga a 2.5.0 ─────────
manifest = _ler("flatpak/io.github.edes_neves.NavePro.yaml")
metainfo = _ler("flatpak/io.github.edes_neves.NavePro.metainfo.xml")
flathub_yml = _ler("flatpak/flathub/io.github.edes_neves.NavePro.yml")
readme = _ler("README.md")
checar("APP_VERSION está definida", bool(config.APP_VERSION),
       config.APP_VERSION)
checar("metainfo anuncia a versão atual (flatpak update)",
       f'<release version="{config.APP_VERSION}"' in metainfo)
checar("README tem as notas da versão atual (corpo da Release)",
       f"### {config.APP_VERSION}" in readme)
for flag in ("--share=network", "--socket=x11", "--filesystem=home:rw",
             "--filesystem=host-os", "--talk-name=org.freedesktop.Flatpak"):
    checar(f"manifesto mantém {flag}", flag in manifest)
checar("manifesto instala license_manager.py e o wrapper mpv no host",
       "install -Dm644 NavePro.py license_manager.py" in manifest
       and "install -Dm755 mpv-host /app/bin/mpv" in manifest)
checar("manifesto do Flathub aponta para a tag da versão atual",
       f"tag: v{config.APP_VERSION}" in flathub_yml)
checar("manifesto do Flathub instala license_manager.py",
       "NavePro.py license_manager.py" in flathub_yml)


print()
if falhas:
    print(f"X {falhas} teste(s) falharam.")
    sys.exit(1)
print("OK todos os testes de compatibilidade do Flatpak passaram.")
