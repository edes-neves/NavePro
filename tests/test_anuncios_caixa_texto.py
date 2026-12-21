#!/usr/bin/env python3
"""Testes headless da caixa de texto/imagem do editor de anúncios.

Extrai `_montar_painel_imagem` via AST e usa widgets/canvas falsos para
simular arrastar as alças e conferir que:
  * o texto é desenhado em pixels (fonte negativa) e acompanha o tamanho da
    caixa, sem vazar para fora dela ao redimensionar;
  * redimensionar a caixa de texto não altera a imagem (nem quando as alças
    das duas caixas se sobrepõem);
  * a geometria salva da imagem é preservada no carregamento e só muda após
    o usuário redimensionar/mover a imagem e soltar (salvar).
"""

import ast
import base64
import os
import sys
import tempfile
import types

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)
if _AQUI not in sys.path:
    sys.path.insert(0, _AQUI)

from navepro.core.fontes_pil import (  # noqa: E402
    _PCT_FONTE_CAIXA,
    _caixa_texto_padrao,
    _calcular_texto_em_caixa,
    _carregar_fonte_pil,
    _fonte_familia_do_pil,
    _layout_texto_rico,
    _limite_altura_texto,
    _texto_tem_formatacao,
)

falhas = []


def check(nome, cond, extra=""):
    print(f"{'OK ' if cond else 'FALHA'} {nome}{(' -> ' + extra) if extra else ''}")
    if not cond:
        falhas.append(nome)


_SRC = open(os.path.join(RAIZ, "navepro", "ui", "janela_anuncios.py"),
            encoding="utf-8").read()
_NOS = {n.name: n for n in ast.walk(ast.parse(_SRC))
        if isinstance(n, ast.FunctionDef)}


class _TclError(Exception):
    pass


class _Widget:
    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs
        self.binds = {}
        self.packed = False

    def pack(self, *args, **kwargs):
        self.packed = True

    def config(self, **kwargs):
        self.kwargs.update(kwargs)

    configure = config

    def bind(self, seq, func):
        self.binds[seq] = func

    def winfo_toplevel(self):
        return self


class _Canvas(_Widget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.itens = {}
        self._proximo = 1

    def _criar(self, tipo, coords, kwargs):
        item_id = self._proximo
        self._proximo += 1
        self.itens[item_id] = (tipo, list(coords), dict(kwargs))
        return item_id

    def create_rectangle(self, *coords, **kwargs):
        return self._criar("rect", coords, kwargs)

    def create_text(self, *coords, **kwargs):
        return self._criar("text", coords, kwargs)

    def create_image(self, *coords, **kwargs):
        return self._criar("image", coords, kwargs)

    def delete(self, *ids):
        for item_id in ids:
            valor = self.itens.get(item_id)
            if valor is None:
                continue
            tipo, coords, kwargs = valor
            self.itens.pop(item_id, None)

    def coords(self, item_id):
        item_id = int(item_id)
        if item_id not in self.itens:
            raise _TclError("item sumiu")
        tipo, coords, _kwargs = self.itens[item_id]
        if tipo == "rect":
            return list(coords)
        return list(coords)

    def textos(self):
        return [v for v in self.itens.values() if v[0] == "text"]

    def retangulos(self):
        return [v for v in self.itens.values() if v[0] == "rect"]


class _FakeTk:
    END = "end"
    TclError = _TclError

    def __init__(self):
        self.canvases = []
        self.widgets = []

    def Frame(self, *args, **kwargs):
        w = _Widget(*args, **kwargs)
        self.widgets.append(w)
        return w

    def Label(self, *args, **kwargs):
        w = _Widget(*args, **kwargs)
        self.widgets.append(w)
        return w

    def Button(self, *args, **kwargs):
        w = _Widget(*args, **kwargs)
        self.widgets.append(w)
        return w

    def Canvas(self, *args, **kwargs):
        c = _Canvas(*args, **kwargs)
        self.canvases.append(c)
        return c


class _Evento:
    def __init__(self, x, y):
        self.x = x
        self.y = y


class _Texto:
    def __init__(self, texto):
        self.texto = texto
        self.binds = {}

    def config(self, **kwargs):
        pass

    configure = config

    def pack(self, *args, **kwargs):
        pass

    def bind(self, seq, func):
        self.binds[seq] = func

    def get(self, inicio, fim=None):
        return self.texto


def _montar(tam_img, tam_txt, texto, caminho):
    fake_tk = _FakeTk()
    fake_tkinter = types.SimpleNamespace(
        messagebox=types.SimpleNamespace(
            showinfo=lambda *a, **k: None,
            showerror=lambda *a, **k: None,
            showwarning=lambda *a, **k: None),
    )
    ns = {
        "tk": fake_tk,
        "tkinter": fake_tkinter,
        "colorchooser": types.SimpleNamespace(askcolor=lambda *a, **k: (None, None)),
        "_PCT_FONTE_CAIXA": _PCT_FONTE_CAIXA,
        "_caixa_texto_padrao": _caixa_texto_padrao,
        "_calcular_texto_em_caixa": _calcular_texto_em_caixa,
        "_fonte_familia_do_pil": _fonte_familia_do_pil,
        "_layout_texto_rico": _layout_texto_rico,
        "_limite_altura_texto": _limite_altura_texto,
        "_texto_tem_formatacao": _texto_tem_formatacao,
        "_adicionar_menu_texto": lambda w: None,
        "_selecao_do_texto": lambda w: None,
        "_aplicar_marcacao_texto": lambda *a, **k: False,
        "_limpar_formatacao_texto": lambda w: False,
        "_tam_img": {"w": None, "h": None, "x": None, "y": None, "orig": None},
        "_tam_txt": {"w": None, "h": None, "x": None, "y": None, "s": 1.0},
        "_texto_salvo": {"t": ""},
        "_widget_texto": {"w": None},
        "log": types.SimpleNamespace(warning=lambda *a, **k: None,
                                     exception=lambda *a, **k: None),
    }
    corpo = ast.get_source_segment(_SRC, _NOS["_montar_painel_imagem"])
    exec(compile(corpo, "<montar_painel_imagem>", "exec"), ns)  # noqa: S102
    container = fake_tk.Frame(None)
    widget_texto = _Texto(texto)
    ns["_montar_painel_imagem"](
        container, widget_texto, caminho, tam_img, tam_txt,
        {"t": texto}, {"w": None})
    canvas = fake_tk.canvases[-1]
    return canvas, widget_texto


def _alca(canvas, cor, hx, hy):
    """Coordenadas da alça (retângulo 10x10) com centro mais perto de (hx,hy)."""
    melhor = None
    for _item_id, (tipo, coords, kwargs) in canvas.itens.items():
        if tipo != "rect" or kwargs.get("fill") != cor:
            continue
        x1, y1, x2, y2 = coords
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        dist = (cx - hx) ** 2 + (cy - hy) ** 2
        if melhor is None or dist < melhor[0]:
            melhor = (dist, cx, cy)
    return melhor[1], melhor[2]


def _arrastar(canvas, x0, y0, x1, y1):
    canvas.binds["<ButtonPress-1>"](_Evento(x0, y0))
    canvas.binds["<B1-Motion>"](_Evento((x0 + x1) / 2, (y0 + y1) / 2))
    canvas.binds["<B1-Motion>"](_Evento(x1, y1))
    canvas.binds["<ButtonRelease-1>"](_Evento(x1, y1))


def _linhas_texto(canvas):
    """Itens de texto do conteúdo (ignora o placeholder vazio)."""
    saida = []
    for _id, (tipo, coords, kwargs) in canvas.itens.items():
        if tipo == "text" and kwargs.get("text"):
            saida.append((coords, kwargs))
    return saida


_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAQAAAADCAIAAAA7ljmRAAAAFElEQVR4nGP8"
    "//8/AzQwwXhAcQBuKAP///9T88kAAAAASUVORK5CYII=")


def _criar_png(tempdir):
    caminho = os.path.join(tempdir, "img.png")
    with open(caminho, "wb") as f:
        f.write(base64.b64decode(_PNG_B64))
    return caminho


ESCALA = 1 / 3.0
VW, VH = 1440, 1080


def _caixa_na_tela(tam):
    px = int((tam.get("x") or 0) * ESCALA)
    py = int((tam.get("y") or 0) * ESCALA)
    pw = max(1, int(max(60, int(tam.get("w") or 60)) * ESCALA))
    ph = max(1, int(max(60, int(tam.get("h") or 60)) * ESCALA))
    return px, py, pw, ph


def _verificar_texto_dentro(canvas, tam_txt, nome):
    px, py, pw, ph = _caixa_na_tela(tam_txt)
    linhas = _linhas_texto(canvas)
    check(f"{nome}: caixa tem texto desenhado", len(linhas) > 0)
    dentro = True
    for coords, kwargs in linhas:
        fonte = kwargs.get("font") or ()
        tamanho = fonte[1] if len(fonte) > 1 else 0
        if not isinstance(tamanho, int) or tamanho >= 0:
            dentro = False
            break
        x, y = coords[0], coords[1]
        # anchor 'n' (texto simples) ou 'nw' (rico): o topo da linha é y.
        altura_linha = abs(tamanho) * 1.2
        if y < py - 1 or y + altura_linha > py + ph + 1:
            dentro = False
            break
        texto = kwargs.get("text") or ""
        try:
            f_pil = _carregar_fonte_pil(abs(tamanho), negrito=True)
            largura = f_pil.getlength(texto)
        except Exception:
            largura = 0
        if kwargs.get("anchor") == "n":
            esq, dir_ = x - largura / 2, x + largura / 2
        else:
            esq, dir_ = x, x + largura
        if esq < px - 2 or dir_ > px + pw + 2:
            dentro = False
            break
    check(f"{nome}: texto fica dentro da caixa", dentro,
          str([(c[0], c[1], k.get("font")) for c, k in linhas]))


with tempfile.TemporaryDirectory() as tmp:
    img = _criar_png(tmp)
    texto = "Aviso importante para toda a congregação neste culto"

    # 1) Geometria salva grande (mas dentro dos limites do app) é preservada
    #    no carregamento — antes ela era re-encolhida ao abrir a prévia.
    tam_img = {"w": 1340, "h": 980, "x": 50, "y": 50, "orig": None}
    tam_txt = {"w": 500, "h": 220, "x": 40, "y": 100, "s": 1.0}
    antes = dict(tam_img)
    canvas, _w = _montar(tam_img, tam_txt, texto, img)
    check("imagem salva não muda ao abrir a prévia",
          all(tam_img.get(k) == antes[k] for k in ("w", "h", "x", "y")),
          str(tam_img))
    _verificar_texto_dentro(canvas, tam_txt, "inicial")

    # 2) Redimensionar só a caixa de texto (alça leste) não toca na imagem.
    img_antes = dict(tam_img)
    px, py, pw, ph = _caixa_na_tela(tam_txt)
    hx, hy = _alca(canvas, "#e3b341", px + pw, py + ph // 2)
    _arrastar(canvas, hx, hy, hx - 60, hy)
    check("redimensionar texto não altera a imagem",
          all(tam_img.get(k) == img_antes[k] for k in ("w", "h", "x", "y")),
          f"{img_antes} -> {tam_img}")
    check("redimensionar texto altera só a caixa de texto",
          tam_txt["w"] < 500, str(tam_txt))
    _verificar_texto_dentro(canvas, tam_txt, "após encolher largura")

    # 3) Caixa muito pequena: o texto continua dentro (fonte em pixels,
    #    sem piso de 8 px na prévia).
    px, py, pw, ph = _caixa_na_tela(tam_txt)
    hx, hy = _alca(canvas, "#e3b341", px + pw, py + ph)
    _arrastar(canvas, hx, hy, px + int(60 * ESCALA), py + int(90 * ESCALA))
    check("caixa de texto encolhe até o mínimo permitido",
          tam_txt["w"] <= 240 and tam_txt["h"] <= 240, str(tam_txt))
    _verificar_texto_dentro(canvas, tam_txt, "caixa pequena")
    fontes = [k.get("font", (None, 0))[1] for _c, k in _linhas_texto(canvas)]
    check("prévia usa tamanho em pixels pequeno (sem piso 8)",
          all(isinstance(t, int) and t < 0 for t in fontes)
          and all(abs(t) < 8 for t in fontes),
          str(fontes))

    # 4) As alças do texto e da imagem ficam lado a lado e se sobrepõem:
    #    clicar na alça amarela do texto deve redimensionar o TEXTO.
    tam_img = {"w": 400, "h": 300, "x": 900, "y": 400, "orig": None}
    tam_txt = {"w": 900, "h": 300, "x": 40, "y": 400, "s": 1.0}
    canvas, _w = _montar(tam_img, tam_txt, texto, img)
    img_antes = dict(tam_img)
    px, py, pw, ph = _caixa_na_tela(tam_txt)
    hx, hy = _alca(canvas, "#e3b341", px + pw, py + ph // 2)
    _arrastar(canvas, hx, hy, hx - 15, hy)
    check("alça do texto sobreposta à da imagem redimensiona o texto",
          tam_txt["w"] < 900 and all(
              tam_img.get(k) == img_antes[k] for k in ("w", "h", "x", "y")),
          f"txt={tam_txt} img={tam_img}")

    # 5) Redimensionar a imagem muda a imagem e preserva o texto.
    canvas, _w = _montar(tam_img, tam_txt, texto, img)
    txt_antes = dict(tam_txt)
    ix = int(tam_img["x"] * ESCALA)
    iy = int(tam_img["y"] * ESCALA)
    iw = int(tam_img["w"] * ESCALA)
    ih = int(tam_img["h"] * ESCALA)
    hx, hy = _alca(canvas, "#58a6ff", ix, iy + ih // 2)
    _arrastar(canvas, hx, hy, hx + 15, hy)
    check("redimensionar imagem altera a imagem",
          tam_img["w"] != img_antes["w"], str(tam_img))
    check("redimensionar imagem não altera a caixa de texto",
          all(tam_txt.get(k) == txt_antes[k] for k in ("w", "h", "x", "y")),
          f"{txt_antes} -> {tam_txt}")
    # Simula salvar e reabrir: a imagem salva não pode mudar de novo.
    salvo = dict(tam_img)
    tam_img_reabre = dict(salvo)
    tam_txt_reabre = dict(tam_txt)
    _montar(tam_img_reabre, tam_txt_reabre, texto, img)
    check("imagem salva permanece idêntica ao reabrir a prévia",
          all(tam_img_reabre.get(k) == salvo.get(k)
              for k in ("w", "h", "x", "y")),
          f"{salvo} -> {tam_img_reabre}")

    # 6) Texto rico também em pixels e dentro da caixa pequena.
    tam_img = {"w": 400, "h": 300, "x": 900, "y": 400, "orig": None}
    tam_txt = {"w": 420, "h": 140, "x": 40, "y": 100, "s": 1.0}
    canvas, _w = _montar(tam_img, tam_txt,
                         "**Forte** e {c:#ff0000}vermelho{/c} " * 8, img)
    _verificar_texto_dentro(canvas, tam_txt, "texto rico")
    fontes = [k.get("font", (None, 0))[1] for _c, k in _linhas_texto(canvas)]
    check("texto rico na prévia usa pixels (negativo)",
          fontes and all(isinstance(t, int) and t < 0 for t in fontes),
          str(fontes))

# 7) Comportamento do layout puro: texto comum não passa da largura da caixa.
_muito_longo = "W" * 60
_fonte_pil, _linhas = _calcular_texto_em_caixa(_muito_longo, 200, 200)
from PIL import Image, ImageDraw  # noqa: E402

_draw = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
check("texto comum: nenhuma linha passa da largura da caixa",
      all(_draw.textlength(ln, font=_fonte_pil) <= 200 + 1 for ln in _linhas),
      str([_draw.textlength(ln, font=_fonte_pil) for ln in _linhas]))

print("\n" + ("TODOS OS CASOS PASSARAM" if not falhas
              else f"FALHAS: {len(falhas)}"))
sys.exit(1 if falhas else 0)
