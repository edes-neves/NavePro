"""Regressão: ocultar/mostrar o relógio individualmente por monitor.

A opção global continua afetando todos os telões; a nova opção individual
altera somente o monitor escolhido, sem tocar nos demais.
"""
import ast
import datetime
import os
import sys
import tkinter as tk
import types

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
sys.path.insert(0, RAIZ)

from navepro.core.telao import TelaoWindow
from navepro.core.telao_grupo import TelaoGrupo

falhas = []


def check(nome, cond, extra=""):
    print(f"{'OK ' if cond else 'FALHA'} {nome}"
          f"{(' -> ' + str(extra)) if extra else ''}")
    if not cond:
        falhas.append(nome)


# ── 1) TelaoWindow: método individual só age no monitor certo ─────────
class _TelaoStub:
    def __init__(self, indice):
        self._monitor_indice = indice
        self.oculto = None
        self.chamadas = []
        self.mostrando_relogio = True
        self.mostrar = []

    def definir_relogio_oculto(self, oculto):
        self.oculto = bool(oculto)
        self.chamadas.append(bool(oculto))

    def mostrar_relogio(self, hora, temp=""):
        self.mostrar.append((hora, temp))


t2 = _TelaoStub(2)
check("individual: monitor 2 aceita o ajuste",
      TelaoWindow.definir_relogio_oculto_no_monitor(t2, 2, True) is True
      and t2.oculto is True and t2.chamadas == [True])
check("individual: outro índice não altera o telão",
      TelaoWindow.definir_relogio_oculto_no_monitor(t2, 3, False) is False
      and t2.oculto is True and t2.chamadas == [True])
check("individual: índice inválido não quebra",
      TelaoWindow.definir_relogio_oculto_no_monitor(t2, "x", True) is False
      and t2.oculto is True)

# ── 2) TelaoGrupo: individual versus global ───────────────────────────
p = _TelaoStub(2)
e = _TelaoStub(3)
g = TelaoGrupo([p, e])
check("grupo: oculta só o monitor 3",
      g.definir_relogio_oculto_no_monitor(3, True) is True
      and p.oculto is None and e.oculto is True)
check("grupo: monitor inexistente não altera ninguém",
      g.definir_relogio_oculto_no_monitor(9, True) is False
      and p.oculto is None and e.oculto is True)
g.definir_relogio_oculto(True)
check("grupo: chamada global continua afetando todos",
      p.oculto is True and e.oculto is True)
g.definir_relogio_oculto_no_monitor(2, False)
check("grupo: mostrar um monitor mantém o outro oculto",
      p.oculto is False and e.oculto is True)

# ── 3) App: estado por monitor, global e reaplicação ──────────────────
_src_app = open(os.path.join(RAIZ, "NavePro.py"), encoding="utf-8").read()
_tree = ast.parse(_src_app)
_nos = {n.name: n for n in ast.walk(_tree) if isinstance(n, ast.FunctionDef)}
_METODOS = (
    "_indices_relogio_projecao",
    "_relogio_oculto_do_monitor",
    "_aplicar_relogio_oculto_por_monitor",
    "alternar_relogio_telao",
    "alternar_relogio_monitor",
    "_atualizar_botoes_relogio_por_monitor",
    "_atualizar_botao_relogio_telao",
)
_ns = {
    "datetime": datetime,
    "tk": tk,
    "get_monitors_config": lambda: [],
    "log": types.SimpleNamespace(exception=lambda *a, **k: None),
}
for _nome in _METODOS:
    exec(compile(ast.get_source_segment(_src_app, _nos[_nome]),
                 f"<{_nome}>", "exec"), _ns)


class _PlayerFake:
    def __init__(self, telao):
        self.telao = telao

    def mostrar_relogio(self, hora, temp=""):
        self.telao.mostrar_relogio(hora, temp)


class _AppFake:
    def __init__(self, grupo):
        self.player = _PlayerFake(grupo)
        self._relogio_oculto_telao = False
        self._relogio_oculto_por_monitor = {2: False, 3: False}
        self._temperatura_oculta_telao = False
        self.temperatura_atual = "25°C"
        self.monitor_index = 2
        self.monitores_projecao = [2, 3]
        self._ultima_hora_telao = None
        self._btn_relogio_telao = None
        self._botoes_relogio_por_monitor = {}

    def _temperatura_valida(self):
        return True


p2 = _TelaoStub(2)
e3 = _TelaoStub(3)
p2.oculto = False
e3.oculto = False
grupo = TelaoGrupo([p2, e3])
app = _AppFake(grupo)
for _nome in _METODOS:
    setattr(app, _nome, _ns[_nome].__get__(app))

check("app: lista os monitores dos telões ativos",
      app._indices_relogio_projecao() == [2, 3],
      app._indices_relogio_projecao())
app.alternar_relogio_monitor(3)
check("app: oculta somente o monitor 3",
      p2.oculto is False and e3.oculto is True
      and app._relogio_oculto_do_monitor(2) is False
      and app._relogio_oculto_do_monitor(3) is True
      and app._relogio_oculto_telao is False)
app.alternar_relogio_monitor(2)
check("app: com os dois ocultos o estado global fica verdadeiro",
      p2.oculto is True and e3.oculto is True
      and app._relogio_oculto_telao is True)
app.alternar_relogio_telao()
check("app: botão global continua mostrando os dois",
      p2.oculto is False and e3.oculto is False
      and app._relogio_oculto_telao is False
      and app._relogio_oculto_do_monitor(2) is False
      and app._relogio_oculto_do_monitor(3) is False)
app.alternar_relogio_telao()
check("app: botão global continua ocultando os dois",
      p2.oculto is True and e3.oculto is True
      and app._relogio_oculto_telao is True)
app.alternar_relogio_monitor(2)
app.alternar_relogio_monitor(2)  # volta a ocultar
app.alternar_relogio_telao()
check("app: estado global falso mostra todos de novo",
      p2.oculto is False and e3.oculto is False
      and app._relogio_oculto_telao is False)

# Reaplicação depois de recriar o telão (ex.: mudar monitores)
app._relogio_oculto_por_monitor = {2: False, 3: True}
app._relogio_oculto_telao = False
p_novo = _TelaoStub(2)
e_novo = _TelaoStub(3)
grupo_novo = TelaoGrupo([p_novo, e_novo])
app.player = _PlayerFake(grupo_novo)
app._aplicar_relogio_oculto_por_monitor(grupo_novo)
check("app: escolha individual sobrevive à recriação do telão",
      p_novo.oculto is False and e_novo.oculto is True)

# ── 4) Interface: seção individual na aba Relógio ─────────────────────
_src_ui = open(os.path.join(RAIZ, "navepro", "ui", "config_relogio.py"),
               encoding="utf-8").read()
check("configuração tem botões individuais por monitor",
      "Ocultar o relógio somente em um monitor (individual)" in _src_ui
      and "_botoes_relogio_por_monitor" in _src_ui
      and "alternar_relogio_monitor" in _src_ui)
check("configuração mantém o botão global existente",
      "_btn_relogio_telao" in _src_ui
      and "alternar_relogio_telao" in _src_ui)

print("\n" + ("TODOS OS CASOS PASSARAM" if not falhas
              else f"FALHAS: {falhas}"))
sys.exit(1 if falhas else 0)
