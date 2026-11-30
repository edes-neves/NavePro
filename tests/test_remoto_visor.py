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
_UI_SRC = open(os.path.join(RAIZ, "navepro", "ui", "remoto.py"),
               encoding="utf-8").read()
_UI_TREE = ast.parse(_UI_SRC)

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


def _fonte_ui(nome: str) -> str:
    for no in _UI_TREE.body:
        if isinstance(no, ast.ClassDef):
            for filho in no.body:
                if (isinstance(filho, ast.FunctionDef)
                        and filho.name == nome):
                    return ast.get_source_segment(_UI_SRC, filho)
    raise AssertionError(f"função {nome} não encontrada em ui/remoto.py")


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

# ── 2.1. Sincronia do vídeo com o PC ────────────────────────────────
checar("o visor alinha o vídeo à posição do computador",
      "video.currentTime" in JS and "_alinharVideoMidia" in JS
      and "posicaoPendente" in JS)
checar("a posição é estimada desde a resposta do estado",
      "_posicaoEsperadaMidia" in JS and "recebidoEm" in JS
      and "performance.now()" in JS)
checar("desvio pequeno é corrigido pela velocidade do vídeo",
      "ajustarSincroniaMidia" in JS and "playbackRate" in JS
      and "setInterval(ajustarSincroniaMidia, 500)" in JS)
checar("o estado do PC informa posição e duração da mídia",
      "'posicao'" in _UI_SRC and "'duracao'" in _UI_SRC
      and "obter_tempo_decorrido" in _UI_SRC)

_ns_estado: dict = {
    "APP_VERSION": "0", "os": os,
    "_previa_slide": lambda slide: "",
    "_SERVICO_PROXIMO_ITEM": {},
    "_carregar_servicos_json": lambda: {"_marcar_reproduzidos": False},
}
exec(compile(_fonte_ui("_remoto_estado"), "<_remoto_estado>", "exec"),
     _ns_estado)  # noqa: S102
_estado = _ns_estado["_remoto_estado"]


class _PlayerEstado:
    telao = None
    playlist = ["/tmp/video.mp4"]
    index = 0
    is_playing = True
    is_paused = False
    duracao_total = 125.5

    def obter_tempo_decorrido(self):
        return 42.25


class _AppEstado:
    player = _PlayerEstado()
    arquivo_atual = "/tmp/video.mp4"

    def _tamanho_projecao(self):
        return {}

    def _remoto_medidor_estado(self):
        return {}


_info = _estado(_AppEstado())["midia"]
checar("posição real da mídia vem do player",
      _info.get("posicao") == 42.25, repr(_info.get("posicao")))
checar("duração real da mídia vem do player",
      _info.get("duracao") == 125.5, repr(_info.get("duracao")))

# ── 3. Rota de streaming autenticada ─────────────────────────────────
checar("a página pede a rota de streaming",
      "/api/remoto/midia_stream" in PAGINA)
checar("o servidor serve a rota de streaming",
      "/api/remoto/midia_stream" in _SRV)
checar("o servidor responde Range (206) para o <video>",
      "_resolver_range" in _SRV and "206 Partial Content" in _SRV)
checar("o caminho vem do app, não do cliente",
      "midia_stream_info" in _SRV
      and "midia_stream_info" in _UI_SRC)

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
