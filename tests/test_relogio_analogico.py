"""Relógio analógico e termômetro analógico no telão.

O modo 'analogico' desenha o relógio nos 3/4 esquerdos da tela (incluindo
a faixa central) e o termômetro na direita (1/4), usando itens de canvas. O modo 'digital' (padrão)
continua usando os textos de sempre. Este teste roda sem display, com um canvas
falso, extraindo os métodos reais de `navepro/core/telao.py` via AST.
"""
import ast
import datetime
import math
import os
import re
import sys
import tkinter as tk
from types import SimpleNamespace

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
ARQ_T = os.path.join(RAIZ, 'navepro', 'core', 'telao.py')
src = open(ARQ_T, encoding='utf-8').read()
tree = ast.parse(src)
nos = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}

_metodos = (
    '_modo_relogio',
    '_itens_relogio_analogico',
    '_itens_temperatura_analogica',
    '_ocultar_relogio_analogico',
    '_ocultar_temperatura_analogica',
    '_invalidar_relogio_analogico',
    '_criar_itens_relogio_analogico',
    '_atualizar_ponteiros_relogio_analogico',
    '_atualizar_temperatura_analogica',
    '_atualizar_relogio_analogico',
    'mostrar_relogio',
    '_esconder_textos_relogio',
    'definir_temperatura_oculta',
    'configurar_relogio',
)
_corpo = "\n".join(ast.get_source_segment(src, nos[n]) for n in _metodos)

ns = {
    'ast': ast,
    'datetime': datetime,
    'math': math,
    're': re,
    'tk': tk,
    '_TEMPERATURA_NUMERICA': re.compile(
        r"^\s*[-+]?\d+(?:[.,]\d+)?\s*°?\s*[CF]?\s*$", re.IGNORECASE),
}
exec(compile("class Telao:\n" + "\n".join(
    "    " + linha for linha in _corpo.split("\n")) + "\n",
    '<telao>', 'exec'), ns)
Telao = ns['Telao']


class Canvas:
    def __init__(self, largura=1920, altura=1080):
        self.largura = largura
        self.altura = altura
        self.itens = {
            'HORA': dict(tipo='text', state='normal', text=''),
            'TEMP': dict(tipo='text', state='normal', text=''),
        }
        self.coordenadas = {}
        self._proximo = 1

    def _novo(self, tipo, **kw):
        iid = self._proximo
        self._proximo += 1
        dados = dict(tipo=tipo, state='normal', text='')
        dados.update(kw)
        self.itens[iid] = dados
        return iid

    def create_oval(self, *args, **kw):
        return self._novo('oval', coords=args, **kw)

    def create_line(self, *args, **kw):
        return self._novo('line', coords=args, **kw)

    def create_arc(self, *args, **kw):
        return self._novo('arc', coords=args, **kw)

    def create_text(self, *args, **kw):
        return self._novo('text', coords=args, **kw)

    def itemconfig(self, item, **kw):
        self.itens[item].update(kw)

    def coords(self, item, *args):
        self.coordenadas[item] = args

    def delete(self, item):
        self.itens.pop(item, None)
        self.coordenadas.pop(item, None)

    def winfo_width(self):
        return self.largura

    def winfo_height(self):
        return self.altura


class Root:
    def __init__(self):
        self.deiconified = 0
        self.lowered = 0

    def deiconify(self):
        self.deiconified += 1

    def lower(self):
        self.lowered += 1

    def attributes(self, *a):
        pass

    def update_idletasks(self):
        pass


class Stub(Telao):
    def __init__(self, modo='digital', mostrando=True):
        self.rodando = True
        self._monitor = SimpleNamespace(width=1920, height=1080)
        self.canvas = Canvas()
        self.root = Root()
        self.overlay_text = 'HORA'
        self.temp_text = 'TEMP'
        self._relogio_cfg = {
            'cor_hora': '#F5BE08', 'cor_temp': '#F5BE08',
            'modo_relogio': modo,
        }
        self._is_visible = True
        self.mostrando_relogio = mostrando
        self._relogio_oculto = False
        self._temperatura_oculta = False
        self._current_alpha = 1.0
        self._current_text = ''
        self._current_temp = ''
        self._modo_relogio_exibido = None
        self._espelho_apresentacao_principal = False
        self._espelho_tela_ativo = False
        self.cores_aplicadas = 0
        self.layouts = []

    def _raiz_viva(self):
        return True

    def _desativar_topmost_projecao(self):
        pass

    def _alpha_relogio(self):
        return 1.0

    def _fonte_temp_para_texto(self, texto):
        return ('Digital-7', 40, 'normal')

    def _familia_texto_relogio(self):
        return 'Arial'

    def _aplicar_cores_relogio(self):
        self.cores_aplicadas += 1

    def _calcular_layout(self, w, h):
        self.layouts.append((w, h))
        self._cx = w // 2
        self._cy_hora = h // 2
        self._cy_temp = h * 3 // 4
        self._font_hora = ('Digital-7', 80, 'normal')


falhas = []


def check(nome, cond, extra=''):
    print(f"{'OK ' if cond else 'FALHA'} {nome}"
          f"{(' -> ' + str(extra)) if extra else ''}")
    if not cond:
        falhas.append(nome)


def itens_visiveis(t, itens):
    return all(t.canvas.itens[i]['state'] == 'normal' for i in itens)


def itens_ocultos(t, itens):
    return all(t.canvas.itens[i]['state'] == 'hidden' for i in itens)


def perto(a, b, tol=0.01):
    return abs(a - b) <= tol


# 1) O modo digital continua sendo o padrão e não cria itens analógicos.
t = Stub()
t.mostrar_relogio('10:10', '25°C')
check('digital: padrão', t._modo_relogio() == 'digital')
check('digital: hora escrita',
      t.canvas.itens['HORA']['text'] == '10:10'
      and t.canvas.itens['HORA']['state'] == 'normal')
check('digital: temperatura escrita',
      t.canvas.itens['TEMP']['text'] == '25°C'
      and t.canvas.itens['TEMP']['state'] == 'normal')
check('digital: sem itens analógicos', not t._itens_relogio_analogico())

# 2) Modo analógico desenha relógio (3/4 esquerdos) e termômetro (1/4 direito).
t = Stub(modo='analogico')
t.mostrar_relogio('10:10', '25°C')
relogio = t._analog_relogio_itens
termo = t._analog_temp_estrutura_itens
check('analógico: itens do relógio criados', len(relogio) > 60, len(relogio))
check('analógico: itens do termômetro criados', len(termo) > 10, len(termo))
check('analógico: hora digital escondida',
      t.canvas.itens['HORA']['state'] == 'hidden'
      and t.canvas.itens['HORA']['text'] == '')
check('analógico: temperatura digital escondida',
      t.canvas.itens['TEMP']['state'] == 'hidden'
      and t.canvas.itens['TEMP']['text'] == '')
check('analógico: relógio visível', itens_visiveis(t, relogio))
check('analógico: termômetro visível', itens_visiveis(t, termo))
label = t._analog_temp_label_item
check('analógico: leitura da temperatura',
      t.canvas.itens[label]['text'] == '25°C'
      and t.canvas.itens[label]['state'] == 'normal')
check('analógico: leitura da temperatura em Digital-7',
      t.canvas.itens[label]['font'][0] == 'Digital-7')
msg = t._analog_temp_msg_item
check('analógico: mensagem de erro escondida',
      t.canvas.itens[msg]['state'] == 'hidden')
cx, cy = t._analog_centro
r = t._analog_raio
check('analógico: relógio no centro dos 3/4 esquerdos',
      cx == round(1920 * 3 / 8) and cy == 1080 // 2, (cx, cy))
check('analógico: termômetro na coluna direita (1/4)',
      t._analog_temp_x == 1920 * 7 // 8, t._analog_temp_x)

# Ponteiros para 10:10: hora em 305°, minuto em 60°.
ang_h = math.radians((10 + 10 / 60.0) * 30.0)
ang_m = math.radians(10 * 6.0)
h_coords = t.canvas.coordenadas.get(t._analog_hora_item, ())
m_coords = t.canvas.coordenadas.get(t._analog_minuto_item, ())
check('analógico: ponteiro de horas',
      len(h_coords) == 4
      and perto(h_coords[2], cx + r * 0.48 * math.sin(ang_h))
      and perto(h_coords[3], cy - r * 0.48 * math.cos(ang_h)), h_coords)
check('analógico: ponteiro de minutos',
      len(m_coords) == 4
      and perto(m_coords[2], cx + r * 0.72 * math.sin(ang_m))
      and perto(m_coords[3], cy - r * 0.72 * math.cos(ang_m)), m_coords)
base = t._analog_nivel_base
topo = t._analog_nivel_topo
y_esp = base - ((25 + 10) / 60.0) * (base - topo)
mercurio = t.canvas.coordenadas.get(t._analog_termometro_item, ())
check('analógico: nível do mercúrio',
      len(mercurio) == 4 and perto(mercurio[3], y_esp, 0.02), mercurio)

# 3) Atualizar a hora não recria os itens; só move os ponteiros.
qtd_relogio = len(relogio)
qtd_termo = len(termo)
t.mostrar_relogio('10:11', '25°C')
check('analógico: atualização reaproveita itens',
      len(t._analog_relogio_itens) == qtd_relogio
      and len(t._analog_temp_estrutura_itens) == qtd_termo)
novo_m = t.canvas.coordenadas.get(t._analog_minuto_item, ())
ang_m2 = math.radians(11 * 6.0)
check('analógico: minutos atualizados',
      len(novo_m) == 4
      and perto(novo_m[2], cx + r * 0.72 * math.sin(ang_m2)), novo_m)

# 4) Mensagem não numérica (erro/rede) esconde o termômetro e mostra o texto.
t.mostrar_relogio('10:11', 'Verifique a rede!')
check('analógico: erro esconde estrutura do termômetro',
      itens_ocultos(t, t._analog_temp_estrutura_itens))
check('analógico: erro esconde leitura',
      t.canvas.itens[label]['state'] == 'hidden'
      and t.canvas.itens[label]['text'] == '')
check('analógico: erro exibe mensagem',
      t.canvas.itens[msg]['state'] == 'normal'
      and t.canvas.itens[msg]['text'] == 'Verifique a rede!')
check('analógico: erro mantém relógio visível',
      itens_visiveis(t, t._analog_relogio_itens))

# 5) Temperatura vazia oculta a coluna direita inteira.
t.mostrar_relogio('10:11', '')
check('analógico: sem temperatura esconde termômetro',
      itens_ocultos(t, t._analog_temp_estrutura_itens)
      and t.canvas.itens[label]['state'] == 'hidden'
      and t.canvas.itens[msg]['state'] == 'hidden')
check('analógico: sem temperatura mantém relógio',
      itens_visiveis(t, t._analog_relogio_itens))

# 6) Voltar a temperatura numérica reexibe o termômetro.
t.mostrar_relogio('10:11', '26°C')
check('analógico: temperatura volta a aparecer',
      itens_visiveis(t, t._analog_temp_estrutura_itens)
      and t.canvas.itens[label]['text'] == '26°C'
      and t.canvas.itens[label]['state'] == 'normal'
      and t.canvas.itens[msg]['state'] == 'hidden')

# 7) Ocultar somente a temperatura no modo analógico preserva o relógio.
t.definir_temperatura_oculta(True)
check('analógico: flag temperatura oculta', t._temperatura_oculta is True)
check('analógico: ocultar temperatura esconde coluna direita',
      itens_ocultos(t, t._analog_temp_estrutura_itens)
      and t.canvas.itens[label]['state'] == 'hidden')
check('analógico: ocultar temperatura preserva relógio',
      itens_visiveis(t, t._analog_relogio_itens))
t.definir_temperatura_oculta(False)
t.mostrar_relogio('10:11', '26°C')
check('analógico: reexibir temperatura',
      itens_visiveis(t, t._analog_temp_estrutura_itens)
      and t.canvas.itens[label]['text'] == '26°C'
      and t.canvas.itens[label]['state'] == 'normal')

# 8) Alternar para digital esconde itens analógicos e volta aos textos.
t._relogio_cfg['modo_relogio'] = 'digital'
t.mostrar_relogio('10:11', '26°C')
check('troca para digital: hora digital visível',
      t.canvas.itens['HORA']['state'] == 'normal'
      and t.canvas.itens['HORA']['text'] == '10:11')
check('troca para digital: temperatura digital visível',
      t.canvas.itens['TEMP']['state'] == 'normal'
      and t.canvas.itens['TEMP']['text'] == '26°C')
check('troca para digital: itens analógicos escondidos',
      itens_ocultos(t, t._itens_relogio_analogico()))

# 9) Alternar de volta para analógico reexibe os itens e esconde os textos.
t._relogio_cfg['modo_relogio'] = 'analogico'
t.mostrar_relogio('10:11', '26°C')
check('troca para analógico: relógio visível',
      itens_visiveis(t, t._analog_relogio_itens)
      and itens_visiveis(t, t._analog_temp_estrutura_itens))
check('troca para analógico: textos digitais escondidos',
      t.canvas.itens['HORA']['state'] == 'hidden'
      and t.canvas.itens['TEMP']['state'] == 'hidden')

# 10) Esconder tudo no modo analógico limpa os itens e o cache de modo.
t._esconder_textos_relogio()
check('analógico: esconder limpa relógio e termômetro',
      itens_ocultos(t, t._analog_relogio_itens)
      and itens_ocultos(t, t._analog_temp_estrutura_itens))
check('analógico: esconder zera caches',
      t._current_text == '' and t._current_temp == ''
      and t._modo_relogio_exibido is None)
t.mostrar_relogio('10:12', '26°C')
check('analógico: mostrar de novo após esconder',
      itens_visiveis(t, t._analog_relogio_itens)
      and t.canvas.itens[label]['text'] == '26°C')

# 11) configurar_relogio aceita o modo, normaliza e invalida os itens.
t2 = Stub(mostrando=False)
t2.configurar_relogio(None)
check('config: modo padrão digital',
      t2._relogio_cfg['modo_relogio'] == 'digital')
t2.configurar_relogio({'modo_relogio': 'Analogico'})
check('config: aceita Analogico', t2._relogio_cfg['modo_relogio'] == 'analogico')
t2.configurar_relogio({'modo_relogio': 'invalido'})
check('config: valor inválido vira digital',
      t2._relogio_cfg['modo_relogio'] == 'digital')
check('config: aplica cores', t2.cores_aplicadas == 3)
check('config: recalcula layout', len(t2.layouts) >= 3)

# 12) A janela Configurar Relógio oferece Digital/Analógico e salva a chave.
_src_cfg = open(os.path.join(RAIZ, 'navepro', 'ui', 'config_relogio.py'),
                encoding='utf-8').read()
check('config UI: variável do modo presente',
      'tab_relogio.var_modo_relogio' in _src_cfg)
check('config UI: opções Digital e Analógico',
      '"Digital"' in _src_cfg and '"Analógico"' in _src_cfg)
check('config UI: salva modo_relogio',
      '"modo_relogio": tab_relogio.var_modo_relogio.get()' in _src_cfg)

# 13) Fatores de tamanho e espaçamento também valem no modo analógico.
def _layout_termo(t):
    arc = t.canvas.itens[t._analog_temp_estrutura_itens[2]]
    topo_y = arc['coords'][1]
    label = t.canvas.itens[t._analog_temp_label_item]
    y_label = label['coords'][1]
    tam_label = label['font'][1]
    altura_label = tam_label * 1.35
    bulbo = t.canvas.itens[t._analog_bulbo_item]['coords']
    base_bulbo = bulbo[3]
    return {
        'topo': topo_y,
        'bulbo_base': base_bulbo,
        'label_y': y_label,
        'label_topo': y_label - altura_label / 2,
        'label_base': y_label + altura_label / 2,
        'gap': (y_label - altura_label / 2) - base_bulbo,
        'tw': int(arc['coords'][2]) - int(arc['coords'][0]),
        'label_size': tam_label,
        'centro_y': (topo_y + y_label + altura_label / 2) / 2,
    }


t = Stub(modo='analogico')
t.mostrar_relogio('10:10', '25°C')
lay1 = _layout_termo(t)
r1 = t._analog_raio
check('analógico: termômetro centrado na vertical',
      perto(lay1['centro_y'], 540, 1.0), lay1['centro_y'])
check('analógico: algarismos não encostam no bulbo',
      lay1['gap'] > 10, lay1['gap'])

t._relogio_cfg['fator_hora'] = 0.5
t._atualizar_relogio_analogico('10:10', '25°C', largura=1920, altura=1080)
oval_relogio = t.canvas.itens[t._analog_relogio_itens[0]]['coords']
check('tamanho do relógio: reduz o raio',
      t._analog_raio < r1 and perto(t._analog_raio, r1 * 0.5, 1.0),
      (r1, t._analog_raio))
check('tamanho do relógio: continua centrado na coluna',
      t._analog_centro == (720, 540)
      and perto((oval_relogio[0] + oval_relogio[2]) / 2, 720, 0.01)
      and perto((oval_relogio[1] + oval_relogio[3]) / 2, 540, 0.01),
      (t._analog_centro, oval_relogio))
t._relogio_cfg['fator_hora'] = 2.0
t._atualizar_relogio_analogico('10:10', '25°C', largura=1920, altura=1080)
limite_raio = int(min(1920 * 3.0 / 8.0, 1080 / 2.0) * 0.95)
check('tamanho do relógio: amplia sem sair da coluna',
      t._analog_raio > r1 and t._analog_raio <= limite_raio,
      (t._analog_raio, limite_raio))
check('tamanho do relógio: ampliado continua centrado',
      t._analog_centro == (720, 540))

t = Stub(modo='analogico')
t._relogio_cfg['fator_temp'] = 0.5
t.mostrar_relogio('10:10', '25°C')
lay_pequeno = _layout_termo(t)
t._relogio_cfg['fator_temp'] = 1.0
t._atualizar_relogio_analogico('10:10', '25°C', largura=1920, altura=1080)
lay_normal = _layout_termo(t)
t._relogio_cfg['fator_temp'] = 1.8
t._atualizar_relogio_analogico('10:10', '25°C', largura=1920, altura=1080)
lay_grande = _layout_termo(t)
check('tamanho da temperatura: reduz o termômetro',
      lay_pequeno['tw'] < lay_normal['tw']
      and lay_pequeno['label_size'] < lay_normal['label_size'],
      (lay_pequeno['tw'], lay_normal['tw']))
check('tamanho da temperatura: amplia o termômetro',
      lay_grande['tw'] > lay_normal['tw']
      and lay_grande['label_size'] > lay_normal['label_size'],
      (lay_normal['tw'], lay_grande['tw']))
check('tamanho da temperatura: continua centrado na vertical',
      all(perto(lay['centro_y'], 540, 1.0)
          for lay in (lay_pequeno, lay_normal, lay_grande)),
      [lay['centro_y'] for lay in (lay_pequeno, lay_normal, lay_grande)])
check('tamanho da temperatura: continua na coluna centralizada',
      t._analog_temp_x == 1680)

t = Stub(modo='analogico')
t._relogio_cfg['espacamento'] = 0.0
t.mostrar_relogio('10:10', '25°C')
gap0 = _layout_termo(t)['gap']
t._relogio_cfg['espacamento'] = 1.0
t._atualizar_relogio_analogico('10:10', '25°C', largura=1920, altura=1080)
gap1 = _layout_termo(t)['gap']
t._relogio_cfg['espacamento'] = 2.5
t._atualizar_relogio_analogico('10:10', '25°C', largura=1920, altura=1080)
lay_esp = _layout_termo(t)
check('espaçamento analógico: afasta os algarismos na vertical',
      gap0 < gap1 < lay_esp['gap'], (gap0, gap1, lay_esp['gap']))
check('espaçamento analógico: conjunto segue centrado',
      perto(lay_esp['centro_y'], 540, 1.0), lay_esp['centro_y'])

print('\n' + ('TODOS OS CASOS PASSARAM' if not falhas
              else f'FALHAS: {falhas}'))
sys.exit(1 if falhas else 0)
