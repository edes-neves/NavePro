#!/usr/bin/env python3
"""Testes do item "YouTube" da Ordem de Serviço.

Trava o que sustenta o recurso em navepro/core/mediaplayer.py:

1. `_eh_url` distingue uma URL (http/https) de um caminho em disco.
2. `_montar_comando_url` entrega a URL ao **mpv** (que transmite pelo
   yt-dlp), não ao player configurado, e liga o IPC no Windows.
3. `_montar_comando_player` roteia qualquer URL para esse caminho dedicado.
"""

import ast
import datetime
import os
import re
import sys
import threading

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
sys.path.insert(0, RAIZ)

from fixture_log import log  # noqa: E402

import navepro.core.mediaplayer as mediaplayer_mod  # noqa: E402
from navepro.core import player as player_mod  # noqa: E402
from navepro.core.ambiente import _eh_wayland, _eh_windows  # noqa: E402
from navepro.core.mediaplayer import (  # noqa: E402
    _MPV_YTDL_OPCOES,
    _YTDLP_IDADE_MAX_DIAS,
    _eh_url,
    _opcoes_telao_mpv,
)
from navepro.core.player import localizar_executavel, nome_pipe_mpv  # noqa: E402
from navepro.core.youtube import (  # noqa: E402
    _eh_url_youtube,
    _normalizar_url_youtube,
)

_FONTE = open(os.path.join(RAIZ, "navepro/core/mediaplayer.py"),
              encoding="utf-8").read()


def _extrair_metodo(classe: str, metodo: str):
    """Extrai um método do mediaplayer.py via AST, sem importar o app."""
    no = ast.parse(_FONTE)
    for node in ast.walk(no):
        if isinstance(node, ast.ClassDef) and node.name == classe:
            for sub in node.body:
                if (isinstance(sub, ast.FunctionDef) and sub.name == metodo):
                    mod = ast.Module(body=[sub], type_ignores=[])
                    ast.fix_missing_locations(mod)
                    ns: dict = {"_eh_windows": _eh_windows,
                                "_eh_url": _eh_url,
                                "_opcoes_telao_mpv": _opcoes_telao_mpv,
                                "_MPV_YTDL_OPCOES": _MPV_YTDL_OPCOES,
                                "_YTDLP_IDADE_MAX_DIAS": _YTDLP_IDADE_MAX_DIAS,
                                "localizar_executavel": localizar_executavel,
                                "nome_pipe_mpv": nome_pipe_mpv,
                                "datetime": datetime, "re": re,
                                "os": os, "log": log}
                    exec(compile(mod, f"<{classe}.{metodo}>", "exec"), ns)
                    return ns[metodo]
    raise AssertionError(f"{classe}.{metodo} não encontrada")


falhas = 0


def checar(desc, cond):
    global falhas
    print(f"{'?' if cond else 'X'} {desc}")
    if not cond:
        falhas += 1


# ── 1. Detecção de URL ────────────────────────────────────────────────
checar("URL do youtu.be é reconhecida", _eh_url("https://youtu.be/abc123"))
checar("URL www.youtube.com é reconhecida",
       _eh_url("https://www.youtube.com/watch?v=abc123"))
checar("http:// também vale", _eh_url("http://exemplo.com/v.mp4"))
checar("caminho local não é URL", not _eh_url("/home/user/video.mp4"))
checar("string vazia não é URL", not _eh_url(""))
checar("espaços em volta não atrapalham", _eh_url("  https://youtu.be/x  "))

# ── 2. Comando do mpv para a URL ──────────────────────────────────────
_montar_url = _extrair_metodo("MediaPlayer", "_montar_comando_url")


class _FakeUrl:
    _player_em_uso = ""
    _contador_pipe = 0
    _pipe_mpv = ""

    @staticmethod
    def _indice_screennumber():
        # Índice do MONITOR CONFIGURADO do telão — 3 de propósito para
        # provar que o mpv recebe esse índice e não o "1" fixo.
        return 3

    @staticmethod
    def _monitor_alvo():
        # Monitor do telão configurado (nome da saída, usado no Wayland).
        return type("_M", (), {"name": "HDMI-2"})()


url = "https://youtu.be/abc123"
self_fake = _FakeUrl()
cmd = _montar_url(self_fake, url, 1920, 0, 1920, 1080)
checar("a URL é o último argumento do comando", cmd[-1] == url)
checar("o player usado passa a ser o mpv", self_fake._player_em_uso == "mpv")
checar("o comando usa o mpv", os.path.basename(cmd[0]).startswith("mpv"))
checar("força um cliente do youtube que o yt-dlp resolve",
       any(c.startswith("--ytdl-raw-options=extractor-args=youtube:")
           for c in cmd))
checar("URL do mpv usa decodificação por hardware",
       "--hwdec=auto-safe" in cmd)
if _eh_windows():
    checar("no Windows liga o IPC (pausa/continuar/parar)",
           any(c.startswith("--input-ipc-server=") for c in cmd))
    checar("no Windows o pipe do mpv é criado", bool(self_fake._pipe_mpv))
else:
    checar("no Linux abre em tela cheia", "--fullscreen" in cmd)
    if _eh_wayland():
        checar("no Wayland a saída do telão vai por NOME (estável)",
               "--screen-name=HDMI-2" in cmd
               and "--fs-screen-name=HDMI-2" in cmd)
        checar("no Wayland não manda índice (ele anularia o nome no mpv)",
               not any(c.startswith(("--screen=", "--fs-screen="))
                       for c in cmd))
    else:
        checar("no X11 o mpv segue o monitor configurado (não o 1 fixo)",
               "--screen=3" in cmd and "--screen=1" not in cmd)
        checar("no X11 o FULLSCREEN explícito vai para o telão (--fs-screen)",
               "--fs-screen=3" in cmd)

# ── 3. _montar_comando_player roteia URL para o mpv ───────────────────
_montar_player = _extrair_metodo("MediaPlayer", "_montar_comando_player")
chamadas = {}


def _montar_url_espiao(self, u, mx, my, mw, mh):
    chamadas["url"] = u
    return ["mpv", u]


fake_player = type("F", (), {
    "player_cmd": "vlc",  # configurado como VLC: a URL NÃO pode ir pro VLC
    "_montar_comando_url": _montar_url_espiao,
})()
cmd = _montar_player(fake_player, url, 1920, 0, 1920, 1080)
checar("_montar_comando_player roteia a URL para o caminho do mpv",
       chamadas.get("url") == url and cmd[-1] == url)

# ── 4. Aviso de yt-dlp desatualizado ──────────────────────────────────
# Extrai o método e liga num "self" falso que devolve a versão desejada,
# para testar a regra de idade sem depender do yt-dlp instalado.
_aviso_ytdlp = _extrair_metodo("MediaPlayer", "_aviso_ytdlp_desatualizado")


def _fake_versao(versao):
    return type("F", (), {"_versao_ytdlp": lambda self: versao})()


_hoje = datetime.date.today()
_velho = (_hoje - datetime.timedelta(days=_YTDLP_IDADE_MAX_DIAS + 60))
_recente = (_hoje - datetime.timedelta(days=5)).strftime("%Y.%m.%d")

aviso = _aviso_ytdlp(_fake_versao(_velho.strftime("%Y.%m.%d")))
checar("yt-dlp velho gera aviso de atualização", bool(aviso))
checar("o aviso mostra a versão instalada",
       _velho.strftime("%Y.%m.%d") in aviso)
checar("o aviso ensina como atualizar (sem o app atualizar sozinho)",
       "pipx upgrade yt-dlp" in aviso)
checar("yt-dlp recente não gera aviso",
       _aviso_ytdlp(_fake_versao(_recente)) == "")
checar("sem yt-dlp não gera aviso (quem trata é _checar_requisitos_url)",
       _aviso_ytdlp(_fake_versao("")) == "")
checar("versão fora do padrão de data não gera aviso",
       _aviso_ytdlp(_fake_versao("nightly")) == "")

# ── 5. Monitor do telão (janela E tela cheia) ────────────────────────
# Bug relatado: ao executar o 2º vídeo do YouTube com o 1º ainda tocando,
# o novo mpv abria no monitor do operador. Causa: o telão só recebia
# `--screen` (posição inicial da janela); a TELA CHEIA usa `--fs-screen`,
# cujo padrão é `current` — o monitor do foco. Agora o fullscreen é
# explícito: índice no X11 e nome da saída no Wayland (onde o índice muda
# de ordem). No Wayland os nomes só valem sozinhos: o mpv ignora
# `--screen-name`/`--fs-screen-name` se o índice correspondente existir.
_orig_wayland = mediaplayer_mod._eh_wayland
_orig_versao = mediaplayer_mod._versao_mpv_cacheada
try:
    mediaplayer_mod._eh_wayland = lambda: True
    mediaplayer_mod._versao_mpv_cacheada = lambda: (0, 37)
    _dec = _opcoes_telao_mpv("HDMI-2", 3)
    checar("Wayland: mpv usa GPU em X11 e escolhe janela + tela cheia pelo nome",
           _dec == ["--vo=gpu,x11", "--gpu-context=x11egl",
                    "--screen-name=HDMI-2", "--fs-screen-name=HDMI-2"])
    checar("Wayland: VO GPU tem fallback para X11",
           "--vo=gpu,x11" in _dec)
    checar("Wayland: manda só nomes (índice anularia o nome no mpv)",
           not any(o.startswith(("--screen=", "--fs-screen="))
                   for o in _dec))
    mediaplayer_mod._versao_mpv_cacheada = lambda: (0, 32)
    checar("mpv anterior ao 0.34: cai no índice (não usa opção inexistente)",
           _opcoes_telao_mpv("HDMI-2", 3) == [
               "--vo=gpu,x11", "--gpu-context=x11egl",
               "--screen=3", "--fs-screen=3"])
    mediaplayer_mod._versao_mpv_cacheada = lambda: (0, 37)
    checar("Wayland sem nome de saída: cai no índice",
           _opcoes_telao_mpv("", 3) == [
               "--vo=gpu,x11", "--gpu-context=x11egl",
               "--screen=3", "--fs-screen=3"])
    mediaplayer_mod._eh_wayland = lambda: False
    checar("X11: janela e tela cheia pelo índice do telão (sem VO x11)",
           _opcoes_telao_mpv("HDMI-2", 3) == ["--screen=3", "--fs-screen=3"])
finally:
    mediaplayer_mod._eh_wayland = _orig_wayland
    mediaplayer_mod._versao_mpv_cacheada = _orig_versao

# ── 6. yt-dlp do host acessível no Flatpak ────────────────────────────
# O Flatpak não herda o PATH do host nem o /usr/local/bin dele (o sandbox
# mostra o /usr/local da runtime). O yt-dlp instalado pelo binário oficial
# (ex.: wget -O /usr/local/bin/yt-dlp) só é visto via /run/host/usr/local/bin.
checar("Flatpak enxerga o /usr/local/bin do host (yt-dlp oficial)",
       "/run/host/usr/local/bin" in player_mod._CAMINHOS_LINUX)
checar("sandbox também cobre /run/host/usr/bin (mpv do apt)",
       "/run/host/usr/bin" in player_mod._CAMINHOS_LINUX)

# ── 7. Título/URL/duração do item YouTube no editor ───────────────────
# No editor "Ad. Item" o título do YouTube é capturado do próprio vídeo
# (yt-dlp), mas continua editável: o operador pode corrigir/acrescentar
# anotações e o texto digitado prevalece. A URL aparece logo abaixo e a
# duração também vem dos metadados. A lista preenche a coluna "Duração" de
# itens antigos consultando o yt-dlp em segundo plano.
_fonte_app = open(os.path.join(RAIZ, "NavePro.py"), encoding="utf-8").read()
_fonte_os = open(os.path.join(RAIZ, "navepro", "ui", "janela_ordem_servico.py"),
                 encoding="utf-8").read()
checar("título do YouTube é capturado pelo yt-dlp no salvamento",
       "_obter_info_youtube(youtube_url)" in _fonte_os)
checar("URL fora do YouTube é recusada com a mensagem pedida",
       "URL inválida! Insira uma URL do YouTube" in _fonte_os)
checar("no YouTube o título continua editável",
       "textvariable=titulo_var" in _fonte_os
       and "titulo_entry.configure(state='readonly')" not in _fonte_os)
checar("o metadado não sobrescreve o título digitado pelo operador",
       'if _yt_info.get("editado")' in _fonte_os
       and "titulo_var.trace_add" in _fonte_os)
checar("falha do yt-dlp não bloqueia o salvamento da URL",
       "Não foi possível obter o título" not in _fonte_os
       and 'if not titulo and info and info.get("titulo")' in _fonte_os)
checar("link colado no campo consulta o título quase de imediato",
       '"<<Paste>>"' in _fonte_os
       and "_YOUTUBE_INFO_COLAR_MS" in _fonte_os
       and "atraso_ms" in _fonte_os)
checar("salvar reutiliza a consulta de título já em andamento",
       "_info_youtube_para_salvar(youtube_url)" in _fonte_os
       and "evento.wait(" in _fonte_os
       and "resultado_token" in _fonte_os)
checar("a URL aparece abaixo do título no editor",
       "after=titulo_entry" in _fonte_os and "youtube_titulo_url_lbl" in _fonte_os)
checar("a lista busca a duração do YouTube sem baixar o vídeo",
       "_obter_info_youtube(caminho)" in _fonte_os)
checar("na lista, a URL aparece na segunda linha do título",
       r'f"{titulo}\n{url}"' in _fonte_os)
checar("a lista mostra a URL do YouTube em linha própria no cartão",
       'titulo, url = texto_titulo.split("\\n", 1)' in _fonte_os
       and '"url": lbl_url' in _fonte_os)
_fonte_exec = open(os.path.join(RAIZ, "navepro", "ui", "execucao_servico.py"),
                      encoding="utf-8").read()
checar("a URL continua sendo a mídia do item (youtube_url lido na execução)",
       "item.get('youtube_url')" in _fonte_app + _fonte_exec)
checar("ao salvar, o vídeo é baixado para tocar do computador",
       "_baixar_video_youtube_ui(" in _fonte_os)
checar("vídeo já baixado não abre a janela de progresso",
       "video_youtube_baixado(url)" in _fonte_os)
checar("ao executar, usa o arquivo local baixado",
       "obter_video_youtube(_url_youtube)" in _fonte_exec)
checar("ao fechar o app, apaga os vídeos temporários",
       "limpar_videos_youtube()" in _fonte_app)
checar("progresso do download sobe à frente (lift/wait_visibility)",
       "janela.lift()" in _fonte_os and "janela.wait_visibility()" in _fonte_os)
checar("a Ordem de Projeção é o pai do diálogo de download",
       "parent=janela" in _fonte_os)
checar("execução usa a janela informada como pai do progresso",
       "parent or getattr(self, \"root\", None)" in _fonte_exec)
_fonte_yt = open(os.path.join(RAIZ, "navepro", "core", "youtube.py"),
                 encoding="utf-8").read()
checar("a barra do download é determinada (mostra porcentagem)",
       "mode='determinate'" in _fonte_os and "lbl_pct" in _fonte_os)
checar("o runtime JS é baixado sozinho quando o yt-dlp exige",
       "_baixar_deno" in _fonte_yt
       and "_garantir_runtime_js(executavel" in _fonte_yt)
checar("o download usa fragmentos em paralelo (mais rápido)",
       "--concurrent-fragments" in _fonte_yt)

# ── 8. Item YouTube no controle remoto (_remoto_resolver_item) ────────
# O editor do celular marca a caixinha "Vídeo do YouTube" sob o tipo Vídeo e
# envia tipo='youtube' + youtube_url. A resolução sem Tk precisa aceitar esse
# tipo, validar a URL e não guardar caminho em disco — espelhando o desktop.


_fonte_remoto = open(os.path.join(RAIZ, "navepro", "ui", "remoto.py"),
                        encoding="utf-8").read()
_fonte_web = open(os.path.join(RAIZ, "navepro", "remoto_web.py"),
                  encoding="utf-8").read()
_fonte_servidor = open(os.path.join(RAIZ, "navepro", "core", "servidor_http.py"),
                       encoding="utf-8").read()
checar("web: valida o domínio antes de salvar o item",
       "function ehUrlYoutube" in _fonte_web
       and "URL inválida! Insira uma URL do YouTube" in _fonte_web)
checar("servidor: endpoint de metadados fora da thread do Tk",
       "/api/remoto/youtube_info" in _fonte_servidor
       and "asyncio.to_thread(_obter_info_youtube" in _fonte_servidor)
checar("web: a lista também mostra a URL abaixo do título",
       "it.tipo === 'youtube' && it.youtube_url" in _fonte_web
       and "item-url" in _fonte_web)
checar("web: título do YouTube continua editável",
       "titulo.readOnly = false" in _fonte_web
       and "tituloItemDigitado()" in _fonte_web)
checar("web: metadado não sobrescreve o título digitado",
       "YT_TITULO_MANUAL" in _fonte_web
       and "if (!YT_TITULO_MANUAL)" in _fonte_web)
checar("web: salvar YouTube não espera o yt-dlp",
       "Aguarde a captura do título" not in _fonte_web)


def _extrair_metodo_app(classe, metodo, ns):
    _no = ast.parse(_fonte_remoto)
    for _n in ast.walk(_no):
        if isinstance(_n, ast.ClassDef) and _n.name in (classe, "ControleRemotoMixin"):
            for _sub in _n.body:
                if isinstance(_sub, ast.FunctionDef) and _sub.name == metodo:
                    _mod = ast.Module(body=[_sub], type_ignores=[])
                    ast.fix_missing_locations(_mod)
                    exec(compile(_mod, f"<{classe}.{metodo}>", "exec"), ns)
                    return ns[metodo]
    raise AssertionError(f"{classe}.{metodo} não encontrada")


_resolver = _extrair_metodo_app("ControleRemotoMixin", "_remoto_resolver_item",
                                {"os": os,
                                 "_eh_url_youtube": _eh_url_youtube,
                                 "_normalizar_url_youtube":
                                     _normalizar_url_youtube})

_ok, _err, _campos = _resolver(None, {
    "tipo": "youtube", "youtube_url": "https://youtu.be/abc123"})
checar("remoto: item YouTube é aceito", _ok and not _err)
checar("remoto: tipo do item vira 'youtube'", _campos.get("tipo") == "youtube")
checar("remoto: a URL é guardada em youtube_url",
       _campos.get("youtube_url") == "https://youtu.be/abc123")
checar("remoto: item YouTube não guarda caminho de arquivo",
       _campos.get("caminho_arquivo") == "")
checar("remoto: sem título, a URL vira o rótulo",
       _campos.get("titulo_custom") == "https://youtu.be/abc123")

_ok, _err, _campos = _resolver(None, {
    "tipo": "youtube", "youtube_url": "https://youtu.be/abc123",
    "titulo": "Culto ao vivo"})
checar("remoto: título digitado é preservado no YouTube",
       _campos.get("titulo_custom") == "Culto ao vivo")

_ok, _err, _campos = _resolver(None, {
    "tipo": "youtube", "youtube_url": "youtu.be/abc123"})
checar("remoto: link colado sem https é normalizado",
       _ok and _campos.get("youtube_url") == "https://youtu.be/abc123")

_ok, _err, _campos = _resolver(None, {
    "tipo": "video", "youtube_url": "https://youtu.be/abc123",
    "titulo": "Título digitado"})
checar("remoto: vídeo com URL do YouTube vira item youtube",
       _ok and _campos.get("tipo") == "youtube"
       and _campos.get("titulo_custom") == "Título digitado")

_ok, _err, _campos = _resolver(None, {"tipo": "youtube", "youtube_url": ""})
checar("remoto: YouTube sem URL é recusado", not _ok and "URL" in _err)

_ok, _err, _campos = _resolver(None, {
    "tipo": "youtube", "youtube_url": "https://exemplo.com/video"})
checar("remoto: URL que não é do YouTube é recusada",
       not _ok and _err == "URL inválida! Insira uma URL do YouTube")

_ok, _err, _campos = _resolver(None, {"tipo": "slide"})
checar("remoto: item comum também ganha a chave youtube_url (vazia)",
       _ok and _campos.get("youtube_url") == "")


def _extrair_funcao_os(nome, ns):
    arvore = ast.parse(_fonte_os)
    janela = next(
        no for no in ast.walk(arvore)
        if isinstance(no, ast.FunctionDef) and no.name == "janela_ordem_servico")
    no = next(
        sub for sub in ast.walk(janela)
        if isinstance(sub, ast.FunctionDef) and sub.name == nome)
    codigo = ast.get_source_segment(_fonte_os, no)
    exec(compile(ast.parse(codigo), f"<{nome}>", "exec"), ns)  # noqa: S102
    return ns[nome]


_url = "https://youtu.be/abc123"
_evento = threading.Event()
_evento.set()
_chamadas = []


def _info_nova(url):
    _chamadas.append(url)
    return {"titulo": "Consulta nova"}


_fn = _extrair_funcao_os("_info_youtube_para_salvar", {
    "_yt_info": {
        "pendente": True, "pendente_url": _url, "evento": _evento,
        "resultado": {"titulo": "Pronto"}, "resultado_url": _url,
        "resultado_token": 4, "token": 4},
    "threading": threading,
    "_YOUTUBE_INFO_ESPERA_S": 16.0,
    "_obter_info_youtube": _info_nova,
})
checar("salvar usa o resultado da consulta já em andamento",
       _fn(_url) == {"titulo": "Pronto"} and not _chamadas)

_chamadas.clear()
_fn = _extrair_funcao_os("_info_youtube_para_salvar", {
    "_yt_info": {
        "pendente": True, "pendente_url": _url, "evento": _evento,
        "resultado": {"titulo": "Antigo"}, "resultado_url": _url,
        "resultado_token": 3, "token": 4},
    "threading": threading,
    "_YOUTUBE_INFO_ESPERA_S": 16.0,
    "_obter_info_youtube": _info_nova,
})
checar("salvar não repete a consulta quando o token mudou",
       _fn(_url) is None and not _chamadas)

_chamadas.clear()
_fn = _extrair_funcao_os("_info_youtube_para_salvar", {
    "_yt_info": {"pendente": False},
    "threading": threading,
    "_YOUTUBE_INFO_ESPERA_S": 16.0,
    "_obter_info_youtube": _info_nova,
})
checar("sem consulta em andamento, salvar mantém a consulta direta",
       _fn(_url) == {"titulo": "Consulta nova"} and _chamadas == [_url])

print("OK" if not falhas else f"\n{falhas} falha(s)")
sys.exit(1 if falhas else 0)
