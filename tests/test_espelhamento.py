"""Testes headless do espelhamento em 3+ monitores (vídeo e apresentação)."""
import base64
import io
import json
import os
import socket
import sys
import tempfile
import threading
import types

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
sys.path.insert(0, RAIZ)

from navepro.core import mediaplayer as mp  # noqa: E402
from navepro.core import player as player_mod  # noqa: E402
from navepro.core import telao as telao_mod  # noqa: E402
from navepro.core.monitores import MonitorInfo  # noqa: E402
from navepro.core.telao_grupo import TelaoGrupo  # noqa: E402

falhas = []


def check(nome, cond, extra=""):
    print(f"{'OK ' if cond else 'FALHA'} {nome}"
          f"{(' -> ' + str(extra)) if extra else ''}")
    if not cond:
        falhas.append(nome)


MONS = [
    MonitorInfo(0, 0, 1920, 1080, "DP-1", True),
    MonitorInfo(1920, 0, 1920, 1080, "HDMI-1"),
    MonitorInfo(0, 1080, 1920, 1080, "HDMI-2"),
]


def _novo_player():
    p = mp.MediaPlayer.__new__(mp.MediaPlayer)
    p.projection_monitors = [2, 3]
    p.monitor_index = 2
    p._players_extras = []
    p._player_mestre_espelho = None
    p._contador_pipe = 0
    p._espelho_round = 0
    p._extras_ultima_sync = 0.0
    p._ja_avisou_sem_mpv_espelho = False
    p.is_playing = False
    p.is_paused = False
    p._lancamento_desanexado = False
    p._ipc = None
    p._pipe_mpv = ""
    p._process = None
    p._player_pid = None
    p._process_lock = threading.Lock()
    p._root_after = None
    p._iniciar_fade_entrada = lambda: None
    return p


class _IpcFake:
    def __init__(self, pos=None, vivo=True):
        self.pos = pos
        self._vivo = vivo
        self.cmd = []
        self.pausas = []
        self.props = []
        self.fechado = False

    def vivo(self):
        return self._vivo

    def propriedade(self, nome, timeout=2.0):
        self.props.append((nome, timeout))
        return self.pos if nome == "time-pos" else None

    def comandar(self, cmd, timeout=2.0):
        self.cmd.append((list(cmd), timeout))
        return True, None

    def definir_pausa(self, pausado, timeout=3.0):
        self.pausas.append((pausado, timeout))
        return True

    def fechar(self):
        self.fechado = True
        self._vivo = False


class _ProcFake:
    _prox = 1000

    def __init__(self, cmd, **kw):
        _ProcFake._prox += 1
        self.pid = _ProcFake._prox
        self.cmd = cmd
        self.kw = kw
        self.returncode = None

    def poll(self):
        return self.returncode


# ── 1) Configuração de monitores e comando ───────────────────────────
_orig = {
    "get_monitors": mp.get_monitors_config,
    "win": mp._eh_windows,
    "way": mp._eh_wayland,
    "flat": mp._eh_flatpak,
    "loc": mp.localizar_executavel,
    "popen": mp.subprocess.Popen,
    "imgrab": telao_mod.ImageGrab,
    "imgtk": telao_mod.ImageTk,
}
try:
    mp.get_monitors_config = lambda: MONS
    p = _novo_player()
    cfg = p._config_monitores_espelho()
    check("usa os monitores de projeção escolhidos",
          [(c[0], c[1].name, c[2]) for c in cfg]
          == [(2, "HDMI-1", 1), (3, "HDMI-2", 2)], str(cfg))
    p.projection_monitors = [2, 2, 99, 3]
    check("deduplica índices e ignora inválidos",
          p._indices_projecao_espelho() == [2, 99, 3]
          and [(c[0], c[1].name) for c in p._config_monitores_espelho()]
          == [(2, "HDMI-1"), (3, "HDMI-2")])
    p.projection_monitors = [2]
    check("um monitor só não ativa o espelho de vídeo",
          p._config_monitores_espelho() == [])

    mp._eh_windows = lambda: False
    mp._eh_wayland = lambda: False
    mp._eh_flatpak = lambda: False
    mp.localizar_executavel = lambda nome: (
        "/usr/bin/mpv" if nome == "mpv" else None)
    p = _novo_player()
    mon = MONS[1]
    cmd_m = p._montar_comando_mpv_espelhado(
        "/tmp/video.mp4", mon, 1, "/tmp/ipc1.sock", mudo=False)
    check("mestre do espelho toca com áudio e IPC próprio",
          "--fullscreen" in cmd_m and "--screen=1" in cmd_m
          and "--fs-screen=1" in cmd_m
          and "--input-ipc-server=/tmp/ipc1.sock" in cmd_m
          and "--hwdec=auto-safe" in cmd_m
          and "--mute=yes" not in cmd_m and "--ao=null" not in cmd_m
          and "--aid=no" not in cmd_m
          and cmd_m[-2:] == ["--", "/tmp/video.mp4"], cmd_m)
    cmd_e = p._montar_comando_mpv_espelhado(
        "/tmp/video.mp4", MONS[2], 2, "/tmp/ipc2.sock", mudo=True)
    check("extra do espelho fica mudo, sem áudio e tem IPC individual",
          "--mute=yes" in cmd_e and "--ao=null" in cmd_e
          and "--aid=no" in cmd_e
          and "--hwdec=auto-safe" in cmd_e
          and "--input-ipc-server=/tmp/ipc2.sock" in cmd_e, cmd_e)
    cmd_u = p._montar_comando_mpv_espelhado(
        "https://youtu.be/abc", mon, 1, "/tmp/ipc3.sock", mudo=True)
    check("URL espelhada usa as mesmas opções do yt-dlp",
          "--ytdl-raw-options=extractor-args=youtube:player_client=android"
          in cmd_u and "https://youtu.be/abc" in cmd_u, cmd_u)

    avisos = []
    p._avisar = avisos.append
    mp.localizar_executavel = lambda nome: None
    p.projection_monitors = [2, 3]
    check("sem mpv o espelhamento cai no player único e avisa",
          p._deve_espelhar_video("/tmp/video.mp4") is False
          and len(avisos) == 1)
    check("o aviso de falta de mpv aparece só uma vez",
          p._deve_espelhar_video("/tmp/video.mp4") is False
          and len(avisos) == 1)

    # ── 2) Lançamento das instâncias extras ─────────────────────────
    mp.localizar_executavel = lambda nome: (
        "/usr/bin/mpv" if nome == "mpv" else None)
    mp.subprocess.Popen = _ProcFake
    p = _novo_player()
    p._cliente_ipc_mpv = lambda caminho: types.SimpleNamespace(
        conectar=lambda: False, fechar=lambda: None, vivo=lambda: False)
    ok = p._iniciar_reproducao_espelhada(
        "/tmp/video.mp4", 1920, 0, 1920, 1080)
    check("inicia mestre + extra", ok is True
          and len(p._players_extras) == 1
          and p._player_mestre_espelho is not None
          and p._process is p._player_mestre_espelho["processo"])
    mestre = p._player_mestre_espelho
    extra = p._players_extras[0]
    check("mestre e extra usam comandos distintos",
          "--mute=yes" not in mestre["processo"].cmd
          and "--mute=yes" in extra["processo"].cmd
          and "--aid=no" not in mestre["processo"].cmd
          and "--aid=no" in extra["processo"].cmd
          and mestre["ipc_caminho"] != extra["ipc_caminho"],
          (mestre["ipc_caminho"], extra["ipc_caminho"]))
    check("estado de reprodução fica ativo",
          p.is_playing is True and p.is_paused is False)
    p._encerrar_players_extras()
    p._fechar_ipc()
    check("encerrar extras limpa a lista e desativa o mestre",
          p._players_extras == [] and extra["ativo"] is False
          and mestre["ativo"] is False and p._player_mestre_espelho is None)

    # ── 3) Sincronização dos extras pelo IPC ────────────────────────
    p = _novo_player()
    p.is_playing = True
    p.obter_tempo_decorrido = lambda: 10.0

    ipc_seek = _IpcFake(10.8)
    entrada_seek = {"ipc": ipc_seek, "pausado": False, "velocidade": 0.92}
    p._players_extras = [entrada_seek]
    p._sincronizar_players_extras()
    check("desvio grande faz seek absoluto e volta à velocidade normal",
          any(c[0][:3] == ["seek", 10.0, "absolute"]
              for c in ipc_seek.cmd)
          and any(c[0] == ["set_property", "speed", 1.0]
                  for c in ipc_seek.cmd)
          and entrada_seek["velocidade"] == 1.0, ipc_seek.cmd)

    ipc_seek2 = _IpcFake(10.8)
    p._players_extras = [{"ipc": ipc_seek2, "pausado": False}]
    p._sincronizar_players_extras()
    check("seek não reenvia speed 1 quando ele já está em 1",
          any(c[0][:3] == ["seek", 10.0, "absolute"]
              for c in ipc_seek2.cmd)
          and not any(c[0][:2] == ["set_property", "speed"]
                      for c in ipc_seek2.cmd), ipc_seek2.cmd)

    ipc_rapido = _IpcFake(10.2)
    entrada_rapida = {"ipc": ipc_rapido, "pausado": False}
    p._players_extras = [entrada_rapida]
    p._sincronizar_players_extras()
    check("extra adiantado recebe speed > 1",
          any(c[0] == ["set_property", "speed", 1.08]
              for c in ipc_rapido.cmd)
          and entrada_rapida["velocidade"] == 1.08, ipc_rapido.cmd)
    p._sincronizar_players_extras()
    check("speed já aplicada não é reenviada",
          len(ipc_rapido.cmd) == 1, ipc_rapido.cmd)

    ipc_lento = _IpcFake(9.75)
    p._players_extras = [{"ipc": ipc_lento, "pausado": False}]
    p._sincronizar_players_extras()
    check("extra atrasado recebe speed < 1",
          any(c[0] == ["set_property", "speed", 0.92]
              for c in ipc_lento.cmd), ipc_lento.cmd)

    ipc_ok = _IpcFake(10.05)
    p._players_extras = [{"ipc": ipc_ok, "pausado": False,
                          "velocidade": 1.0}]
    p._sincronizar_players_extras()
    check("desvio pequeno não reenvia speed 1 quando já está em 1",
          not any(c[0][:2] == ["set_property", "speed"]
                  for c in ipc_ok.cmd), ipc_ok.cmd)

    ipc_volta = _IpcFake(10.05)
    entrada_volta = {"ipc": ipc_volta, "pausado": False,
                     "velocidade": 1.08}
    p._players_extras = [entrada_volta]
    p._sincronizar_players_extras()
    check("desvio pequeno devolve speed 1 uma vez",
          [c[0] for c in ipc_volta.cmd
           if c[0][:2] == ["set_property", "speed"]]
          == [["set_property", "speed", 1.0]]
          and entrada_volta["velocidade"] == 1.0, ipc_volta.cmd)
    p._sincronizar_players_extras()
    check("sincronia seguinte não repete speed 1",
          len(ipc_volta.cmd) == 1, ipc_volta.cmd)

    p_sync = _novo_player()
    p_sync.is_playing = True
    p_sync._players_extras = [{}]
    chamadas_sync = []
    p_sync._sincronizar_espelhamento = (
        lambda forcar=False: chamadas_sync.append(forcar))
    p_sync.sincronizar_tempo_dbus()
    check("status do painel não força sincronia extra no espelho",
          chamadas_sync == [], chamadas_sync)

    ipc_p = _IpcFake(10.0)
    p._players_extras = [{"ipc": ipc_p, "pausado": False}]
    p.is_paused = True
    p._sincronizar_players_extras()
    check("extra é pausado junto com o mestre",
          (True, 0.3) in ipc_p.pausas
          and p._players_extras[0]["pausado"] is True
          and ipc_p.props == [], ipc_p.pausas)
    p.is_paused = False
    p._sincronizar_players_extras()
    check("extra é despausado ao retomar",
          (False, 0.3) in ipc_p.pausas
          and p._players_extras[0]["pausado"] is False, ipc_p.pausas)

    ipc_m = _IpcFake(10.0)
    ipc_e = _IpcFake(10.0)
    p._ipc = ipc_m
    p._players_extras = [{"ipc": ipc_e, "pausado": False}]
    p.is_paused = False
    ok_p = p._definir_pausa_espelhada(True)
    check("pausa espelhada age no mestre e nos extras",
          ok_p is True and (True, 0.8) in ipc_m.pausas
          and (True, 0.3) in ipc_e.pausas)

    # ── 4) Limpeza de sockets/pidfiles e cliente IPC ───────────────
    pasta = tempfile.mkdtemp(prefix="navepro-espelho-")
    sock = os.path.join(pasta, "ipc.sock")
    pidfile = os.path.join(pasta, "mpv.pid")
    open(sock, "w", encoding="utf-8").close()
    open(pidfile, "w", encoding="utf-8").close()
    ipc = _IpcFake()
    ipc.fechado = False
    p._players_extras = [{
        "ativo": True, "ipc": ipc, "processo": _ProcFake(["mpv"]),
        "pidfile": pidfile, "ipc_caminho": sock, "pausado": False,
    }]
    p._encerrar_players_extras()
    check("limpeza pede quit, fecha IPC e apaga socket/pidfile",
          any(c[0] == ["quit"] for c in ipc.cmd) and ipc.fechado
          and not os.path.exists(sock) and not os.path.exists(pidfile))

    ipc2 = _IpcFake()
    p._player_mestre_espelho = {"ativo": True, "ipc": ipc2}
    p._ipc = ipc2
    p._fechar_ipc()
    check("fechar IPC desativa o mestre do espelho",
          p._ipc is None and p._player_mestre_espelho is None
          and ipc2.fechado is True)

    if os.name == "nt":
        print("--  Cliente IPC unix: pulado no Windows")
    else:
        # ── 4b) Cliente IPC unix (Linux/macOS) ──────────────────────────
        caminho_sock = os.path.join(pasta, "cliente.sock")
        servidor = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        servidor.bind(caminho_sock)
        servidor.listen(1)
        servidor.settimeout(3.0)
        recebidos = []

        def _servidor_ipc():
            try:
                conexao, _ = servidor.accept()
            except OSError:
                return
            with conexao:
                conexao.settimeout(2.0)
                acumulado = b""
                while len(recebidos) < 3:
                    try:
                        dados = conexao.recv(4096)
                    except OSError:
                        return
                    if not dados:
                        return
                    acumulado += dados
                    while b"\n" in acumulado:
                        linha, acumulado = acumulado.split(b"\n", 1)
                        try:
                            pedido = json.loads(linha)
                        except ValueError:
                            continue
                        recebidos.append(pedido)
                        rid = pedido.get("request_id")
                        cmd = pedido.get("command") or []
                        resposta = {"request_id": rid, "error": "success"}
                        if cmd[:2] == ["get_property", "time-pos"]:
                            resposta["data"] = 12.5
                        conexao.sendall(b'{"event":"property-change"}\n'
                                        + (json.dumps(resposta) + "\n").encode())

        thread_srv = threading.Thread(target=_servidor_ipc, daemon=True)
        thread_srv.start()
        cli = player_mod.ClienteMpvIpcUnix(caminho_sock, timeout_conexao=2.0)
        try:
            conectou = cli.conectar()
            pos = cli.propriedade("time-pos", timeout=1.0) if conectou else None
            pausou = cli.definir_pausa(True, timeout=1.0) if conectou else False
            cli.encerrar(timeout=1.0)
            check("cliente unix conecta, ignora eventos e lê propriedade",
                  conectou is True and pos == 12.5 and pausou is True
                  and cli.vivo() is True, (recebidos, pos, pausou))
            cli.fechar()
            check("cliente unix envia comandos em JSON e fecha",
                  cli.vivo() is False
                  and any(r.get("command") == ["set_property", "pause", True]
                          for r in recebidos)
                  and any(r.get("command") == ["quit"] for r in recebidos))
        finally:
            cli.fechar()
            servidor.close()
            thread_srv.join(timeout=1.0)
            try:
                os.remove(caminho_sock)
            except OSError:
                pass
            try:
                os.rmdir(pasta)
            except OSError:
                pass

    # ── 5) Grupo: espelho de apresentação nos extras ───────────────
    class _RootFake:
        def __init__(self):
            self.updates = 0
            self.attrs = []
            self.lifts = 0
            self.deiconified = 0

        def update(self):
            self.updates += 1

        def attributes(self, *args):
            self.attrs.append(args)

        def lift(self):
            self.lifts += 1

        def deiconify(self):
            self.deiconified += 1

        def winfo_exists(self):
            return True

    class _PrincipalFake:
        def __init__(self):
            self._monitor = MONS[1]
            self.mostrando_relogio = True
            self.rodando = True
            self.root = _RootFake()
            self.chamadas = []

        def preparar_video(self):
            self.chamadas.append("preparar_video")

        def preparar_apresentacao(self):
            self.chamadas.append("preparar_apresentacao")

        def restaurar_tela(self):
            self.chamadas.append("restaurar_tela")

        def update(self):
            self.chamadas.append("update")

    class _ExtraFake:
        def __init__(self, ok=True):
            self.ok = ok
            self.root = _RootFake()
            self.mostrando_relogio = True
            self.rodando = True
            self.chamadas = []
            self.iniciados = []
            self.bombeou = 0

        def iniciar_espelhamento_tela(self, bbox):
            self.iniciados.append(bbox)
            self.chamadas.append(("iniciar", bbox))
            return self.ok

        def parar_espelhamento_tela(self):
            self.chamadas.append("parar")

        def _bombear_espelhamento_tela(self):
            self.bombeou += 1

        def preparar_video(self):
            self.chamadas.append("preparar_video")

        def restaurar_tela(self):
            self.chamadas.append("restaurar_tela")

    prim = _PrincipalFake()
    e1, e2 = _ExtraFake(), _ExtraFake()
    g = TelaoGrupo([prim, e1, e2])
    check("grupo começa sem espelho de apresentação",
          g.tem_espelhamento_apresentacao is False)
    bbox_esperado = (1920, 0, 3840, 1080)
    ok_g = g.iniciar_espelhamento_apresentacao()
    check("inicia espelho nos extras com a geometria do principal",
          ok_g is True and g.tem_espelhamento_apresentacao is True
          and e1.iniciados == [bbox_esperado]
          and e2.iniciados == [bbox_esperado]
          and getattr(prim, "_espelho_apresentacao_principal", False) is True
          and "preparar_apresentacao" in prim.chamadas
          and "preparar_video" not in prim.chamadas,
          str(prim.chamadas))
    g.update()
    check("update do grupo bombeia quadros dos extras",
          e1.bombeou == 1 and e2.bombeou == 1
          and e1.root.updates == 1 and prim.chamadas.count("update") == 1)
    g.parar_espelhamento_apresentacao()
    check("parar desliga extras e libera o principal",
          g.tem_espelhamento_apresentacao is False
          and getattr(prim, "_espelho_apresentacao_principal", False) is False
          and e1.chamadas[-1] == "parar" and e2.chamadas[-1] == "parar")
    g.iniciar_espelhamento_apresentacao()
    g.restaurar_tela()
    check("restaurar_tela encerra o espelho e restaura todos",
          g.tem_espelhamento_apresentacao is False
          and e1.chamadas[-1] == "restaurar_tela"
          and prim.chamadas[-1] == "restaurar_tela")
    g.iniciar_espelhamento_apresentacao()
    g.preparar_video()
    check("preparar_video encerra o espelho e prepara todos",
          g.tem_espelhamento_apresentacao is False
          and e1.chamadas[-1] == "preparar_video"
          and prim.chamadas[-1] == "preparar_video")
    prim2 = _PrincipalFake()
    g2 = TelaoGrupo([prim2])
    check("um monitor só não tenta espelhar apresentação",
          g2.iniciar_espelhamento_apresentacao() is False
          and g2.tem_espelhamento_apresentacao is False)
    prim3 = _PrincipalFake()
    e3 = _ExtraFake(ok=False)
    g3 = TelaoGrupo([prim3, e3])
    check("falha no extra não marca espelho ativo",
          g3.iniciar_espelhamento_apresentacao() is False
          and g3.tem_espelhamento_apresentacao is False
          and getattr(prim3, "_espelho_apresentacao_principal",
                      False) is False)

    # ── 6) TelaoWindow: suspender/retomar/bombear/parar ────────────
    class _CanvasFake:
        def __init__(self):
            self.deleted = []
            self.created = []
            self.configs = []
            self.raised = []

        def delete(self, item):
            self.deleted.append(item)

        def create_image(self, *args, **kwargs):
            self.created.append((args, kwargs))
            return "item_novo"

        def itemconfig(self, item, **kwargs):
            self.configs.append((item, kwargs))

        def tag_raise(self, item):
            self.raised.append(item)

        def configure(self, **kwargs):
            self.configs.append(("configure", kwargs))

    t = telao_mod.TelaoWindow.__new__(telao_mod.TelaoWindow)
    t.root = _RootFake()
    t.canvas = _CanvasFake()
    t.rodando = True
    t._is_visible = False
    t._current_alpha = 0.0
    t._topmost_projecao = False
    t.mostrando_relogio = True
    t.mostrando_letra = False
    t.overlay_text = "hora"
    t.temp_text = "temp"
    t.ref_text = "ref"
    t._espelho_tela_ativo = True
    t._espelho_tela_pausado = False
    t._espelho_tela_bbox = (1920, 0, 3840, 1080)
    t._espelho_tela_thread = None
    t._espelho_tela_parar = None
    t._espelho_tela_lock = threading.Lock()
    t._espelho_tela_quadro = None
    t._espelho_tela_quadro_seq = 0
    t._espelho_tela_aplicado_seq = 0
    t._espelho_tela_img_item = "item_antigo"
    t._espelho_tela_photo = "foto_antiga"

    t._suspender_espelhamento_tela()
    check("suspender esconde o quadro antigo e pausa a captura",
          t._espelho_tela_pausado is True
          and "item_antigo" in t.canvas.deleted
          and t._espelho_tela_img_item is None
          and t._espelho_tela_photo is None)

    t._retomar_espelhamento_tela()
    check("retomar reexibe o telão extra e o mantém fora do relógio",
          t._espelho_tela_pausado is False
          and t.mostrando_relogio is False
          and t._is_visible is True
          and t.root.deiconified == 1
          and ("-alpha", 1.0) in t.root.attrs
          and ("-topmost", True) in t.root.attrs
          and ("configure", {"bg": "black"}) in t.canvas.configs)

    telao_mod.ImageTk = types.SimpleNamespace(
        PhotoImage=lambda quadro, master=None: ("foto", quadro, master))
    with t._espelho_tela_lock:
        t._espelho_tela_quadro = ("quadro", 1)
        t._espelho_tela_quadro_seq = 5
    t._bombear_espelhamento_tela()
    check("bombear cria a imagem do primeiro quadro",
          len(t.canvas.created) == 1
          and t._espelho_tela_img_item == "item_novo"
          and t._espelho_tela_aplicado_seq == 5
          and t._espelho_tela_photo == ("foto", ("quadro", 1), t.root))
    with t._espelho_tela_lock:
        t._espelho_tela_quadro = ("quadro", 2)
        t._espelho_tela_quadro_seq = 6
    t._bombear_espelhamento_tela()
    check("bombear atualiza o quadro e mantém a imagem no topo",
          any(item == "item_novo" and kwargs.get("image") ==
              ("foto", ("quadro", 2), t.root)
              for item, kwargs in t.canvas.configs)
          and "item_novo" in t.canvas.raised)

    evento = threading.Event()
    t._espelho_tela_parar = evento
    t._desativar_topmost_projecao = lambda: setattr(
        t, "_topmost_projecao", False)
    t.parar_espelhamento_tela()
    check("parar encerra a captura e remove o item",
          t._espelho_tela_ativo is False
          and evento.is_set() is True
          and t._espelho_tela_img_item is None
          and "item_novo" in t.canvas.deleted)

    # ── 6b) Início direto sem bbox usa a geometria do monitor ──────
    t2 = telao_mod.TelaoWindow.__new__(telao_mod.TelaoWindow)
    t2.root = _RootFake()
    t2.canvas = _CanvasFake()
    t2.rodando = True
    t2._is_visible = False
    t2._current_alpha = 0.0
    t2._topmost_projecao = False
    t2.mostrando_relogio = True
    t2.mostrando_letra = False
    t2.overlay_text = "hora"
    t2.temp_text = "temp"
    t2.ref_text = "ref"
    t2._monitor = MonitorInfo(1920, 0, 1920, 1080, "HDMI-1")
    t2._espelho_tela_ativo = False
    t2._espelho_tela_pausado = False
    t2._espelho_tela_bbox = None
    t2._espelho_tela_thread = None
    t2._espelho_tela_parar = None
    t2._espelho_tela_lock = threading.Lock()
    t2._espelho_tela_quadro = None
    t2._espelho_tela_quadro_seq = 0
    t2._espelho_tela_aplicado_seq = 0
    t2._espelho_tela_img_item = None
    t2._espelho_tela_photo = None
    t2._loop_espelhamento_tela = lambda bbox, largura, altura, parar: None
    telao_mod.ImageGrab = object()
    telao_mod.ImageTk = object()
    t2._desativar_topmost_projecao = lambda: setattr(
        t2, "_topmost_projecao", False)
    iniciou = t2.iniciar_espelhamento_tela()
    check("iniciar sem bbox usa a área do monitor em formato bbox",
          iniciou is True and t2._espelho_tela_bbox
          == (1920, 0, 3840, 1080), t2._espelho_tela_bbox)
    t2.parar_espelhamento_tela()

    # ── 6c) Captura com fallback (ImageGrab falhando -> ffmpeg) ────
    png_buf = io.BytesIO()
    telao_mod.Image.new("RGB", (10, 10), (255, 0, 0)).save(
        png_buf, format="PNG")
    png_red = png_buf.getvalue()
    chamadas_captura = []
    orig_which = telao_mod.shutil.which
    orig_run = telao_mod.subprocess.run
    orig_grab = telao_mod.ImageGrab
    orig_display = os.environ.get("DISPLAY")
    orig_wayland = telao_mod._eh_wayland
    orig_linux = telao_mod._eh_linux

    class _GrabFalha:
        def __init__(self):
            self.tentativas = 0

        def grab(self, *args, **kwargs):
            self.tentativas += 1
            raise OSError("X get_image failed")

    grab_falha = _GrabFalha()

    def _which_fake(nome):
        return "/usr/bin/ffmpeg" if nome == "ffmpeg" else None

    def _run_fake(cmd, **kwargs):
        chamadas_captura.append(list(cmd))
        return types.SimpleNamespace(returncode=0, stdout=png_red,
                                     stderr=b"")

    t3 = telao_mod.TelaoWindow.__new__(telao_mod.TelaoWindow)
    t3._espelho_captura_backend = None
    t3._espelho_captura_falhos = set()
    try:
        telao_mod.ImageGrab = grab_falha
        telao_mod.shutil.which = _which_fake
        telao_mod.subprocess.run = _run_fake
        telao_mod._eh_wayland = lambda: False
        telao_mod._eh_linux = lambda: True
        os.environ["DISPLAY"] = ":0"
        quadro = t3._capturar_quadro_espelhado(
            (1920, 0, 3840, 1080), 1920, 1080)
        check("ImageGrab com erro cai no ffmpeg x11grab e redimensiona",
              quadro is not None and quadro.size == (1920, 1080)
              and quadro.getpixel((10, 10)) == (255, 0, 0)
              and t3._espelho_captura_backend == "ffmpeg"
              and chamadas_captura
              and "x11grab" in chamadas_captura[-1]
              and ":0+1920,0" in chamadas_captura[-1]
              and "1920x1080" in chamadas_captura[-1],
              chamadas_captura[-1] if chamadas_captura else None)
        antes = grab_falha.tentativas
        t3._capturar_quadro_espelhado((1920, 0, 3840, 1080), 1920, 1080)
        check("backend ffmpeg fica em cache e não repete o ImageGrab",
              grab_falha.tentativas == antes
              and len(chamadas_captura) == 2)
    finally:
        telao_mod.ImageGrab = orig_grab
        telao_mod.shutil.which = orig_which
        telao_mod.subprocess.run = orig_run
        telao_mod._eh_wayland = orig_wayland
        telao_mod._eh_linux = orig_linux
        if orig_display is None:
            os.environ.pop("DISPLAY", None)
        else:
            os.environ["DISPLAY"] = orig_display

    # ── 6d) Foto do espelho sem PIL.ImageTk (Tk nativo com PNG) ────
    orig_imagetk = telao_mod.ImageTk
    orig_tk_photo = telao_mod.tk.PhotoImage

    class _PhotoFake:
        def __init__(self, master=None, data=None):
            self.master = master
            self.data = data

    try:
        telao_mod.ImageTk = None
        telao_mod.tk.PhotoImage = _PhotoFake
        t4 = telao_mod.TelaoWindow.__new__(telao_mod.TelaoWindow)
        t4.root = object()
        foto = t4._criar_foto_espelho(
            telao_mod.Image.new("RGB", (4, 4), (1, 2, 3)))
        decodificado = None
        if foto is not None and getattr(foto, "data", None):
            decodificado = telao_mod.Image.open(
                io.BytesIO(base64.b64decode(foto.data)))
        check("sem ImageTk converte o quadro em PhotoImage PNG do Tk",
              foto is not None and foto.master is t4.root
              and decodificado is not None
              and decodificado.size == (4, 4)
              and decodificado.getpixel((0, 0)) == (1, 2, 3))
    finally:
        telao_mod.ImageTk = orig_imagetk
        telao_mod.tk.PhotoImage = orig_tk_photo

    # ── 6e) XComposite na thread Tk e alvo repassado pelo grupo ────
    class _CanvasEspelhoFake:
        def __init__(self):
            self.created = []
            self.configs = []
            self.raised = []

        def create_image(self, *args, **kwargs):
            self.created.append((args, kwargs))
            return len(self.created)

        def itemconfig(self, item, **kwargs):
            self.configs.append((item, kwargs))

        def tag_raise(self, item):
            self.raised.append(item)

    t5 = telao_mod.TelaoWindow.__new__(telao_mod.TelaoWindow)
    t5.canvas = _CanvasEspelhoFake()
    t5._espelho_tela_ativo = True
    t5._espelho_tela_pausado = False
    t5._espelho_tela_bbox = (1920, 0, 3840, 1080)
    t5._espelho_tela_lock = threading.Lock()
    t5._espelho_tela_quadro = None
    t5._espelho_tela_quadro_seq = 0
    t5._espelho_tela_aplicado_seq = 0
    t5._espelho_tela_img_item = None
    t5._espelho_tela_photo = None
    t5.mostrando_relogio = True
    t5._espelho_alvo_apresentacao = {"janela": 123}
    t5._capturar_com_xcomposite = lambda _bbox: telao_mod.Image.new(
        "RGB", (20, 10), (0, 255, 0))
    t5._criar_foto_espelho = lambda quadro: types.SimpleNamespace(
        imagem=quadro)
    orig_xcomp = telao_mod._xcomposite_bibliotecas
    orig_linux_xcomp = telao_mod._eh_linux
    try:
        telao_mod._xcomposite_bibliotecas = lambda: (object(), object())
        telao_mod._eh_linux = lambda: True
        t5._bombear_espelhamento_tela()
    finally:
        telao_mod._xcomposite_bibliotecas = orig_xcomp
        telao_mod._eh_linux = orig_linux_xcomp
    item_criado = t5.canvas.created[0] if t5.canvas.created else None
    check("bombear usa XComposite na thread Tk e redimensiona o quadro",
          t5._espelho_xcomposite_ativo is True
          and t5.mostrando_relogio is False
          and item_criado is not None
          and item_criado[1].get("image").imagem.size == (1920, 1080)
          and t5.canvas.raised == [1])

    alvo_fake = {"janela": None, "cancelado": False}
    prim5 = _PrincipalFake()
    e5 = _ExtraFake()
    g5 = TelaoGrupo([prim5, e5])
    g5.iniciar_espelhamento_apresentacao(alvo_fake)
    check("grupo repassa o alvo da apresentação aos telões extras",
          getattr(e5, "_espelho_alvo_apresentacao", None) is alvo_fake)

    # ── 6f) Navegação por teclado num telão qualquer atinge o grupo ─
    class _GrupoNavegacaoFake:
        def __init__(self):
            self._em_slides = True
            self.passos = []

        def _raiz_viva(self):
            return True

        def slide_proximo(self):
            self.passos.append("proximo")
            return True

        def slide_anterior(self):
            self.passos.append("anterior")
            return True

    grupo_nav = _GrupoNavegacaoFake()
    t6 = telao_mod.TelaoWindow.__new__(telao_mod.TelaoWindow)
    t6._em_slides = False
    t6._telao_grupo = grupo_nav
    t6.slide_proximo = lambda: (_ for _ in ()).throw(
        AssertionError("navegou só o telão local"))
    t6.slide_anterior = lambda: (_ for _ in ()).throw(
        AssertionError("navegou só o telão local"))
    t6._navegar_slides_controle(types.SimpleNamespace(keysym="Right"))
    t6._navegar_slides_controle(types.SimpleNamespace(keysym="Left"))
    check("tecla num telão espelhado navega o grupo inteiro",
          grupo_nav.passos == ["proximo", "anterior"], grupo_nav.passos)

    prim_nav = _PrincipalFake()
    extra_nav = _ExtraFake()
    TelaoGrupo([prim_nav, extra_nav])
    check("grupo registra referência nos telões para delegar teclado",
          getattr(prim_nav, "_telao_grupo", None) is not None
          and getattr(extra_nav, "_telao_grupo", None)
          is getattr(prim_nav, "_telao_grupo", None))

    # ── 7) Fiação no fluxo da Ordem de Serviço e no loop principal ─
    src_exec = open(os.path.join(
        RAIZ, "navepro", "ui", "execucao_servico.py"),
        encoding="utf-8").read()
    check("execução do serviço inicia espelho opcional após abrir a apresentação",
          "iniciar_espelhamento_apresentacao" in src_exec)
    src_app = open(os.path.join(RAIZ, "NavePro.py"), encoding="utf-8").read()
    check("loop principal atualiza o grupo durante o espelho",
          "tem_espelhamento_apresentacao" in src_app
          and "150 if espelhando else 500" in src_app)
finally:
    mp.get_monitors_config = _orig["get_monitors"]
    mp._eh_windows = _orig["win"]
    mp._eh_wayland = _orig["way"]
    mp._eh_flatpak = _orig["flat"]
    mp.localizar_executavel = _orig["loc"]
    mp.subprocess.Popen = _orig["popen"]
    telao_mod.ImageGrab = _orig["imgrab"]
    telao_mod.ImageTk = _orig["imgtk"]

print("\n" + ("TODOS OS CASOS PASSARAM" if not falhas else f"FALHAS: {falhas}"))
sys.exit(1 if falhas else 0)
