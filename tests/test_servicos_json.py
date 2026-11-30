#!/usr/bin/env python3
"""Testes de robustez do servicos.json (navepro/core/servicos.py).

Trava a proteção contra PERDA DE DADOS: um servicos.json corrompido não
pode ser sobrescrito silenciosamente pelo próximo salvamento — o arquivo
original é preservado renomeado e, se o .tmp do último save existir, ele
é usado como recuperação. Também cobre o round-trip normal e a
normalização de itens antigos (apresentacao → sermao).
"""

import ast
import json
import os
import sys
import tempfile

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)
if _AQUI not in sys.path:
    sys.path.insert(0, _AQUI)

from fixture_log import log  # noqa: E402

import navepro.core.servicos as servicos_mod  # noqa: E402
from navepro.core.servicos import (  # noqa: E402
    dia_do_servico,
    normalizar_dia_servico,
)

_MOD = os.path.join(RAIZ, "navepro", "core", "servicos.py")
_SRC = open(_MOD, encoding="utf-8").read()
_TREE = ast.parse(_SRC)


def _carregar_ns(arquivo: str) -> dict:
    """Executa as funções de JSON do servicos.py num ns com arquivo temporário."""
    ns: dict = {"os": os, "json": json, "log": log, "SERVICOS_FILE": arquivo}
    for nome in ("_normalizar_servicos", "_recuperar_servicos_json",
                 "_carregar_servicos_json", "_salvar_servicos_json"):
        for no in ast.walk(_TREE):
            if isinstance(no, ast.FunctionDef) and no.name == nome:
                exec(compile(ast.get_source_segment(_SRC, no), f"<{nome}>",
                             "exec"), ns)  # noqa: S102
                break
    return ns


def _rodar() -> int:
    falhas = 0

    def checar(desc, cond):
        nonlocal falhas
        print(f"{'OK ' if cond else 'X  '} {desc}")
        if not cond:
            falhas += 1

    vazio = {"servicos": [], "_proximo_id_servico": 1, "_proximo_id_item": 1}
    dados = {"servicos": [{"id": 1, "nome": "Culto", "itens": []}],
             "_proximo_id_servico": 2, "_proximo_id_item": 1}

    with tempfile.TemporaryDirectory() as raiz:
        arquivo = os.path.join(raiz, "servicos.json")
        ns = _carregar_ns(arquivo)

        # ── 1. Ausência do arquivo: vazio, sem criar nada no disco ──
        checar("arquivo ausente → estrutura vazia",
               ns["_carregar_servicos_json"]() == vazio)
        checar("arquivo ausente não cria nada no disco",
               os.listdir(raiz) == [])

        # ── 2. Round-trip normal (comportamento atual preservado) ───
        checar("salva normalmente", ns["_salvar_servicos_json"](dados))
        checar("round-trip preserva os dados",
               ns["_carregar_servicos_json"]() == dados)

        # ── 3. Corrompido sem .tmp → preservado renomeado ───────────
        with open(arquivo, "w", encoding="utf-8") as f:
            f.write("{isto nao e json")
        checar("corrompido → estrutura vazia (não explode)",
               ns["_carregar_servicos_json"]() == vazio)
        checar("corrompido foi preservado em .corrompido",
               os.path.exists(arquivo + ".corrompido")
               and not os.path.exists(arquivo))
        with open(arquivo + ".corrompido", encoding="utf-8") as f:
            conteudo = f.read()
        checar("conteúdo original continua no arquivo preservado",
               conteudo == "{isto nao e json")

        # ── 4. Corrompido com .tmp válido → recupera do .tmp ────────
        with open(arquivo, "w", encoding="utf-8") as f:
            f.write("{quebrado")
        with open(arquivo + ".tmp", "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False)
        checar("recupera do .tmp do último salvamento",
               ns["_carregar_servicos_json"]() == dados)

        # ── 5. Normalização de item antigo (apresentacao → sermao) ──
        dados2 = {"servicos": [{"id": 1, "nome": "Culto",
                                "itens": [{"id": 1, "tipo": "apresentacao"}]}],
                  "_proximo_id_servico": 2, "_proximo_id_item": 2}
        with open(arquivo, "w", encoding="utf-8") as f:
            json.dump(dados2, f, ensure_ascii=False)
        carregado = ns["_carregar_servicos_json"]()
        checar("normaliza tipo antigo 'apresentacao' → 'sermao'",
               carregado["servicos"][0]["itens"][0]["tipo"] == "sermao")

        # ── 6. JSON válido com formato inesperado também é preservado ─
        tmp_antigo = arquivo + ".tmp"
        if os.path.exists(tmp_antigo):
            os.remove(tmp_antigo)
        with open(arquivo, "w", encoding="utf-8") as f:
            f.write('{"outra": "estrutura"}')
        checar("formato inesperado → estrutura vazia",
               ns["_carregar_servicos_json"]() == vazio)
        checar("formato inesperado também é preservado em .corrompido",
               os.path.exists(arquivo + ".corrompido"))

        # ── 7. Dia da programação (usado pela janela e pelo controle) ─
        checar("normaliza dia com acento/maiúscula",
               normalizar_dia_servico("Terça") == "terca")
        checar("dia explícito prevalece",
               dia_do_servico({"dia": "sabado"}) == "sabado")
        checar("dia legado é inferido pela criação",
               dia_do_servico({"criado_em": "2026-11-17T10:00:00"})
               == "terca")
        checar("programação sem dia/data cai no Domingo",
               dia_do_servico({}) == "domingo")

        # ── 8. Marcação de itens reproduzidos ───────────────────────
        original_carregar = servicos_mod._carregar_servicos_json
        original_salvar = servicos_mod._salvar_servicos_json
        salvo: dict = {}

        def _salvar_fake(d):
            salvo.clear()
            salvo.update(d)
            return True

        servicos_mod._carregar_servicos_json = lambda: {
            "servicos": [{"id": 1, "nome": "Culto",
                          "itens": [{"id": 10, "titulo_custom": "A"}]}],
            "_marcar_reproduzidos": False}
        servicos_mod._salvar_servicos_json = _salvar_fake
        try:
            checar("marca item reproduzido preservando o arquivo",
                   servicos_mod.marcar_item_servico(1, 10, True)
                   and salvo["servicos"][0]["itens"][0]["reproduzido"] is True)
            checar("opção de marcar reproduzidos é salva",
                   servicos_mod.definir_marcar_reproduzidos(True)
                   and salvo["_marcar_reproduzidos"] is True)

            dados_marcados = {"servicos": [{"id": 1, "nome": "Culto", "itens": [
                {"id": 10, "reproduzido": True},
                {"id": 11, "reproduzido": False},
                {"id": 12, "reproduzido": True}]}]}
            servicos_mod._carregar_servicos_json = lambda: dados_marcados
            checar("desmarcar todos limpa só os itens marcados do serviço",
                   servicos_mod.desmarcar_itens_reproduzidos(1) == 2
                   and not any(i["reproduzido"]
                               for i in salvo["servicos"][0]["itens"]))
            checar("desmarcar todos sem itens marcados devolve 0",
                   servicos_mod.desmarcar_itens_reproduzidos(1) == 0)
            checar("desmarcar todos em serviço inexistente devolve None",
                   servicos_mod.desmarcar_itens_reproduzidos(99) is None)
        finally:
            servicos_mod._carregar_servicos_json = original_carregar
            servicos_mod._salvar_servicos_json = original_salvar

        # A opção de manter vídeos fica em arquivo próprio (não é sobrescrita
        # por uma janela aberta que salve servicos.json depois).
        original_preservar = servicos_mod.PRESERVAR_YOUTUBE_FILE
        try:
            with tempfile.TemporaryDirectory() as tmp_pres:
                servicos_mod.PRESERVAR_YOUTUBE_FILE = os.path.join(
                    tmp_pres, "youtube_preservar.json")
                checar("opção de manter vídeos é salva por programação",
                       servicos_mod.definir_manter_videos_servico(1, True)
                       and servicos_mod.servico_manter_videos({"id": 1})
                       and not servicos_mod.servico_manter_videos(
                           {"id": 2}))
                checar("desmarcar sobrepõe o campo antigo do serviço",
                       servicos_mod.definir_manter_videos_servico(1, False)
                       and not servicos_mod.servico_manter_videos(
                           {"id": 1, "manter_videos_youtube": True}))
        finally:
            servicos_mod.PRESERVAR_YOUTUBE_FILE = original_preservar

    return falhas


if __name__ == "__main__":
    f = _rodar()
    print("\n" + ("TODOS OS CASOS PASSARAM" if not f else f"FALHAS: {f}"))
    sys.exit(1 if f else 0)
