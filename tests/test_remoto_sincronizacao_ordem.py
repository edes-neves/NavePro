#!/usr/bin/env python3
"""Sincronização da Ordem de Projeção com o controle remoto.

Cobre dois pontos que faziam o item criado pelo celular não funcionar no PC:

1. o item novo (add/editar/apagar/mover) precisa entrar na hora na cópia em
   memória da janela aberta no computador — senão ele não aparece e o
   próximo salvamento da janela apaga a alteração feita no celular;
2. a execução de um item com vídeo do YouTube baixa antes de tocar; a ação
   remota precisa de um prazo compatível (não os 5 s das ações rápidas).
"""

import ast
import os
import sys
import types

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

falhas = 0


def checar(desc, cond, extra=""):
    global falhas
    print(f"{'OK ' if cond else 'X  '} {desc}{(' -> ' + extra) if extra else ''}")
    if not cond:
        falhas += 1


# ── 1) Estrutura de itens criada no celular entra na janela do PC ────
_src_janela = open(os.path.join(RAIZ, "navepro", "ui",
                                "janela_ordem_servico.py"),
                   encoding="utf-8").read()
_arvore_janela = ast.parse(_src_janela)
_janela_fn = next(
    no for no in ast.walk(_arvore_janela)
    if isinstance(no, ast.FunctionDef) and no.name == "janela_ordem_servico")
_funcs = {no.name: no for no in ast.walk(_janela_fn)
          if isinstance(no, ast.FunctionDef)}

ns = {}
for nome in ("_assinatura_itens", "_sincronizar_itens_do_disco"):
    codigo = ast.get_source_segment(_src_janela, _funcs[nome])
    exec(compile(ast.parse(codigo), f"<{nome}>", "exec"), ns)  # noqa: S102

disco = {
    "servicos": [{
        "id": 7, "nome": "Culto", "itens": [
            {"id": 1, "tipo": "hino", "titulo_custom": "Hino",
             "letra_snapshot": "x", "reproduzido": True},
            {"id": 2, "tipo": "youtube", "titulo_custom": "Vídeo",
             "youtube_url": "https://youtu.be/abc123"},
        ]}],
    "_proximo_id_item": 3,
}
dados = {
    "servicos": [{
        "id": 7, "nome": "Culto", "itens": [
            {"id": 1, "tipo": "hino", "titulo_custom": "Hino",
             "letra_snapshot": "x", "reproduzido": False},
        ]}],
    "_proximo_id_item": 2,
}
recarregou = []
ns.update({
    "_carregar_servicos_json": lambda: disco,
    "dados": dados,
    "servico_selecionado_id": [7],
    "_marcacoes_pendentes": {(7, "1"): (False, True)},
    "_carregar_itens": lambda: recarregou.append(True),
    "_sincronizar_opcao_marcar": lambda disco: None,
})
mudou = ns["_sincronizar_itens_do_disco"]()
itens = dados["servicos"][0]["itens"]
checar("item criado no celular aparece na janela do PC",
       [it.get("id") for it in itens] == [1, 2], repr(itens))
checar("janela recarrega os cartões do serviço atual", mudou and recarregou)
checar("próximo id de item acompanha o celular (sem id repetido)",
       dados.get("_proximo_id_item") == 3, str(dados.get("_proximo_id_item")))
checar("marcação ainda pendente no PC não é desfeita",
       itens[0].get("reproduzido") is False, repr(itens[0]))

# Sem mudança de estrutura, não remonta a lista à toa.
recarregou.clear()
mudou = ns["_sincronizar_itens_do_disco"]()
checar("sem mudança não recarrega os cartões",
       not mudou and not recarregou, repr((mudou, recarregou)))

# ── 2) O item remoto avisa a janela depois de salvar ─────────────────
_src_remoto = open(os.path.join(RAIZ, "navepro", "ui", "remoto.py"),
                   encoding="utf-8").read()
_arvore_remoto = ast.parse(_src_remoto)
_handler_src = None
for no in ast.walk(_arvore_remoto):
    if isinstance(no, ast.ClassDef) and no.name == "ControleRemotoMixin":
        for m in no.body:
            if isinstance(m, ast.FunctionDef) and m.name == "_remoto_servico_item":
                _handler_src = ast.get_source_segment(_src_remoto, m)
if _handler_src is None:
    raise AssertionError("ControleRemotoMixin._remoto_servico_item não encontrada")

def _servicos_json():
    return {
        "servicos": [{"id": 7, "nome": "Culto", "itens": [
            {"id": 1, "tipo": "hino", "titulo_custom": "Hino"}]}],
        "_proximo_id_item": 2}


ns_remoto = {
    "_carregar_servicos_json": _servicos_json,
    "_salvar_servicos_json": lambda _dados: True,
    "modo_demonstracao": lambda: False,
    "LIMITE_DEMO_ITENS_PROJECAO": 3,
    "marcar_item_servico": lambda *a, **k: True,
}
exec(compile(ast.parse(_handler_src), "<_remoto_servico_item>", "exec"),
     ns_remoto)  # noqa: S102
_handler = ns_remoto["_remoto_servico_item"]


class _Fake:
    def __init__(self):
        self.avisos = 0

    def _remoto_resolver_item(self, _dados):
        return True, "", {"tipo": "youtube", "titulo_custom": "Vídeo",
                          "youtube_url": "https://youtu.be/abc123"}

    def _avisar_ordem_servico(self):
        self.avisos += 1


fake = _Fake()
r = _handler(fake, {"operacao": "add", "servico": 7, "tipo": "youtube"})
checar("add remoto salva e avisa a janela da Ordem de Projeção",
       r.get("ok") and fake.avisos == 1, repr((r, fake.avisos)))

fake = _Fake()
r = _handler(fake, {"operacao": "marcar", "servico": 7, "id": 1,
                    "reproduzido": True})
checar("marcação remota também atualiza a janela na hora",
       r.get("ok") and fake.avisos == 1, repr((r, fake.avisos)))

# ── 2b) "Desmarcar todos" na janela do PC ────────────────────────────
class _Var:
    def __init__(self, valor=False):
        self.valor = valor

    def get(self):
        return self.valor


rotulos = []
limpou = []
ns_toggle = {
    "marcar_reproduzidos_var": _Var(False),
    "dados": {},
    "definir_marcar_reproduzidos": lambda ativo: True,
    "log": types.SimpleNamespace(debug=lambda *a, **k: None),
    "_rotulo_marcar_reproduzidos": lambda ativo: rotulos.append(ativo),
    "_desmarcar_itens_do_servico_atual": lambda: limpou.append(True),
}
_toggle_src = ast.get_source_segment(
    _src_janela, _funcs["_alternar_marcar_reproduzidos"])
exec(compile(ast.parse(_toggle_src), "<_alternar_marcar>", "exec"),
     ns_toggle)  # noqa: S102
_toggle = ns_toggle["_alternar_marcar_reproduzidos"]

_toggle()
checar("desmarcar a caixa limpa os itens e volta ao rótulo antigo",
       limpou == [True] and rotulos[-1] is False, repr((limpou, rotulos)))
ns_toggle["marcar_reproduzidos_var"].valor = True
_toggle()
checar("marcar a caixa não limpa nenhum item",
       len(limpou) == 1 and rotulos[-1] is True, repr((limpou, rotulos)))

# ── 2c) "Desmarcar todos" na API do controle remoto ──────────────────
_src_desmarcar = None
for no in ast.walk(_arvore_remoto):
    if isinstance(no, ast.ClassDef) and no.name == "ControleRemotoMixin":
        for m in no.body:
            if (isinstance(m, ast.FunctionDef)
                    and m.name == "_remoto_servico_desmarcar"):
                _src_desmarcar = ast.get_source_segment(_src_remoto, m)
if _src_desmarcar is None:
    raise AssertionError(
        "ControleRemotoMixin._remoto_servico_desmarcar não encontrada")
pedidos = []
ns_desmarcar = {
    "desmarcar_itens_reproduzidos":
        lambda sid: pedidos.append(sid) or 2,
}
exec(compile(ast.parse(_src_desmarcar), "<_remoto_servico_desmarcar>",
             "exec"), ns_desmarcar)  # noqa: S102
_desmarcar = ns_desmarcar["_remoto_servico_desmarcar"]


class _FakeDesmarcar:
    def __init__(self):
        self.avisos = 0

    def _localizar_servico(self, alvo):
        return {"id": int(alvo)} if str(alvo) == "7" else None

    def _avisar_ordem_servico(self):
        self.avisos += 1


fake = _FakeDesmarcar()
r = _desmarcar(fake, {"id": 7})
checar("API desmarca e avisa a janela do PC",
       r.get("ok") and r.get("total") == 2
       and pedidos == [7] and fake.avisos == 1, repr((r, pedidos)))
fake = _FakeDesmarcar()
r = _desmarcar(fake, {"id": 99})
checar("API recusa programação inexistente",
       not r.get("ok") and fake.avisos == 0, repr(r))

# ── 3) A ação que baixa o vídeo não usa o prazo curto ────────────────
_src_servidor = open(os.path.join(RAIZ, "navepro", "core",
                                  "servidor_http.py"),
                     encoding="utf-8").read()
_arvore_servidor = ast.parse(_src_servidor)
_remoto_src = None
for no in ast.walk(_arvore_servidor):
    if isinstance(no, ast.ClassDef) and no.name == "ServidorAsyncHTTP":
        for m in no.body:
            if isinstance(m, ast.FunctionDef) and m.name == "_remoto":
                _remoto_src = ast.get_source_segment(_src_servidor, m)
        break
if _remoto_src is None:
    raise AssertionError("ServidorAsyncHTTP._remoto não encontrada")
ns_srv = {
    "Any": object,
    "_TIMEOUT_REMOTO": 5.0,
    "_TIMEOUT_REMOTO_DOWNLOAD": 1900.0,
}
exec(compile(ast.parse(_remoto_src), "<_remoto>", "exec"),
     ns_srv)  # noqa: S102
_remoto = ns_srv["_remoto"]


class _Srv:
    def __init__(self):
        self.timeouts = []

    def _na_ui(self, fn, timeout=5.0):
        self.timeouts.append(timeout)
        return fn()


def _srv_com(acao):
    s = _Srv()
    s.remoto = lambda a, d: {"ok": True}
    _remoto(s, acao, {})
    return s.timeouts[-1]


checar("executar item espera o download do YouTube",
       _srv_com("executar_servico") == 1900.0, str(_srv_com("executar_servico")))
checar("demais ações remotas seguem com prazo curto",
       _srv_com("estado") == 5.0, str(_srv_com("estado")))

print()
if falhas:
    print(f"X {falhas} teste(s) falharam.")
    sys.exit(1)
print("OK todos os testes de sincronização do controle remoto passaram.")
