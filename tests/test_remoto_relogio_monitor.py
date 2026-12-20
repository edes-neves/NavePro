#!/usr/bin/env python3
"""Testes do ocultar/mostrar relógio somente em um monitor pelo controle remoto.

O estado do relógio passa a listar os monitores de projeção ativos com o
estado individual de cada um; a ação `alternar_relogio_monitor` afeta apenas
o monitor indicado, preservando os demais e o botão global existente.
"""

import ast
import os
import sys
import time

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
sys.path.insert(0, RAIZ)
sys.path.insert(0, _AQUI)

from fixture_log import log  # noqa: E402
from navepro.core import monitores as monitores_mod  # noqa: E402
from navepro.core.monitores import MonitorInfo  # noqa: E402

_SRC = open(os.path.join(RAIZ, "navepro", "ui", "remoto.py"),
            encoding="utf-8").read()
_TREE = ast.parse(_SRC)
_SRV = open(os.path.join(RAIZ, "navepro", "core", "servidor_http.py"),
            encoding="utf-8").read()
_WEB = open(os.path.join(RAIZ, "navepro", "remoto_web.py"),
            encoding="utf-8").read()

falhas = 0


def checar(desc, cond, extra=""):
    global falhas
    print(f"{'OK ' if cond else 'X  '} {desc}{(' -> ' + extra) if extra else ''}")
    if not cond:
        falhas += 1


def _extrair(nome: str) -> str:
    for no in _TREE.body:
        if isinstance(no, ast.ClassDef):
            for m in no.body:
                if isinstance(m, ast.FunctionDef) and m.name == nome:
                    return ast.get_source_segment(_SRC, m)
    raise AssertionError(f"{nome} não encontrada em remoto.py")


_METODOS = (
    "_relogio_padrao",
    "_bool_remoto",
    "_remoto_relogio_estado",
    "_remoto_relogio_alternar_monitor",
    "_remoto_relogio",
)
ns: dict = {"time": time}
for _nome in _METODOS:
    exec(compile(_extrair(_nome), f"<{_nome}>", "exec"), ns)  # noqa: S102


class FakeTelao:
    def __init__(self):
        self._relogio_cfg = {
            "cor_hora": "#F5BE08", "cor_temp": "#F5BE08",
            "cor_fundo": "#000000", "fator_hora": 1.0, "fator_temp": 1.0,
            "espacamento": 1.0, "fundo_opaco": False, "fundo_imagem": "",
        }
        self.mostrando_relogio = True
        self._em_slides = False
        self._monitor_indice = 2
        self.oculto_por_monitor = {}

    def definir_relogio_oculto_no_monitor(self, indice, oculto):
        self.oculto_por_monitor[int(indice)] = bool(oculto)


class FakePlayer:
    def __init__(self):
        self.telao = FakeTelao()


class FakeApp:
    def __init__(self):
        self.player = FakePlayer()
        self.config_data = {}
        self.temperatura_atual = "25°C"
        self._relogio_oculto_telao = False
        self._relogio_oculto_por_monitor = {2: False, 3: False}
        self._temperatura_oculta_telao = False
        self.monitores_projecao = [2, 3]
        self.monitor_index = 2
        self.chamadas = []

    def _indices_relogio_projecao(self):
        return [2, 3]

    def _relogio_oculto_do_monitor(self, indice):
        return bool(self._relogio_oculto_por_monitor.get(
            int(indice), self._relogio_oculto_telao))

    def alternar_relogio_monitor(self, indice):
        indice = int(indice)
        self.chamadas.append(("alternar_relogio_monitor", indice))
        novo = not self._relogio_oculto_do_monitor(indice)
        self._relogio_oculto_por_monitor[indice] = novo
        self.player.telao.definir_relogio_oculto_no_monitor(indice, novo)
        self._relogio_oculto_telao = all(
            self._relogio_oculto_do_monitor(i)
            for i in self._indices_relogio_projecao())

    def _temperatura_valida(self):
        return True


def _ligar(fake):
    for nome in ("_relogio_padrao", "_bool_remoto"):
        setattr(fake, nome, ns[nome])
    for nome in ("_remoto_relogio_estado",
                 "_remoto_relogio_alternar_monitor",
                 "_remoto_relogio"):
        setattr(fake, nome, ns[nome].__get__(fake))
    return fake


monitores_mod.get_monitors_config = lambda: [
    MonitorInfo(0, 0, 1920, 1080, "DP-1", primary=True),
    MonitorInfo(1920, 0, 1920, 1080, "HDMI-1"),
    MonitorInfo(3840, 0, 1920, 1080, "HDMI-2"),
]

# ── 1. Estado lista os monitores de projeção com estado individual ──
fake = _ligar(FakeApp())
j = fake._remoto_relogio_estado()
checar("estado mantém as chaves antigas",
       j["ok"] and j["oculto"] is False
       and j["temperatura_oculta"] is False
       and j["modo"] == "relogio")
checar("estado lista os monitores de projeção ativos",
       [m["indice"] for m in j["monitores"]] == [2, 3])
checar("estado traz nome/resolução e oculto por monitor",
       j["monitores"][0]["nome"] == "Monitor 2 (HDMI-1, 1920x1080)"
       and j["monitores"][0]["oculto"] is False
       and j["monitores"][1]["oculto"] is False)

# ── 2. Alternar somente um monitor ──────────────────────────────────
fake._relogio_oculto_por_monitor = {2: False, 3: False}
j = fake._remoto_relogio_alternar_monitor(
    {"indice_monitor": 3, "oculto": True})
checar("ocultar monitor 3 mantém o 2 visível",
       fake._relogio_oculto_por_monitor == {2: False, 3: True}
       and fake._relogio_oculto_telao is False
       and j["monitores"][0]["oculto"] is False
       and j["monitores"][1]["oculto"] is True)
checar("aplicou somente no telão do monitor 3",
       fake.player.telao.oculto_por_monitor == {3: True})

fake._remoto_relogio_alternar_monitor({"indice_monitor": 3, "oculto": True})
checar("pedir o mesmo estado não alterna de novo",
       len([c for c in fake.chamadas
            if c == ("alternar_relogio_monitor", 3)]) == 1)

j = fake._remoto_relogio_alternar_monitor(
    {"indice_monitor": 2, "oculto": True})
checar("ocultar o monitor 2 deixa o estado global oculto",
       j["oculto"] is True
       and j["monitores"][0]["oculto"] is True
       and j["monitores"][1]["oculto"] is True)

j = fake._remoto_relogio_alternar_monitor(
    {"indice_monitor": 3, "oculto": False})
checar("mostrar só o monitor 3 mantém o 2 oculto",
       j["oculto"] is False
       and j["monitores"][0]["oculto"] is True
       and j["monitores"][1]["oculto"] is False)

j = fake._remoto_relogio_alternar_monitor({"indice_monitor": 2})
checar("sem oculto explícito alterna o monitor indicado",
       j["monitores"][0]["oculto"] is False
       and j["monitores"][1]["oculto"] is False
       and j["oculto"] is False)

# ── 3. Entradas inválidas ───────────────────────────────────────────
fake = _ligar(FakeApp())
antes = dict(fake._relogio_oculto_por_monitor)
j = fake._remoto_relogio_alternar_monitor({"indice_monitor": 9, "oculto": True})
checar("monitor fora da projeção devolve erro e não altera",
       j.get("ok") is False and fake._relogio_oculto_por_monitor == antes)
j = fake._remoto_relogio_alternar_monitor({"indice_monitor": "x"})
checar("índice inválido devolve erro",
       j.get("ok") is False and fake._relogio_oculto_por_monitor == antes)
fake._indices_relogio_projecao = lambda: []
fake.monitores_projecao = []
j = fake._remoto_relogio_alternar_monitor({"indice_monitor": 2})
checar("sem monitores de projeção devolve erro", j.get("ok") is False)

# ── 4. Despacho ─────────────────────────────────────────────────────
fake = _ligar(FakeApp())
j = fake._remoto_relogio(
    {"acao": "alternar_relogio_monitor", "indice_monitor": 3, "oculto": True})
checar("despacho da ação individual funciona",
       j["ok"] and fake._relogio_oculto_por_monitor[3] is True)

# ── 5. Página e servidor ────────────────────────────────────────────
checar("página tem a seção de relógio por monitor",
       'id="relogio_monitores"' in _WEB
       and "function relogioMostrarMonitores" in _WEB
       and "function relogioAlternarMonitor" in _WEB)
checar("página envia a ação individual para /api/remoto/relogio",
       "relogioAcao('alternar_relogio_monitor'" in _WEB
       and "indice_monitor: indice" in _WEB)
checar("servidor mantém POST /api/remoto/relogio",
       "'/api/remoto/relogio': 'relogio'" in _SRV)
checar("despacho registra relogio e relogio_estado",
       "'relogio': lambda d:" in _SRC
       and "'relogio_estado': lambda d:" in _SRC)

print("\n" + ("TODOS OS CASOS PASSARAM" if not falhas else f"FALHAS: {falhas}"))
sys.exit(1 if falhas else 0)
