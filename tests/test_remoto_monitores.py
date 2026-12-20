#!/usr/bin/env python3
"""Testes da configuração de monitores pelo controle remoto.

A API nova permite listar os monitores detectados (operador/projeção) e
salvar/aplicar a escolha, com as mesmas regras da janela do computador.
Os handlers são extraídos de navepro/ui/remoto.py via AST.
"""

import ast
import json
import os
import sys
import tempfile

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


_METODOS = ("_remoto_monitores_estado", "_remoto_monitores_configurar")
ns: dict = {"json": json, "log": log, "CONFIG_FILE": "/tmp/inexistente.json"}
for _nome in _METODOS:
    exec(compile(_extrair(_nome), f"<{_nome}>", "exec"), ns)  # noqa: S102


class FakeApp:
    def __init__(self):
        self.config_data = {}
        self.aplicadas = []
        self.erro_aplicar = None

    def aplicar_config_monitores_agora(self, op, proj):
        self.aplicadas.append((op, list(proj)))
        if self.erro_aplicar:
            raise self.erro_aplicar


def _ligar(fake):
    for nome in _METODOS:
        setattr(fake, nome, ns[nome].__get__(fake))
    return fake


_MONITORES = [
    MonitorInfo(0, 0, 1920, 1080, "DP-1", primary=True),
    MonitorInfo(1920, 0, 1920, 1080, "HDMI-1"),
    MonitorInfo(3840, 0, 1920, 1080, "HDMI-2"),
]
monitores_mod.get_monitors_config = lambda: list(_MONITORES)

# ── 1. Estado: detecta e usa os padrões ─────────────────────────────
fake = _ligar(FakeApp())
j = fake._remoto_monitores_estado()
checar("estado devolve ok e os 3 monitores", j["ok"] and len(j["monitores"]) == 3)
checar("padrão do operador é o primário (monitor 1)",
       j["monitor_operador"] == 1
       and j["monitores"][0]["operador"] is True)
checar("padrão da projeção é o primeiro não primário (monitor 2)",
       j["monitores_projecao"] == [2]
       and j["monitores"][1]["projecao"] is True)
checar("lista traz nome, resolução e posição",
       j["monitores"][1]["nome"] == "HDMI-1"
       and j["monitores"][1]["largura"] == 1920
       and j["monitores"][1]["altura"] == 1080
       and j["monitores"][1]["x"] == 1920
       and j["monitores"][1]["primario"] is False)

fake.config_data = {"monitor_operador": 2, "monitores_projecao": [3, 2]}
j = fake._remoto_monitores_estado()
checar("estado respeita a configuração salva",
       j["monitor_operador"] == 2
       and j["monitores_projecao"] == [3, 2]
       and j["monitores"][1]["operador"] is True
       and j["monitores"][2]["projecao"] is True)

# ── 2. Configurar: salva, aplica e normaliza ─────────────────────────
with tempfile.TemporaryDirectory() as pasta:
    ns["CONFIG_FILE"] = os.path.join(pasta, "config.json")
    fake = _ligar(FakeApp())
    fake.config_data = {"tema": "escuro", "monitor": 2}
    j = fake._remoto_monitores_configurar({
        "monitor_operador": "1",
        "monitores_projecao": [3, 2, 3, "2"],
    })
    checar("configurar devolve ok", j["ok"])
    checar("configurar aplica imediatamente",
           fake.aplicadas == [(1, [2, 3])])
    checar("configurar normaliza e ordena a projeção",
           j["monitores_projecao"] == [2, 3]
           and fake.config_data["monitores_projecao"] == [2, 3])
    checar("configurar mantém a chave antiga monitor coerente",
           fake.config_data["monitor"] == 2)
    checar("configurar preserva outras chaves do config",
           fake.config_data.get("tema") == "escuro")
    with open(ns["CONFIG_FILE"], encoding="utf-8") as f:
        salvo = json.load(f)
    checar("configurar grava o config.json",
           salvo.get("monitor_operador") == 1
           and salvo.get("monitores_projecao") == [2, 3]
           and salvo.get("monitor") == 2)

    # Campos ausentes preservam o que já estava salvo.
    fake = _ligar(FakeApp())
    fake.config_data = {"monitor_operador": 2, "monitores_projecao": [3]}
    j = fake._remoto_monitores_configurar({"monitor_operador": 3})
    checar("configurar só o operador preserva a projeção",
           j["ok"] and j["monitor_operador"] == 3
           and j["monitores_projecao"] == [3]
           and fake.aplicadas == [(3, [3])])
    checar("operador na projeção devolve aviso",
           "aviso" in j and "operador" in j["aviso"])

    # Entradas inválidas não salvam nem aplicam.
    for dados, desc in (
        ({"monitor_operador": 9}, "operador fora da faixa"),
        ({"monitor_operador": "x"}, "operador não numérico"),
        ({"monitores_projecao": []}, "projeção vazia"),
        ({"monitores_projecao": [0]}, "projeção fora da faixa"),
        ({"monitores_projecao": ["x"]}, "projeção não numérica"),
        ({"monitores_projecao": "x"}, "projeção string inválida"),
    ):
        fake = _ligar(FakeApp())
        fake.config_data = {"monitor_operador": 1, "monitores_projecao": [2]}
        j = fake._remoto_monitores_configurar(dados)
        checar(f"{desc} devolve erro",
               j.get("ok") is False and fake.aplicadas == []
               and fake.config_data.get("monitores_projecao") == [2])

    # Falha ao aplicar não desfaz o salvamento.
    fake = _ligar(FakeApp())
    fake.erro_aplicar = RuntimeError("falha simulada")
    j = fake._remoto_monitores_configurar({
        "monitor_operador": 1, "monitores_projecao": [3]})
    checar("falha ao aplicar informa aplicado=False",
           j["ok"] and j["aplicado"] is False
           and fake.config_data["monitores_projecao"] == [3])

# ── 3. Rotas e despacho ──────────────────────────────────────────────
checar("GET /api/remoto/monitores mapeado",
       "('monitores_estado', {})" in _SRV)
checar("POST /api/remoto/monitores/configurar mapeado",
       "'/api/remoto/monitores/configurar': 'monitores_configurar'" in _SRV)
checar("despacho registra monitores_estado e monitores_configurar",
       "'monitores_estado': lambda d:" in _SRC
       and "'monitores_configurar': lambda d:" in _SRC)

# ── 4. Página do celular ─────────────────────────────────────────────
checar("página tem a aba Monitores",
       'data-aba="monitores"' in _WEB and 'id="aba-monitores"' in _WEB)
checar("página tem os controles de monitores",
       'id="monitores_lista"' in _WEB
       and 'id="monitores_aviso"' in _WEB
       and "function carregarMonitores()" in _WEB
       and "function monitoresSalvar()" in _WEB)
checar("página usa as rotas de monitores",
       "/api/remoto/monitores" in _WEB
       and "/api/remoto/monitores/configurar" in _WEB)
checar("página tem relógio individual por monitor",
       'id="relogio_monitores"' in _WEB
       and "function relogioMostrarMonitores" in _WEB
       and "function relogioAlternarMonitor" in _WEB
       and "alternar_relogio_monitor" in _WEB)

print("\n" + ("TODOS OS CASOS PASSARAM" if not falhas else f"FALHAS: {falhas}"))
sys.exit(1 if falhas else 0)
