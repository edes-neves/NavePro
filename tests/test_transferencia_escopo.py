#!/usr/bin/env python3
"""Escopo da transferência: anúncios sozinhos x anúncios + ordens.

O botão "Transferir (PC↔PC)" da janela Anúncios exporta/importa só os
anúncios (mídias deles incluídas), sem tocar nas ordens de serviço. O botão
"Transferir" da Ordem de Projeção mantém o comportamento de sempre: leva
anúncios, ordens e apresentações.
"""

import json
import os
import sys
import tempfile
import zipfile

_AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(_AQUI)
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

import navepro.core.transferencia as tr  # noqa: E402


def _rodar() -> int:
    falhas = 0

    def checar(desc, cond, extra=""):
        nonlocal falhas
        print(f"{'OK ' if cond else 'X  '} {desc}"
              f"{(' -> ' + extra) if extra else ''}")
        if not cond:
            falhas += 1

    with tempfile.TemporaryDirectory() as raiz:
        pasta = os.path.join(raiz, "Igreja")
        os.makedirs(pasta)
        imagem = os.path.join(pasta, "cartaz.png")
        apresentacao = os.path.join(pasta, "Culto.pptx")
        with open(imagem, "wb") as f:
            f.write(b"png-conteudo")
        with open(apresentacao, "wb") as f:
            f.write(b"pptx-conteudo")

        anuncios = [{
            "id": 3,
            "titulo": "Culto de domingo",
            "texto": "Texto do anúncio",
            "arquivo_midia": imagem,
            "nome_arquivo_midia": "cartaz.png",
            "config_midia": json.dumps({
                "mslides": [{"imagem": imagem, "texto": "slide"}]}),
        }]
        servicos = {
            "servicos": [{
                "id": 7, "nome": "Culto", "itens": [{
                    "id": 1, "tipo": "apresentacao",
                    "referencia_id": None,
                    "titulo_custom": "Culto",
                    "caminho_arquivo": apresentacao,
                    "letra_snapshot": "",
                }]}],
            "_proximo_id_servico": 8, "_proximo_id_item": 2,
        }

        # ── 1. Exportação só de anúncios (botão da janela Anúncios) ──
        pacote_anuncios = os.path.join(raiz, "anuncios.navepro")
        resumo = tr.exportar_transferencia(
            pacote_anuncios, anuncios, servicos, incluir_midia=True,
            incluir_servicos=False)
        checar("exportação de anúncios conta só os anúncios",
               resumo.get("anuncios") == 1
               and resumo.get("servicos") == 0
               and resumo.get("apresentacoes") == 0, str(resumo))
        with zipfile.ZipFile(pacote_anuncios, "r") as zf:
            membros = set(zf.namelist())
            manifest = json.loads(zf.read(tr.ARQ_MANIFESTO).decode("utf-8"))
            exportado_serv = json.loads(
                zf.read(tr.ARQ_SERVICOS).decode("utf-8"))
            exportado_anuncios = json.loads(
                zf.read(tr.ARQ_ANUNCIOS).decode("utf-8"))
        checar("manifesto marca pacote sem ordens",
               manifest.get("inclui_servicos") is False
               and manifest.get("servicos") == 0, str(manifest))
        checar("servicos.json do pacote fica vazio",
               exportado_serv.get("servicos") == [],
               str(exportado_serv))
        checar("apresentação das ordens não entra no pacote",
               not any(m.startswith(tr.PASTA_APRESENTACOES + "/")
                       for m in membros), str(sorted(membros)))
        checar("mídia do anúncio entra no pacote",
               any(m.startswith(tr.PASTA_MIDIA + "/") for m in membros),
               str(sorted(membros)))
        checar("anúncio no pacote aponta para a mídia do ZIP",
               exportado_anuncios[0]["arquivo_midia"].startswith(
                   tr.PASTA_MIDIA + "/"),
               str(exportado_anuncios[0]["arquivo_midia"]))
        checar("exportação não altera as ordens em memória",
               servicos["servicos"][0]["itens"][0]["caminho_arquivo"]
               == apresentacao)

        # ── 2. Exportação completa (botão da Ordem de Projeção) ──
        pacote_completo = os.path.join(raiz, "completo.navepro")
        resumo_completo = tr.exportar_transferencia(
            pacote_completo, anuncios, servicos, incluir_midia=False)
        checar("exportação completa mantém anúncios, ordens e apresentação",
               resumo_completo.get("anuncios") == 1
               and resumo_completo.get("servicos") == 1
               and resumo_completo.get("apresentacoes") == 1,
               str(resumo_completo))
        with zipfile.ZipFile(pacote_completo, "r") as zf:
            manifest_completo = json.loads(
                zf.read(tr.ARQ_MANIFESTO).decode("utf-8"))
        checar("manifesto do pacote completo marca ordens",
               manifest_completo.get("inclui_servicos") is True
               and manifest_completo.get("servicos") == 1,
               str(manifest_completo))

        # ── 3. Importação de pacote só de anúncios não mexe nas ordens ──
        backup_original = tr.criar_backup
        tr.criar_backup = lambda *a, **k: "backup-fake"
        try:
            servicos_local = {
                "servicos": [{
                    "id": 1, "nome": "Ordem local", "itens": []}],
                "_proximo_id_servico": 2, "_proximo_id_item": 1,
            }
            salvo = []
            resumo_imp = tr.importar_transferencia(
                pacote_anuncios, servicos_local,
                listar_anuncios=lambda: [],
                inserir_anuncio=lambda _dados: 10,
                atualizar_anuncio=lambda _id, _dados: False,
                copiar_midia=lambda origem: origem,
                excluir_anuncios=lambda _ids: True,
                salvar_servicos=lambda dados: salvo.append(dados) or True,
                modo="substituir")
            checar("pacote sem ordens importa o anúncio",
                   resumo_imp.get("anuncios_novos") == 1, str(resumo_imp))
            checar("pacote sem ordens não apaga nem grava ordens locais",
                   len(servicos_local["servicos"]) == 1
                   and servicos_local["servicos"][0]["nome"] == "Ordem local"
                   and not salvo, str(servicos_local))
            checar("pacote sem ordens não copia apresentações",
                   resumo_imp.get("apresentacoes_copiadas") == 0,
                   str(resumo_imp))
        finally:
            tr.criar_backup = backup_original

        # ── 4. Janela Anúncios importando pacote completo: só anúncios ──
        tr.criar_backup = lambda *a, **k: "backup-fake"
        try:
            servicos_local = {
                "servicos": [{
                    "id": 1, "nome": "Ordem local", "itens": []}],
                "_proximo_id_servico": 2, "_proximo_id_item": 1,
            }
            salvo = []
            copiados = []
            resumo_imp2 = tr.importar_transferencia(
                pacote_completo, servicos_local,
                listar_anuncios=lambda: [],
                inserir_anuncio=lambda _dados: 10,
                atualizar_anuncio=lambda _id, _dados: False,
                copiar_midia=lambda origem: copiados.append(origem) or origem,
                excluir_anuncios=lambda _ids: True,
                salvar_servicos=lambda dados: salvo.append(dados) or True,
                modo="substituir", incluir_servicos=False)
            checar("importação pela janela Anúncios traz só anúncios",
                   resumo_imp2.get("anuncios_novos") == 1
                   and resumo_imp2.get("servicos_novos") == 0,
                   str(resumo_imp2))
            checar("importação pela janela Anúncios preserva ordens locais",
                   len(servicos_local["servicos"]) == 1
                   and servicos_local["servicos"][0]["nome"] == "Ordem local"
                   and not salvo, str(servicos_local))
            checar("importação pela janela Anúncios não copia apresentações",
                   resumo_imp2.get("apresentacoes_copiadas") == 0
                   and not any(p.lower().endswith(".pptx") for p in copiados),
                   str(copiados))
        finally:
            tr.criar_backup = backup_original

    # ── 5. Ligação dos botões das duas janelas ──
    src_anuncios = open(
        os.path.join(RAIZ, "navepro", "ui", "janela_anuncios.py"),
        encoding="utf-8").read()
    src_ordem = open(
        os.path.join(RAIZ, "navepro", "ui", "janela_ordem_servico.py"),
        encoding="utf-8").read()
    src_transf = open(
        os.path.join(RAIZ, "navepro", "ui", "janela_transferencia.py"),
        encoding="utf-8").read()
    checar("botão Transferir da janela Anúncios pede só anúncios",
           "janela_transferencia(" in src_anuncios
           and "incluir_servicos=False" in src_anuncios)
    checar("botão Transferir da Ordem continua exportando tudo",
           "self.janela_transferencia(janela)" in src_ordem
           and "incluir_servicos=False" not in src_ordem)
    checar("janela de transferência repassa o escopo ao núcleo",
           "incluir_servicos=incluir_servicos" in src_transf
           and src_transf.count("incluir_servicos=incluir_servicos") >= 2)

    return falhas


if __name__ == "__main__":
    f = _rodar()
    print("\n" + ("TODOS OS CASOS PASSARAM" if not f else f"FALHAS: {f}"))
    sys.exit(1 if f else 0)
