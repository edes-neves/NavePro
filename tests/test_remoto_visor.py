#!/usr/bin/env python3
"""Testes do visor de mídia do controle remoto (painel inferior).

Trava o comportamento novo: ao executar um vídeo/música pela lista, a página
sobe um painel na metade inferior da tela com Play/Pause, Parar e um visor
(o vídeo em streaming ou uma animação para música). O vídeo usa a rota
autenticada `/api/remoto/midia_stream`, com `Range` para o `<video>` buscar
trechos — e o caminho do arquivo é resolvido no computador, nunca enviado
pelo celular.
"""

import ast
import os
import sys

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

_SRC_WEB = open(os.path.join(RAIZ, "navepro", "remoto_web.py"),
                encoding="utf-8").read()
_NS: dict = {}
exec(compile(_SRC_WEB, "<remoto_web>", "exec"), _NS)  # noqa: S102
PAGINA = _NS["PAGINA"]
CSS = _NS["_REMOTO_CSS"]
JS = _NS["_REMOTO_JS"]

_SRV = open(os.path.join(RAIZ, "navepro", "core", "servidor_http.py"),
            encoding="utf-8").read()
_TREE = ast.parse(_SRV)

falhas = 0


def checar(desc, cond, extra=""):
    global falhas
    print(f"{'OK ' if cond else 'X  '} {desc}{(' -> ' + extra) if extra else ''}")
    if not cond:
        falhas += 1


def _fonte_modulo(nome: str) -> str:
    for no in _TREE.body:
        if isinstance(no, ast.FunctionDef) and no.name == nome:
            return ast.get_source_segment(_SRV, no)
    raise AssertionError(f"função {nome} não encontrada em servidor_http.py")


# ── 1. Painel e visor na página ──────────────────────────────────────
for _id in ("midia_painel", "midia_video", "midia_animacao",
            "midia_visor_aviso", "midia_painel_titulo"):
    checar(f"a página tem o id {_id}", f'id="{_id}"' in PAGINA)
checar("o painel ocupa a metade inferior da tela",
      "#midia_painel" in CSS and "height: 50vh" in CSS
      and "position: fixed" in CSS)
checar("visor de vídeo é um <video> mudo/embutido",
      '<video id="midia_video" playsinline muted>' in PAGINA)
checar("visor de música é um <canvas>", '<canvas id="midia_animacao"' in PAGINA)
checar("painel tem Play/Pause e Parar",
      'id="midia_painel_play"' in PAGINA
      and 'id="midia_painel_parar"' in PAGINA)
checar("painel tem botão de fechar",
      'id="midia_painel_fechar"' in PAGINA
      and "fecharPainelMidia()" in PAGINA)

# ── 2. Executar item abre o painel ───────────────────────────────────
checar("executar item da Projeção abre o visor",
      "abrirPainelMidia(j.midia, j.titulo || nome)" in JS)
checar("executar música/vídeo do BD abre o visor",
      "abrirPainelMidia(tipo, m.nome)" in JS)
checar("o visor só abre para vídeo/áudio",
      "tipo !== 'video' && tipo !== 'audio'" in JS)
checar("a animação de música usa requestAnimationFrame",
      "requestAnimationFrame" in JS and "iniciarAnimacaoMidia" in JS)
checar("o estado do computador sincroniza pausa/fim do visor",
      "sincronizarPainelMidia(j)" in JS)
checar("Parar fecha o visor", "fecharPainelMidia()" in JS
      and "controlePlayer('parar')" in PAGINA)

# ── 3. Rota de streaming autenticada ─────────────────────────────────
checar("a página pede a rota de streaming",
      "/api/remoto/midia_stream" in PAGINA)
checar("o servidor serve a rota de streaming",
      "/api/remoto/midia_stream" in _SRV)
checar("o servidor responde Range (206) para o <video>",
      "_resolver_range" in _SRV and "206 Partial Content" in _SRV)
checar("o caminho vem do app, não do cliente",
      "midia_stream_info" in _SRV
      and "midia_stream_info" in open(
          os.path.join(RAIZ, "navepro", "ui", "remoto.py"),
          encoding="utf-8").read())

# ── 4. _resolver_range ───────────────────────────────────────────────
_ns: dict = {}
exec(compile(_fonte_modulo("_resolver_range"), "<_resolver_range>", "exec"),
     _ns)  # noqa: S102
_range = _ns["_resolver_range"]
checar("sem Range entrega o arquivo inteiro",
      _range("", 100) == (0, 100, False))
checar("Range completo (bytes=0-)",
      _range("bytes=0-", 100) == (0, 100, True))
checar("Range parcial (bytes=10-19)",
      _range("bytes=10-19", 100) == (10, 20, True))
checar("Range aberto (bytes=90-)",
      _range("bytes=90-", 100) == (90, 100, True))
checar("Range sufixo (bytes=-10)",
      _range("bytes=-10", 100) == (90, 100, True))
checar("Range fora do arquivo cai no completo",
      _range("bytes=200-300", 100) == (0, 100, False))
checar("Range invertido cai no completo",
      _range("bytes=5-3", 100) == (0, 100, False))

print()
if falhas:
    print(f"X {falhas} teste(s) falharam.")
    sys.exit(1)
print("OK todos os testes do visor remoto passaram.")
