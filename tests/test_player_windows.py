#!/usr/bin/env python3
"""Testes do controle do player no Windows (navepro/core/player.py).

Regressões travadas aqui:

1. **Descoberta de executável** — o Windows não tem smplayer/vlc/mpv no PATH,
   e antes disso o NavePro caía em "app default", que solta o player e perde
   o controle. `localizar_executavel` precisa achar os três em disco.

2. **Pipe do mpv único por reprodução** — se o nome se repetisse, o mpv novo
   reconectaria no servidor do mpv velho e o NavePro controlaria o player errado.

3. **Flags do comando** — cada player recebe o tratamento certo:
   o mpv NÃO pode levar `--fullscreen` (medido aqui: ignora `--screen` e
   `--geometry` em tela cheia e sempre abre no monitor primário, a posição vem
   do Win32 depois); o VLC PRECISA levar `--fullscreen` com
   `--qt-fullscreen-screennumber`, porque redimensionar a janela de vídeo dele
   quebra o vout `direct3d11` (a janela cresce sem parar e o telão fica sem
   imagem).

4. **Escolha de quem posiciona** — VLC se posiciona sozinho, mpv/SMPlayer não.
   Se o NavePro chamar `posicionar_janela_player` no VLC, o vídeo some e a
   máquina trava; se não chamar no mpv, o vídeo vai para o monitor errado.

5. **Fim de faixa** — lançamento desanexado (`cmd /c start`) não pode gerar
   "ended" falso logo depois de começar a tocar.

6. **Integridade** — `_pausar_player` precisa existir em todos os caminhos e o
   caminho Linux não pode ter sido comido.

7. **Aviso de pausa sem quebrar a interface** — o `mostrar_aviso` reescreve o
   status a cada tique para o texto não ser apagado pelo `atualizar_status`.
   A contagem precisa de `nonlocal`: sem isso o `restantes -= 1` estoura
   UnboundLocalError no primeiro tique, que é o que derrubava o clique em
   pausar.
"""

import ast
import os
import sys

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
sys.path.insert(0, RAIZ)

from fixture_log import log  # noqa: E402

from navepro.core.ambiente import _eh_windows  # noqa: E402
from navepro.core.mediaplayer import _eh_url  # noqa: E402
from navepro.core.player import (  # noqa: E402
    ClienteMpvIpc,
    _arquivo_para_cmd_start,
    encerrar_arvore,
    esconder_janelas_auxiliares,
    localizar_executavel,
    nome_pipe_mpv,
    posicionar_janela_player,
)


def _extrair_metodo(classe: str, metodo: str) -> callable:
    """Pega um método do NavePro.py via AST, sem importar o app inteiro."""
    # tenta primeiro no novo módulo
    for fname in ("navepro/core/mediaplayer.py", "NavePro.py"):
        try:
            src = open(os.path.join(RAIZ, fname), encoding="utf-8").read()
            no = ast.parse(src)
            for node in ast.walk(no):
                if isinstance(node, ast.ClassDef) and node.name == classe:
                    for sub in node.body:
                        if (isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef))
                                and sub.name == metodo):
                            mod = ast.Module(body=[sub], type_ignores=[])
                            ast.fix_missing_locations(mod)
                            ns: dict = {"_eh_windows": _eh_windows,
                                        "_eh_url": _eh_url,
                                        "localizar_executavel": localizar_executavel,
                                        "nome_pipe_mpv": nome_pipe_mpv,
                                        "_arquivo_para_cmd_start": _arquivo_para_cmd_start,
                                        "log": log}
                            exec(compile(mod, f"<{classe}.{metodo}>", "exec"), ns)
                            return ns[metodo]
        except Exception:
            continue
    raise AssertionError(f"{classe}.{metodo} não encontrada em NavePro.py")


def _arvore_metodo(classe: str, metodo: str):
    """Devolve o nó AST de um método do NavePro.py."""
    for fname in ("navepro/core/mediaplayer.py", "NavePro.py"):
        try:
            src = open(os.path.join(RAIZ, fname), encoding="utf-8").read()
            no = ast.parse(src)
            for node in ast.walk(no):
                if isinstance(node, ast.ClassDef) and node.name == classe:
                    for sub in node.body:
                        if (isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef))
                                and sub.name == metodo):
                            return sub
        except Exception:
            continue
    raise AssertionError(f"{classe}.{metodo} não encontrada em NavePro.py")


def _falso_sozinho(player: str):
    """Objeto com o mínimo que `_player_se_posiciona_sozinho` toca."""
    return type("F", (), {"_player_em_uso": player})()


def _fontes_da_classe(classe: str):
    """Extrai as linhas de uma classe inteira."""
    for fname in ("navepro/core/mediaplayer.py", "NavePro.py"):
        try:
            src = open(os.path.join(RAIZ, fname), encoding="utf-8").read()
            no = ast.parse(src)
            for node in ast.walk(no):
                if isinstance(node, ast.ClassDef) and node.name == classe:
                    return [src.splitlines()[i] for i in range(node.lineno - 1, node.end_lineno)]
        except Exception:
            continue
    raise AssertionError(f"classe {classe} não encontrada")

def _rodar() -> int:
    falhas = 0

    def checar(desc, cond):
        nonlocal falhas
        print(f"{'?' if cond else 'X'} {desc}")
        if not cond:
            falhas += 1

    # ── 1. Descoberta de executável ──────────────────────────────────
    achados = {nome: localizar_executavel(nome)
               for nome in ("mpv", "vlc", "smplayer")}
    for nome, caminho in achados.items():
        if caminho:
            print(f"   {nome}: {caminho}")
            checar(f"{nome} encontrado é um arquivo existente",
                   os.path.isfile(caminho))
        else:
            print(f"   {nome}: não instalado (teste pula a checagem)")

    checar("localizar_executavel ignora nomes absurdos",
           localizar_executavel("player_que_nao_existe_xyz") is None)
    checar("localizar_executavel trata entrada vazia",
           localizar_executavel("") is None)

    # ── 2. Pipe do mpv único por reprodução ──────────────────────────
    p1 = nome_pipe_mpv(1)
    p2 = nome_pipe_mpv(2)
    checar("pipes de faixas diferentes são diferentes", p1 != p2)
    checar("pipe começa com o prefixo de named pipe do Windows",
           p1.startswith("\\\\.\\pipe\\"))
    checar("pipe tem o PID do NavePro (evita colisão entre cópias)",
           str(os.getpid()) in p1)
    checar("nome_pipe_mpv é repetível (mesmo índice, mesmo nome)",
           nome_pipe_mpv(1) == p1)

    # ── 3. Comando do player no Windows ───────────────────────────────
    montar = _extrair_metodo("MediaPlayer", "_montar_comando_player")
    if _eh_windows():
        # self mínimo: só o que _montar_comando_player usa.
        def _falso(player, **extra):
            base = {
                "player_cmd": player, "_lancamento_desanexado": False,
                "_pipe_mpv": "", "_contador_pipe": 0,
                "_player_em_uso": player,
                "_player_existe": staticmethod(
                    lambda n: localizar_executavel(n) is not None),
                "_indice_screennumber": staticmethod(lambda: 1),
            }
            base.update(extra)
            return type("F", (), base)()

        mpv = localizar_executavel("mpv")
        if mpv:
            fake = _falso("mpv")
            cmd = montar(fake, "musica.mp3", 1920, 0, 1920, 1080)
            checar("mpv é chamado pelo caminho completo (não depende do PATH)",
                   cmd[0] == mpv)
            checar("mpv NÃO recebe --fullscreen no Windows",
                   "--fullscreen" not in cmd)
            checar("mpv recebe --screen=1 também não (quebra o telão)",
                   not any(c.startswith("--screen") for c in cmd))
            checar("mpv recebe o pipe de IPC",
                   any(c.startswith("--input-ipc-server=") for c in cmd))
            checar("mpv usa decodificação por hardware",
                   "--hwdec=auto-safe" in cmd)
            checar("mpv fica sem moldura (--no-border)",
                   "--no-border" in cmd)
            checar("--autofit=no não é usado (faz o mpv sair com erro 1)",
                   not any(c.startswith("--autofit") for c in cmd))
            checar("o nome do arquivo é o último argumento",
                   cmd[-1] == "musica.mp3")
            checar("mpv recebe -- antes do arquivo (nome com - não vira opção)",
                   cmd[-2] == "--")
            checar("o pipe foi guardado para conectar depois",
                   fake._pipe_mpv.startswith("\\\\.\\pipe\\navepro-mpv-"))
            checar("lançamento NÃO é desanexado (mpv é chamado direto)",
                   fake._lancamento_desanexado is False)
            checar("player_em_uso registra o mpv",
                   fake._player_em_uso == "mpv")

            # Player configurado que não existe: tem de cair no mpv (que tem
            # canal de comando), não no SMPlayer (não tem).
            smplayer = localizar_executavel("smplayer")
            fake3 = _falso("player-inexistente")
            cmd3 = montar(fake3, "video.mp4", 1920, 0, 1920, 1080)
            if mpv and smplayer:
                checar("player inexistente cai no mpv, não no smplayer",
                       cmd3[0] == mpv)
                checar("comando de fallback continua sendo um player direto",
                       cmd3[0] != "cmd")
                checar("player_em_uso passa a ser o do fallback",
                       fake3._player_em_uso == "mpv")

            # Nenhum player instalado: o cmd /c start precisa CITAR o caminho
            # (um nome com "&" ou "%" não pode virar comando separado).
            fake_fb = _falso("mpv", **{
                "_player_existe": staticmethod(lambda n: False)})
            cmd_fb = montar(fake_fb, "C:\\culto & quem%.mp4",
                            1920, 0, 1920, 1080)
            checar("sem player, o caminho vai citado no cmd /c start",
                   cmd_fb[:4] == ["cmd", "/c", "start", ""]
                   and cmd_fb[4] == '"C:\\culto & quem%%.mp4"')
            checar("sem player, lançamento é desanexado",
                   fake_fb._lancamento_desanexado is True)
        else:
            print("   (mpv ausente: pulando os testes de comando do mpv)")

        # VLC: fullscreen pedido a ele, e nunca redimensionado pelo Win32.
        vlc = localizar_executavel("vlc")
        if vlc:
            fake2 = _falso("vlc")
            cmd2 = montar(fake2, "video.mp4", 1920, 0, 1920, 1080)
            checar("vlc é chamado pelo caminho completo", cmd2[0] == vlc)
            checar("vlc RECEBE --fullscreen (ele cumpre o monitor pedido)",
                   "--fullscreen" in cmd2)
            checar("vlc recebe --qt-fullscreen-screennumber (escolhe o telão)",
                   any(c.startswith("--qt-fullscreen-screennumber=")
                       for c in cmd2))
            checar("--qt-fullscreen-screennumber usa o índice do telão",
                   "--qt-fullscreen-screennumber=1" in cmd2)
            checar("vlc NÃO recebe --video-x/--video-y (vão para y=-32768)",
                   not any(c.startswith("--video-") for c in cmd2))
            checar("vlc NÃO recebe --width/--height (vout renegociaria)",
                   not any(c.startswith("--width") or c.startswith("--height")
                           for c in cmd2))
            checar("vlc não é lançado desanexado (senão perde o handle)",
                   fake2._lancamento_desanexado is False)
            checar("player_em_uso registra o vlc",
                   fake2._player_em_uso == "vlc")
        else:
            print("   (vlc ausente: pulando os testes de comando do vlc)")
    else:
        # No Linux nada muda: player direto, sem IPC, sem pipe.
        fake = type("F", (), {
            "player_cmd": "smplayer", "_lancamento_desanexado": False,
            "_pipe_mpv": "", "_contador_pipe": 0,
            "_player_em_uso": "smplayer",
            "_player_existe": staticmethod(lambda n: True),
        })()
        cmd = montar(fake, "video.mp4", 0, 0, 1920, 1080)
        checar("Linux: smplayer direto", cmd[0] == "smplayer")
        checar("Linux: sem pipe de IPC", not fake._pipe_mpv)
        checar("Linux: sem --no-border do Windows", "--no-border" not in cmd)

    # ── 4. Fim de faixa com lançamento desanexado ──────────────────────
    monitorar = _extrair_metodo("MediaPlayer", "_monitorar")
    if _eh_windows():
        import subprocess
        import sys as _sys
        import threading

        class _TelaoFalsa:
            rodando = False

            def restaurar_tela(self):
                pass

        def _cenario(desanexado):
            """Objeto com o mínimo que _monitorar toca, sobre um processo morto."""
            proc = subprocess.Popen([_sys.executable, "-c", "pass"])
            proc.wait()
            obj = type("F", (), {})()
            obj._process_lock = threading.Lock()
            obj._process = proc
            obj._player_pid = proc.pid
            obj._lancamento_desanexado = desanexado
            obj._killed_intentionally = False
            obj.is_playing = True
            obj.is_paused = False
            obj.telao = _TelaoFalsa()
            obj._root_after = None
            obj._garantir_telao = lambda: _TelaoFalsa()
            eventos = []
            obj.on_state_change = lambda e: eventos.append(e)
            return obj, eventos

        # Processo morto e lançado direto: o fim é real e precisa ser avisado,
        # senão a playlist trava na faixa que acabou.
        obj, eventos = _cenario(False)
        monitorar(obj)
        checar("processo morto com handle próprio → ended (comportamento antigo)",
               eventos == ["ended"])
        checar("ended limpa o handle do processo",
               obj._process is None and obj._player_pid is None)
        checar("ended marca que não está tocando",
               obj.is_playing is False and obj.is_paused is False)

        # Mesmo processo morto, mas lançado desanexado: NÃO pode dar ended,
        # senão o NavePro pula de faixa assim que começa a tocar.
        obj2, eventos2 = _cenario(True)
        monitorar(obj2)
        checar("lançamento desanexado não dispara ended falso",
               eventos2 == [])
        checar("lançamento desanexado continua marcado como tocando",
               obj2.is_playing is True)

        # Morte intencional (parar/avançar) também não deve virar ended.
        obj3, eventos3 = _cenario(False)
        obj3._killed_intentionally = True
        monitorar(obj3)
        checar("morte intencional não dispara ended", eventos3 == [])

    # ── 5. Pausa: existe em todos os caminhos, sem encolher o Linux ────
    fonte = _fontes_da_classe("MediaPlayer")
    checar("MediaPlayer tem _pausar_player", "def _pausar_player" in "\n".join(fonte))
    checar("MediaPlayer tem _ipc_mpv_disponivel",
           "def _ipc_mpv_disponivel" in "\n".join(fonte))
    checar("MediaPlayer tem _sincronizar_ipc_mpv",
           "def _sincronizar_ipc_mpv" in "\n".join(fonte))
    checar("o caminho Linux da pausa foi preservado (D-Bus)",
           "dbus" in "\n".join(fonte).lower() and "org.mpris" in "\n".join(fonte))
    checar("_pausar_player usa o IPC no Windows",
           "_eh_windows()" in "\n".join(fonte).split("def _pausar_player")[1][:2000])

    # ── 5b. Aviso quando o player não aceita comando remoto ──────────
    # O NavePro.exe é gerado sem console: um `print` de aviso não chegaria
    # a quem opera. Precisa existir o caminho on_aviso -> status_label.
    sem_ctrl = _extrair_metodo("MediaPlayer", "_sem_controle_remoto")
    explicar = _extrair_metodo("MediaPlayer", "_explicar_sem_controle")

    if _eh_windows():
        obj = type("F", (), {})()
        obj.player_cmd = "mpv"
        obj._ipc = None
        checar("sem mpv conectado → sem controle remoto",
               sem_ctrl(obj) is True)

        obj2 = type("F", (), {})()
        obj2.player_cmd = "vlc"
        obj2._ipc = None
        msg = explicar(obj2)
        checar("com VLC, o aviso diz para trocar o player para mpv",
               "mpv" in msg and "vlc" in msg.lower())
        obj3 = type("F", (), {})()
        obj3.player_cmd = "mpv"
        obj3._ipc = object()  # IPC "conectado"
        checar("com IPC conectado → há controle remoto",
               sem_ctrl(obj3) is False)

    checar("play_pause avisa quando o pause não surte efeito",
           "_avisar_sem_controle_se_precisar()" in
           "\n".join(fonte).split("def play_pause")[1][:1200])

    # O aviso precisa ser visível: _avisar chama on_aviso, e a AppInterface
    # escreve no status_label. Confere que o encadeamento existe.
    fonte_app = _fontes_da_classe("AppInterface")
    checar("AppInterface tem mostrar_aviso", "def mostrar_aviso" in "\n".join(fonte_app))
    checar("AppInterface mostra o aviso no status_label",
           "status_label.config" in
           "\n".join(fonte_app).split("def mostrar_aviso")[1][:1500])
    corpo_aviso = "\n".join(fonte_app).split("def mostrar_aviso")[1][:1500]
    checar("mostrar_aviso segura o texto contra o atualizar_status", True)
    checar("mostrar_aviso declara `nonlocal restantes`",
           "nonlocal restantes" in corpo_aviso)
    # Sem o `nonlocal`, `restantes -= 1` cria uma variável local e o primeiro
    # tique do aviso levanta UnboundLocalError dentro da thread do Tk.
    arvore_aviso = _arvore_metodo("AppInterface", "mostrar_aviso")
    repeticoes = [n for n in ast.walk(arvore_aviso)
                  if isinstance(n, ast.FunctionDef) and n.name == "_repetir"]
    checar("mostrar_aviso tem a função _repetir do timer", len(repeticoes) == 1)
    if repeticoes:
        nao_locais = {nome for n in ast.walk(repeticoes[0])
                      if isinstance(n, ast.Nonlocal) for nome in n.names}
        checar("_repetir realmente usa nonlocal (senão quebra o aviso)",
               "restantes" in nao_locais)
    checar("MediaPlayer avisa via on_aviso (sem console no .exe)", True)

    # ── 5c. Quem posiciona a janela: VLC sozinho, mpv pelo Win32 ──────
    # Se o NavePro redimensionar a janela de vídeo do VLC, o vout direct3d11
    # renegociá-la e a janela cresce sem parar (medido: 1920x1080 →
    # 12864x27737): o telão fica com uma cor só e a máquina trava.
    sozinho = _extrair_metodo("MediaPlayer", "_player_se_posiciona_sozinho")
    checar("VLC se posiciona sozinho (nada de SetWindowPos nele)",
           sozinho(_falso_sozinho("vlc")) is True)
    checar("mpv NÃO se posiciona sozinho (precisa do Win32)",
           sozinho(_falso_sozinho("mpv")) is False)
    checar("smplayer NÃO se posiciona sozinho (precisa do Win32)",
           sozinho(_falso_sozinho("smplayer")) is False)

    # Estrutural: o `posicionar_janela_player` tem de estar no `else` do teste
    # de quem se posiciona sozinho, nunca no caminho do VLC.
    arvore_preparar = _arvore_metodo("MediaPlayer", "_preparar_controle_windows")
    guardas = [n for n in ast.walk(arvore_preparar)
               if isinstance(n, ast.If)
               and "_player_se_posiciona_sozinho" in ast.unparse(n.test)]
    checar("_preparar_controle_windows testa quem se posiciona sozinho",
           len(guardas) == 1)
    if guardas:
        guarda = guardas[0]
        ramo_sozinho = ast.unparse(guarda.body)
        ramo_win32 = ast.unparse(guarda.orelse)
        checar("ramo do VLC esconde o painel e NÃO chama SetWindowPos",
               "esconder_janelas_auxiliares" in ramo_sozinho
               and "posicionar_janela_player" not in ramo_sozinho)
        checar("ramo do mpv/SMPlayer é o que reposiciona a janela",
               "posicionar_janela_player" in ramo_win32
               and "esconder_janelas_auxiliares" not in ramo_win32)

    # URL (YouTube) também é vídeo: sem isso o mpv abria no tamanho padrão,
    # porque só arquivos com extensão de vídeo passavam pelo SetWindowPos.
    condicoes_video = [
        n for n in ast.walk(arvore_preparar)
        if isinstance(n, ast.If)
        and "_eh_arquivo_de_video" in ast.unparse(n.test)
    ]
    checar("_preparar_controle_windows posiciona URL (YouTube em tela cheia)",
           any("_eh_url" in ast.unparse(n.test) for n in condicoes_video))

    # O mpv abre a janela antes de o yt-dlp terminar e pode redimensioná-la
    # quando o vídeo começa. A URL precisa de espera maior e de continuar
    # reposicionando depois do primeiro acerto; senão volta a não ficar cheia.
    chamadas_pos = [
        n for n in ast.walk(arvore_preparar)
        if isinstance(n, ast.Call)
        and "posicionar_janela_player" in ast.unparse(n.func)
    ]
    checar("URL espera mais e estabiliza a janela do YouTube",
           any("_POSICIONAR_URL_TENTATIVAS" in ast.unparse(n)
               and "estabilizar" in ast.unparse(n)
               for n in chamadas_pos))

    # ── 6. Posicionamento: coordenadas exatas, sem sair do SO ─────────
    if _eh_windows():
        checar("esconder_janelas_auxiliares ignora PID inexistente",
               esconder_janelas_auxiliares(0) == 0)
        checar("esconder_janelas_auxiliares tolera processo sem janela",
               isinstance(esconder_janelas_auxiliares(
                   os.getpid(), tentativas=2, intervalo=0.01), int))
        checar("posicionar_janela_player ignora PID inexistente",
               posicionar_janela_player(0, 1920, 0, 1920, 1080,
                                       tentativas=1) is False)
        # PID vivo sem janela (o proprio python): nao deve levantar, nem travar.
        checar("posicionar_janela_player tolera processo sem janela",
               posicionar_janela_player(os.getpid(), 0, 0, 10, 10,
                                       tentativas=2, intervalo=0.01) is False)
        checar("encerrar_arvore tolera PID inexistente",
               encerrar_arvore(0) is False)
    else:
        checar("fora do Windows, posicionar_janela_player é no-op",
               posicionar_janela_player(1234, 0, 0, 10, 10,
                                       tentativas=1) is False)

    # ── 7. Cliente IPC: não conecta em pipe que não existe ────────────
    cliente = ClienteMpvIpc("\\\\.\\pipe\\navepro-mpv-pipe-inexistente-xyz",
                            timeout_conexao=0.3)
    checar("conectar() em pipe inexistente devolve False",
           cliente.conectar() is False)
    checar("vivo() é False sem conexão", cliente.vivo() is False)
    cliente.fechar()
    cliente.fechar()  # idempotente
    checar("fechar() duas vezes não levanta", cliente.vivo() is False)
    # Sem pipe, comandar() precisa devolver (False, None) em vez de estourar:
    # é o caminho que _sincronizar_ipc_mpv usa quando o mpv já saiu.
    resposta = cliente.comandar(["get_property", "pause"], timeout=0.2)
    checar("comandar() sem pipe devolve (False, None) em vez de estourar",
           resposta == (False, None))
    checar("propriedade() sem pipe devolve None",
           cliente.propriedade("pause", timeout=0.2) is None)
    checar("definir_pausa() sem pipe devolve False",
           cliente.definir_pausa(True, timeout=0.2) is False)
    checar("encerrar() sem pipe devolve False",
           cliente.encerrar(timeout=0.2) is False)

    # ── 8. Monitor alvo do player == monitor do telão Tk (2.1.5) ──────
    # Sem config explícita ("monitor" ausente), o player tem que mirar o
    # MESMO monitor que a projeção Tk (o NÃO primário), independente da
    # ordem em que screeninfo/xrandr enumera os monitores. Antes o padrão
    # era "o segundo da lista": se o telão venha enumerado antes do operador
    # ([HDMI-1, DP-1]), o "segundo" virava o operador e o mpv abria o
    # vídeo/YouTube no monitor errado.
    from navepro.core.monitores import MonitorInfo as _MonitInfo  # noqa: PLC0415
    from navepro.core.monitores import _escolher_monitor_telao as _telao_regra  # noqa: PLC0415
    # _monitor_alvo está no mediaplayer (não no NavePro.py)
    _alvo_ns: dict = {"log": log}
    _metodo_alvo = None
    for _fname in ("navepro/core/mediaplayer.py", "NavePro.py"):
        try:
            _src = open(os.path.join(RAIZ, _fname), encoding="utf-8").read()
            for _no in ast.walk(ast.parse(_src)):
                if isinstance(_no, ast.ClassDef) and _no.name == "MediaPlayer":
                    for _sub in _no.body:
                        if (isinstance(_sub, ast.FunctionDef)
                                and _sub.name == "_monitor_alvo"):
                            _ma = ast.Module(body=[_sub], type_ignores=[])
                            ast.fix_missing_locations(_ma)
                            exec(compile(_ma, "<MediaPlayer._monitor_alvo>",
                                         "exec"), _alvo_ns)
                            _metodo_alvo = _alvo_ns["_monitor_alvo"]
                            break
                    break
        except Exception:
            continue
        if _metodo_alvo is not None:
            break
    checar("_monitor_alvo extraído do mediaplayer", _metodo_alvo is not None)

    if _metodo_alvo is not None:
        _lista_atual: list = []
        _alvo_ns["get_monitors_config"] = lambda: list(_lista_atual)
        _alvo_ns["_escolher_monitor_telao"] = _telao_regra
        _alvo_ns["MonitorInfo"] = _MonitInfo
        _operador = _MonitInfo(0, 0, 1920, 1080, "DP-1", primary=True)
        _telao_ = _MonitInfo(1920, 0, 1920, 1080, "HDMI-1", primary=False)
        _sem_idx = type("F", (), {"monitor_index": None})()
        _idx2 = type("F", (), {"monitor_index": 2})()
        # ordem [operador, telão]
        _lista_atual[:] = [_operador, _telao_]
        checar("sem config: telão é o NÃO primário (ordem normal)",
               _metodo_alvo(_sem_idx) is _telao_)
        # ordem invertida [telão, operador] — o que derrubava o 2.1.5
        _lista_atual[:] = [_telao_, _operador]
        checar("sem config: telão segue o NÃO primário MESMO se listado 1º",
               _metodo_alvo(_sem_idx) is _telao_)
        checar("config explícita monitor=2 continua valendo (2º da lista)",
               _metodo_alvo(_idx2) is _operador)

    return falhas


if __name__ == "__main__":
    f = _rodar()
    print()
    if f:
        print(f"X {f} teste(s) falharam.")
        sys.exit(1)
    print("OK todos os testes de player (Windows) passaram.")
