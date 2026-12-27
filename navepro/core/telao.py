"""TelaoWindow - janela de projeção no telão (monitor secundário).

Extraído de NavePro.py sem alterar o comportamento (ver AGENTS.md).
"""

import base64
import ctypes
import ctypes.util
import datetime
import io
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import tkinter as tk
import tkinter.font as tkfont

# Pillow é dependência do app. Import separado porque em algumas distros o
# ImageTk vem em pacote à parte (ex.: Debian python3-pil.imagetk): sem ele só
# a projeção de imagem deixa de funcionar, o resto do telão segue igual.
try:
    from PIL import Image
except ImportError:
    Image = None
try:
    from PIL import ImageGrab
except ImportError:
    ImageGrab = None
try:
    from PIL import ImageTk
except ImportError:
    ImageTk = None

from navepro.core.ambiente import (
    _ambiente_sem_appimage,
    _eh_flatpak,
    _eh_linux,
    _eh_wayland,
    _eh_windows,
)
from navepro.core.foco_apresentacao import _X11_ERRO_LOCK
from navepro.core.fontes_pil import (
    _PCT_FONTE_CAIXA,
    _caixa_texto_config,
    _calcular_texto_em_caixa,
    _fonte_familia_do_pil,
    _layout_texto_rico,
    _limite_altura_texto,
    _texto_tem_formatacao,
)
from navepro.core.log import get_logger
from navepro.core.monitores import (
    _escolher_monitor_telao,
    _monitor_por_indice,
    get_monitors_config,
)
from navepro.core.paths import DATA_USER_DIR, _aplicar_icone_janela
from navepro.core.util_tk import _normalizar_escala_tk

log = get_logger("telao")

# Quando não há internet ou o serviço de temperatura falha, o telão mostra uma
# mensagem de texto no lugar do número. A Digital-7 é de sete segmentos: ótima
# para "25°C", ilegível para frases. Nesses casos usamos uma fonte de texto.
_FONTES_TEXTO_RELOGIO = (
    "Adventist Sans", "DejaVu Sans", "Liberation Sans", "Noto Sans",
    "Helvetica", "TkDefaultFont",
)
_TEMPERATURA_NUMERICA = re.compile(
    r"^\s*[-+]?\d+(?:[.,]\d+)?\s*°?\s*[CF]?\s*$", re.IGNORECASE)


def _texto_biblia_com_caixa(texto: str, modo: str) -> str:
    """Aplica o modo de caixa (normal/maiúsculas/minúsculas) ao versículo."""
    if modo == "maiusculas":
        return texto.upper()
    if modo == "minusculas":
        return texto.lower()
    return texto


def _justify_biblia(alinhamento: str) -> str:
    """Converte o alinhamento configurado para o `justify` do canvas."""
    return {"esquerda": "left", "direita": "right"}.get(alinhamento, "center")


def _imagem_de_png_bytes(dados: bytes):
    """Abre um PNG vindo de um comando externo de captura (sem Tk)."""
    if not dados or Image is None:
        return None
    try:
        with Image.open(io.BytesIO(dados)) as img:
            img.load()
            return img.convert("RGB")
    except Exception:
        return None


def _comando_ferramenta_captura(nome: str) -> list[str] | None:
    """Comando local (ou do host no Flatpak) para uma ferramenta de captura."""
    exe = shutil.which(nome)
    if exe:
        return [exe]
    if _eh_flatpak() and shutil.which("flatpak-spawn"):
        return ["flatpak-spawn", "--host", nome]
    return None


def _recortar_captura_tela(img, bbox: tuple):
    """Recorta o monitor pedido de uma captura de tela inteira."""
    if img is None or Image is None:
        return None
    try:
        left, top, right, bottom = (int(v) for v in bbox)
        largura = max(1, right - left)
        altura = max(1, bottom - top)
        if img.size == (largura, altura):
            return img
        if (left >= 0 and top >= 0 and right <= img.width
                and bottom <= img.height):
            return img.crop((left, top, right, bottom))
    except Exception:
        pass
    return img


class _XImage(ctypes.Structure):
    """Estrutura XImage do Xlib (campos usados para ler os pixels)."""
    _fields_ = [
        ("width", ctypes.c_int), ("height", ctypes.c_int),
        ("xoffset", ctypes.c_int), ("format", ctypes.c_int),
        ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int),
        ("bitmap_unit", ctypes.c_int), ("bitmap_bit_order", ctypes.c_int),
        ("bitmap_pad", ctypes.c_int), ("depth", ctypes.c_int),
        ("bytes_per_line", ctypes.c_int),
        ("bits_per_pixel", ctypes.c_int),
        ("red_mask", ctypes.c_ulong), ("green_mask", ctypes.c_ulong),
        ("blue_mask", ctypes.c_ulong),
    ]


class _XClassHint(ctypes.Structure):
    _fields_ = [("res_name", ctypes.c_void_p),
                ("res_class", ctypes.c_void_p)]


def _ignorar_erro_xcomposite(_display, _evento):
    """Não deixa um BadWindow (janela fechando) derrubar o NavePro."""
    return 0


_XCOMP_ERRO = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(_ignorar_erro_xcomposite)
_XCOMP = None
_XCOMP_TENTOU = False


def _xcomposite_bibliotecas():
    """Carrega X11 + Xcomposite uma vez (None se indisponível)."""
    global _XCOMP, _XCOMP_TENTOU
    if _XCOMP_TENTOU:
        return _XCOMP
    _XCOMP_TENTOU = True
    if not _eh_linux():
        return None
    try:
        x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        comp = ctypes.CDLL(
            ctypes.util.find_library("Xcomposite") or "libXcomposite.so.1")
    except OSError:
        return None

    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x11.XFree.argtypes = [ctypes.c_void_p]
    x11.XFreePixmap.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XSetErrorHandler.restype = ctypes.c_void_p
    x11.XSetErrorHandler.argtypes = [ctypes.c_void_p]
    x11.XQueryTree.restype = ctypes.c_int
    x11.XQueryTree.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
        ctypes.POINTER(ctypes.c_uint),
    ]
    x11.XGetGeometry.restype = ctypes.c_int
    x11.XGetGeometry.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_uint),
        ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint),
        ctypes.POINTER(ctypes.c_uint),
    ]
    x11.XGetClassHint.restype = ctypes.c_int
    x11.XGetClassHint.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_XClassHint)]
    x11.XGetImage.restype = ctypes.c_void_p
    x11.XGetImage.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
        ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int,
    ]
    comp.XCompositeQueryExtension.restype = ctypes.c_int
    comp.XCompositeQueryExtension.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int)]
    comp.XCompositeRedirectWindow.restype = None
    comp.XCompositeRedirectWindow.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int]
    comp.XCompositeUnredirectWindow.restype = None
    comp.XCompositeUnredirectWindow.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int]
    comp.XCompositeNameWindowPixmap.restype = ctypes.c_ulong
    comp.XCompositeNameWindowPixmap.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong]
    _XCOMP = (x11, comp)
    return _XCOMP


def _x11_geometria(lib, display, janela: int) -> tuple[int, int] | None:
    raiz = ctypes.c_ulong()
    x = ctypes.c_int()
    y = ctypes.c_int()
    largura = ctypes.c_uint()
    altura = ctypes.c_uint()
    borda = ctypes.c_uint()
    profundidade = ctypes.c_uint()
    if not lib.XGetGeometry(
            display, janela, ctypes.byref(raiz), ctypes.byref(x),
            ctypes.byref(y), ctypes.byref(largura), ctypes.byref(altura),
            ctypes.byref(borda), ctypes.byref(profundidade)):
        return None
    return int(largura.value), int(altura.value)


def _x11_classe_janela(lib, display, janela: int) -> str:
    hint = _XClassHint()
    if not lib.XGetClassHint(display, janela, ctypes.byref(hint)):
        return ""
    partes = []
    for ponteiro in (hint.res_class, hint.res_name):
        if ponteiro:
            partes.append(ctypes.string_at(ponteiro).decode("utf-8", "replace"))
            lib.XFree(ponteiro)
    return " ".join(partes)


def _resolver_janela_x11_cliente(lib, display, janela: int,
                                 largura: int, altura: int,
                                 profundidade: int = 0) -> int:
    """Desce do invólucro `mutter-x11-frames` até a janela cliente."""
    classe = _x11_classe_janela(lib, display, janela).lower()
    if "mutter-x11-frames" not in classe or profundidade >= 3:
        return janela
    raiz = ctypes.c_ulong()
    pai = ctypes.c_ulong()
    filhos = ctypes.POINTER(ctypes.c_ulong)()
    total = ctypes.c_uint()
    if not lib.XQueryTree(display, janela, ctypes.byref(raiz),
                          ctypes.byref(pai), ctypes.byref(filhos),
                          ctypes.byref(total)):
        return janela
    melhor = None
    try:
        for indice in range(total.value):
            filho = int(filhos[indice])
            geo = _x11_geometria(lib, display, filho)
            if geo is None:
                continue
            if geo == (largura, altura):
                melhor = filho
                break
            if melhor is None:
                melhor = filho
    finally:
        if filhos:
            lib.XFree(filhos)
    if melhor is None:
        return janela
    return _resolver_janela_x11_cliente(
        lib, display, melhor, largura, altura, profundidade + 1)


class TelaoWindow:
    """Janela de projeção exibida no telão (monitor secundário).
    Otimizações:
    - Centralização calculada no init (sem recálculo em cada redesenho)
    - itemconfig só quando o texto realmente muda (evita redraw do Canvas)
    - Atributos '-alpha' e visibilidade mantidos em cache para evitar chamadas Tk
    - root.lower() chamado uma única vez (não repetido via after)
    - update() substituído por update_idletasks() (mais leve) + update() apenas
      quando necessário
    - Fontes calculadas proporcionalmente à altura da tela (uma vez)
    """
    def __init__(self, monitor_index: int = None) -> None:
        self.root = tk.Tk(className="NavePro")
        self.root.title("TELÃO")
        _normalizar_escala_tk(self.root)
        _aplicar_icone_janela(self.root)
        monitors = get_monitors_config()
        log.info(f"🖥️ Monitores detectados: {len(monitors)}")
        for i, m in enumerate(monitors):
            prim = " [primário]" if getattr(m, 'primary', False) else ""
            log.info(f"   Monitor {i+1}: {m.width}x{m.height} em ({m.x},{m.y}){prim}")
        # TelaoWindow (relogio/telão) abre no monitor configurado pelo
        # operador ("monitores_projecao"/"monitor" no config.json). Sem
        # escolha salva, mantém a regra de sempre: o monitor que NÃO é o
        # primário do SO. Se houver apenas um monitor, usa-o.
        monitor = (_monitor_por_indice(monitors, monitor_index)
                   or _escolher_monitor_telao(monitors))
        # Cache de geometria privada (evita acessos repetidos)
        self._monitor = monitor
        self._monitor_indice = None
        for _i, _m in enumerate(monitors, start=1):
            if (_m is monitor
                    or (_m.name == monitor.name and _m.x == monitor.x
                        and _m.y == monitor.y
                        and _m.width == monitor.width
                        and _m.height == monitor.height)):
                self._monitor_indice = _i
                break
        geometry = f"{monitor.width}x{monitor.height}+{monitor.x}+{monitor.y}"
        log.info(f"✅ TELÃO: {geometry}")
        # Inicia em TELA CHEIA (sem bordas) cobrindo o monitor secundário.
        # A tecla F11 alterna para o modo janela (min/max/redimensionar) e
        # volta à tela cheia.
        # Config do relógio (cores, tamanhos, espaçamento, fundo opaco)
        self._relogio_cfg: dict = {
            "cor_hora": "#F5BE08",
            "cor_temp": "#F5BE08",
            "cor_fundo": "#000000",
            "fator_hora": 1.0,
            "fator_temp": 1.0,
            "espacamento": 1.0,
            "fundo_opaco": False,
            "fundo_imagem": "",
            "modo_relogio": "digital",
        }
        self._fundo_relogio_item = None
        self._fundo_relogio_to_tk = None
        self._fundo_relogio_caminho = ""
        self.root.geometry(geometry)
        self.root.configure(bg='black')
        self.root.attributes('-alpha', self._alpha_relogio())
        self.root.attributes('-topmost', False)
        self._topmost_projecao = False
        self._fullscreen: bool = True
        self._aplicar_tela_cheia(True)
        self.root.lift()
        # Só reafirma a geometria no modo tela cheia; no modo janela o
        # gerenciador de janelas controla livremente (min/max/redimensionar).
        self.root.bind("<Configure>", self._reafirmar_geometria)
        # Cache de estado: evita chamadas repetidas à Tk
        self._current_alpha: float = self._alpha_relogio()
        self._current_text: str = ""
        self._current_temp: str = ""
        self._is_visible: bool = True
        self._video_ativo: bool = False
        self.main_frame = tk.Frame(self.root, bg='black')
        self.main_frame.pack(fill='both', expand=True)
        self.canvas = tk.Canvas(self.main_frame, bg='black', highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)
        # Marca d'água do modo demonstração (criada sob demanda).
        self._marca_dagua_demo = None
        # Calcula fontes e posições sem sobreposição (720p–1080p),
        # medindo a altura real (linha) das fontes na tela atual.
        self._font_hora: tuple | None = None
        self._font_temp: tuple | None = None
        self._tam_hora: int = 0
        self._tam_temp: int = 0
        self._cx = 0
        self._cy_hora = 0
        self._cy_temp = 0
        self._calcular_layout(monitor.width, monitor.height)
        # Texto da hora
        self.overlay_text = self.canvas.create_text(
            self._cx, self._cy_hora, text="",
            fill=self._relogio_cfg["cor_hora"], anchor="center",
            font=self._font_hora
        )
        # Texto da temperatura
        self.temp_text = self.canvas.create_text(
            self._cx, self._cy_temp, text="",
            fill=self._relogio_cfg["cor_temp"], anchor="center",
            font=self._font_temp
        )
        # Itens do relógio/termômetro analógico (criados sob demanda no modo
        # analógico; ficam ocultos no modo digital e durante projeções).
        self._analog_relogio_itens: list = []
        self._analog_temp_estrutura_itens: list = []
        self._analog_temp_label_item = None
        self._analog_temp_msg_item = None
        self._analog_hora_item = None
        self._analog_minuto_item = None
        self._analog_termometro_item = None
        self._analog_bulbo_item = None
        self._analog_centro = (0, 0)
        self._analog_raio = 0
        self._analog_nivel_topo = 0
        self._analog_nivel_base = 0
        self._analog_temp_x = 0
        self._analog_geom = None
        self._analog_assinatura = None
        self._modo_relogio_exibido: str | None = None
        # Referência bíblica (livro cap:vers.) — canto inferior direito
        self.ref_text = self.canvas.create_text(
            0, 0, text="", fill="#A0A0A0", anchor="se", state="hidden",
            font=("DejaVu Sans", 16, "bold")
        )
        # Redimensionamento mantido (caso janela seja movida)
        self.canvas.bind("<Configure>", self._centralizar)
        self.root.bind("<Escape>", self._ao_pressionar_esc)
        self.root.bind("<Control-q>", self.fechar)
        self.root.bind("<F11>", self._alternar_fullscreen)
        # Passador de slides (controle remoto): durante uma projeção em
        # slides, setas, AvPag/RetPag, espaço, F5 e BackSpace navegam. Fora
        # de projeção não faz nada.
        self.root.bind("<KeyPress>", self._navegar_slides_controle)
        self.rodando = True
        self.mostrando_relogio = True
        self.mostrando_letra = False
        self._em_slides = False
        self._modo_extra: str | None = None
        self._relogio_oculto = False
        self._temperatura_oculta = False
        self._mostrando_imagem = False
        self._mostrando_imagem_com_texto = False
        self._imagem_item = None
        self._imagem_rect_base = None
        self._imagem_pil = None
        self._imagem_orig_pil = None
        self._imagem_escala = 1.0
        self._texto_box = (0, 0, 100, 100)
        self._texto_escala = 1.0
        self._texto_largura_base = None
        self._caixa_texto_itens: list = []
        self._texto_rico_itens: list = []
        self._caixa_texto_box: tuple | None = None
        self._caixa_texto_margem_ref: int = 0
        self._caixa_texto_ref_cabe: bool = False
        self._slides: list = []
        self._slide_index = 0
        self._proj_cfg: dict = {
            "fonte": "Montserrat",
            "tamanho_pct": 5.0,
            "cor": "#FFFFFF",
            "duracao_seg": 30,
            "cor_ref": "#A0A0A0",
            "cor_fundo": "#000000",
            "fundo_opaco": True,
            "fundo_imagem": "",
            "biblia_caixa": "normal",
            "biblia_alinhamento": "centro",
            "biblia_mostrar_caixa": True,
        }
        self._fundo_imagem_item = None
        self._fundo_imagem_to_tk = None
        self._fundo_imagem_caminho = ""
        self._proj_timer = None
        # Espelhamento de apresentação externa: o monitor extra exibe os
        # quadros capturados do monitor principal enquanto o telão principal
        # fica oculto para deixar o PowerPoint/Impress visível.
        self._espelho_tela_ativo: bool = False
        self._espelho_tela_pausado: bool = False
        self._espelho_tela_bbox: tuple | None = None
        self._espelho_tela_thread = None
        self._espelho_tela_parar = None
        self._espelho_tela_lock = threading.Lock()
        self._espelho_tela_quadro = None
        self._espelho_tela_quadro_seq = 0
        self._espelho_tela_aplicado_seq = 0
        self._espelho_tela_img_item = None
        self._espelho_tela_photo = None
        self._espelho_captura_backend = None
        self._espelho_captura_falhos = set()
        self._temp_salvo = ""
        self._sub_cfg_medidor = None
        self._medidor_cfg: dict = {}
        # Retorno definido pelo operador (NavePro.py): quando uma projeção
        # (slide/texto/imagem) termina e ainda há um medidor ativo, ele é
        # reprojetado no lugar do relógio em vez do relógio voltar sozinho.
        self._ao_voltar_relogio = None
        # Chamado quando uma projeção de texto termina (mesmo que um medidor
        # ativo reassuma a tela): o operador usa para devolver o foco à
        # apresentação PowerPoint/Impress que estava em curso.
        self._ao_encerrar_projecao = None
        self.root.protocol("WM_DELETE_WINDOW", self.fechar)
        # Aplica alpha imediatamente
        self.root.attributes('-alpha', self._alpha_relogio())
        self._current_alpha = self._alpha_relogio()
        # Exibe hora inicial
        self._exibir_hora_inicial()
    def definir_marca_dagua_demo(self, ativo: bool) -> None:
        """Liga/desliga a marca d'água discreta do modo demonstração."""
        try:
            if not ativo:
                if self._marca_dagua_demo is not None:
                    self._marca_dagua_demo.destroy()
                    self._marca_dagua_demo = None
                return
            if self._marca_dagua_demo is not None:
                self._marca_dagua_demo.lift()
                return
            self._marca_dagua_demo = tk.Label(
                self.main_frame, text="MODO DEMONSTRAÇÃO",
                bg='#000000', fg='#8b949e', bd=0, padx=10, pady=4,
                font=("Arial", 12, "bold"))
            self._marca_dagua_demo.place(relx=0.99, rely=0.98, anchor='se')
            self._marca_dagua_demo.lift()
        except tk.TclError:
            pass

    def _alpha_relogio(self) -> float:
        """Retorna o alpha do telão no modo relógio (opaco se configurado)."""
        if getattr(self, "_relogio_cfg", {}).get("fundo_opaco"):
            return 1.0
        return 0.55
    def _calcular_layout(self, largura: int, altura: int) -> bool:
        """Calcula fontes e posições sem sobreposição (720p–1080p).
        Mede a altura real de linha das fontes na tela atual e empilha
        hora + temperatura com espaçamento pequeno, como um bloco único
        centralizado. Funciona de 720p a 1080p e com qualquer fonte
        (inclusive fallback quando 'Digital-7' não existe).
        Retorna True se o layout mudou.
        IMPORTANTE: as fontes são atribuídas ao canvas como TUPLA
        ("Digital-7", tamanho, "normal") e NÃO como tkfont.Font. No X11,
        quando o telão é o segundo Tk() do processo (janela principal
        criada antes), fontes nomeadas (tkfont.Font) são renderizadas
        minúsculas pelo Tk. A tupla renderiza corretamente.
        """
        r_cfg = self._relogio_cfg
        margem_lateral = max(16, int(largura * 0.05))
        espacamento = r_cfg.get("espacamento", 1.0)
        gap = max(0, int(altura * 0.015 * espacamento))
        fator_hora = r_cfg.get("fator_hora", 1.0)
        fator_temp = r_cfg.get("fator_temp", 1.0)
        hora_px = int(altura * 0.48 * fator_hora)
        temp_px = max(24, int(altura * 0.28 * fator_temp))
        self._largura_temp_max = max(200, largura - 2 * margem_lateral)
        def _tam_para_altura(altura_px: int) -> int:
            # Mede a proporção px/point na tela atual (independe de DPI)
            ref = tkfont.Font(family="Digital-7", size=100)
            px_por_pt = ref.metrics("linespace") / 100.0
            if px_por_pt <= 0:
                px_por_pt = 1.0
            size = max(40, min(620, int(altura_px / px_por_pt)))
            fonte = tkfont.Font(family="Digital-7", size=size)
            # Refina pela altura real
            real = fonte.metrics("linespace")
            if real > 0 and abs(real - altura_px) > 2:
                size = max(40, min(620, int(size * altura_px / real)))
            return size
        def _linespace(tam: int) -> int:
            return tkfont.Font(family="Digital-7", size=tam).metrics("linespace")
        tam_hora = _tam_para_altura(hora_px)
        tam_temp = _tam_para_altura(temp_px)
        font_hora = ("Digital-7", tam_hora, "normal")
        font_temp = ("Digital-7", tam_temp, "normal")
        cx = largura // 2
        h_hora = _linespace(tam_hora)
        h_temp = _linespace(tam_temp)
        # Centraliza o conjunto hora + temperatura como um bloco único:
        # sobra a mesma folga acima da hora e abaixo da temperatura
        # (a altura da hora difere da temperatura, então o meio do espaço
        # entre elas NÃO coincide com o centro vertical da tela).
        total = h_hora + gap + h_temp
        topo = max(0, (altura - total) // 2)
        cy_hora = topo + h_hora // 2
        cy_temp = topo + h_hora + gap + h_temp // 2
        mudou = (
            cx != self._cx or cy_hora != self._cy_hora or
            cy_temp != self._cy_temp or
            tam_hora != self._tam_hora or tam_temp != self._tam_temp
        )
        if mudou:
            self._font_hora = font_hora
            self._font_temp = font_temp
            self._tam_hora = tam_hora
            self._tam_temp = tam_temp
            self._cx = cx
            self._cy_hora = cy_hora
            self._cy_temp = cy_temp
        return mudou
    def _centralizar(self, event: object = None) -> None:
        """Recalcula posições e fontes (só se realmente mudou)."""
        if getattr(self, 'mostrando_letra', False):
            return
        w = self.canvas.winfo_width() if not event else event.width
        h = self.canvas.winfo_height() if not event else event.height
        if w < 100 or h < 100:
            return
        if self._calcular_layout(w, h):
            self.canvas.coords(self.overlay_text, self._cx, self._cy_hora)
            self.canvas.coords(self.temp_text, self._cx, self._cy_temp)
            self.canvas.itemconfig(self.overlay_text, font=self._font_hora)
            # Redimensionou: refaz a fonte da temperatura para o texto atual
            # (mensagem de erro continua em fonte de texto, não volta à
            # Digital-7 do slot numérico).
            self._font_temp_exib = None
            self._font_temp_exib_texto = None
            self.canvas.itemconfig(
                self.temp_text,
                font=self._fonte_temp_para_texto(
                    getattr(self, '_current_temp', '') or ''))
            modo_fn = getattr(self, "_modo_relogio", None)
            if (callable(modo_fn) and modo_fn() == "analogico"
                    and getattr(self, "mostrando_relogio", False)):
                atualizar = getattr(self, "_atualizar_relogio_analogico", None)
                if callable(atualizar):
                    atualizar(
                        getattr(self, "_current_text", "") or "",
                        getattr(self, "_current_temp", "") or "",
                        largura=w, altura=h)
    def _reafirmar_geometria(self, event: object = None) -> None:
        """Mantém o telão cobrindo o monitor apenas no modo tela cheia.
        No modo janela não força nada: deixa o usuário minimizar, maximizar,
        redimensionar e mover a janela livremente.
        """
        if not getattr(self, '_fullscreen', False):
            return
        m = self._monitor
        try:
            if (abs(self.root.winfo_width() - m.width) > 4 or
                    abs(self.root.winfo_height() - m.height) > 4 or
                    abs(self.root.winfo_x() - m.x) > 4 or
                    abs(self.root.winfo_y() - m.y) > 4):
                self.root.geometry(f"{m.width}x{m.height}+{m.x}+{m.y}")
        except tk.TclError:
            pass
    def _aplicar_tela_cheia(self, ativo: bool) -> None:
        """Liga/desliga o modo tela cheia do telão no monitor que ele escolheu.
        POR QUE O WINDOWS É DIFERENTE
        O `-fullscreen` do Tk no Windows é implementado com a ÁREA DE TRABALHO
        DO MONITOR PRIMÁRIO (SPI_GETWORKAREA): ele ignora onde a janela está e
        sempre a joga no primário. Medido aqui: uma janela posicionada em
        x=1920 (monitor 2) saía do `-fullscreen` em x=0 — exatamente o sintoma
        "as duas janelas no monitor primário, e o telão só vai para o telão
        quando aperto F11". O F11 parecer consertar é coincidência: ao sair da
        tela cheia o código reaplica a geometria, e aí ela obedece.
        No Windows a tela cheia é então EMULADA: `overrideredirect` remove a
        borda da janela e a geometria exata do monitor faz o resto — o Windows
        respeita posição/tamanho em qualquer monitor.
        No Linux nada muda: continua o `-fullscreen` nativo, que funciona.
        """
        self._fullscreen = bool(ativo)
        monitor = self._monitor
        if monitor is None:
            self.root.attributes('-fullscreen', self._fullscreen)
            return
        geometria = f"{monitor.width}x{monitor.height}+{monitor.x}+{monitor.y}"
        if _eh_windows():
            self.root.overrideredirect(self._fullscreen)
            if self._fullscreen:
                self.root.geometry(geometria)
                # Sem a moldura o Windows não dá foco sozinho; o telão precisa
                # do foco para receber F11, Esc e as setas.
                try:
                    self.root.focus_force()
                except tk.TclError:
                    pass
        else:
            self.root.attributes('-fullscreen', self._fullscreen)
            if self._fullscreen:
                self.root.lift()
        if not self._fullscreen:
            # Saindo da tela cheia a janela volta ao tamanho do monitor, na
            # posição do monitor (e não no canto da tela, como no Tk puro).
            self.root.geometry(geometria)
    def _alternar_fullscreen(self, event: object = None) -> str:
        """Alterna entre tela cheia (sem bordas) e janela redimensionável."""
        self._aplicar_tela_cheia(not getattr(self, '_fullscreen', False))
        return "break"
    def _familia_texto_relogio(self) -> str:
        """Fonte legível para mensagens de texto no lugar da temperatura.

        A Digital-7 (sete segmentos) continua valendo para números; frases de
        indisponibilidade usam a Adventist Sans (a mesma do painel) ou outra
        fonte de texto disponível no sistema.
        """
        try:
            disp = set(tkfont.families(self.root))
        except tk.TclError:
            disp = set()
        if not disp:
            return "Adventist Sans"
        for familia in _FONTES_TEXTO_RELOGIO:
            if familia in disp:
                return familia
        return "TkDefaultFont"

    def _tamanho_texto_para_slot(self, familia: str, tam_digital: int) -> int:
        """Tamanho (pt) da fonte de texto com a altura de linha do slot.

        O slot da temperatura foi dimensionado pela Digital-7. Medimos essa
        altura e escolhemos o tamanho da fonte de texto que ocupa o mesmo
        espaço, sem invadir a hora nem estourar para baixo.
        """
        try:
            altura_px = tkfont.Font(
                family="Digital-7", size=tam_digital).metrics("linespace")
        except tk.TclError:
            return max(12, tam_digital)
        if altura_px <= 0:
            return max(12, tam_digital)
        size = max(12, int(altura_px / 1.35))
        try:
            real = tkfont.Font(family=familia, size=size).metrics("linespace")
        except tk.TclError:
            return size
        if real > 0 and abs(real - altura_px) > 2:
            size = max(12, int(size * altura_px / real))
        return size

    def _fonte_temp_para_texto(self, temperatura: str) -> tuple:
        """Retorna a fonte da temperatura ajustada à largura da tela.

        Números (ex.: '25°C') continuam em Digital-7. Mensagens de erro ou
        indisponibilidade (sem internet, cidade não encontrada) usam uma fonte
        de texto, pois a Digital-7 é de sete segmentos e fica ilegível em
        frases. Encolhe a fonte somente quando o texto real não couber na
        largura. O resultado é cacheado por texto.
        Retorna TUPLA para o canvas (fontes nomeadas renderizam minúsculas no
        segundo Tk do processo).
        """
        if not temperatura:
            return self._font_temp
        if (getattr(self, '_font_temp_exib_texto', None) == temperatura and
                getattr(self, '_font_temp_exib', None) is not None):
            return self._font_temp_exib
        familia = "Digital-7"
        size = int(self._font_temp[1])
        if not _TEMPERATURA_NUMERICA.match(temperatura):
            familia = self._familia_texto_relogio()
            size = self._tamanho_texto_para_slot(familia, size)
        minimo = 40 if familia == "Digital-7" else 12
        largura_max = getattr(self, '_largura_temp_max', None)
        if largura_max:
            w = tkfont.Font(family=familia, size=size).measure(temperatura)
            if w > largura_max and w > 0:
                size = max(minimo, int(size * largura_max / w))
        fonte = (familia, size, "normal")
        self._font_temp_exib = fonte
        self._font_temp_exib_texto = temperatura
        return fonte

    def _modo_relogio(self) -> str:
        """Modo de exibição do relógio: 'digital' (padrão) ou 'analogico'."""
        cfg = getattr(self, "_relogio_cfg", None) or {}
        modo = str(cfg.get("modo_relogio", "digital") or "digital")
        modo = modo.strip().lower()
        return "analogico" if modo.startswith("analog") else "digital"

    def _itens_relogio_analogico(self) -> list:
        """Todos os IDs de canvas do relógio/termômetro analógico."""
        itens = []
        for nome in ("_analog_relogio_itens",
                     "_analog_temp_estrutura_itens"):
            for item in getattr(self, nome, []) or []:
                if item is not None:
                    itens.append(item)
        for nome in ("_analog_temp_label_item", "_analog_temp_msg_item"):
            item = getattr(self, nome, None)
            if item is not None:
                itens.append(item)
        return itens

    def _itens_temperatura_analogica(self) -> list:
        itens = list(getattr(self, "_analog_temp_estrutura_itens", []) or [])
        for nome in ("_analog_temp_label_item", "_analog_temp_msg_item"):
            item = getattr(self, nome, None)
            if item is not None:
                itens.append(item)
        return itens

    def _ocultar_relogio_analogico(self) -> None:
        """Esconde todos os itens do modo analógico (clock/termômetro)."""
        itens = self._itens_relogio_analogico()
        if not itens:
            return
        try:
            for item in itens:
                self.canvas.itemconfig(item, state="hidden")
        except (tk.TclError, AttributeError):
            pass

    def _ocultar_temperatura_analogica(self) -> None:
        """Esconde somente a coluna da temperatura no modo analógico."""
        itens = self._itens_temperatura_analogica()
        if not itens:
            return
        try:
            for item in itens:
                self.canvas.itemconfig(item, state="hidden")
        except (tk.TclError, AttributeError):
            pass

    def _invalidar_relogio_analogico(self) -> None:
        """Remove os itens analógicos para recriá-los com nova geometria/cor."""
        itens = self._itens_relogio_analogico()
        if itens:
            try:
                for item in itens:
                    self.canvas.delete(item)
            except (tk.TclError, AttributeError):
                pass
        self._analog_relogio_itens = []
        self._analog_temp_estrutura_itens = []
        self._analog_temp_label_item = None
        self._analog_temp_msg_item = None
        self._analog_hora_item = None
        self._analog_minuto_item = None
        self._analog_termometro_item = None
        self._analog_bulbo_item = None
        self._analog_geom = None
        self._analog_assinatura = None
        self._modo_relogio_exibido = None

    def _criar_itens_relogio_analogico(self, largura: int, altura: int) -> None:
        """Cria o relógio analógico (3/4 esquerdos) e o termômetro (1/4 direito).

        A faixa central antes vazia fica junto com a coluna do relógio, que é
        centralizado no meio dela (3/8 da largura). O termômetro permanece na
        coluna direita (1/4). Ambos ficam centralizados horizontal e
        verticalmente nas suas colunas; os fatores de tamanho e o espaçamento
        também são aplicados ao modo analógico, sem deslocar os centros.
        """
        self._invalidar_relogio_analogico()
        cfg = getattr(self, "_relogio_cfg", None) or {}
        cor_hora = str(cfg.get("cor_hora") or "#F5BE08")
        cor_temp = str(cfg.get("cor_temp") or "#F5BE08")
        familia = "Arial"
        try:
            familia = self._familia_texto_relogio() or familia
        except Exception:
            pass
        w = max(100, int(largura))
        h = max(100, int(altura))
        tags = ("relogio_analogico",)

        def _num(chave: str, padrao: float, minimo: float,
                 maximo: float) -> float:
            try:
                valor = float(cfg.get(chave, padrao))
            except (TypeError, ValueError):
                valor = padrao
            if not math.isfinite(valor):
                valor = padrao
            return max(minimo, min(maximo, valor))

        fator_hora = _num("fator_hora", 1.0, 0.3, 2.0)
        fator_temp = _num("fator_temp", 1.0, 0.3, 2.0)
        espacamento = _num("espacamento", 1.0, 0.0, 3.0)

        # ── Relógio analógico: 3/4 esquerdos (coluna + faixa central) ──
        # Centro exato da coluna ampliada ((3/4) / 2) e da altura da tela.
        cx, cy = int(round(w * 3.0 / 8.0)), int(round(h / 2.0))
        r_fit = min(w * 3.0 / 8.0, h / 2.0)
        r_base = min(w * 3.0 / 4.0, float(h)) * 0.39
        r = int(round(r_base * fator_hora))
        r = max(12, min(max(12, int(r_fit * 0.95)), r))
        esp = max(2, int(r * 0.018))
        itens_relogio = [
            self.canvas.create_oval(
                cx - r, cy - r, cx + r, cy + r, outline=cor_hora,
                width=esp, tags=tags),
        ]
        for i in range(60):
            ang = math.radians(i * 6.0)
            sen, cos = math.sin(ang), math.cos(ang)
            if i % 5 == 0:
                r_ini = r * 0.84
                larg = max(2, int(r * 0.022))
            else:
                r_ini = r * 0.92
                larg = max(1, int(r * 0.008))
            r_fim = r * 0.985
            itens_relogio.append(self.canvas.create_line(
                cx + r_ini * sen, cy - r_ini * cos,
                cx + r_fim * sen, cy - r_fim * cos,
                fill=cor_hora, width=larg, tags=tags))
        tam_num = max(10, int(r * 0.15))
        for i in range(1, 13):
            ang = math.radians(i * 30.0)
            x = cx + r * 0.70 * math.sin(ang)
            y = cy - r * 0.70 * math.cos(ang)
            itens_relogio.append(self.canvas.create_text(
                x, y, text=str(i), fill=cor_hora,
                font=(familia, tam_num, "bold"), anchor="center",
                tags=tags))
        larg_h = max(4, int(r * 0.055))
        larg_m = max(3, int(r * 0.035))
        self._analog_hora_item = self.canvas.create_line(
            cx, cy, cx, cy - r * 0.48, fill=cor_hora, width=larg_h,
            capstyle="round", tags=tags)
        self._analog_minuto_item = self.canvas.create_line(
            cx, cy, cx, cy - r * 0.72, fill=cor_hora, width=larg_m,
            capstyle="round", tags=tags)
        itens_relogio.extend((self._analog_hora_item,
                              self._analog_minuto_item))
        cap = max(3, int(r * 0.042))
        itens_relogio.append(self.canvas.create_oval(
            cx - cap, cy - cap, cx + cap, cy + cap, fill=cor_hora,
            outline=cor_hora, tags=tags))
        self._analog_relogio_itens = itens_relogio
        self._analog_centro = (cx, cy)
        self._analog_raio = r

        # ── Termômetro analógico: coluna direita (1/4 da tela) ──
        col_w = w / 4.0
        tx = int(round(w * 7.0 / 8.0))
        cy_temp = cy
        base_tw = max(18.0, min(col_w, float(h)) * 0.085)
        base_tick = max(9, int(base_tw * 0.34))
        base_leitura = max(14, min(int(h * 0.042), int(col_w * 0.14)))
        base_msg = max(12, min(int(h * 0.040), int(col_w * 0.12)))
        max_total_h = max(120.0, h * 0.94)
        max_total_w = max(60.0, col_w * 0.92)
        escala = fator_temp

        def _dimensoes(esc: float) -> dict:
            tw = max(10, int(round(base_tw * esc)))
            ow = max(2, int(round(tw * 0.12)))
            br = max(12, int(round(tw * 1.55)))
            tam_tick = max(8, int(round(base_tick * esc)))
            tam_leitura = max(10, int(round(base_leitura * esc)))
            tam_msg = max(10, int(round(base_msg * esc)))
            comp_tick = max(5, int(round(tw * 0.22)))
            tube_h = max(int(tw * 2.4), int(round(h * 0.62 * esc)))
            gap_leitura = max(
                8, int(round(
                    h * (0.020 + 0.015 * espacamento)
                    * max(0.5, min(esc, 1.5)))))
            leitura_h = int(round(tam_leitura * 1.35))
            total_h = (tw / 2.0 + tube_h + br + gap_leitura + leitura_h)
            tick_w = max(8, int(round(tam_tick * 2.2)))
            total_w = tw + ow + comp_tick + 4 + tick_w
            return {
                "tw": tw, "ow": ow, "br": br, "tam_tick": tam_tick,
                "tam_leitura": tam_leitura, "tam_msg": tam_msg,
                "comp_tick": comp_tick, "tube_h": tube_h,
                "gap_leitura": gap_leitura, "leitura_h": leitura_h,
                "total_h": total_h, "total_w": total_w,
            }

        dims = _dimensoes(escala)
        for _ in range(4):
            ajuste = 1.0
            if dims["total_h"] > max_total_h:
                ajuste = min(
                    ajuste, max_total_h / dims["total_h"] * 0.995)
            if dims["total_w"] > max_total_w:
                ajuste = min(
                    ajuste, max_total_w / dims["total_w"] * 0.995)
            if ajuste >= 0.999:
                break
            nova = max(0.05, escala * ajuste)
            if abs(nova - escala) < 1e-4:
                break
            escala = nova
            dims = _dimensoes(escala)

        tw = dims["tw"]
        ow = dims["ow"]
        br = dims["br"]
        tam_tick = dims["tam_tick"]
        tam_leitura = dims["tam_leitura"]
        tam_msg = dims["tam_msg"]
        comp_tick = dims["comp_tick"]
        tube_h = dims["tube_h"]
        gap_leitura = dims["gap_leitura"]
        leitura_h = dims["leitura_h"]
        total_h = dims["total_h"]

        # Centraliza o conjunto inteiro (tubo + bulbo + leitura) na coluna.
        y_topo_cap = cy_temp - total_h / 2.0
        topo = int(round(y_topo_cap + tw / 2.0))
        base = int(round(topo + tube_h))
        y_leitura = int(round(base + br + gap_leitura + leitura_h / 2.0))
        x_esq, x_dir = tx - tw // 2, tx + tw // 2
        estrutura = []
        estrutura.append(self.canvas.create_line(
            x_esq, topo, x_esq, base, fill=cor_temp, width=ow, tags=tags))
        estrutura.append(self.canvas.create_line(
            x_dir, topo, x_dir, base, fill=cor_temp, width=ow, tags=tags))
        estrutura.append(self.canvas.create_arc(
            x_esq, topo - tw // 2, x_dir, topo + tw // 2,
            start=0, extent=180, style="arc", outline=cor_temp,
            width=ow, tags=tags))
        self._analog_bulbo_item = self.canvas.create_oval(
            tx - br, base - br, tx + br, base + br, fill=cor_temp,
            outline=cor_temp, width=ow, tags=tags)
        estrutura.append(self._analog_bulbo_item)
        larg_mercurio = max(4, tw - 2 * ow)
        self._analog_termometro_item = self.canvas.create_line(
            tx, base, tx, base, fill=cor_temp, width=larg_mercurio,
            capstyle="round", tags=tags)
        estrutura.append(self._analog_termometro_item)
        for valor in (-10, 0, 10, 20, 30, 40, 50):
            frac = (valor + 10) / 60.0
            y = base - frac * (base - topo)
            estrutura.append(self.canvas.create_line(
                x_dir, y, x_dir + comp_tick, y, fill=cor_temp,
                width=max(1, int(ow * 0.7)), tags=tags))
            estrutura.append(self.canvas.create_text(
                x_dir + comp_tick + 4, y, text=str(valor), anchor="w",
                fill=cor_temp, font=(familia, tam_tick, "normal"),
                tags=tags))
        self._analog_temp_estrutura_itens = estrutura
        self._analog_nivel_topo = topo
        self._analog_nivel_base = base
        self._analog_temp_x = tx
        self._analog_temp_label_item = self.canvas.create_text(
            tx, y_leitura, text="", anchor="center", fill=cor_temp,
            font=("Digital-7", tam_leitura, "normal"), state="hidden",
            tags=tags)
        self._analog_temp_msg_item = self.canvas.create_text(
            tx, cy_temp, text="", anchor="center", justify="center",
            width=max(80, int(col_w * 0.78)), fill=cor_temp,
            font=(familia, tam_msg, "normal"), state="hidden", tags=tags)
        self._analog_geom = (w, h)
        self._analog_assinatura = (
            w, h, round(fator_hora, 4), round(fator_temp, 4),
            round(espacamento, 4))
    def _atualizar_ponteiros_relogio_analogico(self, texto: str) -> None:
        """Posiciona os ponteiros de hora/minuto para o texto HH:MM."""
        hora_item = getattr(self, "_analog_hora_item", None)
        minuto_item = getattr(self, "_analog_minuto_item", None)
        if hora_item is None or minuto_item is None:
            return
        cx, cy = getattr(self, "_analog_centro", (0, 0))
        r = int(getattr(self, "_analog_raio", 0) or 0)
        m = re.search(r"(\d{1,2})\s*:\s*(\d{2})(?:\s*:\s*(\d{2}))?",
                      str(texto or ""))
        if m:
            hh = int(m.group(1)) % 12
            mm = min(59, max(0, int(m.group(2))))
            ss = min(59, max(0, int(m.group(3) or 0)))
        else:
            agora = datetime.datetime.now()
            hh, mm, ss = agora.hour % 12, agora.minute, agora.second
        ang_h = math.radians((hh + mm / 60.0 + ss / 3600.0) * 30.0)
        ang_m = math.radians((mm + ss / 60.0) * 6.0)
        try:
            self.canvas.coords(
                hora_item, cx, cy,
                cx + r * 0.48 * math.sin(ang_h),
                cy - r * 0.48 * math.cos(ang_h))
            self.canvas.coords(
                minuto_item, cx, cy,
                cx + r * 0.72 * math.sin(ang_m),
                cy - r * 0.72 * math.cos(ang_m))
        except (tk.TclError, AttributeError):
            pass

    def _atualizar_temperatura_analogica(self, temperatura: str) -> None:
        """Atualiza o nível do termômetro ou mostra a mensagem de erro."""
        estrutura = getattr(self, "_analog_temp_estrutura_itens", None) or []
        label = getattr(self, "_analog_temp_label_item", None)
        msg = getattr(self, "_analog_temp_msg_item", None)
        if not estrutura and label is None:
            return
        texto = str(temperatura or "").strip()
        if not texto:
            self._ocultar_temperatura_analogica()
            return
        valor = None
        if _TEMPERATURA_NUMERICA.match(texto):
            m = re.search(r"[-+]?\d+(?:[.,]\d+)?", texto)
            if m:
                try:
                    valor = float(m.group(0).replace(",", "."))
                except ValueError:
                    valor = None
        try:
            if valor is not None:
                if msg is not None:
                    self.canvas.itemconfig(msg, text="", state="hidden")
                for item in estrutura:
                    self.canvas.itemconfig(item, state="normal")
                if label is not None:
                    self.canvas.itemconfig(label, text=texto, state="normal")
                mercurio = getattr(self, "_analog_termometro_item", None)
                if mercurio is not None:
                    base = float(getattr(self, "_analog_nivel_base", 0) or 0)
                    topo = float(getattr(self, "_analog_nivel_topo", 0) or 0)
                    den = max(1.0, base - topo)
                    nivel = max(0.0, min(1.0, (valor + 10.0) / 60.0))
                    y = base - nivel * den
                    tx = getattr(self, "_analog_temp_x", 0)
                    self.canvas.coords(mercurio, tx, base, tx, y)
            else:
                for item in estrutura:
                    self.canvas.itemconfig(item, state="hidden")
                if label is not None:
                    self.canvas.itemconfig(label, text="", state="hidden")
                if msg is not None:
                    self.canvas.itemconfig(msg, text=texto, state="normal")
        except (tk.TclError, AttributeError):
            pass

    def _atualizar_relogio_analogico(self, texto: str, temperatura: str = "",
                                     largura: int | None = None,
                                     altura: int | None = None) -> None:
        """Desenha/atualiza relógio e termômetro analógicos no canvas."""
        if not self._raiz_viva():
            return
        if getattr(self, "_relogio_oculto", False):
            self._ocultar_relogio_analogico()
            return
        w = int(largura or self.canvas.winfo_width() or self._monitor.width)
        h = int(altura or self.canvas.winfo_height() or self._monitor.height)
        if w < 100 or h < 100:
            w, h = self._monitor.width, self._monitor.height
        cfg = getattr(self, "_relogio_cfg", None) or {}

        def _num(chave: str, padrao: float, minimo: float,
                 maximo: float) -> float:
            try:
                valor = float(cfg.get(chave, padrao))
            except (TypeError, ValueError):
                valor = padrao
            if not math.isfinite(valor):
                valor = padrao
            return max(minimo, min(maximo, valor))

        assinatura = (
            w, h, round(_num("fator_hora", 1.0, 0.3, 2.0), 4),
            round(_num("fator_temp", 1.0, 0.3, 2.0), 4),
            round(_num("espacamento", 1.0, 0.0, 3.0), 4))
        if (getattr(self, "_analog_geom", None) != (w, h)
                or getattr(self, "_analog_assinatura", None) != assinatura
                or not getattr(self, "_analog_relogio_itens", None)):
            self._criar_itens_relogio_analogico(w, h)
        for item in getattr(self, "_analog_relogio_itens", []) or []:
            try:
                self.canvas.itemconfig(item, state="normal")
            except (tk.TclError, AttributeError):
                return
        self._atualizar_ponteiros_relogio_analogico(texto)
        self._atualizar_temperatura_analogica(temperatura)

    def mostrar_relogio(self, texto: str, temperatura: str = "") -> None:
        """Exibe relógio e temperatura no telão (só redesenha se mudou).

        Durante um vídeo em execução não redesenha nada: o player precisa
        permanecer por cima até ``restaurar_tela``. Numa apresentação
        externa (PowerPoint/Impress), o telão principal continua oculto
        enquanto os telões extras espelham a tela (ver
        ``_espelho_apresentacao_principal``).
        """
        if not self.rodando or not self._raiz_viva():
            return
        if getattr(self, "_video_ativo", False):
            return
        if not self.mostrando_relogio:
            # Durante projeções (slides/vídeo/texto/imagem/medidor) o relógio
            # não deve redesenhar hora/temperatura por cima do conteúdo.
            return
        # Ao voltar ao relógio a janela deixa de ser topmost: a apresentação
        # em tela cheia (Impress/PowerPoint) precisa ficar na frente dela.
        self._desativar_topmost_projecao()
        if getattr(self, "_espelho_apresentacao_principal", False):
            # O telão principal precisa continuar oculto enquanto a
            # apresentação externa estiver em curso (o relógio só voltaria a
            # cobri-la); os extras retomam o espelho da tela.
            self.preparar_apresentacao()
            return
        if getattr(self, "_espelho_tela_ativo", False):
            retomar = getattr(self, "_retomar_espelhamento_tela", None)
            if retomar is not None and retomar():
                return
        if getattr(self, "_relogio_oculto", False):
            # Relógio oculto pelo operador: mantém o telão limpo (só o fundo,
            # com a cor ou imagem configurada). Projeções/medidores não são
            # afetados — só o modo relógio.
            if not self._is_visible:
                self.root.deiconify()
                self._is_visible = True
            self._esconder_textos_relogio()
            return
        if getattr(self, "_temperatura_oculta", False):
            # Só a temperatura foi ocultada: o relógio continua normalmente.
            temperatura = ""
        modo_fn = getattr(self, "_modo_relogio", None)
        modo = modo_fn() if callable(modo_fn) else "digital"
        modo_mudou = getattr(self, "_modo_relogio_exibido", None) != modo
        # Evita chamadas Tk desnecessárias se os valores não mudaram
        texto_mudou = texto != self._current_text
        temp_mudou = temperatura != self._current_temp
        if (not texto_mudou and not temp_mudou and not modo_mudou
                and self.mostrando_relogio):
            return
        self.mostrando_relogio = True
        self._current_text = texto
        self._current_temp = temperatura
        self._modo_relogio_exibido = modo
        # Só mexe na visibilidade se necessário
        if not self._is_visible:
            self.root.deiconify()
            self._is_visible = True
        # Só mexe no alpha se necessário
        alpha_base = self._alpha_relogio()
        if self._current_alpha != alpha_base:
            self.root.attributes('-alpha', alpha_base)
            self._current_alpha = alpha_base
        if modo == "analogico":
            # No modo analógico os textos digitais ficam reservados para
            # projeções/medidores; o relógio/termômetro usam formas no canvas.
            self.canvas.itemconfig(self.overlay_text, text="", state="hidden")
            self.canvas.itemconfig(self.temp_text, text="", state="hidden")
            atualizar = getattr(self, "_atualizar_relogio_analogico", None)
            if callable(atualizar):
                atualizar(texto, temperatura)
            return
        ocultar_analogico = getattr(self, "_ocultar_relogio_analogico", None)
        if callable(ocultar_analogico):
            ocultar_analogico()
        # Atualiza apenas o que mudou
        if texto_mudou or modo_mudou:
            self.canvas.itemconfig(self.overlay_text, text=texto, state="normal")
        if temperatura:
            if temp_mudou or modo_mudou:
                self.canvas.itemconfig(
                    self.temp_text,
                    text=temperatura,
                    font=self._fonte_temp_para_texto(temperatura),
                    state="normal",
                )
        elif self._current_temp or modo_mudou:
            self.canvas.itemconfig(self.temp_text, text="", state="hidden")
        # lower() apenas quando necessário (janela pode ter subido)
        # Usamos lower() apenas na primeira vez ou após vídeo
        if not self._is_visible or not self.mostrando_relogio:
            self.root.lower()
    def _esconder_textos_relogio(self) -> None:
        """Esconde hora e temperatura do canvas (mantém o fundo do telão)."""
        if not self._raiz_viva():
            return
        try:
            self.canvas.itemconfig(self.overlay_text, text="", state="hidden")
            self.canvas.itemconfig(self.temp_text, text="", state="hidden")
        except tk.TclError:
            return
        ocultar_analogico = getattr(self, "_ocultar_relogio_analogico", None)
        if callable(ocultar_analogico):
            ocultar_analogico()
        self._current_text = ""
        self._current_temp = ""
        self._modo_relogio_exibido = None
        try:
            self.root.update_idletasks()
        except tk.TclError:
            pass
    def definir_relogio_oculto(self, oculto: bool) -> None:
        """Oculta ou mostra o relógio + temperatura no telão.

        Afeta apenas o modo relógio: projeções (texto/slides/imagem) e
        medidores (cronômetro/contagem) continuam funcionando normalmente.
        Oculto, o fundo do telão (cor ou imagem configurada) permanece.
        Ao mostrar de novo, quem chamou deve redesenhar via mostrar_relogio.
        """
        self._relogio_oculto = bool(oculto)
        if not self._raiz_viva():
            return
        # Durante uma projeção/medidor a decisão fica registrada e é
        # aplicada quando o telão voltar ao modo relógio.
        if not getattr(self, "mostrando_relogio", False):
            return
        if self._relogio_oculto:
            self._esconder_textos_relogio()
    def definir_relogio_oculto_no_monitor(self, indice_monitor: int,
                                          oculto: bool) -> bool:
        """Oculta/mostra o relógio somente neste telão, se for o monitor dado.

        O índice é o mesmo 1-based de ``monitores_projecao`` no config.json.
        Retorna True quando o telão corresponde ao monitor e foi alterado.
        """
        try:
            indice = int(indice_monitor)
        except (TypeError, ValueError):
            return False
        if getattr(self, "_monitor_indice", None) != indice:
            return False
        self.definir_relogio_oculto(oculto)
        return True
    def definir_temperatura_oculta(self, oculto: bool) -> None:
        """Oculta ou mostra somente a temperatura no telão.

        O relógio (hora) continua visível normalmente. Afeta apenas o modo
        relógio: projeções e medidores não são interrompidos. Ao mostrar de
        novo, quem chamou deve redesenhar via ``mostrar_relogio``.
        """
        self._temperatura_oculta = bool(oculto)
        if not self._raiz_viva():
            return
        if not getattr(self, "mostrando_relogio", False):
            return
        if self._temperatura_oculta:
            modo_fn = getattr(self, "_modo_relogio", None)
            if callable(modo_fn) and modo_fn() == "analogico":
                ocultar_temp = getattr(
                    self, "_ocultar_temperatura_analogica", None)
                if callable(ocultar_temp):
                    ocultar_temp()
                self._current_temp = ""
                return
            try:
                self.canvas.itemconfig(
                    self.temp_text, text="", state="hidden")
            except tk.TclError:
                return
            self._current_temp = ""
    def _raiz_viva(self) -> bool:
        """True se o Tk do telão ainda existe (não foi fechado/destruído)."""
        try:
            return bool(getattr(self, "rodando", False)) and bool(
                self.root.winfo_exists())
        except tk.TclError:
            return False
    def preparar_video(self) -> None:
        """Prepara para exibição de vídeo (esconde o telão).

        Marca que há vídeo/apresentação em execução para que o relógio e os
        medidores não sejam reexibidos por cima do player até
        ``restaurar_tela``.
        """
        if not self._raiz_viva():
            return
        self._video_ativo = True
        parar_espelho = getattr(self, "parar_espelhamento_tela", None)
        if parar_espelho is not None:
            parar_espelho()
        self._desativar_topmost_projecao()
        self.mostrando_relogio = False
        if self._current_alpha != 0.0:
            try:
                self.root.attributes('-alpha', 0.0)
            except tk.TclError:
                return
            self._current_alpha = 0.0
        if self._is_visible:
            try:
                self.root.withdraw()
            except tk.TclError:
                pass
            self._is_visible = False
    def preparar_apresentacao(self) -> None:
        """Esconde o telão para exibir uma apresentação externa.

        Diferente de ``preparar_video``, NÃO liga ``_video_ativo``: a
        apresentação (PowerPoint/Impress/PDF) não é mídia tocando no player.
        Assim, projetar versículos/slides por cima dela continua funcionando
        e, ao encerrar a projeção, o relógio pode ser restaurado e o foco
        volta para a apresentação (``_avisar_fim_projecao``). Antes esse
        caminho chamava ``preparar_video``, deixando ``_video_ativo`` preso
        durante toda a apresentação e bloqueando o retorno do foco.
        """
        if not self._raiz_viva():
            return
        self._video_ativo = False
        parar_espelho = getattr(self, "parar_espelhamento_tela", None)
        if parar_espelho is not None:
            parar_espelho()
        self._desativar_topmost_projecao()
        self.mostrando_relogio = False
        if self._current_alpha != 0.0:
            try:
                self.root.attributes('-alpha', 0.0)
            except tk.TclError:
                return
            self._current_alpha = 0.0
        if self._is_visible:
            try:
                self.root.withdraw()
            except tk.TclError:
                pass
            self._is_visible = False
    def restaurar_tela(self) -> None:
        """Restaura o telão após o término do vídeo (sem after repetido).

        Se houver um medidor (cronômetro/contagem) projetado e ainda ativo,
        ele é retomado no lugar do relógio; caso contrário, restaura o
        relógio + temperatura. Sem isso, a hora/temperatura redesenham por
        cima do número e o nome/frase da contagem some.

        Ao fim de um vídeo/áudio o foco foi para o player externo; depois de
        restaurar a tela, o foco é devolvido à apresentação em curso (se
        houver) para o PowerPoint/Impress voltar a responder sem clique.
        """
        if not self._raiz_viva():
            return
        self._video_ativo = False
        parar_espelho = getattr(self, "parar_espelhamento_tela", None)
        if parar_espelho is not None:
            parar_espelho()
        modo = getattr(self, "_modo_extra", None)
        if getattr(self, "mostrando_letra", False) and \
                modo in ("contagem", "cronometro"):
            # Retoma o medidor preservando número/frase e a transparência
            # originais (não sobrescreve a temperatura do relógio).
            cfg = getattr(self, "_medidor_cfg", None) or {}
            tempo = self._current_text or "00:00"
            sub = self._current_temp or ""
            self._projetar_medidor(
                cfg, modo, subtitulo=sub, tempo=tempo, guardar_temp=False)
            self._avisar_fim_projecao()
            return
        if self._is_visible and self.mostrando_relogio:
            return  # Já está visível
        # Medidor suspenso por uma projeção (slide/texto/imagem) que estava
        # na tela quando a música/vídeo terminou: retoma ele, não o relógio.
        if self._retomar_medidor_ativo():
            self._avisar_fim_projecao()
            return
        self._current_alpha = self._alpha_relogio()
        self._is_visible = True
        self.mostrando_relogio = True
        # Reseta cache de hora para forçar redesenho do relógio
        self._current_text = ""
        self._current_temp = ""
        self.root.deiconify()
        self.root.attributes('-alpha', self._alpha_relogio())
        self.root.lower()
        if getattr(self, "_relogio_oculto", False):
            # O operador optou por não exibir o relógio: mantém limpo.
            self._esconder_textos_relogio()
        self._avisar_fim_projecao()
    # ── Projeção de texto (letra / versículo) ─────────────────────
    def configurar_projecao(self, cfg: dict | None = None) -> None:
        """Define as configurações de aparência da projeção de texto."""
        defaults = {
            "fonte": "Montserrat",
            "tamanho_pct": 5.0,
            "cor": "#FFFFFF",
            "duracao_seg": 30,
            "cor_ref": "#A0A0A0",
            "cor_fundo": "#000000",
            "fundo_opaco": True,
            "fundo_imagem": "",
            "biblia_caixa": "normal",
            "biblia_alinhamento": "centro",
            "biblia_mostrar_caixa": True,
        }
        merged = dict(defaults)
        if isinstance(cfg, dict):
            for k, v in cfg.items():
                if k in defaults and v not in (None, ""):
                    merged[k] = v
        self._proj_cfg = merged
    def _alpha_projecao(self) -> float:
        """Alpha do telão durante uma projeção (opaco por padrão).
        Padrão histórico do NavePro: projeções são opacas (alpha 1.0).
        Se o operador desmarcar "Fundo opaco" na Aparência da Projeção,
        aplica a mesma transparência do modo relógio (0.55).
        """
        if not getattr(self, "_proj_cfg", {}).get("fundo_opaco", True):
            return 0.55
        return 1.0
    def _aplicar_fundo_projecao(self) -> None:
        """Aplica a cor de fundo ou a imagem de fundo configurada no telão.
        A imagem de fundo (se definida) vira um item de canvas posicionado
        abaixo de TODO o conteúdo projetado (tag_lower); sem imagem, aplica
        apenas a cor de fundo. Não afeta o modo relógio: ao retornar para o
        relógio, _retornar_ao_relogio limpa o item de imagem de fundo.
        """
        ocultar_analogico = getattr(self, "_ocultar_relogio_analogico", None)
        if callable(ocultar_analogico):
            ocultar_analogico()
        # Durante a projeção, some com a imagem de fundo do relógio para ela
        # não aparecer por trás (cada modo gerencia seu próprio fundo).
        if getattr(self, "_fundo_relogio_item", None) is not None:
            try:
                self.canvas.delete(self._fundo_relogio_item)
            except tk.TclError:
                pass
            self._fundo_relogio_item = None
            self._fundo_relogio_to_tk = None
            self._fundo_relogio_caminho = ""
        cfg = getattr(self, "_proj_cfg", {})
        cor_fundo = cfg.get("cor_fundo", "#000000")
        caminho = (cfg.get("fundo_imagem") or "").strip()
        atual = getattr(self, "_fundo_imagem_caminho", "")
        if caminho == atual and getattr(self, "_fundo_imagem_item", None) is not None:
            return
        # Remove o item de fundo anterior (se houver)
        if getattr(self, "_fundo_imagem_item", None) is not None:
            try:
                self.canvas.delete(self._fundo_imagem_item)
            except tk.TclError:
                pass
            self._fundo_imagem_item = None
        self._fundo_imagem_to_tk = None
        self._fundo_imagem_caminho = caminho
        ext_ok = caminho.lower().endswith(
            (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif"))
        if caminho and os.path.exists(caminho) and ext_ok:
            try:
                with Image.open(caminho) as img:  # noqa: F821
                    img_fundo = img.convert("RGB")
                w = self.canvas.winfo_width() or self._monitor.width
                h = self.canvas.winfo_height() or self._monitor.height
                if w < 1 or h < 1:
                    w, h = self._monitor.width, self._monitor.height
                redimensao = getattr(Image, "LANCZOS", None) or getattr(Image, "BICUBIC", None)  # noqa: F821
                img_fundo = img_fundo.resize((w, h), redimensao)
                self._fundo_imagem_to_tk = ImageTk.PhotoImage(  # noqa: F821
                    img_fundo, master=self.root)
                self._fundo_imagem_item = self.canvas.create_image(
                    w // 2, h // 2, image=self._fundo_imagem_to_tk,
                    anchor="center", tags=("fundo_imagem",))
                try:
                    self.canvas.tag_lower(self._fundo_imagem_item)
                except tk.TclError:
                    pass
                self.canvas.configure(bg=cor_fundo)
            except Exception as e:
                log.warning(f"⚠️ Não foi possível exibir a imagem de fundo: {e}")
                self._fundo_imagem_item = None
                self.canvas.configure(bg=cor_fundo)
        else:
            self.root.configure(bg=cor_fundo)
            self.main_frame.configure(bg=cor_fundo)
            self.canvas.configure(bg=cor_fundo)
        self.root.update_idletasks()
    def configurar_relogio(self, cfg: dict | None = None) -> None:
        """Define a configuração de aparência do relógio/temperatura no telão."""
        defaults = {
            "cor_hora": "#F5BE08",
            "cor_temp": "#F5BE08",
            "cor_fundo": "#000000",
            "fator_hora": 1.0,
            "fator_temp": 1.0,
            "espacamento": 1.0,
            "fundo_opaco": False,
            "fundo_imagem": "",
            "modo_relogio": "digital",
        }
        merged = dict(defaults)
        if isinstance(cfg, dict):
            for k, v in cfg.items():
                if k in defaults and v not in (None, ""):
                    merged[k] = v
        modo = str(merged.get("modo_relogio") or "digital").strip().lower()
        merged["modo_relogio"] = (
            "analogico" if modo.startswith("analog") else "digital")
        self._relogio_cfg = merged
        # Aplica cores ao canvas
        self._aplicar_cores_relogio()
        # Recalcula layout com novos tamanhos/espacamento
        w = self.canvas.winfo_width() or self._monitor.width
        h = self.canvas.winfo_height() or self._monitor.height
        if w < 100 or h < 100:
            w, h = self._monitor.width, self._monitor.height
        if w > 100 and h > 100:
            self._calcular_layout(w, h)
            if self.mostrando_relogio and not getattr(
                    self, "_relogio_oculto", False):
                self.canvas.coords(self.overlay_text, self._cx, self._cy_hora)
                self.canvas.coords(self.temp_text, self._cx, self._cy_temp)
                self.canvas.itemconfig(self.overlay_text, font=self._font_hora)
                # Mantém a fonte certa para o texto atual (mensagem de erro
                # em fonte de texto, número em Digital-7).
                self._font_temp_exib = None
                self._font_temp_exib_texto = None
                texto_atual = getattr(self, '_current_text', '') or ''
                temp_atual = getattr(self, '_current_temp', '') or ''
                if self._modo_relogio() == "analogico":
                    self.canvas.itemconfig(
                        self.overlay_text, text="", state="hidden")
                    self.canvas.itemconfig(
                        self.temp_text, text="", state="hidden")
                    self._modo_relogio_exibido = "analogico"
                    if not texto_atual:
                        texto_atual = datetime.datetime.now().strftime("%H:%M")
                    self._atualizar_relogio_analogico(
                        texto_atual, temp_atual, largura=w, altura=h)
                else:
                    self._ocultar_relogio_analogico()
                    self._modo_relogio_exibido = "digital"
                    self.canvas.itemconfig(
                        self.overlay_text, text=texto_atual, state="normal")
                    self.canvas.itemconfig(
                        self.temp_text,
                        font=self._fonte_temp_para_texto(temp_atual))
                    if temp_atual:
                        self.canvas.itemconfig(
                            self.temp_text, text=temp_atual, state="normal")
                    else:
                        self.canvas.itemconfig(
                            self.temp_text, text="", state="hidden")
                self.root.update_idletasks()
        # Aplica a opacidade configurada ao telão (apenas no modo relógio)
        if self.mostrando_relogio:
            alpha_base = self._alpha_relogio()
            if self._current_alpha != alpha_base:
                self.root.attributes('-alpha', alpha_base)
                self._current_alpha = alpha_base
    def _aplicar_cores_relogio(self) -> None:
        """Aplica as cores configuradas do relógio e temperatura ao canvas."""
        cfg = self._relogio_cfg
        self._invalidar_relogio_analogico()
        cor_hora = cfg.get("cor_hora", "#F5BE08")
        cor_temp = cfg.get("cor_temp", "#F5BE08")
        cor_fundo = cfg.get("cor_fundo", "#000000")
        self.canvas.itemconfig(self.overlay_text, fill=cor_hora)
        self.canvas.itemconfig(self.temp_text, fill=cor_temp)
        # Imagem de fundo do relógio (opcional): vira item de canvas abaixo
        # do texto. Sem imagem, aplica apenas a cor de fundo.
        caminho = (cfg.get("fundo_imagem") or "").strip()
        caminho_atual = getattr(self, "_fundo_relogio_caminho", "")
        item_atual = getattr(self, "_fundo_relogio_item", None)
        if caminho != caminho_atual or item_atual is None:
            if item_atual is not None:
                try:
                    self.canvas.delete(item_atual)
                except tk.TclError:
                    pass
                self._fundo_relogio_item = None
            self._fundo_relogio_to_tk = None
            self._fundo_relogio_caminho = caminho
            ext_ok = caminho.lower().endswith(
                (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif"))
            if caminho and os.path.exists(caminho) and ext_ok:
                try:
                    with Image.open(caminho) as img:  # noqa: F821
                        img_fundo = img.convert("RGB")
                    w = self.canvas.winfo_width() or self._monitor.width
                    h = self.canvas.winfo_height() or self._monitor.height
                    if w < 1 or h < 1:
                        w, h = self._monitor.width, self._monitor.height
                    redimensao = getattr(Image, "LANCZOS", None) or getattr(Image, "BICUBIC", None)  # noqa: F821
                    img_fundo = img_fundo.resize((w, h), redimensao)
                    self._fundo_relogio_to_tk = ImageTk.PhotoImage(  # noqa: F821
                        img_fundo, master=self.root)
                    self._fundo_relogio_item = self.canvas.create_image(
                        w // 2, h // 2, image=self._fundo_relogio_to_tk,
                        anchor="center", tags=("fundo_relogio",))
                    try:
                        self.canvas.tag_lower(self._fundo_relogio_item)
                    except tk.TclError:
                        pass
                except Exception as e:
                    log.warning(f"⚠️ Não foi possível exibir a imagem de fundo do relógio: {e}")
                    self._fundo_relogio_item = None
                    self._fundo_relogio_caminho = ""
        self.root.configure(bg=cor_fundo)
        self.main_frame.configure(bg=cor_fundo)
        self.canvas.configure(bg=cor_fundo)
    def _desativar_topmost_projecao(self) -> None:
        """Devolve o telão à camada normal (relógio ou vídeo)."""
        if not getattr(self, "_topmost_projecao", False):
            return
        try:
            self.root.attributes('-topmost', False)
        except tk.TclError:
            return
        self._topmost_projecao = False
    def _elevar_para_projecao(self) -> None:
        """Coloca o telão acima de uma apresentação em tela cheia.

        O ``lift()`` sozinho só vence enquanto a janela acabou de ser
        mapeada. Depois que o foco volta ao Impress/PowerPoint, a janela em
        tela cheia fica na frente e a projeção seguinte aparece por baixo.
        ``-topmost`` muda a camada do telão e vence a tela cheia em todas as
        projeções; o estado é desligado ao voltar ao relógio
        (``mostrar_relogio``) e ao preparar um vídeo.
        """
        suspender_espelho = getattr(self, "_suspender_espelhamento_tela", None)
        if suspender_espelho is not None:
            suspender_espelho()
        try:
            if not getattr(self, "_topmost_projecao", False):
                self.root.attributes('-topmost', True)
                self._topmost_projecao = True
            self.root.lift()
        except tk.TclError:
            pass

    # ── Espelhamento da tela de um monitor principal num telão extra ──
    def _backends_captura_tela(self) -> list[str]:
        """Ordem das formas de capturar a tela conforme o sistema."""
        if not _eh_linux():
            return ["pillow"]
        if _eh_wayland():
            return ["grim", "gnome-screenshot", "spectacle", "pillow"]
        return ["pillow", "ffmpeg", "gnome-screenshot", "spectacle", "grim"]

    def _capturar_com_backend(self, nome: str, bbox: tuple):
        """Captura o monitor por um backend específico (imagem PIL ou None)."""
        if Image is None:
            return None
        if nome == "pillow":
            if ImageGrab is None:
                return None
            try:
                try:
                    img = ImageGrab.grab(bbox=bbox, all_screens=True)
                except TypeError:
                    img = ImageGrab.grab(bbox=bbox)
            except Exception:
                return None
            return _recortar_captura_tela(img, bbox)
        if nome == "ffmpeg":
            return self._capturar_com_ffmpeg(bbox)
        if nome == "grim":
            prefixo = _comando_ferramenta_captura("grim")
            if prefixo is None:
                return None
            left, top, right, bottom = (int(v) for v in bbox)
            regiao = (f"{left},{top} "
                      f"{max(1, right - left)}x{max(1, bottom - top)}")
            try:
                res = subprocess.run(
                    [*prefixo, "-g", regiao, "-"],
                    capture_output=True, timeout=2.0,
                    env=_ambiente_sem_appimage())
            except Exception:
                return None
            if res.returncode != 0:
                return None
            return _imagem_de_png_bytes(res.stdout)
        if nome in ("gnome-screenshot", "spectacle"):
            prefixo = _comando_ferramenta_captura(nome)
            if prefixo is None:
                return None
            pasta = DATA_USER_DIR if _eh_flatpak() else None
            try:
                fd, caminho = tempfile.mkstemp(
                    prefix="navepro-captura-", suffix=".png", dir=pasta)
                os.close(fd)
            except OSError:
                return None
            try:
                if nome == "gnome-screenshot":
                    args = [*prefixo, "-f", caminho]
                else:
                    args = [*prefixo, "-b", "-n", "-f", "-o", caminho]
                try:
                    res = subprocess.run(
                        args, capture_output=True, timeout=2.5,
                        env=_ambiente_sem_appimage())
                except Exception:
                    return None
                if res.returncode != 0 or not os.path.exists(caminho):
                    return None
                try:
                    with Image.open(caminho) as img:
                        img.load()
                        return _recortar_captura_tela(
                            img.convert("RGB"), bbox)
                except Exception:
                    return None
            finally:
                try:
                    os.remove(caminho)
                except OSError:
                    pass
        return None

    def _capturar_com_ffmpeg(self, bbox: tuple):
        """Captura via x11grab (Linux/X11 e XWayland) com ffmpeg."""
        prefixo = _comando_ferramenta_captura("ffmpeg")
        if prefixo is None:
            return None
        display = os.environ.get("DISPLAY", "")
        if not display:
            return None
        try:
            left, top, right, bottom = (int(v) for v in bbox)
        except (TypeError, ValueError):
            return None
        largura = max(1, right - left)
        altura = max(1, bottom - top)
        args = [*prefixo, "-loglevel", "error", "-nostdin",
                "-f", "x11grab"]
        if left >= 0 and top >= 0:
            args += ["-video_size", f"{largura}x{altura}",
                     "-i", f"{display}+{left},{top}"]
        else:
            args += ["-i", display]
        args += ["-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"]
        try:
            res = subprocess.run(
                args, capture_output=True, timeout=3.0,
                env=_ambiente_sem_appimage())
        except Exception:
            return None
        if res.returncode != 0:
            return None
        img = _imagem_de_png_bytes(res.stdout)
        return _recortar_captura_tela(img, bbox)

    def _capturar_com_xcomposite(self, bbox: tuple):
        """Captura a janela X11/XWayland da apresentação via XComposite.

        No GNOME/Wayland o XWayland não desenha as janelas na raiz X11: o
        `x11grab`/`ImageGrab` do root pega só preto e o cursor. O XComposite
        entrega o pixmap redirecionado da janela cliente do slide show, que
        é justamente o conteúdo exibido no monitor da apresentação.
        """
        if Image is None or not _eh_linux():
            return None
        libs = _xcomposite_bibliotecas()
        if libs is None:
            return None
        alvo = getattr(self, "_espelho_alvo_apresentacao", None)
        if not isinstance(alvo, dict):
            return None
        try:
            janela = int(alvo.get("janela") or 0)
        except (TypeError, ValueError):
            return None
        if janela <= 0:
            return None
        x11, comp = libs
        display = x11.XOpenDisplay(None)
        if not display:
            return None
        anterior = None
        redirecionada = False
        _X11_ERRO_LOCK.acquire()
        try:
            anterior = x11.XSetErrorHandler(
                ctypes.cast(_XCOMP_ERRO, ctypes.c_void_p))
            ev = ctypes.c_int()
            er = ctypes.c_int()
            if not comp.XCompositeQueryExtension(
                    display, ctypes.byref(ev), ctypes.byref(er)):
                return None
            geo = _x11_geometria(x11, display, janela)
            if geo is None:
                return None
            janela = _resolver_janela_x11_cliente(
                x11, display, janela, geo[0], geo[1])
            geo = _x11_geometria(x11, display, janela)
            if geo is None:
                return None
            largura, altura = geo
            if largura < 1 or altura < 1:
                return None
            comp.XCompositeRedirectWindow(display, janela, 0)
            redirecionada = True
            x11.XSync(display, False)
            pixmap = comp.XCompositeNameWindowPixmap(display, janela)
            if not pixmap:
                return None
            try:
                imgp = x11.XGetImage(
                    display, pixmap, 0, 0, largura, altura, 0xFFFFFFFF, 2)
                if not imgp:
                    return None
                try:
                    ximg = ctypes.cast(imgp, ctypes.POINTER(_XImage)).contents
                    if ximg.width < 1 or ximg.height < 1:
                        return None
                    if ximg.bits_per_pixel == 32:
                        modo = "BGRX" if ximg.byte_order == 0 else "XRGB"
                    elif ximg.bits_per_pixel == 24:
                        modo = "BGR" if ximg.byte_order == 0 else "RGB"
                    else:
                        return None
                    passo = int(ximg.bytes_per_line)
                    largura_bytes = int(ximg.width) * (
                        int(ximg.bits_per_pixel) // 8)
                    dados = ctypes.string_at(
                        ximg.data, passo * int(ximg.height))
                    if passo != largura_bytes:
                        dados = b"".join(
                            dados[i * passo:i * passo + largura_bytes]
                            for i in range(int(ximg.height)))
                    return Image.frombytes(
                        "RGB", (int(ximg.width), int(ximg.height)),
                        dados, "raw", modo, 0, 1)
                finally:
                    x11.XFree(imgp)
            finally:
                x11.XFreePixmap(display, pixmap)
                x11.XSync(display, False)
        except Exception:
            return None
        finally:
            try:
                if redirecionada:
                    try:
                        comp.XCompositeUnredirectWindow(display, janela, 0)
                        x11.XSync(display, False)
                    except Exception:
                        pass
                try:
                    x11.XSync(display, False)
                finally:
                    if anterior is not None:
                        x11.XSetErrorHandler(anterior)
            finally:
                _X11_ERRO_LOCK.release()
                x11.XCloseDisplay(display)

    def _capturar_bruto_tela(self, bbox: tuple):
        """Tenta os backends em ordem; lembra o que falhou nesta sessão."""
        backend = getattr(self, "_espelho_captura_backend", None)
        falhos = getattr(self, "_espelho_captura_falhos", None)
        if falhos is None:
            falhos = set()
            self._espelho_captura_falhos = falhos
        if backend is not None:
            try:
                img = self._capturar_com_backend(backend, bbox)
            except Exception:
                img = None
            if img is not None:
                return img
            self._espelho_captura_backend = None
            falhos.add(backend)
        for nome in self._backends_captura_tela():
            if nome in falhos:
                continue
            try:
                img = self._capturar_com_backend(nome, bbox)
            except Exception:
                img = None
            if img is not None:
                self._espelho_captura_backend = nome
                return img
            falhos.add(nome)
        return None

    def _preparar_quadro_espelhado(self, img, largura: int, altura: int):
        """Redimensiona/converte a captura para o tamanho do telão extra."""
        if img is None or Image is None:
            return None
        try:
            alvo = (max(1, int(largura)), max(1, int(altura)))
            if getattr(img, "size", None) != alvo:
                resample = getattr(getattr(Image, "Resampling", Image),
                                   "LANCZOS", None)
                try:
                    img = img.resize(alvo, resample) if resample is not None \
                        else img.resize(alvo)
                except Exception:
                    pass
            return img.convert("RGB")
        except Exception:
            return None

    def _capturar_quadro_espelhado(self, bbox: tuple, largura: int,
                                   altura: int):
        """Captura e redimensiona um quadro do monitor principal (sem Tk)."""
        if Image is None:
            return None
        img = self._capturar_bruto_tela(bbox)
        if img is None:
            return None
        return self._preparar_quadro_espelhado(img, largura, altura)

    def _capturar_quadro_espelhado_thread(self, bbox: tuple, largura: int,
                                          altura: int):
        """Captura um quadro na thread de fundo (XComposite ou backend geral).

        O XComposite também roda aqui: antes ele era feito na thread do Tk
        dentro de ``_bombejar_espelhamento_tela``, segurando a interface a
        cada quadro (XGetImage + Pillow da tela inteira).
        """
        alvo = getattr(self, "_espelho_alvo_apresentacao", None)
        if (_eh_linux() and isinstance(alvo, dict) and alvo.get("janela")
                and _xcomposite_bibliotecas() is not None):
            try:
                img = self._capturar_com_xcomposite(bbox)
            except Exception:
                img = None
            if img is not None:
                self._espelho_xcomposite_ativo = True
                return self._preparar_quadro_espelhado(img, largura, altura)
            self._espelho_xcomposite_ativo = False
        else:
            self._espelho_xcomposite_ativo = False
        return self._capturar_quadro_espelhado(bbox, largura, altura)

    def _loop_espelhamento_tela(self, bbox: tuple, largura: int,
                                altura: int, parar) -> None:
        """Thread de captura contínua; só publica quadros quando ativo."""
        while not parar.is_set():
            if (getattr(self, "_espelho_tela_ativo", False)
                    and not getattr(self, "_espelho_tela_pausado", False)):
                quadro = self._capturar_quadro_espelhado_thread(
                    bbox, largura, altura)
                if quadro is not None:
                    with self._espelho_tela_lock:
                        self._espelho_tela_quadro = quadro
                        self._espelho_tela_quadro_seq += 1
            parar.wait(0.10)

    def _apagar_item_espelho_tela(self) -> None:
        item = getattr(self, "_espelho_tela_img_item", None)
        if item is not None:
            try:
                self.canvas.delete(item)
            except Exception:
                pass
        self._espelho_tela_img_item = None
        self._espelho_tela_photo = None

    def _suspender_espelhamento_tela(self) -> None:
        """Suspende o espelho enquanto uma projeção temporária ocupa o telão."""
        if not getattr(self, "_espelho_tela_ativo", False):
            return
        self._espelho_tela_pausado = True
        self._apagar_item_espelho_tela()
        with self._espelho_tela_lock:
            self._espelho_tela_quadro = None
            self._espelho_tela_aplicado_seq = 0

    def _retomar_espelhamento_tela(self) -> bool:
        """Retoma a exibição do espelho se ele estava suspenso por projeção."""
        if not getattr(self, "_espelho_tela_ativo", False):
            return False
        self._espelho_tela_pausado = False
        with self._espelho_tela_lock:
            self._espelho_tela_quadro = None
            self._espelho_tela_quadro_seq += 1
            self._espelho_tela_aplicado_seq = 0
        self.mostrando_relogio = False
        self.mostrando_letra = False
        try:
            self.canvas.configure(bg='black')
        except Exception:
            pass
        if not getattr(self, "_is_visible", False):
            try:
                self.root.deiconify()
            except tk.TclError:
                pass
            self._is_visible = True
        try:
            self.root.attributes('-alpha', 1.0)
            self._current_alpha = 1.0
            self.root.attributes('-topmost', True)
            self._topmost_projecao = True
            self.root.lift()
        except tk.TclError:
            pass
        for item in (getattr(self, "overlay_text", None),
                     getattr(self, "temp_text", None),
                     getattr(self, "ref_text", None)):
            if item is None:
                continue
            try:
                self.canvas.itemconfig(item, text="", state="hidden")
            except tk.TclError:
                pass
        ocultar_analogico = getattr(self, "_ocultar_relogio_analogico", None)
        if callable(ocultar_analogico):
            ocultar_analogico()
        return True

    def _criar_foto_espelho(self, quadro):
        """Converte o quadro PIL em PhotoImage; usa Tk nativo sem ImageTk."""
        if ImageTk is not None:
            try:
                return ImageTk.PhotoImage(quadro, master=self.root)
            except Exception:
                pass
        try:
            buffer = io.BytesIO()
            quadro.save(buffer, format="PNG")
            dados = base64.b64encode(buffer.getvalue()).decode("ascii")
            return tk.PhotoImage(master=self.root, data=dados)
        except Exception:
            return None

    def _captura_tela_em_thread(self) -> bool:
        """True se a thread de captura do espelho está viva e trabalhando."""
        thread = getattr(self, "_espelho_tela_thread", None)
        if thread is None:
            return False
        try:
            return bool(thread.is_alive())
        except Exception:
            return False

    def _bombear_espelhamento_tela(self) -> None:
        """Aplica no Tk o quadro mais novo capturado (chamado na thread Tk)."""
        if not getattr(self, "_espelho_tela_ativo", False):
            return
        if getattr(self, "_espelho_tela_pausado", False):
            return
        quadro = None
        seq = None
        if not self._captura_tela_em_thread():
            # Sem a thread de captura (ex.: chamada direta em testes), mantém
            # o caminho XComposite síncrono de antes.
            alvo = getattr(self, "_espelho_alvo_apresentacao", None)
            if (_eh_linux() and isinstance(alvo, dict) and alvo.get("janela")
                    and _xcomposite_bibliotecas() is not None):
                bbox = getattr(self, "_espelho_tela_bbox", None)
                if bbox is not None:
                    try:
                        img = self._capturar_com_xcomposite(bbox)
                    except Exception:
                        img = None
                    if img is not None:
                        quadro = self._preparar_quadro_espelhado(
                            img, int(bbox[2]) - int(bbox[0]),
                            int(bbox[3]) - int(bbox[1]))
                self._espelho_xcomposite_ativo = quadro is not None
            else:
                self._espelho_xcomposite_ativo = False
        if quadro is None:
            with self._espelho_tela_lock:
                seq = self._espelho_tela_quadro_seq
                quadro = self._espelho_tela_quadro
            if (quadro is None
                    or seq == getattr(self, "_espelho_tela_aplicado_seq", 0)):
                return
        try:
            foto = self._criar_foto_espelho(quadro)
            if foto is None:
                return
            if getattr(self, "_espelho_tela_img_item", None) is None:
                self._espelho_tela_img_item = self.canvas.create_image(
                    0, 0, image=foto, anchor="nw",
                    tags=("espelho_tela",))
            else:
                self.canvas.itemconfig(
                    self._espelho_tela_img_item, image=foto)
            self.canvas.tag_raise(self._espelho_tela_img_item)
            self._espelho_tela_photo = foto
            if seq is not None:
                self._espelho_tela_aplicado_seq = seq
            self.mostrando_relogio = False
        except Exception:
            pass

    def iniciar_espelhamento_tela(self, bbox: tuple | None = None) -> bool:
        """Exibe neste telão a captura contínua do monitor em `bbox`."""
        if not self._raiz_viva():
            return False
        if Image is None:
            log.warning("⚠️ Espelhamento de apresentação indisponível: "
                        "Pillow não instalado.")
            return False
        if bbox is None:
            monitor = getattr(self, "_monitor", None)
            if monitor is None:
                return False
            bbox = (monitor.x, monitor.y,
                    monitor.x + monitor.width, monitor.y + monitor.height)
        bbox = tuple(int(v) for v in bbox)
        largura = max(1, bbox[2] - bbox[0])
        altura = max(1, bbox[3] - bbox[1])
        self.parar_espelhamento_tela()
        self._espelho_tela_bbox = bbox
        self._espelho_tela_ativo = True
        self._espelho_tela_pausado = False
        self._espelho_tela_quadro = None
        self._espelho_tela_quadro_seq = 0
        self._espelho_tela_aplicado_seq = 0
        self._espelho_tela_img_item = None
        self._espelho_tela_photo = None
        self._espelho_captura_backend = None
        self._espelho_captura_falhos = set()
        self._espelho_xcomposite_ativo = False
        self.mostrando_relogio = False
        self.mostrando_letra = False
        try:
            self.canvas.configure(bg='black')
        except Exception:
            pass
        if not getattr(self, "_is_visible", False):
            try:
                self.root.deiconify()
            except tk.TclError:
                pass
            self._is_visible = True
        try:
            self.root.attributes('-alpha', 1.0)
            self._current_alpha = 1.0
            self.root.attributes('-topmost', True)
            self._topmost_projecao = True
            self.root.lift()
        except tk.TclError:
            pass
        for item in (getattr(self, "overlay_text", None),
                     getattr(self, "temp_text", None),
                     getattr(self, "ref_text", None)):
            if item is None:
                continue
            try:
                self.canvas.itemconfig(item, text="", state="hidden")
            except tk.TclError:
                pass
        ocultar_analogico = getattr(self, "_ocultar_relogio_analogico", None)
        if callable(ocultar_analogico):
            ocultar_analogico()
        parar = threading.Event()
        self._espelho_tela_parar = parar
        thread = threading.Thread(
            target=self._loop_espelhamento_tela,
            args=(bbox, largura, altura, parar),
            daemon=True, name="navepro-espelho-apresentacao")
        self._espelho_tela_thread = thread
        thread.start()
        return True

    def parar_espelhamento_tela(self) -> None:
        """Encerra a captura e remove o quadro espelhado deste telão."""
        ativo = getattr(self, "_espelho_tela_ativo", False)
        self._espelho_tela_ativo = False
        self._espelho_tela_pausado = False
        self._espelho_xcomposite_ativo = False
        self._espelho_alvo_apresentacao = None
        parar = getattr(self, "_espelho_tela_parar", None)
        if parar is not None:
            try:
                parar.set()
            except Exception:
                pass
        self._espelho_tela_parar = None
        self._espelho_tela_thread = None
        self._apagar_item_espelho_tela()
        with self._espelho_tela_lock:
            self._espelho_tela_quadro = None
            self._espelho_tela_quadro_seq = 0
            self._espelho_tela_aplicado_seq = 0
        if ativo:
            self._desativar_topmost_projecao()

    def projetar_texto(self, texto: str, titulo: str = "") -> None:
        """Projeta texto (letra/versículo) no telão com a fonte configurada.
        Esconde relógio e temperatura, exibe o texto formatado no centro e
        agenda o retorno automático do relógio + temperatura após o tempo
        configurado (duracao_seg).
        """
        if not self.rodando or not self._raiz_viva():
            return
        cfg = getattr(self, "_proj_cfg", None)
        if cfg is None:
            self.configurar_projecao()
        # Cancela retorno automático anterior (re-projeção)
        if getattr(self, "_proj_timer", None) is not None:
            try:
                self.root.after_cancel(self._proj_timer)
            except tk.TclError:
                pass
            self._proj_timer = None
        # Guarda a temperatura exibida para restaurar depois
        self._guardar_temp_para_restaurar()
        # Remove qualquer imagem de uma projeção anterior
        self._limpar_camada_imagem()
        self.mostrando_letra = True
        self._em_slides = False
        self.mostrando_relogio = False
        self._modo_extra = None
        # Exibe a janela e aplica o fundo/opacidade configurados
        if not self._is_visible:
            self.root.deiconify()
            self._is_visible = True
        alpha = self._alpha_projecao()
        if self._current_alpha != alpha:
            self.root.attributes('-alpha', alpha)
            self._current_alpha = alpha
        self._aplicar_fundo_projecao()
        self._elevar_para_projecao()
        # Esconde temperatura
        self.canvas.itemconfig(self.temp_text, text="", state="hidden")
        # Monta o texto final (título em destaque + letra)
        texto_final = f"{titulo}\n\n{texto}" if titulo else texto
        self._desenhar_texto_no_canvas(texto_final)
        # Agenda retorno automático do relógio + temperatura
        seg = max(1, int(float(cfg.get("duracao_seg", 30))))
        self._proj_timer = self.root.after(seg * 1000, self._retornar_ao_relogio)
    def _limpar_texto_rico(self) -> None:
        """Remove os itens do texto rico (negrito/cor) desenhados no canvas."""
        for item in getattr(self, "_texto_rico_itens", []) or []:
            try:
                self.canvas.delete(item)
            except tk.TclError:
                pass
        self._texto_rico_itens = []

    def _limpar_caixa_texto(self) -> None:
        """Remove a caixa (cartão) desenhada atrás do texto bíblico."""
        self._limpar_texto_rico()
        for item in getattr(self, "_caixa_texto_itens", []) or []:
            try:
                self.canvas.delete(item)
            except tk.TclError:
                pass
        self._caixa_texto_itens = []
        self._caixa_texto_box = None
        self._caixa_texto_margem_ref = 0
        self._caixa_texto_ref_cabe = False

    def _rgb_da_cor(self, cor: str, padrao: tuple = (0, 0, 0)) -> tuple:
        """Converte uma cor Tk (hex ou nome) em (r, g, b) de 0 a 255."""
        try:
            r, g, b = self.root.winfo_rgb(cor)
            return (r // 257, g // 257, b // 257)
        except (tk.TclError, ValueError):
            return padrao

    @staticmethod
    def _misturar_cores(a: tuple, b: tuple, peso_b: float) -> tuple:
        """Mistura duas cores RGB; peso_b=0 devolve `a`, 1 devolve `b`."""
        peso_b = max(0.0, min(1.0, float(peso_b)))
        return tuple(int(round(x + (y - x) * peso_b))
                     for x, y in zip(a, b, strict=False))

    @staticmethod
    def _hex_da_cor(rgb: tuple) -> str:
        return "#{:02X}{:02X}{:02X}".format(
            *(max(0, min(255, int(v))) for v in rgb))

    def _cores_da_caixa_texto(self, cor_fundo: str) -> tuple:
        """Cores do cartão sempre contrastantes com o fundo escolhido.

        Fundo escuro → cartão levemente mais claro com borda clara; fundo
        claro → cartão escuro com borda ainda mais escura. Assim o cartão e
        a borda aparecem independentemente do fundo escolhido pelo operador.
        """
        rgb = self._rgb_da_cor(cor_fundo, (0, 0, 0))
        lum = sum(c * p for c, p in zip(
            rgb, (0.299, 0.587, 0.114), strict=False)) / 255.0
        if lum < 0.5:
            borda = self._hex_da_cor(
                self._misturar_cores(rgb, (255, 255, 255), 0.92))
            fundo = self._hex_da_cor(
                self._misturar_cores(rgb, (255, 255, 255), 0.14))
            sombra = self._hex_da_cor(
                self._misturar_cores(rgb, (0, 0, 0), 0.65))
        else:
            borda = self._hex_da_cor(
                self._misturar_cores(rgb, (0, 0, 0), 0.88))
            fundo = self._hex_da_cor(
                self._misturar_cores(rgb, (0, 0, 0), 0.74))
            sombra = self._hex_da_cor(
                self._misturar_cores(rgb, (0, 0, 0), 0.55))
        return fundo, borda, sombra

    @staticmethod
    def _pontos_caixa_arredondada(x1: int, y1: int, x2: int, y2: int,
                                  raio: int) -> list:
        """Pontos de um retângulo com cantos arredondados (canvas smooth)."""
        raio = max(0, min(int(raio), (x2 - x1) // 2, (y2 - y1) // 2))
        return [
            x1 + raio, y1, x2 - raio, y1, x2, y1,
            x2, y1 + raio, x2, y2 - raio, x2, y2,
            x2 - raio, y2, x1 + raio, y2, x1, y2,
            x1, y2 - raio, x1, y1 + raio, x1, y1,
        ]

    def _desenhar_caixa_texto(self, cor_fundo: str, largura_referencia: int = 0,
                              altura_referencia: int = 0) -> None:
        """Desenha o cartão arredondado atrás do texto já posicionado.

        O tamanho é medido pelo bbox real do texto (com folga interna) e
        limitado às margens da tela. Quando a referência bíblica é informada,
        o cartão ganha espaço extra embaixo para ela caber no canto inferior
        direito DENTRO da caixa (e não mais fora dela).
        """
        self._limpar_caixa_texto()
        try:
            self.root.update_idletasks()
            bbox = self.canvas.bbox(self.overlay_text)
        except (tk.TclError, AttributeError):
            bbox = None
        if not bbox:
            return
        w = self.canvas.winfo_width() or self._monitor.width
        h = self.canvas.winfo_height() or self._monitor.height
        bx1, by1, bx2, by2 = bbox
        base = min(w, h)
        pad_x = max(28, int(base * 0.035))
        pad_y = max(20, int(base * 0.028))
        largura = max(bx2 - bx1 + 2 * pad_x, int(w * 0.18))
        if largura_referencia:
            largura = max(largura, largura_referencia + 2 * pad_x)
        altura = max(by2 - by1 + 2 * pad_y, int(h * 0.10))
        margem_ref = max(14, int(base * 0.016))
        extra_inferior = 0
        if altura_referencia:
            gap_ref = max(8, int(base * 0.010))
            # +2 de folga compensa o arredondamento inteiro de cy/altura;
            # sem ela a checagem abaixo podia falhar por 1px e a referência
            # caía no canto da tela (fora do cartão).
            extra_inferior = max(
                0, altura_referencia + gap_ref + margem_ref - pad_y) + 2
            altura += extra_inferior
        cx = (bx1 + bx2) // 2
        # O texto permanece no mesmo lugar; só o cartão cresce para baixo.
        cy = (by1 + by2) // 2 + extra_inferior // 2
        x1, x2 = cx - largura // 2, cx + largura // 2
        y1, y2 = cy - altura // 2, cy + altura // 2
        margem_x = max(24, int(w * 0.04))
        margem_y = max(20, int(h * 0.04))
        x1 = max(margem_x, x1)
        x2 = min(w - margem_x, x2)
        y1 = max(margem_y, y1)
        y2 = min(h - margem_y, y2)
        raio = max(16, int(base * 0.022))
        desloc = max(5, int(base * 0.007))
        espessura = max(3, int(base * 0.004))
        fundo, borda, sombra = self._cores_da_caixa_texto(cor_fundo)
        try:
            itens = [
                self.canvas.create_polygon(
                    *self._pontos_caixa_arredondada(
                        x1 + desloc, y1 + desloc, x2 + desloc, y2 + desloc,
                        raio),
                    smooth=True, splinesteps=24, fill=sombra, outline="",
                    tags=("caixa_texto",)),
                self.canvas.create_polygon(
                    *self._pontos_caixa_arredondada(x1, y1, x2, y2, raio),
                    smooth=True, splinesteps=24, fill=fundo, outline=borda,
                    width=espessura, tags=("caixa_texto",)),
            ]
            for item in itens:
                self.canvas.tag_lower(item, self.overlay_text)
        except tk.TclError:
            return
        self._caixa_texto_itens = itens
        self._caixa_texto_box = (x1, y1, x2, y2)
        self._caixa_texto_margem_ref = margem_ref
        if altura_referencia:
            gap_ref = max(8, int(base * 0.010))
            self._caixa_texto_ref_cabe = (
                y2 - margem_ref - altura_referencia >= by2 + gap_ref)

    def _desenhar_texto_no_canvas(self, texto: str, referencia: str = "",
                                  largura_max: int | None = None) -> tuple:
        """Desenha texto centralizado no canvas com auto-ajuste de fonte.
        Usado tanto na projeção simples (projetar_texto) quanto nos slides.
        Retorna a tupla de fonte aplicada.
        Se referencia for fornecida (ex.: "João 3:16"), o texto é desenhado
        dentro de uma caixa (cartão) contrastante com o fundo e a referência
        fica no canto inferior direito DENTRO dessa caixa.
        Se largura_max for fornecida, o texto é quebrado (e centralizado)
        dentro dessa largura máxima — usado pelo anúncio de imagem + texto,
        em que parte da tela é ocupada pela imagem.
        """
        if not self._raiz_viva():
            return ("", 0)
        cfg = getattr(self, "_proj_cfg", None)
        if cfg is None:
            self.configurar_projecao()
            cfg = self._proj_cfg
        self._limpar_caixa_texto()
        # Opções da Bíblia (só valem quando há referência bíblica): caixa
        # das letras (normal/maiúsculas/minúsculas) e alinhamento no cartão.
        if referencia:
            texto = _texto_biblia_com_caixa(
                texto, str(cfg.get("biblia_caixa", "normal")))
            justify = _justify_biblia(
                str(cfg.get("biblia_alinhamento", "centro")))
        else:
            justify = "center"
        # Calcula largura de quebra e fonte inicial
        w = self.canvas.winfo_width() or self._monitor.width
        h = self.canvas.winfo_height() or self._monitor.height
        mostrar_caixa = bool(cfg.get("biblia_mostrar_caixa", True))
        usar_caixa = bool(
            referencia and texto.strip() and not largura_max and mostrar_caixa)
        wrap_width = max(200, int(w * 0.95))
        if largura_max:
            wrap_width = max(120, min(wrap_width, int(largura_max)))
        centro_x = w // 2
        if largura_max:
            centro_x = int(largura_max) // 2
        tamanho = max(18, int(h * (float(cfg.get("tamanho_pct", 5.0)) / 100.0)))
        familia = cfg.get("fonte", "Montserrat")
        cor = cfg.get("cor", "#FFFFFF")
        # Fallback de fonte: Montserrat/Arial podem não existir no python do
        # sistema usado pelo AppImage; cai para uma fonte sans confirmada.
        disp = set(tkfont.families(self.root))
        if disp and familia not in disp:
            familia = next(
                (f for f in ("DejaVu Sans", "Liberation Sans", "Helvetica",
                             "Noto Sans", "TkDefaultFont") if f in disp),
                "TkDefaultFont")
            cfg["fonte"] = familia
        # Ajusta tamanho para não transbordar verticalmente
        ref = tkfont.Font(family=familia, size=tamanho)
        if usar_caixa:
            # A largura acompanha o conteúdo e a fonte: o limite cresce com
            # o A+/A− e com o tamanho do versículo antes de a caixa começar
            # a ganhar altura, para ela crescer nos dois eixos.
            natural = max(
                (ref.measure(parte) for parte in texto.split("\n") if parte),
                default=0)
            fator_fonte = max(0.5, tamanho / max(1.0, h * 0.05))
            fator_texto = min(1.0, len(texto.strip()) / 160.0)
            limite = int(w * min(
                0.90, (0.52 + 0.16 * fator_texto) * fator_fonte))
            wrap_width = max(
                200, min(limite, int(max(natural, w * 0.20) * 1.04)))
        linhas = 0
        for parte in texto.split("\n"):
            if not parte:
                linhas += 1
            else:
                comp = ref.measure(parte)
                linhas += max(1, int(comp / wrap_width)) if comp > wrap_width else 1
        altura_total = linhas * max(1, ref.metrics("linespace"))
        max_altura = int(h * (0.78 if usar_caixa else 0.92))
        if altura_total > max_altura and altura_total > 0:
            fator = max_altura / altura_total
            tamanho = max(12, int(tamanho * fator))
        def _aplicar_texto(tam: int) -> tuple:
            fonte_iter = (familia, tam, "normal")
            self.canvas.itemconfig(
                self.overlay_text,
                text=texto,
                font=fonte_iter,
                fill=cor,
                width=wrap_width,
                justify=justify,
                state="normal",
            )
            self.canvas.coords(self.overlay_text, centro_x, h // 2)
            try:
                self.root.update_idletasks()
            except (tk.TclError, AttributeError):
                pass
            return fonte_iter

        fonte = _aplicar_texto(tamanho)
        # A contagem de linhas acima é estimada antes de o Tk quebrar o
        # texto. Num versículo grande a estimativa pode ficar curta: o texto
        # real ocupa mais altura, encosta na margem inferior e a referência
        # acaba caindo fora do cartão. Mede o bbox REAL e procura a MAIOR
        # fonte em que texto (com a referência embaixo) ainda cabe no telão.
        if usar_caixa and referencia:
            base = min(w, h)
            pad_y = max(20, int(base * 0.028))
            margem_y = max(20, int(h * 0.04))
            tam_ref_ini = max(12, int(tamanho * 0.45))
            try:
                medidor_ref_ini = tkfont.Font(
                    family=familia, size=tam_ref_ini, weight="bold")
                altura_ref_ini = medidor_ref_ini.metrics("linespace")
            except tk.TclError:
                altura_ref_ini = tam_ref_ini + 4
            ref_espaco = altura_ref_ini + max(
                8, int(base * 0.010)) + max(14, int(base * 0.016))
            # Altura máxima do texto para o cartão (texto + respiro +
            # referência) ainda terminar acima da margem inferior.
            limite_texto = max(
                200, h - 2 * margem_y - 2 * max(pad_y, ref_espaco) - 4)
            bbox = self.canvas.bbox(self.overlay_text)
            if bbox and bbox[3] - bbox[1] > limite_texto:
                lo, hi = 12, max(12, tamanho - 1)
                melhor = 12
                while lo <= hi:
                    meio = (lo + hi) // 2
                    _aplicar_texto(meio)
                    bbox = self.canvas.bbox(self.overlay_text)
                    if bbox and bbox[3] - bbox[1] <= limite_texto:
                        melhor = meio
                        lo = meio + 1
                    else:
                        hi = meio - 1
                tamanho = melhor
                fonte = _aplicar_texto(tamanho)

        self._font_letra = fonte
        self._current_text = texto
        self._current_temp = ""
        # Projeção de texto nunca mostra a temperatura do relógio
        try:
            self.canvas.itemconfig(self.temp_text, text="", state="hidden")
        except (tk.TclError, AttributeError):
            pass
        # Referência bíblica (livro cap:vers.). Na Bíblia ela fica DENTRO do
        # cartão, no canto inferior direito; nos demais casos (ex.: anúncio
        # com largura_max) mantém o canto inferior direito do telão.
        cor_ref = cfg.get("cor_ref", "#A0A0A0")
        largura_ref = 0
        altura_ref = 0
        fonte_ref = None
        if referencia:
            tam_ref = max(12, int(tamanho * 0.45))
            fonte_ref = (familia, tam_ref, "bold")
            try:
                medidor_ref = tkfont.Font(
                    family=familia, size=tam_ref, weight="bold")
                largura_ref = medidor_ref.measure(referencia)
                altura_ref = medidor_ref.metrics("linespace")
            except tk.TclError:
                largura_ref = len(referencia) * max(6, tam_ref // 2)
                altura_ref = tam_ref + 4
        if usar_caixa:
            self._desenhar_caixa_texto(
                cfg.get("cor_fundo", "#000000") if cfg else "#000000",
                largura_referencia=largura_ref,
                altura_referencia=altura_ref)
        if referencia and fonte_ref is not None:
            self.canvas.itemconfig(
                self.ref_text,
                text=referencia,
                fill=cor_ref,
                font=fonte_ref,
                state="normal",
            )
            if usar_caixa and self._caixa_texto_ref_cabe:
                _x1, _y1, x2, y2 = self._caixa_texto_box
                margem = self._caixa_texto_margem_ref
                self.canvas.coords(self.ref_text, x2 - margem, y2 - margem)
                self.canvas.tag_raise(self.ref_text)
            else:
                self.canvas.coords(self.ref_text, w - 30, h - 30)
        else:
            self.canvas.itemconfig(self.ref_text, text="", state="hidden")
        self.root.update_idletasks()
        return fonte
    # ── Projeção em slides (título + versos, navegação do administrador) ──
    def _limpar_camada_imagem(self) -> None:
        """Remove a camada de imagem projetada (anúncio de imagem/composto).
        Chamado ao projetar um conteúdo só de texto POR CIMA de uma projeção
        anterior com imagem, para não deixar a imagem antiga "colada" no telão
        (o texto novo apareceria por trás da imagem velha).
        """
        self._limpar_caixa_texto()
        if getattr(self, "_imagem_item", None) is not None:
            try:
                self.canvas.delete(self._imagem_item)
            except tk.TclError:
                pass
            self._imagem_item = None
        self._imagem_pil = None
        self._imagem_orig_pil = None
        self._imagem_escala = 1.0
        self._imagem_rect_base = None
        self._texto_largura_base = None
        self._texto_box = (0, 0, 100, 100)
        self._texto_escala = 1.0
        self._mostrando_imagem = False
        self._mostrando_imagem_com_texto = False
    def projetar_slides(self, slides: list, indice_inicial: int = 0) -> None:
        """Inicia projeção em slides (ex.: título do hino e versos).
        Slide 0 deve ser o número/título do hino; os demais, os versos
        (2 linhas por slide). indice_inicial define o primeiro slide
        exibido (usado para iniciar pelo versículo selecionado). Não há
        retorno automático: o administrador navega com as setas
        (slide_proximo/slide_anterior) e encerra com Esc ou
        parar_projecao(), voltando o relógio + temperatura ao telão.
        """
        if not self.rodando or not self._raiz_viva() or not slides:
            return
        # Cancela retorno automático anterior (re-projeção)
        if getattr(self, "_proj_timer", None) is not None:
            try:
                self.root.after_cancel(self._proj_timer)
            except tk.TclError:
                pass
            self._proj_timer = None
        # Guarda a temperatura exibida para restaurar depois
        self._guardar_temp_para_restaurar()
        # Remove qualquer imagem de uma projeção anterior (ex.: anúncio de
        # imagem + texto) para o novo texto aparecer limpo por cima.
        self._limpar_camada_imagem()
        self._slides = list(slides)
        self._slide_index = 0
        self._em_slides = True
        self.mostrando_letra = True
        self.mostrando_relogio = False
        self._modo_extra = None
        # Exibe a janela e aplica o fundo/opacidade configurados
        if not self._is_visible:
            self.root.deiconify()
            self._is_visible = True
        alpha = self._alpha_projecao()
        if self._current_alpha != alpha:
            self.root.attributes('-alpha', alpha)
            self._current_alpha = alpha
        self._aplicar_fundo_projecao()
        self._elevar_para_projecao()
        # Esconde temperatura
        self.canvas.itemconfig(self.temp_text, text="", state="hidden")
        self._mostrar_slide(max(0, min(indice_inicial, len(self._slides) - 1)))
    def projetar_imagem(self, caminho: str) -> bool:
        """Projeta uma imagem estática centralizada no telão (slide de imagem).
        A imagem é redimensionada para caber na tela preservando a proporção.
        A parada (Esc, parar_projecao, _retornar_ao_relogio) volta o relógio +
        temperatura. Retorna False se o arquivo for inválido/inexistente.
        """
        if not self.rodando or not self._raiz_viva() or not caminho \
                or not os.path.exists(caminho):
            return False
        try:
            from PIL import Image
        except Exception as e:
            log.warning(f"⚠️ PIL indisponível para projetar imagem: {e}")
            return False
        # Cancela retorno automático anterior (re-projeção)
        if getattr(self, "_proj_timer", None) is not None:
            try:
                self.root.after_cancel(self._proj_timer)
            except tk.TclError:
                pass
            self._proj_timer = None
        # Remove qualquer composição anterior (anúncio imagem + texto): o
        # _imagem_rect_base velho redirecionaria a imagem pura para a posição
        # do editor em vez de centralizá-la.
        self._limpar_camada_imagem()
        # Guarda a temperatura exibida para restaurar depois
        self._guardar_temp_para_restaurar()
        self.mostrando_letra = True
        self._em_slides = False
        self._modo_extra = None
        self._mostrando_imagem = True
        self._mostrando_imagem_com_texto = False
        self.mostrando_relogio = False
        # Exibe a janela e aplica o fundo/opacidade configurados
        if not self._is_visible:
            self.root.deiconify()
            self._is_visible = True
        alpha = self._alpha_projecao()
        if self._current_alpha != alpha:
            self.root.attributes('-alpha', alpha)
            self._current_alpha = alpha
        self._aplicar_fundo_projecao()
        self._elevar_para_projecao()
        # Dá foco de teclado ao telão assim que a projeção começa: sem isso
        # o operador precisa clicar no telão uma vez para o teclado/passador
        # de slides (setas, AvPag/RetPag, espaço, F5) responder.
        self._garantir_foco_teclado()
        # Esconde temperatura
        self.canvas.itemconfig(self.temp_text, text="", state="hidden")
        self.canvas.itemconfig(self.ref_text, text="", state="hidden")
        self.canvas.itemconfig(self.overlay_text, text="", state="hidden")
        try:
            with Image.open(caminho) as img_src:  # noqa: F821
                img_orig = img_src.convert("RGBA")
        except Exception as e:
            log.warning(f"⚠️ Não foi possível abrir a imagem {caminho}: {e}")
            self._retornar_ao_relogio()
            return False
        # Guarda o original para permitir ajustar o tamanho em tempo real
        # (botões "🖼️ −/+" na tela do operador) re-renderizando por cima.
        self._imagem_orig_pil = img_orig
        self._imagem_escala = 1.0
        try:
            ok = self._renderizar_imagem_projetada()
        except Exception as e:
            log.warning(f"⚠️ Não foi possível exibir a imagem no telão: {e}")
            ok = False
        if not ok:
            self._retornar_ao_relogio()
            return False
        return True
    def _renderizar_imagem_projetada(self) -> bool:
        """Renderiza a imagem projetada com a escala atual.
        Quando o anúncio está em modo composição (imagem + texto em camadas
        vivas), renderiza SOMENTE a camada da imagem — o texto continua no
        canvas (overlay_text) intacto. Assim os botões "🖼️ −/+" do painel
        redimensionam apenas a imagem em tempo real.
        """
        orig = getattr(self, "_imagem_orig_pil", None)
        if orig is None or not getattr(self, "_mostrando_imagem", False):
            return False
        try:
            orig.copy()
        except Exception:
            return False
        w = self.canvas.winfo_width() or self._monitor.width
        h = self.canvas.winfo_height() or self._monitor.height
        lar, alt = orig.size
        if lar <= 0 or alt <= 0:
            return False
        escala = float(getattr(self, "_imagem_escala", 1.0) or 1.0)
        rect = getattr(self, "_imagem_rect_base", None)
        if rect is not None:
            # Modo composição (imagem + texto): usa a posição/tamanho salvos
            # no editor (espaço virtual 1440x1080) e redimensiona ao redor
            # do ponto central — nunca escala o texto nem o fundo.
            base_x, base_y, base_w, base_h = rect
            novo_w = max(1, min(int(base_w * escala), w))
            novo_h = max(1, min(int(base_h * escala), h))
            cx = base_x + base_w // 2
            cy = base_y + base_h // 2
            pos_x = max(0, min(cx - novo_w // 2, max(0, w - novo_w)))
            pos_y = max(0, min(cy - novo_h // 2, max(0, h - novo_h)))
            tamanho = (max(1, novo_w), max(1, novo_h))
            pos = (pos_x, pos_y)
        else:
            # Imagem pura: redimensiona para caber na tela preservando a
            # proporção (comportamento original de projetar_imagem).
            fator = min(w / lar, h / alt) * escala
            tamanho = (max(1, int(lar * fator)), max(1, int(alt * fator)))
            pos = None
        redimensao = getattr(Image, "LANCZOS", None) or getattr(Image, "BICUBIC", None)  # noqa: F821
        img_final = orig.resize(tamanho, redimensao)
        try:
            # master=self.root: o telão tem um Tcl/Tk interpreter próprio; sem
            # isso a PhotoImage fica registrada no root da janela principal e
            # o canvas do telão não a enxerga (TclError "image doesn't exist").
            self._imagem_pil = ImageTk.PhotoImage(img_final, master=self.root)  # noqa: F821
            if getattr(self, "_imagem_item", None) is not None:
                try:
                    self.canvas.delete(self._imagem_item)
                except tk.TclError:
                    pass
                self._imagem_item = None
            if pos is None:
                pos = (w // 2, h // 2)
                self._imagem_item = self.canvas.create_image(
                    pos[0], pos[1], image=self._imagem_pil, anchor="center")
            else:
                self._imagem_item = self.canvas.create_image(
                    pos[0], pos[1], image=self._imagem_pil, anchor="nw")
        except Exception as e:
            log.warning(f"⚠️ Não foi possível renderizar a imagem no telão: {e}")
            return False
        self.root.update_idletasks()
        return True
    def imagem_aumentar(self) -> bool:
        """Aumenta a imagem já projetada (redimensionamento ao vivo no telão)."""
        escala = float(getattr(self, "_imagem_escala", 1.0) or 1.0)
        self._imagem_escala = min(2.5, escala + 0.15)
        return self._renderizar_imagem_projetada()
    def imagem_diminuir(self) -> bool:
        """Diminui a imagem já projetada (redimensionamento ao vivo no telão)."""
        escala = float(getattr(self, "_imagem_escala", 1.0) or 1.0)
        self._imagem_escala = max(0.25, escala - 0.15)
        return self._renderizar_imagem_projetada()
    def projetar_imagem_com_texto(self, caminho: str, texto: str,
                                  config_midia: str = "") -> bool:
        """Projeta imagem + texto em CAMADAS separadas no telão.
        A imagem é posicionada/tamanhada conforme config_midia (espaço
        virtual 1440x1080 do editor) e o texto é desenhado por cima como
        camada de canvas (como nos hinos). Assim o operador pode:
          - "🖼️ −/+" redimensionar SÓ a imagem (escala ao vivo);
          - "A−/A+" redimensionar SÓ o texto (fonte ao vivo).
        Sem config_midia (legado), a imagem fica à direita ocupando 55% da
        área útil (mesmo layout lado a lado do compositor antigo).
        Retorna False se o arquivo for inválido/inexistente.
        """
        if not self.rodando or not self._raiz_viva() or not caminho \
                or not os.path.exists(caminho):
            return False
        try:
            pass
        except Exception as e:
            log.warning(f"⚠️ PIL indisponível para projetar imagem + texto: {e}")
            return False
        # Cancela retorno automático anterior (re-projeção)
        if getattr(self, "_proj_timer", None) is not None:
            try:
                self.root.after_cancel(self._proj_timer)
            except tk.TclError:
                pass
            self._proj_timer = None
        # Guarda a temperatura exibida para restaurar depois
        self._guardar_temp_para_restaurar()
        self.mostrando_letra = True
        self._em_slides = False
        self._modo_extra = None
        self._mostrando_imagem = True
        self._mostrando_imagem_com_texto = True
        self._imagem_escala = 1.0
        self.mostrando_relogio = False
        # Exibe a janela e aplica o fundo/opacidade configurados
        if not self._is_visible:
            self.root.deiconify()
            self._is_visible = True
        alpha = self._alpha_projecao()
        if self._current_alpha != alpha:
            self.root.attributes('-alpha', alpha)
            self._current_alpha = alpha
        self._aplicar_fundo_projecao()
        self._elevar_para_projecao()
        # Esconde temperatura e referência (o texto do anúncio usa o overlay)
        self.canvas.itemconfig(self.temp_text, text="", state="hidden")
        self.canvas.itemconfig(self.ref_text, text="", state="hidden")
        self.canvas.itemconfig(self.overlay_text, text="", state="hidden")
        ok = self._composicao_anuncio(caminho, texto, config_midia)
        if not ok:
            self._retornar_ao_relogio()
            return False
        return True
    def _composicao_anuncio(self, caminho: str, texto: str,
                            config_midia: str = "") -> bool:
        """Composição imagem + texto em camadas (reutilizada pela projeção).
        Desenha a imagem (camada própria) e o texto (overlay na caixa
        ajustada) a partir de config_midia. Não altera os flags de estado
        (/em_slides, /mostrando_*); o chamador decide. Retorna False se o
        arquivo for inválido/inexistente (sem voltar ao relógio).
        """
        if not self.rodando or not caminho or not os.path.exists(caminho):
            return False
        try:
            from PIL import Image
        except Exception as e:
            log.warning(f"⚠️ PIL indisponível para projetar imagem + texto: {e}")
            return False
        try:
            with Image.open(caminho) as img_src:  # noqa: F821
                img_orig = img_src.convert("RGBA")
        except Exception as e:
            log.warning(f"⚠️ Não foi possível abrir a imagem {caminho}: {e}")
            return False
        w = self.canvas.winfo_width() or self._monitor.width
        h = self.canvas.winfo_height() or self._monitor.height
        # Área útil (margens do editor/compositor) para a imagem.
        margem_h = int(w * 0.04) or 40
        margem_v = int(h * 0.06) or 60
        area_w = max(100, w - margem_h * 2)
        area_h = max(100, h - margem_v * 2)
        cfg: dict = {}
        try:
            c = json.loads(config_midia or "{}")
            if isinstance(c, dict):
                cfg = c
        except (ValueError, TypeError, AttributeError):
            cfg = {}
        conf_w = int(cfg.get("w") or 0)
        conf_h = int(cfg.get("h") or 0)
        conf_x = int(cfg.get("x") or 0)
        conf_y = int(cfg.get("y") or 0)
        absoluto = conf_w > 0 and conf_h > 0 and conf_x > 0 and conf_y > 0
        ow, oh = img_orig.size
        if absoluto:
            # Formato novo: converte o espaço virtual 1440x1080 do editor.
            escala_x = w / 1440.0
            escala_y = h / 1080.0
            img_w = max(20, min(int(conf_w * escala_x), w))
            img_h = max(20, min(int(conf_h * escala_y), h))
            img_x = max(0, min(int(conf_x * escala_x), w - img_w))
            img_y = max(0, min(int(conf_y * escala_y), h - img_h))
        elif conf_w > 0 and conf_h > 0:
            # Config legada (320x250 sem posição): imagem à direita, 55%.
            frac = max(0.20, min(0.75, conf_w / (conf_w + 200)))
            asp = ow / max(1, oh)
            iw = max(120, int(area_w * frac))
            ih = int(iw / asp)
            if ih > area_h:
                ih = int(area_h)
                iw = max(120, int(ih * asp))
            img_w = max(20, min(iw, w))
            img_h = max(20, min(ih, h))
            img_x = max(0, min(w - margem_h - img_w, w - img_w))
            img_y = margem_v + (area_h - img_h) // 2
        else:
            # Sem configuração: mesma regra do compositor (lado a lado 55%).
            asp = ow / max(1, oh)
            iw = max(120, int(area_w * 0.55))
            ih = int(iw / asp)
            if ih > area_h:
                ih = int(area_h)
                iw = max(120, int(ih * asp))
            img_w = max(20, min(iw, w))
            img_h = max(20, min(ih, h))
            img_x = max(0, min(w - margem_h - img_w, w - img_w))
            img_y = margem_v + (area_h - img_h) // 2
        self._imagem_rect_base = (img_x, img_y, img_w, img_h)
        self._imagem_orig_pil = img_orig
        # Escala de imagem salva pelos botões 🖼️ −/+ do painel de projeção
        # (persistida em config_midia). Aplica ao vivo sobre a base acima.
        self._imagem_escala = min(2.5, max(0.25, float(cfg.get("img_escala") or 1.0)))
        # Anúncio de imagem nunca mostra temperatura/referência da Bíblia.
        self.canvas.itemconfig(self.temp_text, text="", state="hidden")
        self.canvas.itemconfig(self.ref_text, text="", state="hidden")
        # Texto como digitado pelo usuário, dentro da caixa ajustada no editor.
        texto = (texto or "").strip()
        if not texto:
            # Slide só de imagem: esconde o texto de um slide anterior
            # (overlay_text foi usado pela projeção/tela anterior).
            self._limpar_texto_rico()
            self.canvas.itemconfig(self.overlay_text, text="", state="hidden")
            self._current_text = ""
        self._composicao_aspect_imagem = ow / max(1.0, oh)
        caixa = _caixa_texto_config(config_midia, texto,
                                    aspect_imagem=ow / max(1.0, oh))
        escala_x = w / 1440.0
        escala_y = h / 1080.0
        cx = max(0, min(int(caixa["x"] * escala_x), w - 1))
        cy = max(0, min(int(caixa["y"] * escala_y), h - 1))
        cw = max(40, min(int(caixa["w"] * escala_x), w - cx))
        ch = max(40, min(int(caixa["h"] * escala_y), h - cy))
        self._texto_box = (cx, cy, cw, ch)
        self._texto_escala = float(caixa.get("s") or 1.0)
        self._texto_largura_base = None
        if texto:
            self._desenhar_texto_anuncio(texto)
        try:
            ok = self._renderizar_imagem_projetada()
        except Exception as e:
            log.warning(f"⚠️ Não foi possível exibir a imagem + texto no telão: {e}")
            ok = False
        return ok
    def _desenhar_texto_anuncio(self, texto: str) -> None:
        """Desenha o texto do anúncio (caixa) no telão, respeitando a escala.
        O texto é desenhado centralizado na caixa (posição/tamanho salvos no
        editor, tx/ty/tw/th) com fonte proporcional à altura da caixa; a
        escala ('ts') é aplicada em tempo real pelos botões A−/A+ do painel.
        A cor segue a configuração "🎨 Projeção" (cor do texto), como no
        modo só-texto.
        """
        cfg = getattr(self, "_proj_cfg", None)
        if cfg is None:
            self.configurar_projecao()
            cfg = getattr(self, "_proj_cfg", None)
        cor_texto = (cfg or {}).get("cor", "#FFFFFF") or "#FFFFFF"
        cx, cy, cw, ch = self._texto_box
        escala = float(getattr(self, "_texto_escala", 1.0) or 1.0)
        alt_tela = self.canvas.winfo_height() or 0
        if alt_tela < 200:
            # Canvas ainda sem tamanho (primeira projeção): usa o monitor.
            alt_tela = int(getattr(self._monitor, "height", 0) or 0) or ch
        # Com a escala normal o texto é ajustado para caber na própria caixa;
        # o A+ (escala > 1) permite passar da caixa, até 92% do telão.
        limite = _limite_altura_texto(ch, escala, alt_tela)
        self._limpar_texto_rico()
        if _texto_tem_formatacao(texto):
            # Texto rico: cada trecho (negrito/cor) vira um item do canvas.
            # O overlay_text fica oculto para não duplicar o texto.
            layout = _layout_texto_rico(
                texto, cw, ch, base_pct=_PCT_FONTE_CAIXA * escala,
                limite_alt=limite)
            self.canvas.itemconfig(self.overlay_text, text="", state="hidden")
            passo = layout["altura_linha"]
            alt_bloco = layout["altura_bloco"]
            topo = cy + (ch - alt_bloco) // 2
            if topo < 0:
                topo = 0
            elif topo + alt_bloco > alt_tela:
                topo = max(0, alt_tela - alt_bloco)
            pt = -max(1, min(300, int(layout["tamanho"])))
            for i, linha in enumerate(layout["linhas"]):
                x = (cx + layout["padding"]
                     + (layout["largura_util"]
                        - layout["larguras"][i]) // 2)
                y = topo + i * passo
                for parte, negrito, cor, largura_parte in linha:
                    if not parte:
                        continue
                    fonte_pil = layout["fontes"][bool(negrito)]
                    item = self.canvas.create_text(
                        x, y, text=parte, anchor="nw",
                        font=(_fonte_familia_do_pil(fonte_pil), pt,
                              "bold" if negrito else "normal"),
                        fill=cor or cor_texto)
                    self._texto_rico_itens.append(item)
                    x += largura_parte
            self._current_text = texto
            self._current_temp = ""
            self.root.update_idletasks()
            return
        # Caminho histórico (texto sem marcação): um único item, tudo negrito.
        fonte_pil, linhas = _calcular_texto_em_caixa(
            texto, cw, ch, base_pct=_PCT_FONTE_CAIXA * escala,
            limite_alt=limite)
        familia = _fonte_familia_do_pil(fonte_pil)
        pt = -max(1, min(300, int(fonte_pil.size)))
        passo = fonte_pil.size + max(1, fonte_pil.size // 5)
        self.canvas.itemconfig(
            self.overlay_text,
            text="\n".join(linhas),
            font=(familia, pt, "bold"),
            fill=cor_texto,
            width=cw,
            justify="center",
            state="normal",
        )
        # Centraliza vertical e horizontalmente na caixa, sem deixar o bloco
        # sair do telão (a fonte maior pode passar da altura da caixa).
        alt_bloco = passo * len(linhas)
        topo = cy + (ch - alt_bloco) // 2
        if topo < 0:
            topo = 0
        elif topo + alt_bloco > alt_tela:
            topo = max(0, alt_tela - alt_bloco)
        centro_x = cx + cw // 2
        centro_y = topo + alt_bloco // 2
        self.canvas.coords(self.overlay_text, centro_x, centro_y)
        self._current_text = texto
        self._current_temp = ""
        self.root.update_idletasks()
    def _mostrar_slide(self, indice: int) -> bool:
        """Exibe o slide no índice dado (se válido) e retorna True."""
        if not self._slides:
            return False
        if indice < 0 or indice >= len(self._slides):
            return False
        # Garante que a temperatura do relógio não fique sobre o slide (pode
        # ter sido redesenhada por uma atualização de clima em andamento).
        try:
            self.canvas.itemconfig(self.temp_text, text="", state="hidden")
        except (tk.TclError, AttributeError):
            pass
        self._current_temp = ""
        self._slide_index = indice
        slide = self._slides[indice]
        if isinstance(slide, dict):
            # Anúncio multi-slide texto+imagem (ou só texto por slide).
            texto = (slide.get("texto") or "").strip()
            caminho = (slide.get("imagem") or "").strip()
            if caminho and os.path.exists(caminho):
                self._mostrando_imagem = True
                self._mostrando_imagem_com_texto = True
                ok = self._composicao_anuncio(
                    caminho, texto, slide.get("config") or "")
                if ok:
                    # Lembra que ainda estamos em slides (não em imagem única):
                    # a navegação por setas continua valendo para o próximo.
                    self._em_slides = True
                    return True
                # Se a composição falhar, mostra ao menos o texto.
                self._limpar_camada_imagem()
            else:
                self._limpar_camada_imagem()
            self._desenhar_texto_no_canvas(texto or "ANÚNCIO")
            return True
        if isinstance(slide, tuple):
            texto, ref = slide
        else:
            texto, ref = slide, ""
        self._desenhar_texto_no_canvas(texto, referencia=ref)
        return True
    def reaplicar_projecao_atual(self) -> bool:
        """Redesenha o slide atual (ex.: após ligar/desligar a caixa).

        Só age quando há uma projeção em slides ativa; assim não mexe em
        imagens nem anúncios compostos, que têm desenho próprio.
        """
        if not getattr(self, "rodando", False) or not self._raiz_viva():
            return False
        if not (getattr(self, "_em_slides", False) and self._slides):
            return False
        return self._mostrar_slide(self._slide_index)
    def slide_proximo(self) -> bool:
        """Avança para o próximo slide.
        Se já estiver no último slide, encerra a apresentação como a tecla
        Esc (volta o relógio + temperatura ao telão) e retorna True.
        """
        if not getattr(self, "_em_slides", False):
            return False
        if self._slide_index >= len(self._slides) - 1:
            self.parar_projecao()
            return True
        return self._mostrar_slide(self._slide_index + 1)
    def slide_anterior(self) -> bool:
        """Volta para o slide anterior (retorna False se não houver)."""
        if not getattr(self, "_em_slides", False):
            return False
        return self._mostrar_slide(self._slide_index - 1)
    def _navegar_slides_controle(self, event: object = None) -> str | None:
        """Navega os slides a partir do passador de slides (controle remoto).
        Interpreta as teclas comuns desses aparelhos (setas, AvPag/RetPag,
        espaço, F5, BackSpace) como avançar/voltar slide. Só age durante uma
        projeção em slides; caso contrário, deixa a tecla seguir seu fluxo
        normal (Esc, F11, Ctrl+Q etc. continuam intactos).
        """
        alvo = self._destino_navegacao_slides()
        if not getattr(alvo, "_em_slides", False):
            return None
        keysym = str(getattr(event, 'keysym', '') or '').lower()
        if keysym in ('right', 'down', 'next', 'page_next', 'page_down',
                      'space', 'f5'):
            alvo.slide_proximo()
            return "break"
        if keysym in ('left', 'up', 'prior', 'page_prior', 'page_up',
                      'backspace'):
            alvo.slide_anterior()
            return "break"
        return None
    def _garantir_foco_teclado(self) -> None:
        """Traz o foco de teclado para o telão ao iniciar uma projeção.
        O telão é uma janela Tk própria; como o operador costuma acionar a
        projeção pela janela do painel, o foco fica lá e as teclas do
        teclado/passador não chegam ao telão. Aqui o foco é forçado e
        reforçado em alguns ciclos, porque parte dos gerenciadores de
        janelas só o honra depois de processar o mapa/raise da janela.
        """
        try:
            self._elevar_para_projecao()
            self.root.focus_force()
            self.canvas.focus_set()
            self.root.after_idle(self._reforcar_foco)
            self.root.after(150, self._reforcar_foco)
        except tk.TclError:
            pass
    def _reforcar_foco(self) -> None:
        """Reaplica o foco no telão enquanto ele estiver vivo (best-effort)."""
        try:
            if not getattr(self, "_em_slides", False) or not self._raiz_viva():
                return
            self.root.focus_force()
        except tk.TclError:
            pass
    def _destino_navegacao_slides(self):
        """Telão/grupo que deve receber a navegação por teclado.

        Com espelhamento (TelaoGrupo), uma tecla recebida por qualquer telão
        precisa avançar/voltar em TODOS, não só na janela que tem o foco.
        """
        grupo = getattr(self, "_telao_grupo", None)
        if grupo is not None:
            try:
                if grupo._raiz_viva():
                    return grupo
            except Exception:
                pass
        return self
    def _ao_pressionar_esc(self, event: object = None) -> str | None:
        """Esc durante projeção encerra a projeção e volta o relógio ao telão.
        Fora de uma projeção, mantém o comportamento de fechar a janela.
        """
        alvo = self._destino_navegacao_slides()
        if getattr(alvo, "mostrando_letra", False):
            alvo.parar_projecao()
            return "break"
        self.fechar()
        return None
    def _guardar_temp_para_restaurar(self) -> None:
        """Memoriza a temperatura do relógio para restaurá-la após a projeção.
        Cada texto projetado limpa ``_current_temp`` ao ser desenhado. Em
        projeções encadeadas (ex.: vários itens de um serviço) a projeção
        seguinte encontraria ``_current_temp`` vazio e apagaria o valor salvo,
        fazendo a temperatura não voltar ao encerrar. Só sobrescreve o valor
        memorizado quando há uma temperatura real no relógio.
        Com um medidor projetado, ``_current_temp`` guarda o nome/frase da
        contagem (não a temperatura): nesse caso o valor salvo não muda.
        """
        if getattr(self, "_modo_extra", None) in ("contagem", "cronometro"):
            return
        if self._current_temp:
            self._temp_salvo = self._current_temp
    def definir_retorno_medidor(self, callback) -> None:
        """Registra o retorno chamado quando uma projeção comum termina.

        O operador (NavePro.py) registra um callback que reprojeta o medidor
        ativo (contagem/cronômetro) no lugar do relógio. ``None`` desliga o
        retorno (ex.: medidor encerrado pelo operador).
        """
        self._ao_voltar_relogio = callback
    def _retomar_medidor_ativo(self) -> bool:
        """Chama o retorno registrado pelo operador; True se ele assumiu a tela.

        Retorna False quando não há retorno registrado ou quando o callback
        decidir que o telão deve seguir para o relógio.
        """
        cb = getattr(self, "_ao_voltar_relogio", None)
        if cb is None:
            return False
        try:
            return bool(cb())
        except Exception as e:
            log.warning(f"⚠️ Falha ao retomar o medidor ativo: {e}")
            return False
    def definir_retorno_apresentacao(self, callback) -> None:
        """Registra o retorno de foco após o fim de uma projeção de texto.

        O operador (NavePro.py) usa para trazer de volta a janela do
        PowerPoint/Impress que estava em modo de apresentação. ``None``
        desliga o retorno.
        """
        self._ao_encerrar_projecao = callback
    def _avisar_fim_projecao(self) -> None:
        """Informa ao operador que a projeção terminou (para devolver foco).

        Fica silencioso enquanto um vídeo está ativo; o aviso acontece no
        ``restaurar_tela`` ao fim do vídeo.
        """
        if getattr(self, "_video_ativo", False):
            return
        cb = getattr(self, "_ao_encerrar_projecao", None)
        if cb is None:
            return
        try:
            cb()
        except Exception as e:
            log.warning(f"⚠️ Falha no retorno após a projeção: {e}")
    def _retornar_ao_relogio(self) -> None:
        """Retorna relógio + temperatura ao telão ao fim da projeção."""
        self._proj_timer = None
        modo_antes = getattr(self, "_modo_extra", None)
        self._modo_extra = None
        if not getattr(self, "mostrando_letra", False):
            return
        self.mostrando_letra = False
        self._em_slides = False
        self._slides = []
        self._slide_index = 0
        self.mostrando_relogio = True
        limpar_caixa = getattr(self, "_limpar_caixa_texto", None)
        if limpar_caixa is not None:
            limpar_caixa()
        # Limpa a projeção de imagem (se houver)
        if getattr(self, "_imagem_item", None) is not None:
            try:
                self.canvas.delete(self._imagem_item)
            except tk.TclError:
                pass
            self._imagem_item = None
        self._imagem_pil = None
        self._imagem_orig_pil = None
        self._imagem_escala = 1.0
        self._imagem_rect_base = None
        self._texto_largura_base = None
        self._texto_box = (0, 0, 100, 100)
        self._texto_escala = 1.0
        self._mostrando_imagem = False
        self._mostrando_imagem_com_texto = False
        # Remove a imagem de fundo da projeção (o modo relógio usa a própria
        # cor de fundo configurada no "Configura Relógio").
        if getattr(self, "_fundo_imagem_item", None) is not None:
            try:
                self.canvas.delete(self._fundo_imagem_item)
            except tk.TclError:
                pass
            self._fundo_imagem_item = None
        self._fundo_imagem_to_tk = None
        self._fundo_imagem_caminho = ""
        # Restaura a aparência padrão do relógio no canvas: fonte Digital-7,
        # cor, e posições originais de hora e temperatura (a projeção troca a
        # fonte e move o texto para o centro da tela).
        self._aplicar_cores_relogio()
        self.canvas.itemconfig(self.overlay_text, width=0,
                               font=self._font_hora, state="normal")
        self.canvas.itemconfig(self.temp_text, width=0,
                               font=self._font_temp)
        self.canvas.itemconfig(self.ref_text, text="", state="hidden")
        self.canvas.coords(self.overlay_text, self._cx, self._cy_hora)
        self.canvas.coords(self.temp_text, self._cx, self._cy_temp)
        self._font_temp_exib = None
        self._font_temp_exib_texto = None
        self._current_text = ""
        self._current_temp = ""
        # Se um medidor (contagem/cronômetro) continua ativo no operador,
        # ele volta no lugar do relógio (ex.: fim de um slide projetado).
        # Esc/parar_projecao() sobre o próprio medidor NÃO volta para cá:
        # nesse caso modo_antes já era o medidor e o relógio é restaurado.
        if modo_antes not in ("contagem", "cronometro") and \
                self._retomar_medidor_ativo():
            self._avisar_fim_projecao()
            return
        temp = getattr(self, "_temp_salvo", "") or ""
        self.mostrar_relogio(datetime.datetime.now().strftime("%H:%M"), temp)
        self.root.update_idletasks()
        # O relógio é a camada mais baixa do monitor de projeção. Ao voltar de
        # uma projeção de versículos, a janela do telão ainda pode estar acima
        # da apresentação externa (o retorno de foco ativa o Impress/PowerPoint,
        # mas não reordena o telão). Abaixa o relógio antes de devolver o foco,
        # como já é feito ao fim de um vídeo em `restaurar_tela`. Quando um
        # espelho de apresentação está ativo, `mostrar_relogio` retoma o espelho
        # e `mostrando_relogio` fica False: nesse caso não há relógio a abaixar.
        if self.mostrando_relogio and not getattr(self, "_video_ativo", False):
            try:
                self.root.lower()
            except tk.TclError:
                pass
        self._avisar_fim_projecao()
    def parar_projecao(self) -> None:
        """Encerra a projeção de texto e restaura o relógio imediatamente."""
        if getattr(self, "_proj_timer", None) is not None:
            try:
                self.root.after_cancel(self._proj_timer)
            except tk.TclError:
                pass
            self._proj_timer = None
        if not getattr(self, "mostrando_letra", False):
            return
        self._retornar_ao_relogio()
    def update(self) -> None:
        """Atualiza a janela com processamento mínimo."""
        if self.rodando:
            if getattr(self, "_espelho_tela_ativo", False):
                bombear = getattr(self, "_bombear_espelhamento_tela", None)
                if bombear is not None:
                    bombear()
            try:
                # update_idletasks é mais leve que update() - processa apenas
                # eventos pendentes de redesenho, não a fila de eventos completa
                self.root.update_idletasks()
            except tk.TclError:
                pass
    def fechar(self, event: object = None) -> None:
        self.rodando = False
        try:
            self.root.destroy()
        except tk.TclError:
            pass
    def _exibir_hora_inicial(self, temperatura: str = "") -> None:
        """Exibe a hora atual e temperatura no telão logo após a criação.
        Se houver uma projeção (slides/texto/imagem/medidor) ou vídeo em
        curso, não desenha a hora por cima do conteúdo: apenas atualiza a
        temperatura memorizada, para que ela volte certa quando a projeção
        terminar. O relógio só é redesenhado no modo relógio.
        """
        if not self._raiz_viva():
            return
        if not getattr(self, "mostrando_relogio", True):
            if temperatura:
                self._current_temp = temperatura
                self._guardar_temp_para_restaurar()
            return
        if getattr(self, "_relogio_oculto", False):
            # Relógio oculto: memoriza a temperatura, mas não desenha nada.
            if temperatura:
                self._current_temp = temperatura
                self._guardar_temp_para_restaurar()
            self._esconder_textos_relogio()
            return
        if getattr(self, "_temperatura_oculta", False):
            # Só a temperatura foi ocultada: desenha apenas a hora.
            temperatura = ""
            self._current_temp = ""
            try:
                self.canvas.itemconfig(
                    self.temp_text, text="", state="hidden")
            except tk.TclError:
                return
        hora = datetime.datetime.now().strftime("%H:%M")
        modo_fn = getattr(self, "_modo_relogio", None)
        if callable(modo_fn) and modo_fn() == "analogico":
            self.canvas.itemconfig(
                self.overlay_text, text="", state="hidden")
            self.canvas.itemconfig(
                self.temp_text, text="", state="hidden")
            self._current_text = hora
            self._current_temp = temperatura
            self._modo_relogio_exibido = "analogico"
            atualizar = getattr(self, "_atualizar_relogio_analogico", None)
            if callable(atualizar):
                atualizar(hora, temperatura)
            self.root.update_idletasks()
            return
        self.canvas.itemconfig(self.overlay_text, text=hora, state="normal")
        self._current_text = hora
        if temperatura:
            self.canvas.itemconfig(
                self.temp_text,
                text=temperatura,
                font=self._fonte_temp_para_texto(temperatura),
                state="normal",
            )
            self._current_temp = temperatura
        # update_idletasks é mais leve que update()
        self.root.update_idletasks()
    # ── Cronômetro e contagem regressiva (projeção dos medidores) ──
    def _tam_digital(self, altura_px: int, fator: float) -> int:
        """Calcula o tamanho em pt da fonte Digital-7 para o medidor.
        A proporção linha/base da Digital-7 é medida com uma fonte de
        referência e a escala é cravada para ~40% da altura da tela
        (ajustável via fator), como acontece com o relógio.
        """
        ref = tkfont.Font(family="Digital-7", size=100)
        px_por_pt = ref.metrics("linespace") / 100.0
        if px_por_pt <= 0:
            px_por_pt = 1.0
        alvo = max(60, int(altura_px * 0.40 * fator))
        size = max(40, min(620, int(alvo / px_por_pt)))
        fonte = tkfont.Font(family="Digital-7", size=size)
        real = fonte.metrics("linespace")
        if real > 0 and abs(real - alvo) > 2:
            size = max(40, min(620, int(size * alvo / real)))
        return size
    def _projetar_medidor(self, cfg: dict, modo: str,
                          subtitulo: str = "", tempo: str = "00:00",
                          guardar_temp: bool = True) -> None:
        """Inicia/atualiza a projeção de um medidor (cronômetro/contagem).
        Reusa o ciclo de vida das projeções: enquanto ativo, mostrando_
        letra fica True e Esc ou parar_projecao() restauram o relógio.
        Usa a mesma fonte Digital-7, cores, fundo e transparência do
        relógio ("fundo_opaco" => opaco, senão 0.55).

        ``guardar_temp`` fica False quando o medidor está sendo retomado
        após o fim de um vídeo/música: nesse caso ``_current_temp`` já
        guarda o nome/frase da contagem e não se deve sobrescrever a
        temperatura do relógio memorizada em ``_temp_salvo``.
        """
        if not self._raiz_viva():
            return
        video_ativo = bool(getattr(self, "_video_ativo", False))
        ocultar_analogico = getattr(self, "_ocultar_relogio_analogico", None)
        if callable(ocultar_analogico):
            ocultar_analogico()
        # Cancela retorno automático anterior (re-projeção)
        if getattr(self, "_proj_timer", None) is not None:
            try:
                self.root.after_cancel(self._proj_timer)
            except tk.TclError:
                pass
            self._proj_timer = None
        if guardar_temp:
            self._guardar_temp_para_restaurar()
        self._medidor_cfg = dict(cfg)
        self._limpar_camada_imagem()
        self.mostrando_letra = True
        self._em_slides = False
        self.mostrando_relogio = False
        if not video_ativo:
            if not self._is_visible:
                self.root.deiconify()
                self._is_visible = True
            # Transparência igual à do relógio (opaco se fundo_opaco)
            alpha = 1.0 if cfg.get("fundo_opaco") else self._alpha_relogio()
            if self._current_alpha != alpha:
                self.root.attributes('-alpha', alpha)
                self._current_alpha = alpha
        # Fundo (cor lisa; imagem de fundo não é usada nos medidores)
        cor_fundo = cfg.get("cor_fundo", "#000000")
        if getattr(self, "_fundo_imagem_item", None) is not None:
            try:
                self.canvas.delete(self._fundo_imagem_item)
            except tk.TclError:
                pass
            self._fundo_imagem_item = None
        self._fundo_imagem_to_tk = None
        self._fundo_imagem_caminho = ""
        self.root.configure(bg=cor_fundo)
        self.main_frame.configure(bg=cor_fundo)
        self.canvas.configure(bg=cor_fundo)
        if not video_ativo:
            self._elevar_para_projecao()
        w = self.canvas.winfo_width() or self._monitor.width
        h = self.canvas.winfo_height() or self._monitor.height
        if w < 100 or h < 100:
            w, h = self._monitor.width, self._monitor.height
        try:
            fator = float(cfg.get("fator_hora", 1.0) or 1.0)
        except (TypeError, ValueError):
            fator = 1.0
        tam = self._tam_digital(h, fator)
        cor = cfg.get("cor_hora", "#F5BE08")
        cor_sub = cfg.get("cor_temp", cor)
        self.canvas.itemconfig(
            self.overlay_text,
            text=tempo, font=("Digital-7", tam, "normal"),
            fill=cor, width=0, justify="center", state="normal",
        )
        self._current_text = tempo
        if subtitulo:
            if modo == "contagem":
                # Nome/frase da contagem regressiva: fonte/tamanho/negrito/
                # maiúsculas/quebra de linha são configuráveis e valem só
                # para o subtítulo. Guarda o cfg p/ as atualizações seguintes.
                self._sub_cfg_medidor = dict(cfg)
                fam_sub = str(cfg.get("fonte_sub", "Arial") or "Arial")
                try:
                    fator_sub = float(cfg.get("fator_sub", 0.30) or 0.30)
                except (TypeError, ValueError):
                    fator_sub = 0.30
                peso_sub = ("bold"
                            if str(cfg.get("peso_sub", "bold")) != "normal"
                            else "normal")
                tam_sub = max(12, int(tam * fator_sub))
                tam_sub = min(tam_sub, 320)
                texto_sub = subtitulo
                if cfg.get("maiusculas_sub"):
                    texto_sub = subtitulo.upper()
                wrapl = int(w * 0.9) if cfg.get("quebrar_sub") else 0
                self.canvas.itemconfig(
                    self.temp_text,
                    text=texto_sub, font=(fam_sub, tam_sub, peso_sub),
                    fill=cor_sub, width=wrapl, justify="center", state="normal",
                )
                self._current_temp = subtitulo
                self._posicionar_medidor_contagem(
                    w, h, cfg, tam, fam_sub, tam_sub, peso_sub)
            else:
                # Cronômetro (sem subtítulo): mantém o comportamento anterior.
                tam_sub = max(18, int(tam * 0.30))
                tam_sub = min(tam_sub, 160)
                self.canvas.itemconfig(
                    self.temp_text,
                    text=subtitulo, font=("Digital-7", tam_sub, "normal"),
                    fill=cor_sub, width=0, justify="center", state="normal",
                )
                self._current_temp = subtitulo
                self.canvas.coords(self.overlay_text, w // 2, int(h * 0.42))
                self.canvas.coords(self.temp_text, w // 2, int(h * 0.63))
        else:
            self.canvas.itemconfig(self.temp_text, text="", state="hidden")
            self._current_temp = ""
            self.canvas.coords(self.overlay_text, w // 2, h // 2)
        self.canvas.itemconfig(self.ref_text, text="", state="hidden")
        self._modo_extra = modo
        self.root.update_idletasks()
    def _posicionar_medidor_contagem(self, w: int, h: int, cfg: dict,
                                     tam: int, fam_sub: str, tam_sub: int,
                                     peso_sub: str) -> None:
        """Posiciona o nome/frase da contagem acima ou abaixo do número.
        O número fica centralizado na vertical da tela (h/2), como no
        cronômetro. Usa as alturas reais (bbox) do número e do nome/frase
        para garantir que nunca se sobreponham: o afastamento entre a borda
        do número e a borda do nome/frase é proporcional à altura da tela
        ("dist_sub", padrão 0.05) e a posição ("posicao_sub") escolhe acima
        ou abaixo do número.
        """
        cy_num = h // 2
        posicao = str(cfg.get("posicao_sub", "abaixo") or "abaixo")
        try:
            dist = float(cfg.get("dist_sub", 0.05) or 0.05)
        except (TypeError, ValueError):
            dist = 0.05
        dist = max(0.0, min(dist, 0.75))
        gap = int(h * dist) + 1
        try:
            self.root.update_idletasks()
            b_num = self.canvas.bbox(self.overlay_text)
            b_sub = self.canvas.bbox(self.temp_text)
        except tk.TclError:
            b_num = b_sub = None
        if b_num is not None and len(b_num) == 4 and b_num[3] > b_num[1]:
            h_num = b_num[3] - b_num[1]
        else:
            h_num = tkfont.Font(family="Digital-7", size=tam).metrics("linespace")
        if b_sub is not None and len(b_sub) == 4 and b_sub[3] > b_sub[1]:
            h_sub = b_sub[3] - b_sub[1]
        else:
            h_sub = tkfont.Font(family=fam_sub, size=tam_sub,
                                weight=peso_sub).metrics("linespace")
        if posicao == "acima":
            cy_sub = cy_num - h_num // 2 - gap - h_sub // 2
        else:
            cy_sub = cy_num + h_num // 2 + gap + h_sub // 2
        margem = 10
        if h_sub > 0:
            if posicao == "acima":
                topo_ok = margem + h_sub // 2
                if cy_sub < topo_ok:
                    # Não cabe acima com o número centralizado: encosta o
                    # nome/frase no topo e desce o número para abrir espaço.
                    cy_sub = topo_ok
                    cy_num = cy_sub + h_num // 2 + gap + h_sub // 2
                    if cy_num > h - margem - h_num // 2:
                        cy_num = h - margem - h_num // 2
                        cy_sub = cy_num - h_num // 2 - gap - h_sub // 2
            else:
                base_ok = h - margem - h_sub // 2
                if cy_sub > base_ok:
                    # Não cabe abaixo com o número centralizado: encosta o
                    # nome/frase na base e sobe o número para abrir espaço.
                    cy_sub = base_ok
                    cy_num = cy_sub - h_num // 2 - gap - h_sub // 2
                    if cy_num < margem + h_num // 2:
                        cy_num = margem + h_num // 2
                        cy_sub = cy_num + h_num // 2 + gap + h_sub // 2
        self.canvas.coords(self.overlay_text, w // 2, cy_num)
        self.canvas.coords(self.temp_text, w // 2, cy_sub)
    def _atualizar_medidor(self, tempo: str, subtitulo: str = "") -> None:
        """Atualiza o número e o subtítulo do medidor sem redesenhar o layout."""
        if not self._raiz_viva():
            return
        try:
            self.canvas.itemconfig(self.overlay_text, text=tempo)
            self._current_text = tempo
            if subtitulo:
                texto = subtitulo
                scfg = getattr(self, "_sub_cfg_medidor", None)
                if scfg and scfg.get("maiusculas_sub"):
                    texto = subtitulo.upper()
                self.canvas.itemconfig(self.temp_text, text=texto)
                self._current_temp = subtitulo
            self.root.update_idletasks()
        except tk.TclError:
            pass
    def encerrar_medidor(self) -> None:
        """Encerra o medidor ativo e volta o relógio + temperatura ao telão.

        Se um vídeo estiver em execução, apenas limpa o medidor e mantém o
        telão oculto; o relógio só aparece quando o vídeo terminar.
        """
        self._modo_extra = None
        self._sub_cfg_medidor = None
        # Desliga o retorno do operador: sem isso, uma projeção que estava
        # na tela (slide) terminaria e o medidor já encerrado voltaria.
        self._ao_voltar_relogio = None
        if getattr(self, "_video_ativo", False):
            if getattr(self, "mostrando_letra", False):
                self.parar_projecao()
            return
        if getattr(self, "mostrando_letra", False):
            self.parar_projecao()
        else:
            if not self._is_visible:
                self.root.deiconify()
                self._is_visible = True
            self.root.lift()
# ────────────────────────────────────────────────────────────────────