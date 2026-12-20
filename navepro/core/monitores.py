"""Detecção de monitores (screeninfo > xrandr > tkinter).

Extraído de NavePro.py sem alterar o comportamento (ver AGENTS.md).
"""

import shutil
import subprocess
import time
import tkinter as tk

try:
    from screeninfo import get_monitors as _get_monitors
    _HAS_SCREENINFO = True
except ImportError:
    _HAS_SCREENINFO = False

from navepro.config import CACHE_TTL_SEGUNDOS
from navepro.core.ambiente import (
    _ambiente_sem_appimage,
    _eh_flatpak,
    _eh_linux,
)
from navepro.core.log import get_logger

log = get_logger("monitores")


# ────────────────────────────────────────────────────────────────────
# MONITORES - DETECÇÃO (mantido)
# ────────────────────────────────────────────────────────────────────


class MonitorInfo:
    """Informações de um monitor detectado."""
    def __init__(self, x: int, y: int, w: int, h: int, name: str = "Monitor",
                 primary: bool = False) -> None:
        self.x = x
        self.y = y
        self.width = w
        self.height = h
        self.name = name
        self.primary = primary

    def __repr__(self) -> str:
        return (f"Monitor({self.name}: {self.width}x{self.height} em ({self.x},{self.y})"
                f"{' [primário]' if self.primary else ''})")


# Cache global de monitores com TTL
_MONITORS_CACHE: tuple[float, list[MonitorInfo]] | None = None

def get_monitors_config() -> list[MonitorInfo]:
    """
    Detecta monitores com cache TTL (60s).
    Prioriza screeninfo > xrandr (geometria real) > heurística tkinter.
    """
    global _MONITORS_CACHE
    # Verifica cache
    if _MONITORS_CACHE is not None:
        timestamp, cached = _MONITORS_CACHE
        if time.time() - timestamp < CACHE_TTL_SEGUNDOS:
            return cached
        _MONITORS_CACHE = None

    # Método 1: screeninfo (biblioteca Python, multiplataforma)
    if _HAS_SCREENINFO:
        try:
            monitors = _get_monitors()
            if monitors:
                result = [
                    MonitorInfo(m.x, m.y, m.width, m.height,
                                m.name or f"Monitor {i+1}",
                                primary=getattr(m, 'is_primary', False))
                    for i, m in enumerate(monitors)
                ]
                _MONITORS_CACHE = (time.time(), result)
                log.info(f"✅ screeninfo: {len(monitors)} monitor(es) detectado(s)")
                return result
        except ImportError:
            pass
        except Exception as e:
            log.warning(f"⚠️ screeninfo: {e}")

    # Método 2: xrandr (Linux X11) - geometria REAL dos monitores,
    # evita o palpite de metades iguais quando há telões com resoluções
    # diferentes (ex.: 1920x1080 + 1280x720).
    # No Windows nenhuma dessas ferramentas existe — o screeninfo/cTk dão conta.
    # No Flatpak o sandbox não traz o binário xrandr; nesse caso o comando
    # roda no host via flatpak-spawn, como os players e o yt-dlp.
    if _eh_linux():
        comandos_xrandr = []
        if shutil.which('xrandr'):
            comandos_xrandr.append(['xrandr'])
        if _eh_flatpak() and shutil.which('flatpak-spawn'):
            comandos_xrandr.append(['flatpak-spawn', '--host', 'xrandr'])
        for comando in comandos_xrandr:
            try:
                result = subprocess.run(
                    comando, capture_output=True, text=True, timeout=5,
                    env=_ambiente_sem_appimage()
                )
                connected: list[MonitorInfo] = []
                for line in result.stdout.split('\n'):
                    if ' connected' in line and '+' in line:
                        parts = line.split()
                        primary = ' primary' in line
                        for p in parts:
                            if 'x' in p and '+' in p:
                                size_pos = p.split('+')
                                if len(size_pos) >= 3:
                                    size = size_pos[0].split('x')
                                    x, y = int(size_pos[1]), int(size_pos[2])
                                    w, h = int(size[0]), int(size[1])
                                    connected.append(
                                        MonitorInfo(x, y, w, h, parts[0], primary=primary)
                                    )
                                break
                if connected:
                    connected.sort(key=lambda m: (m.x, m.y))
                    _MONITORS_CACHE = (time.time(), connected)
                    log.info(f"✅ xrandr: {len(connected)} monitor(es) detectado(s)")
                    return connected
            except Exception as e:
                log.warning(f"⚠️ xrandr: {e}")

    # Método 3: tkinter + heurística de largura (apenas último recurso)
    try:
        root = tk.Tk(className="NavePro_monitor")
        root.withdraw()
        screen_width = root.winfo_screenwidth()
        screen_height = root.winfo_screenheight()
        root.destroy()

        if screen_width > 2500:
            half = screen_width // 2
            result = [
                MonitorInfo(0, 0, half, screen_height, "Monitor 1"),
                MonitorInfo(half, 0, screen_width - half, screen_height, "Monitor 2"),
            ]
            result.sort(key=lambda m: (m.x, m.y))
        else:
            result = [MonitorInfo(0, 0, screen_width, screen_height, "Monitor 1")]
        _MONITORS_CACHE = (time.time(), result)
        return result
    except Exception as e:
        log.warning(f"⚠️ tkinter fallback: {e}")

    # Fallback
    log.warning("⚠️ Usando fallback: dual-monitor 1920x1080")
    result = [
        MonitorInfo(0, 0, 1920, 1080, "Monitor 1"),
        MonitorInfo(1920, 0, 1920, 1080, "Monitor 2"),
    ]
    result.sort(key=lambda m: (m.x, m.y))
    _MONITORS_CACHE = (time.time(), result)
    return result


# ────────────────────────────────────────────────────────────────────
# ESCOLHA DO MONITOR (painel / telão)
# ────────────────────────────────────────────────────────────────────


def _escolher_monitor_painel(monitors: list[MonitorInfo]) -> MonitorInfo | None:
    """Monitor do painel do administrador: o primário do SO, ou o primeiro.

    É a mesma escolha de sempre — só que isolada, para que o telão possa
    garantir que não vai cair no mesmo monitor.
    """
    if not monitors:
        return None
    for m in monitors:
        if getattr(m, 'primary', False):
            return m
    # Nenhum primário informado: por convenção do SO o primeiro é o primário.
    return monitors[0]


def _escolher_monitor_telao(monitors: list[MonitorInfo]) -> MonitorInfo | None:
    """Escolhe em qual monitor o TELÃO abre.

    Regra: nunca o mesmo monitor do painel, senão as duas janelas se sobrepõem
    e o telão não cobre a segunda tela. O painel ocupa o primário (ver
    _escolher_monitor_painel), então o telão pega o primeiro que sobra.

    Importante para o caso em que a detecção do primário falha: antes, o telão
    caía em monitors[0] — exatamente o monitor do painel. Agora ele é sempre
    um monitor diferente, mesmo sem primário definido.

    Com o primário corretamente detectado (xrandr no Linux, screeninfo no
    Windows), o resultado é o primeiro não primário — idêntico ao
    comportamento anterior.
    """
    if not monitors:
        return None
    if len(monitors) == 1:
        return monitors[0]
    painel = _escolher_monitor_painel(monitors)
    for m in monitors:
        if m is not painel:
            return m
    return monitors[0]


def _monitor_por_indice(monitors: list[MonitorInfo],
                        indice) -> MonitorInfo | None:
    """Devolve o monitor pelo índice 1-based (como no config.json), ou None.

    Índices inválidos (fora da faixa, vazio, não numérico) devolvem ``None``
    para o chamador cair no padrão: o primário para a janela do operador e o
    não-primário para o telão. Aceita string numérica por robustez com configs
    editadas à mão.
    """
    if not monitors or indice is None:
        return None
    try:
        i = int(indice)
    except (TypeError, ValueError):
        return None
    if 1 <= i <= len(monitors):
        return monitors[i - 1]
    return None


def _indices_projecao_do_config(config) -> list[int]:
    """Índices (1-based) dos monitores de projeção salvos no config.json.

    Lê a lista ``monitores_projecao`` (todos os itens válidos, sem repetir e
    em ordem) e, para compatibilidade, aceita a chave antiga ``monitor``
    quando não houver lista. Devolve lista vazia quando não há escolha salva —
    aí vale o padrão do telão (o monitor não-primário).
    """
    if not isinstance(config, dict):
        return []
    indices: list[int] = []
    lista = config.get("monitores_projecao")
    if isinstance(lista, (list, tuple)):
        for item in lista:
            try:
                i = int(item)
            except (TypeError, ValueError):
                continue
            if i > 0 and i not in indices:
                indices.append(i)
    if indices:
        return indices
    antigo = config.get("monitor")
    if isinstance(antigo, int) and antigo > 0:
        return [antigo]
    return []


def _indice_projecao_do_config(config) -> int | None:
    """Índice (1-based) do PRIMEIRO monitor de projeção salvo (ou None).

    Mantido para os pontos que só precisam de um alvo único (ex.: posição do
    player de vídeo). A escolha completa (vários monitores) vem de
    :func:`_indices_projecao_do_config`.
    """
    indices = _indices_projecao_do_config(config)
    return indices[0] if indices else None
