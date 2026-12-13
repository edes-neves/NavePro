#!/usr/bin/env python3
"""Testes da configuração de monitores (operador e projeção) com 3 telas.

Trava o que sustenta o recurso "Configurar Monitores":

1. `_monitor_por_indice` traduz o índice 1-based do config.json no monitor
   certo, tolerando índices inválidos (cai no padrão).
2. `_indice_projecao_do_config` lê a lista nova `monitores_projecao` (1º item
   válido) e ainda aceita a chave antiga `monitor`.
3. O telão e o player de vídeo honram o índice escolhido; sem escolha,
   continuam usando a regra de sempre (monitor não-primário).
4. O menu Configurações oferece "Configurar Monitores".
"""

import os
import sys

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
sys.path.insert(0, RAIZ)

from navepro.core.monitores import (  # noqa: E402
    MonitorInfo,
    _escolher_monitor_painel,
    _escolher_monitor_telao,
    _indice_projecao_do_config,
    _monitor_por_indice,
)


def _src(rel: str) -> str:
    with open(os.path.join(RAIZ, rel), encoding="utf-8") as f:
        return f.read()


falhas = 0


def checar(desc, cond):
    global falhas
    print(f"{'?' if cond else 'X'} {desc}")
    if not cond:
        falhas += 1


# ── 1. Índice -> monitor (3 telas) ───────────────────────────────────
mons = [
    MonitorInfo(0, 0, 1920, 1080, "DP-1", primary=True),
    MonitorInfo(1920, 0, 1920, 1080, "HDMI-1"),
    MonitorInfo(3840, 0, 1280, 720, "HDMI-2"),
]
checar("índice 1 -> primeiro monitor", _monitor_por_indice(mons, 1).name == "DP-1")
checar("índice 2 -> segundo monitor", _monitor_por_indice(mons, 2).name == "HDMI-1")
checar("índice 3 -> terceiro monitor", _monitor_por_indice(mons, 3).name == "HDMI-2")
checar("índice 0 é inválido", _monitor_por_indice(mons, 0) is None)
checar("índice 4 é inválido", _monitor_por_indice(mons, 4) is None)
checar("índice não numérico é inválido", _monitor_por_indice(mons, "x") is None)
checar("índice None é inválido", _monitor_por_indice(mons, None) is None)
checar("lista vazia não quebra", _monitor_por_indice([], 1) is None)

# ── 2. Config de projeção ────────────────────────────────────────────
checar("lista [3] -> 3", _indice_projecao_do_config(
    {"monitores_projecao": [3]}) == 3)
checar("lista [2, 3] -> usa o 1º (2)", _indice_projecao_do_config(
    {"monitores_projecao": [2, 3]}) == 2)
checar("lista com item inválido -> ignora", _indice_projecao_do_config(
    {"monitores_projecao": ["x", 3]}) == 3)
checar("chave antiga 'monitor' ainda vale", _indice_projecao_do_config(
    {"monitor": 2}) == 2)
checar("config vazia -> None", _indice_projecao_do_config({}) is None)
checar("lista inválida cai na chave antiga", _indice_projecao_do_config(
    {"monitores_projecao": ["x"], "monitor": 3}) == 3)
checar("config não-dict -> None", _indice_projecao_do_config(None) is None)

# ── 3. Padrões preservados (sem config) ──────────────────────────────
checar("padrão do painel = primário",
       _escolher_monitor_painel(mons).name == "DP-1")
checar("padrão do telão = 1º não-primário",
       _escolher_monitor_telao(mons).name == "HDMI-1")
checar("projeção configurada no 3º é respeitada",
       _monitor_por_indice(
           mons, _indice_projecao_do_config({"monitores_projecao": [3]})
       ).name == "HDMI-2")

# ── 4. Fiação no código (telão, player, painel, menu) ────────────────
_src_telao = _src("navepro/core/telao.py")
checar("TelaoWindow honra monitor_index",
       "_monitor_por_indice(monitors, monitor_index)" in _src_telao)
checar("TelaoWindow importa o helper",
       "_monitor_por_indice," in _src_telao)
_src_player = _src("navepro/core/mediaplayer.py")
checar("MediaPlayer passa o índice ao (re)criar o telão",
       "TelaoWindow(self.monitor_index)" in _src_player)
_src_app = _src("NavePro.py")
checar("operador usa 'monitor_operador' do config",
       '"monitor_operador"' in _src_app
       and "_monitor_por_indice(" in _src_app)
checar("projeção usa _indice_projecao_do_config",
       "_indice_projecao_do_config(" in _src_app)
checar("existe a janela Configurar Monitores",
       "def abrir_config_monitores_dialogo" in _src_app)
checar("a janela salva monitor_operador e monitores_projecao",
       '"monitor_operador"' in _src_app
       and '"monitores_projecao"' in _src_app)
_src_painel = _src("navepro/ui/painel.py")
checar("menu Configurações tem 'Configurar Monitores'",
       "Configurar Monitores" in _src_painel
       and "abrir_config_monitores_dialogo" in _src_painel)
checar("a seleção de monitores é reutilizável (NavePro)",
       "_construir_selecao_monitores" in _src_app)
_src_relogio = _src("navepro/ui/config_relogio.py")
checar("a janela Configurar Relógio tem a aba '🖥️ Monitores'",
       "🖥️ Monitores" in _src_relogio
       and "_construir_selecao_monitores" in _src_relogio)

print("OK" if not falhas else f"\n{falhas} falha(s)")
sys.exit(1 if falhas else 0)
