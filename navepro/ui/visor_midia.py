"""Visor de mídia do operador (prévia do vídeo no computador).

Replica no PC o painel que o controle remoto mostra na aba "Projeção": uma
janela independente com o vídeo em reprodução (mudo), Play/Pause, Parar,
maximizar, minimizar, tela cheia e fechar. Ela abre por padrão maximizada,
ocupando a área disponível do monitor do operador; o botão ⛶ (Restaurar)
devolve o tamanho pequeno anterior (400x300 no canto inferior direito). Não
fica presa a nada: pode ser movida, redimensionada, maximizada ou minimizada
como qualquer janela.

O visor é uma janela normal (com botão nativo de minimizar), independente da
Ordem. Ele usa `-topmost`: fica sempre por cima de TODAS as janelas do
NavePro (e das demais aplicações), mesmo quando o foco está em outra janela.

F11 (com o visor em foco) e duplo clique alternam tela cheia; F11 de novo
ou Esc voltam ao tamanho normal. A opção "Ocultar janela do vídeo" (na Ordem
de Projeção e no painel principal) esconde o visor e impede que ele reabra
até a opção ser desmarcada.

O vídeo é renderizado por uma SEGUNDA instância do mpv embutida no Tk pelo
`--wid` (nenhum áudio e nenhum controle sobre o player do telão). O processo
tem IPC próprio e é sincronizado com a posição/estado do `MediaPlayer`; se o
mpv não estiver instalado (ou não aceitar embutir), a janela mostra um aviso
em vez de derrubar o aplicativo.
"""

from __future__ import annotations

import itertools
import json
import os
import socket
import subprocess
import tempfile
import threading
import time
import tkinter as tk

from navepro.core.ambiente import (
    _ambiente_sem_appimage,
    _eh_flatpak,
    _eh_wayland,
    _eh_windows,
)
from navepro.core.log import get_logger
from navepro.core.paths import DATA_USER_DIR
from navepro.core.player import ClienteMpvIpc, localizar_executavel
from navepro.core.textos import detectar_tipo_arquivo
from navepro.core.util_tk import _habilitar_maximizar_janela

log = get_logger("visor_midia")

# Tamanho inicial fixo (400x300) e margem no canto inferior direito do
# monitor do operador. Depois de aberta, a janela é livre para mover/redimensionar.
_VISOR_LARGURA = 400
_VISOR_ALTURA = 300
_VISOR_MARGEM = 12
# Intervalo do acompanhamento (estado do player e posição do visor).
_VISOR_TICK_MS = 250
# Consulta o IPC do mpv com frequência: o visor é uma segunda reprodução e
# sem isso o desvio em relação ao telão fica visível.
_VISOR_SYNC_S = 0.45
# Desvio a partir do qual vale a pena buscar de novo no mpv. Abaixo disso,
# ajusta só a velocidade (sem "pulos" na imagem).
_VISOR_DESVIO_SEEK = 0.25
_VISOR_DESVIO_FINO = 0.06
_VISOR_VEL_LENTA = 0.9
_VISOR_VEL_RAPIDA = 1.1
_VISOR_TIMEOUT_IPC = 0.25

_CONTADOR_IPC = itertools.count(1)


def _geometria_visor(area: tuple[int, int, int, int]
                     ) -> tuple[int, int, int, int]:
    """Geometria inicial `(x, y, w, h)`: 400x300 no canto inferior direito.

    `area` é o retângulo `(x, y, largura, altura)` do monitor do operador.
    Serve só para a primeira abertura. Depois disso o visor é uma janela
    independente e o operador decide onde colocá-la.
    """
    ax, ay, aw, ah = (int(v) for v in area)
    aw = max(1, aw)
    ah = max(1, ah)
    w = max(1, min(_VISOR_LARGURA, aw))
    h = max(1, min(_VISOR_ALTURA, ah))
    x = max(ax, ax + aw - w - _VISOR_MARGEM)
    y = max(ay, ay + ah - h - _VISOR_MARGEM)
    return (x, y, w, h)


def _caminho_ipc_visor(windows: bool, indice: int,
                       pasta: str | None = None) -> str:
    """Caminho único do IPC do mpv do visor (named pipe ou unix socket).

    ``pasta`` permite escolher um diretório compartilhado com o host. No
    Flatpak o ``/tmp`` é privado do sandbox e o mpv do visor roda no HOST
    (via ``flatpak-spawn``); o socket precisa ficar em ``~/.navepro``, que o
    manifesto expõe nos dois lados. Sem ``pasta``, usa a pasta temporária.
    """
    if windows:
        return f"\\\\.\\pipe\\navepro-visor-{os.getpid()}-{indice}"
    pasta = pasta or tempfile.gettempdir()
    return os.path.join(pasta,
                        f"navepro-visor-{os.getpid()}-{indice}.sock")


def _montar_comando_visor(executavel: str, wid: int, ipc: str,
                          arquivo: str, posicao: float = 0.0,
                          pausado: bool = False,
                          wayland: bool = False) -> list[str]:
    """Comando do mpv embutido no `wid` do Tk, mudo e com IPC próprio."""
    cmd = [
        executavel,
        "--no-config",
        "--really-quiet",
        "--no-terminal",
        "--hwdec=auto-safe",
        f"--wid={int(wid)}",
        "--no-border",
        "--no-osc",
        "--no-osd-bar",
        "--no-input-default-bindings",
        "--input-vo-keyboard=no",
        "--input-terminal=no",
        "--mute=yes",
        "--ao=null",
        "--volume=0",
        "--keep-open=no",
        f"--input-ipc-server={ipc}",
    ]
    if wayland:
        # A janela do Tk é X11 (XWayland); o mpv nativo Wayland ignora o
        # `--wid`, então força o mesmo caminho X11 já usado no telão, com
        # GPU e fallback para o VO x11.
        cmd.extend(["--vo=gpu,x11", "--gpu-context=x11egl"])
    if posicao and posicao > 0:
        cmd.append(f"--start={posicao:.3f}")
    cmd.append("--pause=yes" if pausado else "--pause=no")
    cmd.append(arquivo)
    return cmd


class _IpcMpvSocket:
    """Cliente JSON do IPC do mpv por unix socket (mesmo protocolo do pipe).

    O `ClienteMpvIpc` do projeto só existe para o named pipe do Windows.
    Este cliente cobre o Linux e mantém a MESMA interface (`comandar`,
    `propriedade`, `definir_pausa`), então o restante do visor não precisa
    saber em qual sistema está.
    """

    def __init__(self, caminho: str, timeout_conexao: float = 4.0) -> None:
        self.caminho = caminho
        self.timeout_conexao = timeout_conexao
        self._sock: socket.socket | None = None
        self._buffer = b""
        self._req_id = 0
        self._lock = threading.Lock()

    def conectar(self) -> bool:
        limite = time.monotonic() + self.timeout_conexao
        while time.monotonic() < limite:
            sock = None
            try:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.settimeout(0.25)
                sock.connect(self.caminho)
                self._sock = sock
                return True
            except OSError:
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
                time.sleep(0.05)
        return False

    def vivo(self) -> bool:
        return self._sock is not None

    def fechar(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _ler_linha(self, limite: float) -> str | None:
        sock = self._sock
        if sock is None:
            return None
        while time.monotonic() < limite:
            if b"\n" in self._buffer:
                linha, self._buffer = self._buffer.split(b"\n", 1)
                return linha.decode("utf-8", "replace")
            restante = max(0.01, limite - time.monotonic())
            try:
                sock.settimeout(min(restante, 0.1))
                dados = sock.recv(65536)
            except TimeoutError:
                continue
            except OSError:
                return None
            if not dados:
                return None
            self._buffer += dados
        return None

    def comandar(self, comando: list, timeout: float = _VISOR_TIMEOUT_IPC):
        sock = self._sock
        if sock is None:
            return False, None
        with self._lock:
            self._req_id += 1
            meu_id = self._req_id
            carga = json.dumps({"command": list(comando),
                                "request_id": meu_id}) + "\n"
            try:
                sock.sendall(carga.encode("utf-8"))
            except OSError:
                return False, None
            limite = time.monotonic() + timeout
            while True:
                linha = self._ler_linha(limite)
                if linha is None:
                    return False, None
                try:
                    dados = json.loads(linha)
                except ValueError:
                    continue
                if dados.get("request_id") != meu_id:
                    continue
                if dados.get("error") == "success":
                    return True, dados.get("data")
                return False, dados.get("data")

    def propriedade(self, nome: str, timeout: float = _VISOR_TIMEOUT_IPC):
        ok, dados = self.comandar(["get_property", nome], timeout=timeout)
        return dados if ok else None

    def definir_pausa(self, pausado: bool,
                      timeout: float = _VISOR_TIMEOUT_IPC) -> bool:
        ok, _ = self.comandar(["set_property", "pause", bool(pausado)],
                              timeout=timeout)
        return ok


class _VisorMpv:
    """Segunda instância do mpv, embutida e sincronizada com o telão."""

    def __init__(self, arquivo: str, wid: int, posicao: float = 0.0,
                 pausado: bool = False) -> None:
        self.arquivo = arquivo
        self.wid = wid
        self.posicao_inicial = max(0.0, float(posicao or 0.0))
        self.pausado_inicial = bool(pausado)
        self.executavel = localizar_executavel("mpv")
        self._process: subprocess.Popen | None = None
        self._ipc = None
        self._ipc_caminho = ""
        self._thread_ipc: threading.Thread | None = None
        self._thread_err: threading.Thread | None = None
        self._erro_saida: list[str] = []
        self._encerrando = False
        self.erro = ""

    def iniciar(self) -> bool:
        if not self.executavel:
            self.erro = ("O mpv não está instalado; a prévia do vídeo no "
                         "computador fica indisponível.")
            return False
        windows = _eh_windows()
        indice = next(_CONTADOR_IPC)
        # No Flatpak o mpv é lançado no host: um socket em /tmp (privado do
        # sandbox) nunca conectaria, e a prévia ficaria sem sincronia.
        es_flatpak = not windows and _eh_flatpak()
        pasta_ipc = DATA_USER_DIR if es_flatpak else None
        self._ipc_caminho = _caminho_ipc_visor(windows, indice, pasta_ipc)
        cmd = _montar_comando_visor(
            self.executavel, self.wid, self._ipc_caminho, self.arquivo,
            self.posicao_inicial, self.pausado_inicial,
            wayland=(not windows and _eh_wayland()))
        env = _ambiente_sem_appimage()
        if es_flatpak:
            # O shim mpv-host grava o PID do player em ~/.navepro/<nome>.pid.
            # A prévia usa um arquivo próprio para não sobrescrever o
            # mpv-host.pid do telão (o pause/stop do telão lê esse arquivo e
            # passaria a mirar no mpv da prévia).
            env["NAVEPRO_MPV_PIDFILE"] = os.path.join(
                DATA_USER_DIR, "mpv-host-visor.pid")
        try:
            self._process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                start_new_session=True,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            self.erro = f"Não foi possível abrir o mpv da prévia: {exc}"
            return False

        self._thread_err = threading.Thread(
            target=self._ler_stderr, args=(self._process,), daemon=True,
            name="navepro-visor-stderr")
        self._thread_err.start()

        # A conexão com o IPC pode levar alguns segundos (o mpv precisa
        # subir o servidor). Faz isso em segundo plano para não travar a
        # thread do Tk; até lá o vídeo já aparece, só sem sincronizar.
        cliente = (_IpcMpvSocket(self._ipc_caminho)
                   if not windows
                   else ClienteMpvIpc(self._ipc_caminho))
        self._thread_ipc = threading.Thread(
            target=self._conectar_ipc, args=(cliente,), daemon=True,
            name="navepro-visor-ipc")
        self._thread_ipc.start()
        return True

    def _conectar_ipc(self, cliente) -> None:
        try:
            conectado = cliente.conectar()
        except Exception:
            conectado = False
        if not conectado:
            try:
                cliente.fechar()
            except Exception:
                pass
            return
        if self._encerrando:
            try:
                cliente.fechar()
            except Exception:
                pass
            return
        self._ipc = cliente

    def _ler_stderr(self, proc) -> None:
        """Guarda as últimas mensagens do mpv (para log se ele encerrar)."""
        try:
            for linha in iter(proc.stderr.readline, b""):
                texto = linha.decode("utf-8", "replace").strip()
                if not texto:
                    continue
                self._erro_saida.append(texto)
                if len(self._erro_saida) > 20:
                    self._erro_saida.pop(0)
        except Exception:
            pass

    def mensagem_erro(self) -> str:
        """Saída de erro do mpv (só faz sentido depois que ele encerrou)."""
        proc = self._process
        if proc is not None and proc.poll() is None:
            return ""
        return "\n".join(self._erro_saida[-8:])

    def vivo(self) -> bool:
        proc = self._process
        return bool(proc is not None and proc.poll() is None)

    def pausar(self, pausado: bool) -> bool:
        ipc = self._ipc
        if ipc is None:
            return False
        try:
            return bool(ipc.definir_pausa(bool(pausado),
                                         timeout=_VISOR_TIMEOUT_IPC))
        except Exception:
            return False

    def posicao(self) -> float | None:
        ipc = self._ipc
        if ipc is None:
            return None
        try:
            valor = ipc.propriedade("time-pos", timeout=_VISOR_TIMEOUT_IPC)
        except Exception:
            return None
        try:
            return float(valor)
        except (TypeError, ValueError):
            return None

    def buscar(self, posicao: float) -> None:
        ipc = self._ipc
        if ipc is None:
            return
        try:
            ipc.comandar(["seek", float(max(0.0, posicao)),
                          "absolute+exact"], timeout=_VISOR_TIMEOUT_IPC)
        except Exception:
            pass

    def definir_velocidade(self, velocidade: float) -> bool:
        ipc = self._ipc
        if ipc is None:
            return False
        try:
            ok, _ = ipc.comandar(
                ["set_property", "speed", float(velocidade)],
                timeout=_VISOR_TIMEOUT_IPC)
            return bool(ok)
        except Exception:
            return False

    def encerrar(self) -> None:
        self._encerrando = True
        ipc = self._ipc
        self._ipc = None
        if ipc is not None:
            try:
                ipc.comandar(["quit"], timeout=0.2)
            except Exception:
                pass
            try:
                ipc.fechar()
            except Exception:
                pass
        proc = self._process
        self._process = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if not _eh_windows() and self._ipc_caminho:
            try:
                os.remove(self._ipc_caminho)
            except OSError:
                pass


class VisorMidiaMixin:
    """Janela independente de prévia do vídeo do NavePro.

    O acompanhamento é do aplicativo inteiro (não de uma janela específica):
    a prévia abre sempre que houver um vídeo em reprodução, venha ele da
    Ordem de Projeção ou da busca do painel principal.
    """

    def iniciar_visor_midia(self, ordem_janela=None) -> None:
        """Liga o acompanhamento da reprodução (uma única vez por execução).

        ``ordem_janela`` é aceito por compatibilidade com a Ordem de Projeção;
        a prévia agora vive enquanto o aplicativo estiver aberto, então abrir
        ou fechar a Ordem não a encerra.
        """
        if getattr(self, "_shutting_down", False):
            return
        if getattr(self, "_visor_midia_ativo", False):
            return
        self._encerrar_visor_midia()
        self._visor_midia_ativo = True
        self._visor_midia_ordem = ordem_janela
        self._visor_midia_janela = None
        self._visor_midia_palco = None
        self._visor_midia_mpv = None
        self._visor_midia_arquivo = ""
        self._visor_midia_titulo = ""
        self._visor_midia_oculto = False
        var_oculto = getattr(self, "_visor_midia_oculto_var", None)
        try:
            self._visor_midia_oculto_usuario = bool(
                var_oculto.get()) if var_oculto is not None else False
        except tk.TclError:
            self._visor_midia_oculto_usuario = False
        self._visor_midia_tela_cheia = False
        self._visor_midia_geo_antes_fs = ""
        self._visor_midia_pausado = False
        self._visor_midia_velocidade = 1.0
        self._visor_midia_erro = ""
        self._visor_midia_reiniciado = False
        self._visor_midia_ultimo_sync = 0.0
        self._visor_midia_tick = None
        self._visor_midia_bind_destroy = None
        self._visor_midia_reforco_agendado = False
        self._visor_midia_topo_ciclo = 0
        self._visor_midia_alternar_max = None
        self._visor_midia_btn_max = None
        self._visor_midia_btn_min = None
        if ordem_janela is not None:
            try:
                ordem_janela.update_idletasks()
            except tk.TclError:
                pass
            try:
                self._visor_midia_bind_destroy = ordem_janela.bind(
                    "<Destroy>", self._ao_destruir_ordem_visor, add="+")
            except tk.TclError:
                pass
        # `-topmost` sozinho não é honrado por alguns WMs (Ubuntu 26.04).
        # Em cada clique/foco em qualquer janela do NavePro, reergue o visor.
        if not getattr(self, "_visor_midia_bind_all_ativo", False):
            try:
                self.root.bind_all(
                    "<Button-1>", self._ao_interagir_navepro, add="+")
                self.root.bind_all(
                    "<FocusIn>", self._ao_interagir_navepro, add="+")
                self._visor_midia_bind_all_ativo = True
            except tk.TclError:
                pass
        self._agendar_visor_midia(0)

    def _var_oculto_visor(self):
        """BooleanVar compartilhada pelas caixas "Ocultar janela do vídeo"."""
        var = getattr(self, "_visor_midia_oculto_var", None)
        if var is None:
            var = tk.BooleanVar(
                master=getattr(self, "root", None),
                value=bool(getattr(self, "_visor_midia_oculto_usuario",
                                  False)))
            self._visor_midia_oculto_var = var
        return var

    def _alternar_visor_midia_oculto_checkbox(self) -> None:
        var = self._var_oculto_visor()
        self.definir_visor_midia_oculto(bool(var.get()))

    def _ao_destruir_ordem_visor(self, event=None) -> None:
        if event is not None and event.widget is not self._visor_midia_ordem:
            return
        self._encerrar_visor_midia()

    def _ordem_visor_viva(self) -> bool:
        ordem = getattr(self, "_visor_midia_ordem", None)
        if ordem is None:
            # Modo aplicativo: a prévia acompanha o NavePro, não uma janela.
            return True
        try:
            return bool(ordem.winfo_exists())
        except tk.TclError:
            return False

    def _agendar_visor_midia(self, atraso: int = _VISOR_TICK_MS) -> None:
        if getattr(self, "_shutting_down", False):
            return
        try:
            self._visor_midia_tick = self.root.after(
                atraso, self._tick_visor_midia)
        except tk.TclError:
            self._visor_midia_tick = None

    def _media_atual_para_visor(self) -> str | None:
        """Caminho do vídeo em reprodução, ou None (áudio/parado/URL)."""
        player = getattr(self, "player", None)
        if player is None or not bool(getattr(player, "is_playing", False)):
            return None
        playlist = list(getattr(player, "playlist", None) or [])
        try:
            indice = int(getattr(player, "index", 0) or 0)
        except (TypeError, ValueError):
            indice = 0
        if not (0 <= indice < len(playlist)):
            return None
        arquivo = str(playlist[indice] or "").strip()
        if not arquivo or arquivo.lower().startswith(("http://", "https://")):
            return None
        if detectar_tipo_arquivo(arquivo) != "video":
            return None
        return arquivo

    def _tick_visor_midia(self) -> None:
        self._visor_midia_tick = None
        if getattr(self, "_shutting_down", False):
            return
        if not self._ordem_visor_viva():
            self._encerrar_visor_midia()
            return
        if getattr(self, "_visor_midia_oculto_usuario", False):
            # Caixa "Ocultar janela do vídeo" marcada (painel ou Ordem de
            # Projeção): encerra a prévia (e o mpv) enquanto a opção estiver
            # ativa.
            if getattr(self, "_visor_midia_janela", None) is not None:
                self._destruir_visor_midia()
            self._visor_midia_arquivo = ""
            self._agendar_visor_midia()
            return
        arquivo = self._media_atual_para_visor()
        if arquivo is None:
            # O visor do celular também fecha quando a mídia termina/para.
            self._destruir_visor_midia()
            self._visor_midia_arquivo = ""
            self._visor_midia_oculto = False
            self._agendar_visor_midia()
            return
        if self._visor_midia_oculto and arquivo == self._visor_midia_arquivo:
            self._agendar_visor_midia()
            return
        self._visor_midia_oculto = False
        if self._visor_midia_janela is None:
            self._criar_visor_midia()
            # Só embute o mpv depois que o WM mapeou a janela; embutir no
            # mesmo ciclo em que ela nasce fazia o mpv sair na hora em
            # alguns ambientes.
            self._agendar_visor_midia(80)
            return
        if arquivo != self._visor_midia_arquivo:
            self._iniciar_mpv_visor(arquivo)
        else:
            self._sincronizar_visor_midia()
        # Enquanto o NavePro estiver ativo, garante que nenhuma janela dele
        # ficou por cima da prévia (fallback para WMs que ignoram -topmost).
        self._visor_midia_topo_ciclo = (
            getattr(self, "_visor_midia_topo_ciclo", 0) + 1) % 2
        if self._visor_midia_topo_ciclo == 0:
            self._garantir_visor_no_topo_navepro()
        self._agendar_visor_midia()

    def _criar_visor_midia(self) -> None:
        try:
            # Janela normal (minimiza/maximiza de verdade). Fica sempre por
            # cima de TODAS as janelas do NavePro via `-topmost`.
            janela = tk.Toplevel(self.root)
        except tk.TclError:
            return
        janela.title("🎬 Prévia da projeção")
        janela.configure(bg="#0d1117")
        self._aplicar_topmost_visor(janela)
        janela.protocol("WM_DELETE_WINDOW", self._fechar_visor_manual)
        janela.bind("<F11>", self._alternar_tela_cheia_visor, add="+")
        janela.bind("<Escape>", self._sair_tela_cheia_visor, add="+")
        janela.bind("<Double-Button-1>", self._alternar_tela_cheia_visor,
                    add="+")
        janela.bind("<Map>", self._ao_mapear_visor, add="+")

        topo = tk.Frame(janela, bg="#161b22")
        topo.pack(fill="x")
        titulo = tk.Label(topo, text="🎬 Prévia", bg="#161b22",
                          fg="#f0c040", font=("Arial", 10, "bold"),
                          anchor="w")
        titulo.pack(side="left", padx=(10, 6), pady=5)
        self._visor_midia_titulo_lbl = titulo
        btn_fechar = tk.Button(
            topo, text="✕", command=self._fechar_visor_manual,
            bg="#161b22", fg="#c9d1d9", activebackground="#da3633",
            activeforeground="white", relief="flat", bd=0,
            font=("Arial", 10, "bold"), padx=8, cursor="hand2")
        btn_fechar.pack(side="right", padx=(0, 6), pady=3)
        self._visor_midia_btn_min = tk.Button(
            topo, text="🗕 Minimizar", command=self._minimizar_visor_midia,
            bg="#161b22", fg="#c9d1d9", activebackground="#6e40c9",
            activeforeground="white", relief="flat", bd=0,
            font=("Arial", 9, "bold"), padx=8, cursor="hand2")
        self._visor_midia_btn_min.pack(side="right", padx=4, pady=3)
        self._visor_midia_btn_max = tk.Button(
            topo, text="⛶ Maximizar", command=self._alternar_maximizar_visor,
            bg="#161b22", fg="#c9d1d9", activebackground="#6e40c9",
            activeforeground="white", relief="flat", bd=0,
            font=("Arial", 9, "bold"), padx=8, cursor="hand2")
        self._visor_midia_btn_max.pack(side="right", padx=4, pady=3)

        self._visor_midia_palco = tk.Frame(janela, bg="black",
                                           highlightthickness=0, bd=0)
        self._visor_midia_palco.pack(fill="both", expand=True)

        controles = tk.Frame(janela, bg="#161b22")
        controles.pack(fill="x")
        tk.Button(
            controles, text="⏯ Play/Pause",
            command=self._alternar_pausa_visor,
            bg="#21262d", fg="#f0c040", activebackground="#6e40c9",
            activeforeground="white", relief="flat", bd=0,
            font=("Arial", 9, "bold"), padx=12, pady=3,
            cursor="hand2").pack(side="left", padx=6, pady=4)
        tk.Button(
            controles, text="⏹ Parar", command=self._parar_pelo_visor,
            bg="#da3633", fg="white", activebackground="#f85149",
            activeforeground="white", relief="flat", bd=0,
            font=("Arial", 9, "bold"), padx=12, pady=3,
            cursor="hand2").pack(side="left", padx=(0, 6), pady=4)

        self._visor_midia_janela = janela
        try:
            janela.deiconify()
            janela.update_idletasks()
            janela.lift()
        except tk.TclError:
            pass
        self._posicionar_visor_inicial()
        area = None
        try:
            area = self._area_monitor_operador()
        except Exception:
            pass
        self._visor_midia_alternar_max = _habilitar_maximizar_janela(
            janela, area=area, atalho_f11=False,
            ao_mudar_estado=self._ao_mudar_estado_max_visor)
        # Abre por padrão ocupando a área disponível do monitor do operador.
        # O helper acima já guardou a geometria pequena (400x300 no canto
        # inferior direito) antes de maximizar, então o botão ⛶ (agora
        # "Restaurar") leva de volta a esse tamanho — o padrão anterior.
        # Só maximiza quando a área do monitor é conhecida: no multi-monitor,
        # maximizar "pela tela virtual" cobriria também o telão.
        if area:
            self._maximizar_visor_inicial()
        self._aplicar_topmost_visor(janela)
        try:
            janela.lift()
        except tk.TclError:
            pass

    def _maximizar_visor_inicial(self) -> None:
        """Maximiza o visor logo ao abrir (ocupa a área do monitor).

        Usa o mesmo alternador do botão ⛶ para reaproveitar o mecanismo já
        testado de maximizar/restaurar (inclusive o fallback por geometria em
        WMs que ignoram ``-zoomed``). Como a janela acabou de ser posicionada
        em 400x300, o alternador salva esse tamanho e maximiza; o "Restaurar"
        volta para ele.
        """
        alternar = getattr(self, "_visor_midia_alternar_max", None)
        if not callable(alternar):
            return
        try:
            alternar()
        except Exception:
            log.exception("Falha ao maximizar o visor de mídia ao abrir.")

    def _aplicar_topmost_visor(self, janela=None) -> None:
        """Mantém a prévia acima de todas as janelas do NavePro."""
        janela = janela or getattr(self, "_visor_midia_janela", None)
        if janela is None:
            return
        try:
            janela.attributes("-topmost", True)
        except tk.TclError:
            pass

    def _ao_mapear_visor(self, event=None) -> None:
        """Reaplica o topmost depois de restaurar da minimização."""
        if event is not None and event.widget is not self._visor_midia_janela:
            return
        self._aplicar_topmost_visor()

    def _ao_interagir_navepro(self, event=None) -> None:
        """Clique/foco em qualquer janela do NavePro reergue a prévia."""
        if getattr(self, "_shutting_down", False):
            return
        if getattr(self, "_visor_midia_janela", None) is None:
            return
        if getattr(self, "_visor_midia_reforco_agendado", False):
            return
        self._visor_midia_reforco_agendado = True
        try:
            self.root.after_idle(self._reforcar_visor_no_topo)
        except tk.TclError:
            self._visor_midia_reforco_agendado = False

    def _reforcar_visor_no_topo(self) -> None:
        self._visor_midia_reforco_agendado = False
        if getattr(self, "_shutting_down", False):
            return
        janela = getattr(self, "_visor_midia_janela", None)
        if janela is None:
            return
        try:
            if not janela.winfo_ismapped() or janela.state() == "iconic":
                return
        except tk.TclError:
            return
        self._aplicar_topmost_visor(janela)
        self._garantir_visor_no_topo_navepro()

    def _app_tem_foco(self) -> bool:
        """True quando o foco está em alguma janela do NavePro."""
        try:
            return self.root.focus_displayof() is not None
        except tk.TclError:
            return False

    def _garantir_visor_no_topo_navepro(self) -> None:
        """Mantém o visor acima de todas as janelas do NavePro.

        Alguns WMs (Ubuntu 26.04) ignoram `-topmost`. Enquanto o NavePro
        estiver ativo, se outra janela dele estiver no topo, eleva o visor.
        Não mexe quando o foco está em outro programa.
        """
        if getattr(self, "_shutting_down", False):
            return
        if not self._app_tem_foco():
            return
        janela = getattr(self, "_visor_midia_janela", None)
        if janela is None:
            return
        try:
            if not janela.winfo_ismapped() or janela.state() == "iconic":
                return
            nomes = list(self.root.tk.splitlist(
                self.root.tk.call("wm", "stackorder", ".")))
        except tk.TclError:
            return
        if not nomes or nomes[-1] == str(janela):
            return  # já é a janela do NavePro mais acima
        try:
            janela.lift()
        except tk.TclError:
            pass

    def _posicionar_visor_inicial(self) -> None:
        """Abre o visor em 400x300 no canto inferior direito do monitor."""
        janela = getattr(self, "_visor_midia_janela", None)
        if janela is None:
            return
        area = None
        try:
            area = self._area_monitor_operador()
        except Exception:
            area = None
        if not area:
            base = getattr(self, "_visor_midia_ordem", None)
            if base is None:
                base = getattr(self, "root", None)
            if base is not None:
                try:
                    area = (base.winfo_rootx(), base.winfo_rooty(),
                            base.winfo_width(), base.winfo_height())
                except tk.TclError:
                    area = None
        if not area:
            return
        try:
            x, y, w, h = _geometria_visor(area)
            janela.geometry(f"{w}x{h}+{x}+{y}")
            # O GNOME/mutter posiciona a MOLDURA no ponto pedido e desloca a
            # área útil pela barra de título. Mede o desvio e aplica de novo
            # para o visor abrir de fato no canto inferior direito.
            janela.update_idletasks()
            dx = janela.winfo_rootx() - x
            dy = janela.winfo_rooty() - y
            if dx or dy:
                janela.geometry(f"{w}x{h}+{x - dx}+{y - dy}")
        except tk.TclError:
            pass

    def _minimizar_visor_midia(self) -> None:
        """Minimiza de verdade (vai para a barra de tarefas)."""
        janela = getattr(self, "_visor_midia_janela", None)
        if janela is None:
            return
        if getattr(self, "_visor_midia_tela_cheia", False):
            self._sair_tela_cheia_visor()
        try:
            janela.iconify()
        except tk.TclError:
            pass

    def _alternar_maximizar_visor(self) -> None:
        # O botão "Restaurar" da barra também sai da tela cheia; evita
        # misturar o maximizar do WM com o modo tela cheia.
        if getattr(self, "_visor_midia_tela_cheia", False):
            self._sair_tela_cheia_visor()
            return
        alternar = getattr(self, "_visor_midia_alternar_max", None)
        if not callable(alternar):
            return
        try:
            alternar()
        except Exception:
            log.exception("Falha ao maximizar o visor de mídia.")
        self._aplicar_topmost_visor()

    def _ao_mudar_estado_max_visor(self, maximizada: bool) -> None:
        try:
            self._visor_midia_btn_max.configure(
                text="⛶ Restaurar" if maximizada else "⛶ Maximizar")
        except (tk.TclError, AttributeError):
            pass

    def _alternar_tela_cheia_visor(self, event=None) -> str | None:
        """F11 ou duplo clique: entra/sai da tela cheia."""
        if event is not None:
            try:
                if event.widget.winfo_class() in (
                        "Button", "Checkbutton", "TButton"):
                    return None
            except (AttributeError, tk.TclError):
                pass
        if getattr(self, "_visor_midia_tela_cheia", False):
            self._sair_tela_cheia_visor()
        else:
            self._entrar_tela_cheia_visor()
        return "break"

    def _entrar_tela_cheia_visor(self) -> None:
        janela = getattr(self, "_visor_midia_janela", None)
        if janela is None or getattr(self, "_visor_midia_tela_cheia", False):
            return
        try:
            self._visor_midia_geo_antes_fs = janela.geometry()
        except tk.TclError:
            self._visor_midia_geo_antes_fs = ""
        self._visor_midia_tela_cheia = True
        try:
            janela.attributes("-fullscreen", True)
        except tk.TclError:
            # Fallback para WMs que ignoram -fullscreen.
            try:
                x, y, w, h = self._area_monitor_operador()
                janela.geometry(f"{w}x{h}+{x}+{y}")
            except Exception:
                pass
        try:
            janela.lift()
            janela.focus_set()
        except tk.TclError:
            pass
        self._aplicar_topmost_visor(janela)

    def _sair_tela_cheia_visor(self, event=None) -> str | None:
        if not getattr(self, "_visor_midia_tela_cheia", False):
            return None
        janela = getattr(self, "_visor_midia_janela", None)
        self._visor_midia_tela_cheia = False
        if janela is None:
            return "break"
        try:
            janela.attributes("-fullscreen", False)
        except tk.TclError:
            pass
        geo = getattr(self, "_visor_midia_geo_antes_fs", "")
        self._visor_midia_geo_antes_fs = ""
        if geo:
            try:
                janela.geometry(geo)
            except tk.TclError:
                pass
        self._aplicar_topmost_visor(janela)
        return "break"

    def definir_visor_midia_oculto(self, oculto: bool) -> None:
        """Mostra/oculta a prévia (caixa "Ocultar janela do vídeo")."""
        if getattr(self, "_shutting_down", False):
            return
        self._visor_midia_oculto_usuario = bool(oculto)
        var = getattr(self, "_visor_midia_oculto_var", None)
        if var is not None:
            try:
                var.set(bool(oculto))
            except tk.TclError:
                pass
        if not getattr(self, "_visor_midia_ativo", False):
            return
        self._visor_midia_oculto = False
        self._visor_midia_arquivo = ""
        if oculto:
            self._destruir_visor_midia()
            return
        # Desmarcou: esquece o fechamento manual e reabre já se houver vídeo.
        self._cancelar_tick_visor_midia()
        self._agendar_visor_midia(0)

    def _alternar_pausa_visor(self) -> None:
        player = getattr(self, "player", None)
        if player is not None:
            player.play_pause()
            self._sincronizar_visor_midia(forcar=True)

    def _parar_pelo_visor(self) -> None:
        self._destruir_visor_midia()
        parar = getattr(self, "parar", None)
        if callable(parar):
            parar()

    def _fechar_visor_manual(self) -> None:
        """Fecha o visor até a próxima mídia (não reabre a mesma)."""
        self._visor_midia_oculto = True
        self._destruir_visor_midia()

    def _iniciar_mpv_visor(self, arquivo: str, reinicio: bool = False) -> None:
        if not reinicio:
            self._visor_midia_reiniciado = False
        self._encerrar_mpv_visor()
        palco = getattr(self, "_visor_midia_palco", None)
        if palco is None:
            return
        # Remove o aviso de uma tentativa anterior (senão ele cobriria o
        # vídeo embutido do mpv, que desenha na própria janela do palco).
        for widget in palco.winfo_children():
            try:
                widget.destroy()
            except tk.TclError:
                pass
        try:
            palco.update_idletasks()
            wid = int(palco.winfo_id())
        except (tk.TclError, ValueError):
            wid = 0
        player = getattr(self, "player", None)
        try:
            posicao = float(player.obter_tempo_decorrido() or 0.0)
        except Exception:
            posicao = 0.0
        pausado = bool(getattr(player, "is_paused", False))
        visor = _VisorMpv(arquivo, wid, posicao, pausado)
        if not visor.iniciar():
            self._visor_midia_mpv = None
            self._visor_midia_erro = visor.erro
            self._mostrar_erro_visor(visor.erro)
        else:
            self._visor_midia_mpv = visor
            self._visor_midia_erro = ""
            self._visor_midia_pausado = pausado
            self._visor_midia_velocidade = 1.0
            self._visor_midia_ultimo_sync = 0.0
        self._visor_midia_arquivo = arquivo
        self._visor_midia_titulo = os.path.basename(arquivo) or "Vídeo"
        try:
            self._visor_midia_titulo_lbl.configure(
                text=f"🎬 {self._visor_midia_titulo}")
        except (tk.TclError, AttributeError):
            pass

    def _mostrar_erro_visor(self, mensagem: str) -> None:
        palco = getattr(self, "_visor_midia_palco", None)
        if palco is None:
            return
        for widget in palco.winfo_children():
            try:
                widget.destroy()
            except tk.TclError:
                pass
        try:
            tk.Label(palco, text=mensagem, bg="black", fg="#f0c040",
                     font=("Arial", 11, "bold"), wraplength=520,
                     justify="center").pack(expand=True)
        except tk.TclError:
            pass

    def _sincronizar_visor_midia(self, forcar: bool = False) -> None:
        visor = getattr(self, "_visor_midia_mpv", None)
        if visor is None:
            return
        if not visor.vivo():
            detalhe = visor.mensagem_erro()
            if detalhe:
                log.warning("mpv da prévia encerrou: %s", detalhe)
            self._encerrar_mpv_visor()
            arquivo_atual = getattr(self, "_visor_midia_arquivo", "")
            if arquivo_atual and not getattr(
                    self, "_visor_midia_reiniciado", False):
                # Uma tentativa extra cobre a corrida de a janela ainda não
                # estar pronta quando o mpv foi embutido.
                self._visor_midia_reiniciado = True
                self._visor_midia_arquivo = ""
                log.info("Reabrindo a prévia (o mpv havia encerrado).")
                self._iniciar_mpv_visor(arquivo_atual, reinicio=True)
                return
            self._mostrar_erro_visor(
                "A prévia foi encerrada. Pare e execute o vídeo de novo "
                "para reabri-la.")
            return
        player = getattr(self, "player", None)
        pausado = bool(getattr(player, "is_paused", False))
        if forcar or pausado != self._visor_midia_pausado:
            # Se o IPC ainda não conectou, tenta de novo no próximo tick.
            if visor.pausar(pausado):
                self._visor_midia_pausado = pausado
        agora = time.monotonic()
        if not forcar and agora - self._visor_midia_ultimo_sync < _VISOR_SYNC_S:
            return
        self._visor_midia_ultimo_sync = agora
        if pausado:
            self._aplicar_velocidade_visor(1.0)
            return
        # Lê a posição do visor e, logo depois, a do telão. A diferença de
        # tempo entre as duas leituras é somada à do visor para comparar as
        # duas no mesmo instante (o IPC do mpv pode levar alguns ms).
        inicio = time.monotonic()
        posicao_visor = visor.posicao()
        try:
            posicao_telao = float(player.obter_tempo_decorrido() or 0.0)
        except Exception:
            return
        fim = time.monotonic()
        if posicao_visor is None:
            return
        desvio = (posicao_visor + (fim - inicio)) - posicao_telao
        if abs(desvio) > _VISOR_DESVIO_SEEK:
            visor.buscar(posicao_telao)
            self._aplicar_velocidade_visor(1.0)
        elif abs(desvio) > _VISOR_DESVIO_FINO:
            # Positivo = visor adiantado: desacelera um pouco até alinhar.
            self._aplicar_velocidade_visor(
                _VISOR_VEL_LENTA if desvio > 0 else _VISOR_VEL_RAPIDA)
        else:
            self._aplicar_velocidade_visor(1.0)

    def _aplicar_velocidade_visor(self, velocidade: float) -> None:
        """Ajusta a velocidade do mpv para corrigir desvios pequenos."""
        if abs(getattr(self, "_visor_midia_velocidade", 1.0)
               - velocidade) < 0.005:
            return
        visor = getattr(self, "_visor_midia_mpv", None)
        if visor is None:
            return
        if visor.definir_velocidade(velocidade):
            self._visor_midia_velocidade = velocidade

    def _encerrar_mpv_visor(self) -> None:
        visor = getattr(self, "_visor_midia_mpv", None)
        self._visor_midia_mpv = None
        if visor is not None:
            try:
                visor.encerrar()
            except Exception:
                log.exception("Falha ao encerrar o mpv do visor de mídia.")

    def _destruir_visor_midia(self) -> None:
        self._encerrar_mpv_visor()
        janela = getattr(self, "_visor_midia_janela", None)
        self._visor_midia_janela = None
        self._visor_midia_palco = None
        self._visor_midia_alternar_max = None
        self._visor_midia_btn_max = None
        self._visor_midia_btn_min = None
        self._visor_midia_tela_cheia = False
        self._visor_midia_geo_antes_fs = ""
        self._visor_midia_reforco_agendado = False
        if janela is not None:
            try:
                janela.destroy()
            except tk.TclError:
                pass

    def _cancelar_tick_visor_midia(self) -> None:
        tick = getattr(self, "_visor_midia_tick", None)
        self._visor_midia_tick = None
        if tick is not None:
            try:
                self.root.after_cancel(tick)
            except (tk.TclError, ValueError):
                pass

    def _encerrar_visor_midia(self) -> None:
        self._cancelar_tick_visor_midia()
        ordem = getattr(self, "_visor_midia_ordem", None)
        fid = getattr(self, "_visor_midia_bind_destroy", None)
        self._visor_midia_bind_destroy = None
        if ordem is not None and fid:
            try:
                ordem.unbind("<Destroy>", fid)
            except tk.TclError:
                pass
        self._visor_midia_ordem = None
        self._visor_midia_ativo = False
        self._destruir_visor_midia()
