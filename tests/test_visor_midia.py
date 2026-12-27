#!/usr/bin/env python3
"""Testes do visor de mídia do PC (prévia do vídeo do NavePro).

A janela embute uma segunda instância do mpv pelo `--wid` do Tk, sem áudio,
e acompanha posição/pausa do player do telão. Ela abre em 400x300 no canto
inferior direito do monitor do operador, é uma janela normal e independente
(com minimizar nativo) e fica sempre por cima de todas as janelas do NavePro.
F11 e duplo clique alternam a tela cheia (Esc/F11 voltam).
A Ordem e o painel principal têm uma caixa para ocultá-la. Aqui ficam os
invariantes que não dependem de abrir uma tela de verdade (geometria,
comando do mpv e a integração).
"""

import ast
import os
import socket
import sys
import tempfile
import threading
import time
import types

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

_MOD = os.path.join(RAIZ, "navepro", "ui", "visor_midia.py")
_SRC = open(_MOD, encoding="utf-8").read()
_TREE = ast.parse(_SRC)
_FUNCS = {
    no.name: no for no in _TREE.body
    if isinstance(no, ast.FunctionDef)
}

falhas = 0


def checar(desc, cond, extra=""):
    global falhas
    print(f"{'OK ' if cond else 'X  '} {desc}{(' -> ' + extra) if extra else ''}")
    if not cond:
        falhas += 1


def _executar(nome: str, ns: dict | None = None) -> dict:
    ns = ns if ns is not None else {}
    codigo = ast.get_source_segment(_SRC, _FUNCS[nome])
    exec(compile(ast.parse(codigo), f"<{nome}>", "exec"), ns)  # noqa: S102
    return ns


def _fonte_metodo(nome: str) -> str:
    for no in _TREE.body:
        if isinstance(no, ast.ClassDef) and no.name == "VisorMidiaMixin":
            for filho in no.body:
                if (isinstance(filho, ast.FunctionDef)
                        and filho.name == nome):
                    return ast.get_source_segment(_SRC, filho)
    raise AssertionError(f"método {nome} não encontrado")


# ── 1. Geometria inicial: 400x300 no canto inferior direito ──────────
ns = _executar("_geometria_visor", {"_VISOR_LARGURA": 400,
                                    "_VISOR_ALTURA": 300,
                                    "_VISOR_MARGEM": 12})
_geo = ns["_geometria_visor"]
area = (100, 50, 1200, 800)
x, y, w, h = _geo(area)
checar("aberto: 400x300", w == 400 and h == 300, repr((w, h)))
checar("aberto: canto inferior direito com margem",
      x == 100 + 1200 - 400 - 12 and y == 50 + 800 - 300 - 12,
      repr((x, y)))
checar("aberto: cabe dentro do monitor",
      x >= 100 and y >= 50 and x + w <= 1300 and y + h <= 850,
      repr((x, y, w, h)))
x, y, w, h = _geo((0, 0, 250, 180))
checar("aberto: não passa do monitor pequeno",
      w == 250 and h == 180 and x == 0 and y == 0, repr((x, y, w, h)))

# ── 2. Comando do mpv embutido ───────────────────────────────────────
ns = _executar("_montar_comando_visor")
_montar = ns["_montar_comando_visor"]
cmd = _montar("/usr/bin/mpv", 9876, "/tmp/np.sock", "/tmp/video.mp4",
              12.5, True, False)
texto = " ".join(cmd)
checar("mpv é embutido no id da janela do Tk", "--wid=9876" in cmd)
checar("mpv do visor é mudo e sem áudio",
      "--mute=yes" in cmd and "--ao=null" in cmd and "--volume=0" in cmd)
checar("mpv do visor não captura o teclado",
      "--input-vo-keyboard=no" in cmd)
checar("mpv do visor tem IPC próprio", "--input-ipc-server=/tmp/np.sock" in cmd)
checar("mpv do visor usa decodificação por hardware",
      "--hwdec=auto-safe" in cmd)
checar("mpv do visor começa na posição atual do telão",
      "--start=12.500" in cmd)
checar("mpv do visor começa pausado quando o telão está pausado",
      "--pause=yes" in cmd)
checar("o arquivo é o último argumento", cmd[-1] == "/tmp/video.mp4")
checar("sem Wayland não força o backend X11", "--vo=x11" not in cmd)
cmd_wl = _montar("/usr/bin/mpv", 1, "/tmp/np.sock", "/tmp/v.mp4",
                 0, False, True)
checar("no Wayland usa GPU em X11 (XWayland) com fallback X11",
      "--vo=gpu,x11" in cmd_wl and "--gpu-context=x11egl" in cmd_wl)
checar("mpv do visor no Wayland também usa hardware",
      "--hwdec=auto-safe" in cmd_wl)
checar("sem posição não passa --start",
      not any(parte.startswith("--start=") for parte in cmd_wl))

# ── 3. Caminho do IPC por sistema ────────────────────────────────────
ns = _executar("_caminho_ipc_visor", {"os": os, "tempfile": tempfile})
_caminho = ns["_caminho_ipc_visor"]
checar("Windows usa named pipe",
      _caminho(True, 1).startswith("\\\\.\\pipe\\navepro-visor-"))
checar("Linux usa unix socket na pasta temporária",
      _caminho(False, 1).endswith(".sock"))
pasta_host = os.path.join(tempfile.gettempdir(), "navepro-pasta-host")
checar("IPC pode usar pasta compartilhada com o host (Flatpak)",
      os.path.dirname(_caminho(False, 1, pasta_host)) == pasta_host
      and _caminho(False, 1, pasta_host).endswith(".sock"))

# ── 3.1. Pausa/continuar do telão propaga para a prévia ──────────────
_ns_sync = {
    "time": time,
    "log": types.SimpleNamespace(
        warning=lambda *a, **k: None, info=lambda *a, **k: None,
        exception=lambda *a, **k: None),
    "_VISOR_SYNC_S": 0.45,
    "_VISOR_DESVIO_SEEK": 0.25,
    "_VISOR_DESVIO_FINO": 0.06,
    "_VISOR_VEL_LENTA": 0.9,
    "_VISOR_VEL_RAPIDA": 1.1,
}
for _nome_metodo in ("_sincronizar_visor_midia",
                     "_aplicar_velocidade_visor"):
    _codigo = _fonte_metodo(_nome_metodo)
    exec(compile(ast.parse(_codigo), f"<{_nome_metodo}>", "exec"),
         _ns_sync)  # noqa: S102


class _VisorFake:
    def __init__(self, posicao=0.0):
        self.posicao_valor = posicao
        self.pausas = []
        self.buscas = []
        self.velocidades = []

    def vivo(self):
        return True

    def pausar(self, pausado):
        self.pausas.append(pausado)
        return True

    def posicao(self):
        return self.posicao_valor

    def buscar(self, posicao):
        self.buscas.append(posicao)

    def definir_velocidade(self, velocidade):
        self.velocidades.append(velocidade)
        return True

    def mensagem_erro(self):
        return ""


class _PlayerFake:
    def __init__(self, pausado=False, tempo=0.0):
        self.is_paused = pausado
        self.tempo = tempo

    def obter_tempo_decorrido(self):
        return self.tempo


def _objeto_sync(visor, player):
    obj = types.SimpleNamespace(
        _visor_midia_mpv=visor,
        _visor_midia_pausado=False,
        _visor_midia_ultimo_sync=0.0,
        _visor_midia_velocidade=1.0,
        player=player)
    obj._sincronizar_visor_midia = types.MethodType(
        _ns_sync["_sincronizar_visor_midia"], obj)
    obj._aplicar_velocidade_visor = types.MethodType(
        _ns_sync["_aplicar_velocidade_visor"], obj)
    return obj


_visor_pausa = _VisorFake(posicao=30.0)
_objeto_sync(_visor_pausa, _PlayerFake(pausado=True, tempo=30.0)) \
    ._sincronizar_visor_midia(forcar=True)
checar("pausa do telão também pausa a prévia",
      _visor_pausa.pausas == [True] and not _visor_pausa.buscas,
      repr((_visor_pausa.pausas, _visor_pausa.buscas)))

_visor_retoma = _VisorFake(posicao=30.0)
_obj_retoma = _objeto_sync(_visor_retoma, _PlayerFake(pausado=False,
                                                     tempo=30.0))
_obj_retoma._visor_midia_pausado = True
_obj_retoma._sincronizar_visor_midia(forcar=True)
checar("retomar o telão também retoma a prévia",
      _visor_retoma.pausas == [False], repr(_visor_retoma.pausas))

_visor_desvio = _VisorFake(posicao=40.0)
_objeto_sync(_visor_desvio, _PlayerFake(pausado=False, tempo=30.0)) \
    ._sincronizar_visor_midia(forcar=True)
checar("desvio grande continua alinhando a prévia ao telão",
      _visor_desvio.buscas == [30.0], repr(_visor_desvio.buscas))

# ── 4. Cliente IPC do unix socket (protocolo JSON do mpv) ────────────
if not sys.platform.startswith("win"):
    from navepro.ui.visor_midia import _IpcMpvSocket  # noqa: E402

    with tempfile.TemporaryDirectory() as tmp:
        caminho = os.path.join(tmp, "mpv.sock")
        pronto = threading.Event()

        def _servidor():
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                srv.bind(caminho)
                srv.listen(1)
                pronto.set()
                conn, _ = srv.accept()
                with conn:
                    dados = b""
                    while b"\n" not in dados:
                        dados += conn.recv(4096)
                    pedido = __import__("json").loads(
                        dados.split(b"\n", 1)[0].decode())
                    resposta = {
                        "request_id": pedido.get("request_id"),
                        "error": "success",
                        "data": 12.5,
                    }
                    conn.sendall(
                        (__import__("json").dumps(resposta) + "\n").encode())
            finally:
                srv.close()

        th = threading.Thread(target=_servidor, daemon=True)
        th.start()
        pronto.wait(2)
        cliente = _IpcMpvSocket(caminho, timeout_conexao=2)
        checar("conecta no unix socket do mpv", cliente.conectar())
        checar("lê uma propriedade do mpv pela mesma interface",
              cliente.propriedade("time-pos") == 12.5)
        cliente.fechar()

# ── 5. Integração com a Ordem de Projeção e o encerramento ───────────
_src_ordem = open(os.path.join(RAIZ, "navepro", "ui",
                               "janela_ordem_servico.py"),
                  encoding="utf-8").read()
_src_app = open(os.path.join(RAIZ, "NavePro.py"), encoding="utf-8").read()
_src_painel = open(os.path.join(RAIZ, "navepro", "ui", "painel.py"),
                   encoding="utf-8").read()
checar("a Ordem de Projeção inicia o visor ao abrir",
      "iniciar_visor(janela)" in _src_ordem
      and '"iniciar_visor_midia"' in _src_ordem)
checar("o aplicativo inicia o visor fora da Ordem (busca do painel)",
      "iniciar_visor_midia(None)" in _src_app)
checar("iniciar o visor é idempotente (não reinicia a prévia)",
      "_visor_midia_ativo" in _fonte_metodo("iniciar_visor_midia"))
checar("o visor abre sem depender de uma janela Ordem",
      "ordem is None" not in _fonte_metodo("_criar_visor_midia"))
_ns_viva = {"tk": types.SimpleNamespace(TclError=Exception)}
exec(compile(ast.parse(_fonte_metodo("_ordem_visor_viva")),
             "<_ordem_visor_viva>", "exec"), _ns_viva)  # noqa: S102
_obj_viva = types.SimpleNamespace(_visor_midia_ordem=None)
_obj_viva._ordem_visor_viva = types.MethodType(
    _ns_viva["_ordem_visor_viva"], _obj_viva)
checar("a prévia sobrevive ao fechamento da Ordem (modo aplicativo)",
      _obj_viva._ordem_visor_viva() is True)
checar("o painel principal tem a caixa para ocultar a janela do vídeo",
      'text="Ocultar janela do vídeo"' in _src_painel
      and "_alternar_visor_midia_oculto_checkbox" in _src_painel)
checar("as duas caixas compartilham a BooleanVar de ocultação",
      "_var_oculto_visor()" in _src_painel
      and "_var_oculto_visor()" in _src_ordem)
checar("AppInterface herda o VisorMidiaMixin",
      "VisorMidiaMixin" in _src_app)
checar("o encerramento do app fecha o visor",
      "self._encerrar_visor_midia()" in _src_app)
checar("visor não usa grab (não bloqueia a Ordem)",
      "grab_set" not in _SRC)
checar("visor é janela normal/independente (sem transient)",
      "tk.Toplevel(self.root)" in _SRC
      and "janela.transient(" not in _SRC)
checar("visor não segue a Ordem ao ser movida/redimensionada",
      "_ao_configurar_ordem_visor" not in _SRC)
checar("visor tem minimizar nativo e maximizar",
      "janela.iconify()" in _SRC and "_habilitar_maximizar_janela" in _SRC)
checar("visor fica sempre por cima de todas as janelas (-topmost)",
      '_aplicar_topmost_visor' in _SRC
      and 'attributes("-topmost", True)' in _SRC)
checar("clique/foco em qualquer janela do NavePro reergue o visor",
      "bind_all(" in _SRC
      and "_ao_interagir_navepro" in _SRC
      and "_reforcar_visor_no_topo" in _SRC)
checar("fallback para WMs que ignoram -topmost (Ubuntu 26.04)",
      "_garantir_visor_no_topo_navepro" in _SRC
      and "focus_displayof" in _SRC
      and '"stackorder", "."' in _SRC
      and "_visor_midia_topo_ciclo" in _SRC)
checar("o mpv só é embutido depois que a janela foi mapeada",
      "_agendar_visor_midia(80)" in _SRC)
checar("a prévia tenta reabrir uma vez antes de mostrar o erro",
      "_visor_midia_reiniciado" in _SRC and "reinicio=True" in _SRC)
checar("erros do mpv ficam registrados no log",
      "mpv da prévia encerrou" in _SRC and "_ler_stderr" in _SRC)
checar("sincronia fina: corrige desvio por seek ou velocidade",
      "_VISOR_DESVIO_SEEK" in _SRC and "_VISOR_DESVIO_FINO" in _SRC
      and "definir_velocidade" in _SRC
      and "_aplicar_velocidade_visor" in _SRC)
checar("no Flatpak o IPC fica em ~/.navepro (visível também no host)",
      "_eh_flatpak()" in _SRC and "DATA_USER_DIR" in _SRC)
checar("a prévia no Flatpak não sobrescreve o pidfile do telão",
      "NAVEPRO_MPV_PIDFILE" in _SRC and "mpv-host-visor.pid" in _SRC)
for _wrapper in (os.path.join(RAIZ, "flatpak", "mpv-host"),
                 os.path.join(RAIZ, "flatpak", "flathub", "mpv-host")):
    _src_wrapper = open(_wrapper, encoding="utf-8").read()
    checar(f"shim mpv-host aceita pidfile próprio ({os.path.basename(_wrapper)})",
          'NAVEPRO_MPV_PIDFILE' in _src_wrapper
          and 'echo $$ > "$1"' in _src_wrapper)
checar("a posição do visor é comparada no mesmo instante da do telão",
      "fim - inicio" in _SRC and "time.monotonic()" in _SRC)
checar("o F11 do visor é tela cheia (não o maximizar da Ordem)",
      'janela.bind("<F11>"' in _SRC
      and "_alternar_tela_cheia_visor" in _SRC
      and "atalho_f11=False" in _SRC)
checar("Esc e duplo clique saem/alternam a tela cheia",
      'janela.bind("<Escape>"' in _SRC
      and "_sair_tela_cheia_visor" in _SRC
      and 'janela.bind("<Double-Button-1>"' in _SRC
      and 'janela.attributes("-fullscreen", True)' in _SRC)
checar("a Ordem tem a caixa para ocultar a janela do vídeo",
      'text="Ocultar janela do vídeo"' in _src_ordem
      and "definir_visor_midia_oculto" in _src_ordem)
checar("a ocultação impede a reabertura do visor",
      "_visor_midia_oculto_usuario" in _SRC)

print()
if falhas:
    print(f"X {falhas} teste(s) falharam.")
    sys.exit(1)
print("OK todos os testes do visor de mídia do PC passaram.")
