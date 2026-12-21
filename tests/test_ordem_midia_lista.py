#!/usr/bin/env python3
"""Editor da Ordem: prévia de mídia lista TODOS os resultados da busca."""

import ast
import os
import sys
import types

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
sys.path.insert(0, RAIZ)

from navepro.core.textos import _numero_do_titulo  # noqa: E402

_MOD = os.path.join(RAIZ, "navepro", "ui", "janela_ordem_servico.py")
_SRC = open(_MOD, encoding="utf-8").read()
_TREE = ast.parse(_SRC)
_JANELA = next(
    no for no in ast.walk(_TREE)
    if isinstance(no, ast.FunctionDef) and no.name == "janela_ordem_servico")
_FUNCS = {
    no.name: no for no in ast.walk(_JANELA)
    if isinstance(no, ast.FunctionDef)
}

falhas = []


def check(nome, cond, extra=""):
    print(f"{'OK ' if cond else 'FALHA'} {nome}"
          f"{(' -> ' + str(extra)) if extra else ''}")
    if not cond:
        falhas.append(nome)


def _carregar_ns(ns, *nomes):
    for nome in nomes:
        trecho = ast.get_source_segment(_SRC, _FUNCS[nome])
        exec(compile(ast.parse(trecho), f"<{nome}>", "exec"), ns)  # noqa: S102
    return ns


class _Var:
    def __init__(self, valor):
        self.valor = valor

    def get(self):
        return self.valor


class _Preview:
    def __init__(self):
        self.texto = ""
        self.estado = "disabled"
        self.tags = {}
        self.tagcfg = {}
        self.raised = []
        self.binds = {}
        self.index_retorno = "1.0"

    def config(self, **kw):
        if "state" in kw:
            self.estado = kw["state"]

    def delete(self, _ini, _fim):
        self.texto = ""

    def insert(self, _idx, texto):
        self.texto += texto

    def tag_delete(self, tag):
        self.tags.pop(tag, None)

    def tag_add(self, tag, ini, fim):
        self.tags.setdefault(tag, []).append((ini, fim))

    def tag_remove(self, tag, _ini, _fim):
        self.tags[tag] = []

    def tag_configure(self, tag, **kw):
        self.tagcfg[tag] = kw

    def tag_bind(self, tag, seq, func):
        self.binds[(tag, seq)] = func

    def bind(self, seq, func):
        self.binds[seq] = func

    def tag_raise(self, tag):
        self.raised.append(tag)

    def index(self, _spec):
        return self.index_retorno


_TK = types.SimpleNamespace(END="end", TclError=Exception)

_ROWS = [
    {"id": 7, "nome_exibicao": "Jesus Exaltado",
     "nome_original": "jesus1.mp4", "tipo": "video"},
    {"id": 8, "nome_exibicao": "8. Jesus é Bom",
     "nome_original": "jesus2.mp4", "tipo": "video"},
    {"id": 9, "nome_exibicao": "Cristo",
     "nome_original": "jesus_cristo.mp4", "tipo": "video"},
]


def _montar_ns(termo, tipo):
    preview = _Preview()
    chamadas = []

    def buscar(t, tipo="video"):
        chamadas.append((t, tipo))
        if t == "nada":
            return []
        return list(_ROWS)

    ns = {
        "os": os,
        "tk": _TK,
        "_numero_do_titulo": _numero_do_titulo,
        "midia_num_var": _Var(termo),
        "tipo_var": _Var(tipo),
        "preview_midia": preview,
        "_buscar_midia_por_termo": buscar,
        "_estado_midia": {"rows": [], "selecionado": None, "id": None,
                          "manual": False},
        "_estado_prev_midia": {"timer": None},
        "add_win": types.SimpleNamespace(after_cancel=lambda _t: None),
    }
    _carregar_ns(
        ns, "_rotulo_midia", "_selecionar_resultado_midia",
        "_ao_clicar_resultado_midia", "_resultados_midia", "_resolver_midia",
        "_mostrar_preview_midia", "_atualizar_preview_midia")
    ns["_preview"] = preview
    ns["_chamadas"] = chamadas
    return ns


# ── 1) Prévia lista todas as mídias encontradas ─────────────────────
ns = _montar_ns("jesus", "video")
ns["_atualizar_preview_midia"]()
texto = ns["_preview"].texto
linhas = texto.splitlines()
check("prévia lista os três resultados (não só o primeiro)",
      len(linhas) == 3
      and linhas[0] == "7. Jesus Exaltado"
      and linhas[1] == "8. Jesus é Bom"
      and linhas[2] == "9. Cristo", linhas)
check("busca usou o termo e o tipo selecionado",
      ns["_chamadas"] == [("jesus", "video")], ns["_chamadas"])
check("primeiro item já aparece marcado ao listar",
      ns["_estado_midia"]["selecionado"] == 0
      and ns["_estado_midia"]["id"] == 7
      and ("midia_resultado_sel", [("1.0", "1.end")])
      in ns["_preview"].tags.items()
      and ns["_preview"].tagcfg.get("midia_resultado_sel", {}).get(
          "background") == "#1f6feb",
      (ns["_estado_midia"], ns["_preview"].tagcfg))
check("linhas de resultado ficam clicáveis (bind + cursor)",
      "<Button-1>" in ns["_preview"].binds
      and len(ns["_preview"].tags.get("midia_resultado", [])) == 3,
      (ns["_preview"].binds, ns["_preview"].tags))

# ── 2) Clicar seleciona o item e o salvamento usa o escolhido ───────
res_antes = ns["_resolver_midia"]()
check("sem clique, resolver usa o primeiro resultado",
      res_antes[0] is True and res_antes[2] == "7. Jesus Exaltado"
      and res_antes[3] == 7, res_antes)
ns["_preview"].index_retorno = "2.0"  # segunda linha da lista
ns["_ao_clicar_resultado_midia"](
    types.SimpleNamespace(x=10, y=30))
res = ns["_resolver_midia"]()
check("clique seleciona a segunda linha e resolver devolve o id dela",
      ns["_estado_midia"]["selecionado"] == 1
      and ns["_estado_midia"]["id"] == 8
      and res[0] is True and res[2] == "8. Jesus é Bom" and res[3] == 8
      and ("2.0", "2.end") in ns["_preview"].tags["midia_resultado_sel"],
      (ns["_estado_midia"], res, ns["_preview"].tags))

# ── 3) Tipo "Áudio" busca áudios ────────────────────────────────────
ns_audio = _montar_ns("jesus", "audio")
ns_audio["_atualizar_preview_midia"]()
check("tipo áudio passa tipo=audio na busca",
      ns_audio["_chamadas"] == [("jesus", "audio")]
      and len(ns_audio["_preview"].texto.splitlines()) == 3,
      ns_audio["_chamadas"])

# ── 4) Sem resultado mostra o aviso de sempre ───────────────────────
ns_vazio = _montar_ns("nada", "video")
ns_vazio["_atualizar_preview_midia"]()
check("sem resultado mantém a mensagem de aviso",
      "Nenhum vídeo/música encontrado" in ns_vazio["_preview"].texto
      and '"nada"' in ns_vazio["_preview"].texto,
      ns_vazio["_preview"].texto)

# ── 5) Tamanhos dos campos pedidos ──────────────────────────────────
trecho_entry = _SRC.split("entry_midia_num = tk.Entry")[1].split(
    "entry_midia_num.pack")[0]
check("campo Nº ou nome ficou 5x mais largo (width=40)",
      "width=40" in trecho_entry, trecho_entry)
trecho_preview = _SRC.split("preview_midia = tk.Text")[1].split(
    "preview_midia.pack")[0]
check("campo de resultados ficou 2x mais alto (height=6)",
      "height=6" in trecho_preview, trecho_preview)

print("OK" if not falhas else f"\n{len(falhas)} falha(s)")
sys.exit(1 if falhas else 0)
