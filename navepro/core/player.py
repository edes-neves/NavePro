"""NavePro - Localização e controle de players externos.

Este módulo concentra o que é específico de cada plataforma para tocar mídia
no telão. No Windows: localização de players e controle do mpv por IPC. No
Linux: os nomes D-Bus/MPRIS dos players e o modo de falar com o player do
host quando o NavePro roda dentro de um Flatpak.

1. `localizar_executavel` - além do PATH, procura o programa nos diretórios
   padrão de instalação do Windows. Sem isso, um VLC instalado em
   "C:\\Program Files\\VideoLAN\\VLC\\vlc.exe" (que normalmente NÃO está no
   PATH) é julgado inexistente, e o NavePro cai no "aplicativo padrão do
   sistema" - que é justamente o player que não aceita comandos.

2. `ClienteMpvIpc` - canal de controle do mpv. No Linux o NavePro controla o
   player por D-Bus/MPRIS; no Windows o equivalente é o `--input-ipc-server`
   do mpv, que em Windows é um *named pipe* (`\\\\.\\pipe\\nome`). Protocolo
   JSON linha a linha, igual ao unix socket. Usa só stdlib + ctypes, sem
   nenhuma dependência nova.

3. `encerrar_arvore` - no Windows não existe grupo de processos (o
   `os.killpg` do Linux), então `taskkill /T /F` é o equivalente: mata o
   player e todos os filhos dele.

Tudo é importável em qualquer sistema operacional: as partes de Windows só
rodam dentro de funções protegidas por `_eh_windows()`.
"""

import ctypes
import ctypes.wintypes as wt
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time

from navepro.core.ambiente import _ambiente_sem_appimage, _eh_windows


def _arquivo_para_cmd_start(caminho: str) -> str:
    """Cita o caminho para o `cmd /c start` sem interpretar metacaracteres.

    O cmd.exe separa comandos por &/|/^ FORA de aspas e expande %VAR%
    mesmo DENTRO delas: um nome de arquivo como "culto & quem.mp4" virava
    dois comandos. Entre aspas (e com o % duplicado) tudo vira texto
    literal para o `start` — nomes de arquivo do Windows nunca têm `"`.
    """
    return f'"{caminho.replace("%", "%%")}"'

# Nomes de programa que o NavePro pode precisar localizar no Windows, com os
# caminhos relativos de instalação padrão de cada um. A sintaxe é a do
# Windows (%VAR%), que é a que o os.path.expandvars entende nesta plataforma.
_CANDIDATOS_WINDOWS: dict[str, tuple[str, ...]] = {
    "mpv": (
        r"%WinGet%\Packages\*\mpv.exe",
        r"%WinGet%\Links\mpv.exe",
        r"%LocalAppData%\Programs\mpv\mpv.exe",
        r"%ProgramFiles%\mpv\mpv.exe",
    ),
    "vlc": (
        r"%ProgramFiles%\VideoLAN\VLC\vlc.exe",
        r"%ProgramFilesX86%\VideoLAN\VLC\vlc.exe",
        r"%LocalAppData%\Programs\VideoLAN\VLC\vlc.exe",
    ),
    "smplayer": (
        r"%ProgramFiles%\SMPlayer\SMPlayer.exe",
        r"%ProgramFilesX86%\SMPlayer\SMPlayer.exe",
    ),
    "mpc-hc": (
        r"%ProgramFiles%\MPC-HC\mpc-hc.exe",
        r"%ProgramFilesX86%\MPC-HC\mpc-hc.exe",
        r"%ProgramFiles%\ClassiC Lite\mpc-hc.exe",
    ),
    "mpc": (
        r"%ProgramFiles%\MPC-HC\mpc.exe",
        r"%ProgramFilesX86%\MPC-HC\mpc.exe",
    ),
    "powerpnt": (
        r"%ProgramFiles%\Microsoft Office\root\Office*\POWERPNT.EXE",
        r"%ProgramFilesX86%\Microsoft Office\root\Office*\POWERPNT.EXE",
        r"%ProgramFiles%\Microsoft Office\Office*\POWERPNT.EXE",
        r"%ProgramFilesX86%\Microsoft Office\Office*\POWERPNT.EXE",
        r"%ProgramFiles%\Microsoft Office 15\root\office15\POWERPNT.EXE",
        r"%ProgramFilesX86%\Microsoft Office 15\root\office15\POWERPNT.EXE",
    ),
}

# Caminhos absolutos do Linux, mantidos exatamente como o NavePro já usava.
# `~/.local/bin` entra por causa do yt-dlp instalado com pipx (fica só ali e
# não no PATH quando o app roda dentro do Flatpak) — sem isso o item YouTube
# era bloqueado com "instale o yt-dlp" mesmo com o yt-dlp no host.
# `/run/host/usr/local/bin` cobre o yt-dlp instalado pelo binário oficial
# (wget para /usr/local/bin, fora do apt): dentro do Flatpak o caminho do
# host fica montado em /run/host/... e o /usr/local/bin do sandbox é o da
# runtime, não o do sistema.
_CAMINHOS_LINUX: tuple[str, ...] = (
    "/usr/bin", "/usr/local/bin", "/run/host/usr/bin",
    "/run/host/usr/local/bin",
    os.path.expanduser("~/.local/bin"),
)

# Cache de resoluções: localizar executável custa alguns stat() no disco e o
# NavePro pergunta várias vezes por faixa. Valores: nome -> caminho ou None.
_CACHE_EXECUTAVEIS: dict[str, str | None] = {}


def _variaveis_windows() -> dict[str, str]:
    """Expande as variáveis de ambiente usadas nos caminhos de instalação."""
    env = os.environ.copy()
    env.setdefault("WinGet",
                   os.path.join(env.get("LOCALAPPDATA", ""),
                                "Microsoft", "WinGet"))
    env.setdefault("ProgramFilesX86",
                   env.get("ProgramFiles", "C:\\Program Files (x86)"))
    return env


def _trocar_wrapper_console(caminho: str) -> str:
    """Se o PATH devolveu o wrapper `.com`, prefere o `.exe` de verdade.

    Instaladores Windows costumam expor um `programa.com` (versão console) ao
    lado do `programa.exe` (versão janela). Quando o NavePro roda a partir de
    um .exe sem console, o wrapper não é necessário - e o .exe evita a
    janela preta piscando. Só Windows; no Linux não há extensão.
    """
    if not _eh_windows() or not caminho.lower().endswith(".com"):
        return caminho
    irmao = caminho[:-4] + ".exe"
    if os.path.isfile(irmao):
        return irmao
    return caminho


def _app_path_windows(nome: str) -> str | None:
    """Procura `nome` no registro App Paths do Windows.

    É onde instaladores registram o caminho real do executável (o PowerPoint
    do Microsoft 365, por exemplo, fica em `...\\Microsoft Office\\root\\
    Office16\\POWERPNT.EXE` e normalmente não está no PATH). Só Windows:
    `winreg` não existe nas outras plataformas.
    """
    if not _eh_windows():
        return None
    exe = nome if nome.lower().endswith(".exe") else nome + ".exe"
    try:
        import winreg
    except ImportError:
        return None

    chaves = (
        (winreg.HKEY_CURRENT_USER,
         rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe}"),
        (winreg.HKEY_LOCAL_MACHINE,
         rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe}"),
        (winreg.HKEY_LOCAL_MACHINE,
         rf"Software\WOW6432Node\Microsoft\Windows\CurrentVersion"
         rf"\App Paths\{exe}"),
    )
    for raiz, subchave in chaves:
        try:
            with winreg.OpenKey(raiz, subchave) as chave:
                valor, _tipo = winreg.QueryValueEx(chave, None)
        except OSError:
            continue
        if valor and os.path.isfile(valor):
            return _trocar_wrapper_console(valor)
    return None


def _expandir_padrao(relativo: str, env: dict[str, str]) -> str:
    """Substitui %VAR% usando o dicionário `env`.

    Não dá para usar o os.path.expandvars aqui: ele lê o os.environ do
    processo, e o WinGet/LOCALAPPDATA podem ter sido resolvidos por nós (o
    instalador mudou o PATH depois que o NavePro subiu).
    """
    resultado = relativo
    while True:
        inicio = resultado.find("%")
        if inicio < 0:
            return resultado
        fim = resultado.find("%", inicio + 1)
        if fim < 0:
            return resultado
        nome = resultado[inicio + 1:fim]
        if not nome:
            return resultado
        valor = None
        for chave, conteudo in env.items():
            if chave.upper() == nome.upper():
                valor = conteudo
                break
        if valor is None:
            return resultado
        resultado = resultado[:inicio] + valor + resultado[fim + 1:]


def _candidatos_windows(nome: str) -> list[str]:
    """Lista os caminhos absolutos onde `nome` costuma estar no Windows."""
    env = _variaveis_windows()
    exe = nome if nome.lower().endswith(".exe") else nome + ".exe"
    base = exe[:-4] if exe.lower().endswith(".exe") else exe
    chave = nome.lower()
    if chave not in _CANDIDATOS_WINDOWS:
        chave = base.lower()
    relatorios = _CANDIDATOS_WINDOWS.get(chave, ())
    achados: list[str] = []
    for relativo in relatorios:
        expandido = _expandir_padrao(relativo, env)
        if any(ch in expandido for ch in "*?"):
            for item in sorted(glob.glob(expandido)):
                if os.path.isfile(item):
                    achados.append(_trocar_wrapper_console(item))
        elif os.path.isfile(expandido):
            achados.append(_trocar_wrapper_console(expandido))
    return achados


def localizar_executavel(nome: str) -> str | None:
    """Devolve o caminho completo de um programa, ou None se não achar.

    Ordem: cache, PATH, caminhos de instalação padrão do SO. No Windows isso
    inclui o WinGet, o scoop e o Chocolatey, porque é comum o programa
    funcionar e ainda assim não estar no PATH do processo.
    """
    if not nome:
        return None
    if nome in _CACHE_EXECUTAVEIS:
        return _CACHE_EXECUTAVEIS[nome]

    achado: str | None = None

    # 1. PATH do processo (inclui o .exe implícito do Windows).
    via_path = shutil.which(nome)
    if via_path:
        achado = _trocar_wrapper_console(via_path)

    # 2. Caminhos absolutos de instalação (App Paths do registro e pastas
    #    padrão). O PowerPoint do Microsoft 365 só aparece no registro.
    if achado is None and _eh_windows():
        achado = _app_path_windows(nome)
    if achado is None and _eh_windows():
        for candidato in _candidatos_windows(nome):
            achado = candidato
            break

    # 3. Caminhos absolutos do Linux (AppImage/sandbox usem /run/host/usr/bin).
    if achado is None:
        for pasta in _CAMINHOS_LINUX:
            completo = os.path.join(pasta, nome)
            if os.path.exists(completo) and os.access(completo, os.X_OK):
                achado = completo
                break

    _CACHE_EXECUTAVEIS[nome] = achado
    return achado


def encerrar_arvore(pid: int, timeout: float = 3.0) -> bool:
    """Encerra o processo `pid` e todos os filhos dele.

    Equivalente Windows do `os.killpg` que o Linux usa. Sem o `/T`, um player
    que lance um processo auxiliar sobrevive ao `terminate()` e continua
    tocando no telão.
    """
    if not _eh_windows() or not pid:
        return False
    import subprocess
    try:
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            capture_output=True, timeout=timeout,
        )
        return True
    except Exception:
        return False


class ClienteMpvIpc:
    """Cliente do IPC JSON do mpv, via named pipe do Windows.

    espelha o que o Linux faz com D-Bus/MPRIS: `definir_pausa` responde ao
    botão ⏯ / tecla espaço, `propriedade('time-pos')` alimenta o tempo
    decorrido e `propriedade('duration')` a barra de progresso.

    Uma instância por reprodução. Se o mpv não estiver com
    `--input-ipc-server`, `conectar()` devolve False e o NavePro segue
    funcionando só com o estado interno.
    """

    _GENERIC_READ = 0x80000000
    _GENERIC_WRITE = 0x40000000
    _OPEN_EXISTING = 3
    _INVALID_HANDLE = ctypes.c_void_p(-1).value

    def __init__(self, caminho_pipe: str, timeout_conexao: float = 6.0) -> None:
        self.caminho_pipe = caminho_pipe
        self.timeout_conexao = timeout_conexao
        self._handle = None
        self._req_id = 0
        self._k32 = None

    # ── infra ctypes ──────────────────────────────────────────────
    def _kernel32(self):
        """Carrega o kernel32 já com os protótipos certainados.

        Sem os argtypes o ctypes converte o HANDLE para int e estoura
        OverflowError em 64 bits - foi o que quebrou o primeiro teste.
        """
        if self._k32 is None:
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD,
                                      wt.LPVOID, wt.DWORD, wt.DWORD,
                                      wt.HANDLE]
            k.CreateFileW.restype = wt.HANDLE
            k.ReadFile.argtypes = [wt.HANDLE, wt.LPVOID, wt.DWORD,
                                   ctypes.POINTER(wt.DWORD), wt.LPVOID]
            k.WriteFile.argtypes = [wt.HANDLE, wt.LPCVOID, wt.DWORD,
                                    ctypes.POINTER(wt.DWORD), wt.LPVOID]
            k.PeekNamedPipe.argtypes = [wt.HANDLE, wt.LPVOID, wt.DWORD,
                                        wt.LPVOID, ctypes.POINTER(wt.DWORD),
                                        wt.LPVOID]
            k.CloseHandle.argtypes = [wt.HANDLE]
            k.FlushFileBuffers.argtypes = [wt.HANDLE]
            k.WaitNamedPipeW.argtypes = [wt.LPCWSTR, wt.DWORD]
            self._k32 = k
        return self._k32

    # ── ciclo de vida ─────────────────────────────────────────────
    def conectar(self) -> bool:
        """Abre o pipe, aguardando o mpv criar o servidor.

        O mpv cria o named pipe pouco depois de subir; por isso há espera com
        `WaitNamedPipeW` em vez de uma conexão seca.
        """
        # Named pipe é API do Windows: fora dele não existe kernel32 nem
        # servidor para esperar. Devolver False mantém o chamador sem
        # exceção — o IPC do mpv só é usado no Windows.
        if not _eh_windows():
            return False
        k = self._kernel32()
        limite = time.monotonic() + self.timeout_conexao
        while time.monotonic() < limite:
            try:
                k.WaitNamedPipeW(self.caminho_pipe, 250)
            except OSError:
                pass
            handle = k.CreateFileW(
                self.caminho_pipe,
                self._GENERIC_READ | self._GENERIC_WRITE,
                0, None, self._OPEN_EXISTING, 0, None,
            )
            if handle and handle != self._INVALID_HANDLE:
                self._handle = handle
                return True
            time.sleep(0.1)
        return False

    def vivo(self) -> bool:
        """True se há um pipe conectado (o cliente está utilizável).

        Não confirma se o mpv continua tocando - para isso use a propriedade
        'pause' ou o poll() do processo, que é a fonte de verdade do fim de
        faixa.
        """
        return self._handle is not None

    def fechar(self) -> None:
        """Fecha o handle do pipe. Seguro chamar várias vezes."""
        if self._handle is not None:
            try:
                self._kernel32().CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None

    # ── leitura/escrita ───────────────────────────────────────────
    def _ler_linha(self, limite: float) -> str | None:
        """Lê UMA linha JSON, ou None se o pipe fechou / estourou o prazo.

        Usa PeekNamedPipe em vez de ReadFile direto: ReadFile num named pipe
        síncrono bloqueia para sempre se o mpv não responder, e isto roda na
        thread do Tk — travar aqui trava a interface inteira.
        """
        k = self._kernel32()
        while time.monotonic() < limite:
            disponivel = wt.DWORD(0)
            ok = k.PeekNamedPipe(self._handle, None, 0, None,
                                 ctypes.byref(disponivel), None)
            if not ok or disponivel.value == 0:
                # 0 bytes com pipe vivo = nada aind; pipe morto = erro.
                if not ok:
                    return None
                time.sleep(0.005)
                continue
            buffer = ctypes.create_string_buffer(disponivel.value)
            lidos = wt.DWORD(0)
            if not k.ReadFile(self._handle, buffer, disponivel.value,
                              ctypes.byref(lidos), None) or not lidos.value:
                return None
            return buffer.raw[:lidos.value].decode("utf-8", "replace")
        return None

    def _escrever(self, texto: str) -> bool:
        k = self._kernel32()
        dados = texto.encode("utf-8")
        escritos = wt.DWORD(0)
        if not k.WriteFile(self._handle, dados, len(dados),
                           ctypes.byref(escritos), None):
            return False
        k.FlushFileBuffers(self._handle)
        return True

    def comandar(self, comando: list, timeout: float = 3.0):
        """Envia um comando JSON ao mpv e devolve (ok, dados).

        O mpv entrelaça eventos (`{"event": ...}`) entre as respostas, então
        as linhas são filtradas pelo `request_id` até achar a resposta certa.
        """
        if self._handle is None:
            return False, None
        self._req_id += 1
        meu_id = self._req_id
        carga = json.dumps({"command": list(comando),
                            "request_id": meu_id}) + "\n"
        try:
            if not self._escrever(carga):
                return False, None
        except Exception:
            return False, None

        limite = time.monotonic() + timeout
        while True:
            linha = self._ler_linha(limite)
            if linha is None:
                return False, None
            for pedaco in linha.splitlines():
                pedaco = pedaco.strip()
                if not pedaco:
                    continue
                try:
                    mensagem = json.loads(pedaco)
                except (ValueError, TypeError):
                    continue
                if mensagem.get("request_id") != meu_id:
                    continue  # evento do mpv, ignora
                if mensagem.get("error") == "success":
                    return True, mensagem.get("data")
                return False, mensagem.get("error")

    # ── atalhos de uso ────────────────────────────────────────────
    def propriedade(self, nome: str, timeout: float = 2.0):
        """Lê uma propriedade do mpv (ex.: 'time-pos', 'duration', 'pause')."""
        ok, dados = self.comandar(["get_property", nome], timeout=timeout)
        return dados if ok else None

    def definir_pausa(self, pausado: bool, timeout: float = 3.0) -> bool:
        """Pausa (True) ou continua (False). É o equivalente ao PlayPause."""
        ok, _ = self.comandar(["set_property", "pause", bool(pausado)],
                              timeout=timeout)
        return ok

    def encerrar(self, timeout: float = 3.0) -> bool:
        """Pede o fim da reprodução (`quit`). O mpv sai e o pipe fecha."""
        ok, _ = self.comandar(["quit"], timeout=timeout)
        return ok


class ClienteMpvIpcUnix:
    """Cliente JSON do IPC do mpv por unix socket (Linux/macOS).

    Mesmo protocolo do `ClienteMpvIpc` (named pipe do Windows), usado quando
    a projeção é espelhada em vários monitores e cada mpv precisa de um canal
    próprio para pausar/continuar e sincronizar a posição.
    """

    def __init__(self, caminho: str, timeout_conexao: float = 4.0) -> None:
        self.caminho = caminho
        self.timeout_conexao = timeout_conexao
        self._sock = None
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
        caso = self._sock
        self._sock = None
        if caso is not None:
            try:
                caso.close()
            except OSError:
                pass

    def _ler_linha(self, limite: float):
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

    def comandar(self, comando: list, timeout: float = 2.0):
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

    def propriedade(self, nome: str, timeout: float = 2.0):
        ok, dados = self.comandar(["get_property", nome], timeout=timeout)
        return dados if ok else None

    def definir_pausa(self, pausado: bool, timeout: float = 3.0) -> bool:
        ok, _ = self.comandar(["set_property", "pause", bool(pausado)],
                              timeout=timeout)
        return ok

    def encerrar(self, timeout: float = 3.0) -> bool:
        ok, _ = self.comandar(["quit"], timeout=timeout)
        return ok


def nome_pipe_mpv(indice: int) -> str:
    """Gera um nome de named pipe único por reprodução.

    Inclui o PID do NavePro e um contador: se o pipe anterior ainda existir
    (mpv demorando a morrer), o novo mpv não herda a conversa velha.
    """
    return f"\\\\.\\pipe\\navepro-mpv-{os.getpid()}-{indice}"


# ── Posicionamento da janela do player ─────────────────────────────
# Constantes Win32 usadas por posicionar_janela_player.
_GWL_STYLE = -16
_GWL_EXSTYLE = -20
_WS_POPUP = 0x80000000
_WS_CAPTION = 0x00C00000
_WS_THICKFRAME = 0x00040000
_WS_DLGFRAME = 0x00080000
_WS_EX_APPWINDOW = 0x00040000
_SWP_FRAMECHANGED = 0x0020
_SWP_SHOWWINDOW = 0x0040
_HWND_TOPMOST = -1
_SW_HIDE = 0

# Títulos das janelas de saída de vídeo dos players conhecidos. O VLC cria
# uma janela por fora ("VLC (Direct3D11 output)" / "(OpenGL output)") e outra
# dentro para o painel; só a primeira é o vídeo que deve ir para o telão.
_MARCAS_VIDEO = ("output", "direct3d", "opengl", "vout")


def _user32():
    """Carrega o user32 com os protótipos certainados (HANDLE em 64 bits)."""
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.SetWindowLongW.restype = ctypes.c_long
    u.GetWindowLongW.restype = ctypes.c_long
    u.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_long]
    u.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
    u.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, wt.UINT]
    u.SetWindowPos.restype = wt.BOOL
    u.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    u.IsWindowVisible.argtypes = [wt.HWND]
    u.IsIconic.argtypes = [wt.HWND]
    u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    return u


def _janela_do_processo(u, pid: int) -> int | None:
    """HWND da janela visível principal do processo `pid`, se houver.

    O EnumWindows passa por janelas auxiliares do próprio processo (IME,
    SMTC, ícones invisíveis), então filtra por visível + título com "mpv"
    ou o nome do arquivo - o que sobra é a janela de vídeo.
    """
    candidatas: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def _cb(hwnd, _lparam):
        dono = wt.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(dono))
        if dono.value == pid and u.IsWindowVisible(hwnd):
            tamanho = u.GetWindowTextLengthW(hwnd)
            if tamanho:
                buffer = ctypes.create_unicode_buffer(tamanho + 1)
                u.GetWindowTextW(hwnd, buffer, tamanho + 1)
                titulo = buffer.value
                if "IME" not in titulo:
                    candidatas.append((hwnd, titulo))
        return True

    u.EnumWindows(_cb, 0)
    if not candidatas:
        return None
    # A janela de vídeo é a de maior área — as auxiliares são 0x0 ou minúsculas.
    melhor = None
    melhor_area = -1
    for hwnd, _titulo in candidatas:
        r = wt.RECT()
        if not u.GetWindowRect(hwnd, ctypes.byref(r)):
            continue
        area = (r.right - r.left) * (r.bottom - r.top)
        if area > melhor_area:
            melhor_area, melhor = area, hwnd
    return melhor


def esconder_janelas_auxiliares(pid: int, tentativas: int = 20,
                                intervalo: float = 0.15) -> int:
    """Esconde as janelas do player que NÃO são a saída de vídeo.

    Usado quando o player é capaz de se posicionar sozinho (VLC com
    `--fullscreen` + `--qt-fullscreen-screennumber`): aí o NavePro não mexe em
    geometria nenhuma, e o painel de controle do VLC — que o VLC abre na tela
    primária — ficaria por cima/dentro do telão.

    Devolve quantas janelas foram escondidas. Só age em janelas cujo título
    não é a saída de vídeo (ver `_MARCAS_VIDEO`), então nunca esconde a
    janela que está tocando.
    """
    if not _eh_windows() or not pid:
        return 0
    try:
        u = _user32()
    except Exception:
        return 0

    escondidas = 0
    for _ in range(max(1, tentativas)):
        alvos: list = []

        @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def _cb(hwnd, _lparam, _alvos=alvos):
            dono = wt.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(dono))
            if dono.value != pid or not u.IsWindowVisible(hwnd):
                return True
            tamanho = u.GetWindowTextLengthW(hwnd)
            buffer = ctypes.create_unicode_buffer(tamanho + 1)
            if tamanho:
                u.GetWindowTextW(hwnd, buffer, tamanho + 1)
            titulo = buffer.value.lower()
            if not any(marca in titulo for marca in _MARCAS_VIDEO):
                r = wt.RECT()
                if u.GetWindowRect(hwnd, ctypes.byref(r)):
                    if (r.right - r.left) > 0 and (r.bottom - r.top) > 0:
                        _alvos.append(hwnd)
            return True

        u.EnumWindows(_cb, 0)
        if not alvos:
            return escondidas
        for hwnd in alvos:
            try:
                u.ShowWindow(hwnd, _SW_HIDE)
                escondidas += 1
            except Exception:
                pass
        time.sleep(intervalo)
    return escondidas


def posicionar_janela_player(
    pid: int, x: int, y: int, largura: int, altura: int,
    tentativas: int = 40, intervalo: float = 0.1, topo: bool = True,
    estabilizar: float = 0.0,
) -> bool:
    """Coloca a janela do player cobrindo exatamente o monitor do telão.

    POR QUE NÃO USAR O `--fullscreen` DO PLAYER
    Medido neste Windows: mpv 0.41 ignora `--screen` (0, 1 e 2 dão sempre o
    monitor primário) e ignora `--geometry` quando está em tela cheia — vai
    para (0,0) do jeito que for. O Tk do telão tem o mesmo defeito. Então o
    player é aberto NORMAL e a janela é colocada por aqui.

    ATENÇÃO — não use isto com o VLC
    Redimensionar a janela de vídeo do VLC 3.0.24 (módulo de saída
    `direct3d11`) faz o vout renegociar o tamanho a cada chamada: a janela
    cresce sem parar (medido aqui: 1920x1080 → 5328x9368 → 10240x21341 →
    12864x27737) e o monitor do telão fica com uma cor só, sem imagem. O
    redimensionamento contínuo também trava a máquina. Para o VLC o NavePro
    usa `--fullscreen` + `--qt-fullscreen-screennumber` e deixa o próprio VLC
    se posicionar — ver `_montar_comando_player`. Esta função continua sendo
    usada pelo mpv, que abre uma janela só e obedece ao `SetWindowPos`.

    Janela sem moldura (`WS_POPUP` + `WS_EX_APPWINDOW`) e em cima das outras,
    para o telão ficar limpo e o vídeo não ser interrompido por clique.

    Repete algumas vezes porque o player se reposiciona quando carrega o
    arquivo, logo depois de aparecer a janela. Se não houver janela visível
    (arquivo só de áudio, ou player que não abre janela), devolve False e o
    NavePro segue normalmente.

    `estabilizar` (segundos) mantém o reposicionamento ativo DEPOIS do
    primeiro sucesso. É o caso da URL do YouTube: o mpv cria a janela antes de
    o yt-dlp terminar e pode redimensioná-la quando o vídeo começa; sem isso a
    janela era colocada uma vez, voltava ao tamanho normal e o vídeo não ficava
    em tela cheia.
    """
    if not _eh_windows() or not pid:
        return False
    try:
        u = _user32()
    except Exception:
        return False

    alvo = (int(x), int(y), int(largura), int(altura))
    inicio_estavel: float | None = None
    for _ in range(max(1, tentativas)):
        hwnd = _janela_do_processo(u, pid)
        if hwnd:
            try:
                estilo = u.GetWindowLongW(hwnd, _GWL_STYLE)
                novo = ((estilo & ~(_WS_CAPTION | _WS_THICKFRAME | _WS_DLGFRAME))
                        | _WS_POPUP)
                u.SetWindowLongW(hwnd, _GWL_STYLE, novo)
                ex = u.GetWindowLongW(hwnd, _GWL_EXSTYLE)
                u.SetWindowLongW(hwnd, _GWL_EXSTYLE, ex | _WS_EX_APPWINDOW)
                u.SetWindowPos(hwnd, _HWND_TOPMOST if topo else -2,
                               alvo[0], alvo[1], alvo[2], alvo[3],
                               _SWP_FRAMECHANGED | _SWP_SHOWWINDOW)
                if u.IsIconic(hwnd):
                    u.ShowWindow(hwnd, 5)  # SW_SHOW
                r = wt.RECT()
                if u.GetWindowRect(hwnd, ctypes.byref(r)):
                    if (r.left, r.top, r.right - r.left,
                            r.bottom - r.top) == alvo:
                        if estabilizar <= 0:
                            return True
                        agora = time.monotonic()
                        if inicio_estavel is None:
                            inicio_estavel = agora
                        elif agora - inicio_estavel >= estabilizar:
                            return True
            except Exception:
                return False
        time.sleep(intervalo)
    return inicio_estavel is not None



# ── D-Bus/MPRIS (Linux) ──────────────────────────────────────────
# Nomes MPRIS que o NavePro sabe falar. O mpv é o que registra o nome
# quando roda por baixo do smplayer — é ele que faltava no mapa (e no
# manifesto do Flatpak): sem o nome certo, o pause do painel "funciona"
# no papel e o vídeo segue tocando.
MPRIS_DESTS: dict[str, str] = {
    "smplayer": "org.mpris.MediaPlayer2.smplayer",
    "vlc": "org.mpris.MediaPlayer2.vlc",
    "mpv": "org.mpris.MediaPlayer2.mpv",
}


def destino_mpris(comando: str) -> str | None:
    """Destino D-Bus MPRIS pelo nome base do comando.

    O comando pode vir como caminho completo (/run/host/usr/bin/mpv no
    Flatpak, C:\\...\\mpv.exe no Windows); o que interessa para o MPRIS é
    o nome do player. Separa barra de qualquer sistema e remove o .exe,
    para valer nos dois lados.
    """
    base = (comando or "").replace("\\", "/").rsplit("/", 1)[-1].strip().lower()
    if base.endswith(".exe"):
        base = base[:-4]
    return MPRIS_DESTS.get(base)


def _endereco_bus_host() -> str:
    """Endereço do barramento de sessão do HOST (fora do sandbox).

    Dentro do Flatpak o DBUS_SESSION_BUS_ADDRESS aponta para o barramento
    filtrado do próprio sandbox; ao rodar um comando no host com
    `flatpak-spawn --host`, esse caminho não existe lá. O barramento real
    fica em XDG_RUNTIME_DIR/bus (no Flatpak, o XDG_RUNTIME_DIR já é o
    /run/user/<uid> do host).
    """
    base = os.environ.get('XDG_RUNTIME_DIR')
    if not base:
        # os.getuid() é POSIX; no Windows o canal do host nem é usado, mas o
        # fallback evita AttributeError (o subprocess.run engoliria o erro e
        # devolveria False em silêncio).
        getuid = getattr(os, "getuid", None)
        base = f"/run/user/{getuid()}" if getuid else "/run/user/0"
    return f"unix:path={base}/bus"


def _comando_dbus(host: bool) -> list[str]:
    """Argumentos-base do dbus-send, no host (Flatpak) ou no sandbox.

    Dentro do Flatpak o player roda no HOST e o barramento do sandbox não
    entrega os MÉTODOS de forma confiável. Rodando o dbus-send no host, via
    `flatpak-spawn --host`, o fade controla o volume do player real — o
    endereço do barramento é repassado porque o do sandbox não vale lá.
    """
    if not host:
        return ['dbus-send']
    return ['flatpak-spawn', '--host',
            f'--env=DBUS_SESSION_BUS_ADDRESS={_endereco_bus_host()}',
            'dbus-send']


def mpris_status(dest: str, timeout: float = 1.0) -> str | None:
    """PlaybackStatus ('Playing'/'Paused'/'Stopped') de um nome MPRIS.

    A leitura de propriedade funciona mesmo de dentro do Flatpak; o que
    não funciona de forma confiável são os MÉTODOS (PlayPause). Ler o
    status antes/depois é o que permite saber se um comando surtiu efeito.
    """
    try:
        resp = subprocess.run(
            ['dbus-send', '--session', '--print-reply',
             f'--dest={dest}', '/org/mpris/MediaPlayer2',
             'org.freedesktop.DBus.Properties.Get',
             'string:org.mpris.MediaPlayer2.Player',
             'string:PlaybackStatus'],
            timeout=timeout, capture_output=True, text=True,
            env=_ambiente_sem_appimage())
    except Exception:
        return None
    m = re.search(r'string "(Playing|Paused|Stopped)"', resp.stdout or '')
    return m.group(1) if m else None


def mpris_ativo(destinos: list, timeout: float = 1.0) -> str | None:
    """Primeiro destino MPRIS que realmente responde no barramento.

    Só o returncode do `dbus-send` não prova que o player está lá: sem
    --print-reply ele devolve exit 0 MESMO quando o nome não existe (o
    erro nem vai pro stderr). Por isso o NameHasOwner, que responde
    boolean true/false de verdade — é o que impede o painel de mostrar
    "pausado" com o vídeo tocando.
    """
    for dest in destinos:
        if not dest:
            continue
        try:
            resp = subprocess.run(
                ['dbus-send', '--session', '--print-reply',
                 '--dest=org.freedesktop.DBus', '/org/freedesktop/DBus',
                 'org.freedesktop.DBus.NameHasOwner', f'string:{dest}'],
                timeout=timeout, capture_output=True, text=True,
                env=_ambiente_sem_appimage())
        except Exception:
            continue
        if resp.returncode == 0 and re.search(r'boolean true', resp.stdout or ''):
            return dest

    # Nome com sufixo de instância (org.mpris.MediaPlayer2.smplayer_1).
    # Só aceita o que bate com os nomes pedidos — nunca outro player.
    alvos = [d for d in destinos if d]
    if not alvos:
        return None
    try:
        resp = subprocess.run(
            ['dbus-send', '--session', '--print-reply',
             '--dest=org.freedesktop.DBus', '/org/freedesktop/DBus',
             'org.freedesktop.DBus.ListNames'],
            timeout=timeout, capture_output=True, text=True,
            env=_ambiente_sem_appimage())
        if resp.returncode != 0:
            return None
        for nome in re.findall(r'string "([^"]+)"', resp.stdout or ''):
            if not nome.startswith('org.mpris.MediaPlayer2.'):
                continue
            for alvo in alvos:
                if nome == alvo or nome.startswith(alvo + '_'):
                    return nome
    except Exception:
        pass
    return None


def mpris_obter_volume(dest: str, timeout: float = 1.0,
                       host: bool = False) -> float | None:
    """Volume de um destino MPRIS em 0.0-1.0, ou None se não responde.

    A leitura de propriedade funciona inclusive de dentro do Flatpak (só os
    MÉTODOS é que são pouco confiáveis lá). É o que permite ao fade saber de
    onde partir, em vez de assumir um valor fixo.

    Com `host=True` a leitura é feita no HOST (flatpak-spawn), para falar com
    o player que roda fora do sandbox.
    """
    try:
        resp = subprocess.run(
            _comando_dbus(host) + [
                '--session', '--print-reply',
                f'--dest={dest}', '/org/mpris/MediaPlayer2',
                'org.freedesktop.DBus.Properties.Get',
                'string:org.mpris.MediaPlayer2.Player', 'string:Volume'],
            timeout=timeout, capture_output=True, text=True,
            env=_ambiente_sem_appimage())
    except Exception:
        return None
    m = re.search(r'double\s+([0-9.]+)', resp.stdout or '')
    if not m:
        return None
    try:
        return max(0.0, min(1.0, float(m.group(1))))
    except ValueError:
        return None


def mpris_definir_volume(dest: str, valor: float, timeout: float = 1.0,
                         host: bool = False) -> bool:
    """Define o Volume (0.0-1.0) de um destino MPRIS. True se aplicado.

    Volume é propriedade padrão do MPRIS: o Set costuma valer mesmo em
    players que ignoram os métodos PlayPause. Ainda assim é best-effort — o
    chamador trata False como "não deu para controlar o volume".

    Com `host=True` o Set é enviado pelo HOST (flatpak-spawn), para o player
    que roda fora do sandbox — é o canal do fade no Flatpak.
    """
    valor = max(0.0, min(1.0, float(valor)))
    try:
        resp = subprocess.run(
            _comando_dbus(host) + [
                '--session', '--type=method_call',
                f'--dest={dest}', '/org/mpris/MediaPlayer2',
                'org.freedesktop.DBus.Properties.Set',
                'string:org.mpris.MediaPlayer2.Player', 'string:Volume',
                f'variant:double:{valor:.3f}'],
            timeout=timeout, capture_output=True, text=True,
            env=_ambiente_sem_appimage())
    except Exception:
        return False
    return resp.returncode == 0
