"""Regressão: vídeo em execução precisa ficar sempre por cima do relógio.

Bug relatado: com a contagem regressiva ativa, ao iniciar um vídeo o player
fica por cima do telão. Se o operador (ou o controle remoto) encerrar a
contagem durante o vídeo, o telão voltava a mostrar o relógio por cima do
player. O telão precisa continuar oculto até o vídeo terminar; só então o
relógio (ou o medidor que ainda estiver ativo) pode reaparecer.
"""
import os
import sys
import types

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
sys.path.insert(0, RAIZ)

from navepro.core import telao as telao_mod  # noqa: E402

falhas = []


def check(nome, cond, extra=""):
    print(f"{'OK ' if cond else 'FALHA'} {nome}{(' -> ' + extra) if extra else ''}")
    if not cond:
        falhas.append(nome)


class _RootFake:
    def __init__(self):
        self.deiconified = 0
        self.withdrawn = 0
        self.lowered = 0
        self.lifted = 0
        self.attrs = []

    def winfo_exists(self):
        return True

    def deiconify(self):
        self.deiconified += 1

    def withdraw(self):
        self.withdrawn += 1

    def lower(self):
        self.lowered += 1

    def lift(self):
        self.lifted += 1

    def attributes(self, *args):
        self.attrs.append(args)

    def configure(self, **kwargs):
        pass

    def update_idletasks(self):
        pass


class _CanvasFake:
    def __init__(self):
        self.configs = []

    def delete(self, *args):
        pass

    def itemconfig(self, item, **kwargs):
        self.configs.append((item, kwargs))

    def coords(self, *args):
        pass

    def configure(self, **kwargs):
        pass

    def winfo_width(self):
        return 1920

    def winfo_height(self):
        return 1080


class _FrameFake:
    def configure(self, **kwargs):
        pass


def _novo_telao():
    t = telao_mod.TelaoWindow.__new__(telao_mod.TelaoWindow)
    t.root = _RootFake()
    t.canvas = _CanvasFake()
    t.main_frame = _FrameFake()
    t._monitor = types.SimpleNamespace(width=1920, height=1080)
    t.rodando = True
    t._video_ativo = False
    t._topmost_projecao = False
    t._is_visible = True
    t._current_alpha = 0.55
    t._current_text = ""
    t._current_temp = ""
    t.mostrando_relogio = True
    t.mostrando_letra = False
    t._modo_extra = None
    t._em_slides = False
    t._slides = []
    t._slide_index = 0
    t._relogio_oculto = False
    t._temperatura_oculta = False
    t._espelho_apresentacao_principal = False
    t._espelho_tela_ativo = False
    t._proj_timer = None
    t._medidor_cfg = {}
    t._sub_cfg_medidor = None
    t._temp_salvo = "25°C"
    t._imagem_item = None
    t._imagem_pil = None
    t._imagem_orig_pil = None
    t._imagem_escala = 1.0
    t._imagem_rect_base = None
    t._texto_largura_base = None
    t._texto_box = (0, 0, 100, 100)
    t._texto_escala = 1.0
    t._mostrando_imagem = False
    t._mostrando_imagem_com_texto = False
    t._fundo_imagem_item = None
    t._fundo_imagem_to_tk = None
    t._fundo_imagem_caminho = ""
    t._font_hora = ("Digital-7", 40, "normal")
    t._font_temp = ("Digital-7", 30, "normal")
    t._font_temp_exib = None
    t._font_temp_exib_texto = None
    t._cx, t._cy_hora, t._cy_temp = 100, 100, 140
    t.overlay_text = "hora"
    t.temp_text = "temp"
    t.ref_text = "ref"
    t._ao_voltar_relogio = None
    t._ao_encerrar_projecao = None
    t.parar_espelhamento_tela = lambda: None
    t._desativar_topmost_projecao = lambda: None
    t._alpha_relogio = lambda: 0.55
    t._fonte_temp_para_texto = lambda texto: ("Arial", 12)
    t._aplicar_cores_relogio = lambda: None
    t._limpar_camada_imagem = lambda: None
    t._guardar_temp_para_restaurar = lambda: None
    t._tam_digital = lambda h, fator: 100
    t._posicionar_medidor_contagem = lambda *args, **kwargs: None
    t.elevacoes = []
    t._elevar_para_projecao = lambda: t.elevacoes.append(True)
    return t


# 1) Encerrar a contagem durante o vídeo não pode mostrar o relógio por cima
t = _novo_telao()
t.mostrando_letra = True
t.mostrando_relogio = False
t._modo_extra = "contagem"
t._current_text = "05:00"
t._current_temp = "Vamos começar em:"
avisos = []
t._ao_encerrar_projecao = lambda: avisos.append("fim")

t.preparar_video()
check("preparar_video marca vídeo ativo e oculta o telão",
      t._video_ativo is True and t._is_visible is False
      and t._current_alpha == 0.0 and t.root.withdrawn == 1)

t.encerrar_medidor()
check("encerrar contagem durante vídeo não reexibe o telão",
      t.root.deiconified == 0 and t._is_visible is False
      and t._current_alpha == 0.0 and t._video_ativo is True)
check("encerrar contagem durante vídeo limpa o medidor",
      t._modo_extra is None and t.mostrando_letra is False
      and t._ao_voltar_relogio is None)
check("encerrar contagem durante vídeo não devolve foco ainda",
      avisos == [])

t.restaurar_tela()
check("fim do vídeo restaura o relógio normalmente",
      t._video_ativo is False and t._is_visible is True
      and t.mostrando_relogio is True and t.root.deiconified == 1
      and t.root.lowered == 1 and ("-alpha", 0.55) in t.root.attrs)
check("fim do vídeo devolve o foco uma única vez", avisos == ["fim"])

t.mostrar_relogio("12:34", "25°C")
check("relógio volta a ser desenhado depois do vídeo",
      t._current_text == "12:34" and t._current_temp == "25°C")

# 2) Chamada direta de mostrar_relogio durante o vídeo é ignorada
t = _novo_telao()
t.preparar_video()
t.mostrando_relogio = True
t._current_text = ""
t.mostrar_relogio("12:34", "25°C")
check("mostrar_relogio não desenha por cima do vídeo",
      t.root.deiconified == 0 and t._is_visible is False
      and t._current_text == "")

# 3) Projetar/atualizar contagem durante o vídeo também não sobe por cima
t = _novo_telao()
t.preparar_video()
t._projetar_medidor({"cor_fundo": "#000000", "fundo_opaco": True},
                    "contagem", subtitulo="Frase", tempo="01:00")
check("medidor durante vídeo fica pronto, mas não aparece",
      t.root.deiconified == 0 and t._is_visible is False
      and t._current_alpha == 0.0 and t.elevacoes == []
      and t._modo_extra == "contagem" and t.mostrando_letra is True)
t.restaurar_tela()
check("fim do vídeo mostra o medidor que estava ativo",
      t._video_ativo is False and t._is_visible is True
      and t.root.deiconified == 1 and t.elevacoes == [True]
      and t._modo_extra == "contagem")

# 4) Apresentação externa: preparar_apresentacao NÃO marca vídeo ativo.
#    Bug da 2.5.0: abrir PowerPoint/Impress chamava preparar_video, deixando
#    _video_ativo=True durante toda a apresentação; ao encerrar um versículo
#    projetado por cima, mostrar_relogio e _avisar_fim_projecao retornavam
#    cedo e o foco nunca voltava para a apresentação.
t = _novo_telao()
avisos_fim = []
t._ao_encerrar_projecao = lambda: avisos_fim.append("fim")
t.preparar_apresentacao()
check("preparar_apresentacao oculta o telão sem marcar vídeo ativo",
      t._video_ativo is False and t._is_visible is False
      and t._current_alpha == 0.0 and t.mostrando_relogio is False
      and t.root.withdrawn == 1)
# Simula a projeção de um versículo/slide sobre a apresentação e o término.
t.mostrando_letra = True
t.mostrando_relogio = False
t._em_slides = True
t._slides = ["verso"]
t._slide_index = 0
t._is_visible = True
t._current_alpha = 0.55
t.parar_projecao()
check("fim do versículo devolve o foco e restaura o relógio",
      avisos_fim == ["fim"] and t._video_ativo is False
      and t.mostrando_relogio is True,
      f"avisos={avisos_fim} video={t._video_ativo}")
check("fim do versículo abaixa o relógio sob a apresentação",
      t.root.lowered == 1, str(t.root.lowered))

print("\n" + ("TODOS OS CASOS PASSARAM" if not falhas else f"FALHAS: {falhas}"))
sys.exit(1 if falhas else 0)
