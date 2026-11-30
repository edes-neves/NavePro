#!/usr/bin/env python3
"""Testes da página do controle remoto (navepro/remoto_web.py).

A página é uma STRING (constante do módulo) para sobreviver ao PyInstaller,
AppImage e Flatpak — não existe arquivo estático no bundle. Como não há HTML
de verdade para o linter enxergar, estes testes travam os invariantes que, se
quebrados, deixam o controle remoto mudo sem aviso:

1. A PAGINA é montada como CSS + HTML + JS e continua um documento único.
2. Nenhum ``</style>``/``</script>`` embutido no CSS/JS (fecharia a tag cedo e
   destruiria o resto da página).
3. Todo id usado por ``getElementById`` existe no HTML (um id renomeado de um
   lado só quebra o JS silenciosamente no celular).
4. Toda rota ``/api/remoto/*`` usada pela página existe no servidor — evita o
   "drift" em que a página chama um endpoint que o servidor não serve.
"""

import os
import re
import sys

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
sys.path.insert(0, RAIZ)

# remoto_web.py é só constantes de string (sem imports): dá para executar o
# fonte direto num namespace, sem tocar no pacote navepro nem em tkinter.
_SRC = open(os.path.join(RAIZ, "navepro", "remoto_web.py"),
            encoding="utf-8").read()
_NS: dict = {}
exec(compile(_SRC, "<remoto_web>", "exec"), _NS)

PAGINA = _NS["PAGINA"]
CSS = _NS["_REMOTO_CSS"]
JS = _NS["_REMOTO_JS"]

_SRV_SRC = open(os.path.join(RAIZ, "navepro", "core", "servidor_http.py"),
                encoding="utf-8").read()

falhas = []


def check(nome, cond, extra=""):
    print(f"{'OK ' if cond else 'FALHA'} {nome}{(' -> ' + extra) if extra else ''}")
    if not cond:
        falhas.append(nome)


# ── 1. Documento único, montado a partir das partes ──────────────────
check("PAGINA embute o CSS", CSS in PAGINA)
check("PAGINA embute o JS", JS in PAGINA)
check("PAGINA começa com <!DOCTYPE html>", PAGINA.lstrip().startswith("<!DOCTYPE html>"))
check("PAGINA termina com </html>", PAGINA.rstrip().endswith("</html>"))
check("uma única tag <style>", PAGINA.count("<style>") == 1)
check("uma única tag </style>", PAGINA.count("</style>") == 1)
check("uma única tag <script>", PAGINA.count("<script>") == 1)
check("uma única tag </script>", PAGINA.count("</script>") == 1)
try:
    PAGINA.encode("utf-8")
    _utf8_ok = True
except UnicodeEncodeError:
    _utf8_ok = False
check("PAGINA codifica em UTF-8 (sem surrogate isolado)", _utf8_ok)

# ── 2. Nada que feche a tag por dentro ───────────────────────────────
check("CSS não contém '</style>'", "</style>" not in CSS)
check("JS não contém '</script>'", "</script>" not in JS)

# ── 3. ids do getElementById existem no HTML ─────────────────────────
ids_usados = set(re.findall(r"getElementById\(['\"]([^'\"]+)['\"]\)", JS))
ids_definidos = set(re.findall(r"id=['\"]([^'\"]+)['\"]", PAGINA))
faltando = sorted(ids_usados - ids_definidos)
check(f"todo getElementById tem id no HTML ({len(ids_usados)} ids)",
      not faltando, ", ".join(faltando))
check("há ids (o regex não passou em branco)", bool(ids_usados))

# ── 4. Aba Serviço: alternância Cartões/sem caixas ───────────────────
check("aba Serviço tem o botão Cartões",
      'id="btn_cartoes"' in PAGINA and "alternarCartoes()" in PAGINA)
check("lista de itens começa com cartões",
      'id="lista_itens_servico" class="cartoes"' in PAGINA)
check("cartões têm caixa e o modo sem caixas tira a borda",
      "#lista_itens_servico.cartoes li.item-servico" in CSS
      and "#lista_itens_servico:not(.cartoes) li.item-servico" in CSS)
check("preferência dos cartões sobrevive ao recarregar a página",
      "localStorage.getItem('navepro_cartoes')" in JS
      and "localStorage.setItem('navepro_cartoes'" in JS)
check("o botão reflete o estado ao iniciar",
      "atualizarBotaoCartoes();" in JS)

# ── 4b. Aba Serviço: dias da semana e programações do dia ────────────
check("aba Serviço tem os botões dos dias da semana",
      'id="dias_servico"' in PAGINA and "renderizarDiasServico()" in JS)
check("CSS destaca o dia escolhido",
      ".dia-btn" in CSS and ".dia-btn.on" in CSS)
check("JS filtra as programações pelo dia selecionado",
      "function renderizarListaServicos" in JS
      and "diaDoServico(s) === DIA_SERVICO" in JS)
check("dia escolhido sobrevive ao recarregar a página",
      "localStorage.getItem('navepro_dia_servico')" in JS
      and "localStorage.setItem('navepro_dia_servico'" in JS)
check("campo Programação aparece acima da lista",
      'class="serv-subtitulo">Programa' in PAGINA)

# ── 4c. Itens reproduzidos no controle remoto ────────────────────────
check("aba Serviço tem a opção Marcar reproduzidos",
      'id="chk_marcar_reproduzidos"' in PAGINA
      and "alternarMarcarReproduzidos" in JS)
check("cada item tem caixa de reproduzido",
      "item-marcado" in JS and "marcarItemServico" in JS)
check("item reproduzido fica tachado no celular",
      ".item-servico.reproduzido .item-titulo" in CSS
      and "text-decoration: line-through" in CSS)
check("API de marcação automática é chamada pela página",
      "/api/remoto/servico_auto" in PAGINA)
check("caixa marcada vira \"Desmarcar todos\"",
      'id="lbl_marcar_reproduzidos"' in PAGINA
      and "atualizarRotuloMarcar" in JS
      and "'Desmarcar todos'" in JS)
check("desmarcar todos limpa os itens da programação aberta",
      "/api/remoto/servico_desmarcar" in PAGINA
      and "SERVICO_SEL.id" in JS)
check("aba Serviço permite manter vídeos do YouTube",
      "definirManterVideos" in JS and "manter-videos" in JS)
check("rota de manter vídeos existe na página e no servidor",
      "/api/remoto/servico_manter_videos" in PAGINA)

# ── 4d. Executar item exige confirmação ──────────────────────────────
check("o botão Executar do item pede confirmação",
      "function confirmarExecucao" in JS
      and "if (!confirmarExecucao(it.titulo)) return;" in JS
      and "executarServico(servId, it.id, servNome);" in JS)
check("a confirmação mostra o título do item",
      "'Executar o item \"'" in JS and "nome + '\"?'" in JS)

# ── 5. Botões "Buscar": lupa e texto cabem dentro do botão ───────────
_botoes_busca = re.findall(
    r'<button class="([^"]*)"[^>]*>\s*&#128269;\s*Buscar</button>', PAGINA)
check("há botões Buscar na página", len(_botoes_busca) == 3,
      f"{len(_botoes_busca)} encontrados")
check("todo botão Buscar usa a classe de folga lateral",
      all("btn-busca" in classes.split() for classes in _botoes_busca))
check("CSS do botão Buscar dá folga lateral e não quebra o texto",
      ".btn.btn-busca" in CSS
      and "padding-left: 18px" in CSS
      and "padding-right: 18px" in CSS
      and "white-space: nowrap" in CSS)
_bloco_add = (CSS.split("#btn_add_item", 1)[-1].split("}", 1)[0]
              if "#btn_add_item" in CSS else "")
check("botão + Adicionar item também tem folga lateral",
      'id="btn_add_item"' in PAGINA
      and "padding-left: 18px" in _bloco_add
      and "padding-right: 18px" in _bloco_add
      and "white-space: nowrap" in _bloco_add)

# ── 6. Rotas da página existem no servidor ───────────────────────────
rotas_pagina = set(re.findall(r"/api/remoto/[a-z_/]+", PAGINA))
rotas_servidor = set(re.findall(r"/api/remoto/[a-z_/]+", _SRV_SRC))
orfa = sorted(rotas_pagina - rotas_servidor)
check(f"toda rota da página existe no servidor ({len(rotas_pagina)} rotas)",
      not orfa, ", ".join(orfa))
check("há rotas (o regex não passou em branco)", bool(rotas_pagina))

print("\n" + ("TODOS OS CASOS PASSARAM" if not falhas else f"FALHAS: {falhas}"))
sys.exit(1 if falhas else 0)
