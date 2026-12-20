"""execucao_servico (mixin).

Extraído de NavePro.py sem alteração de comportamento: a AppInterface
herda deste mixin.
"""

from __future__ import annotations

import os
import subprocess
import threading
import tkinter as tk
import tkinter.messagebox
import tkinter.simpledialog
from collections.abc import Callable

from navepro.core.ambiente import _ambiente_sem_appimage, _eh_flatpak, _eh_windows
from navepro.core.anuncios import _buscar_anuncio_por_ref, _projetar_anuncio_ordserv
from navepro.core.apresentacao import (
    _ambiente_apresentacao,
    _comando_apresentacao,
    _monitorar_apresentacao,
)
from navepro.core.banco import db_query
from navepro.core.foco_apresentacao import (
    _agendar_captura_janela_apresentacao,
    _criar_alvo_apresentacao,
)
from navepro.core.log import get_logger
from navepro.core.mediaplayer import _eh_url
from navepro.core.servicos import (
    _SERVICO_ITEM_REPRODUZINDO,
    _SERVICO_PROXIMO_ITEM,
    _slides_versiculo_item,
    marcar_item_servico,
)
from navepro.core.slides import _montar_slides_letra
from navepro.core.widgets_arredondados import TkArredondado
from navepro.core.youtube import obter_video_youtube

log = get_logger("execucao_servico")

# Botões e campos desenham cantos arredondados (fachada do tkinter).
tk = TkArredondado(tk)


class ExecucaoServicoMixin:
    def executar_proximo_item_servico(self, servico: dict | None, *,
                                      escolhido: int | str | None = None,
                                      ao_destacar: Callable | None = None,
                                      parent=None,
                                      marcar_reproduzido: bool = False,
                                      ao_terminar: Callable | None = None
                                      ) -> dict:
        """Reproduz APENAS o próximo item de `servico` e para.

        A escolha do operador (`escolhido`) vale uma única vez: se informado,
        a próxima reprodução começa nele e a partir daí o avanço é item a item
        até o fim da lista, voltando ao primeiro ao terminar — a escolha
        anterior é esquecida. Sem seleção, segue do começo ao fim. Independente
        do tipo (hino/vídeo/áudio/texto): reproduz/projeta só o item e fica
        aguardando a próxima chamada. Não altera a playlist nem a opção de
        repetição da janela principal — o estado anterior é restaurado quando
        o item termina.

        Não abre diálogo (usado pelo controle remoto na thread do servidor):
        devolve {'ok': True, 'indice', 'id', 'titulo'} ou
        {'ok': False, 'codigo': ('sem_servico'|'vazio'|'item_inexistente'|
        'falha'), 'erro'}.
        `ao_destacar(item)` é chamado para a janela realçar o item na lista.
        `parent` é a janela que deve ficar atrás do diálogo de download
        (normalmente a própria janela da Ordem de Projeção); sem ele, o
        progresso pode nascer atrás dela no GNOME/Wayland.
        `marcar_reproduzido=True` marca o item como reproduzido quando ele
        termina: no fim da mídia (`ao_terminar`) ou quando o próximo item
        começa (slides que permanecem no telão). O chamador persiste em
        servicos.json.
        """
        if not servico:
            return {'ok': False, 'codigo': 'sem_servico',
                    'erro': 'Nenhuma projeção selecionada.'}
        itens = list(servico.get("itens") or [])
        if not itens:
            return {'ok': False, 'codigo': 'vazio',
                    'erro': 'Projeção sem itens.'}
        chave = servico.get("id") or servico.get("nome") or "?"
        prox = _SERVICO_PROXIMO_ITEM.get(chave)
        if escolhido is not None:
            # O id pode vir do JSON como texto (dados antigos/importados ou
            # editados à mão). Comparar como texto evita executar o item do
            # ponteiro quando o botão mandou um id que não bate por tipo.
            alvo_id = str(escolhido)
            idx_escolhido = next((i for i, it in enumerate(itens)
                                  if str(it.get("id")) == alvo_id), None)
            if idx_escolhido is None:
                return {'ok': False, 'codigo': 'item_inexistente',
                        'erro': f'Item {escolhido} não encontrado no serviço.'}
            prox = idx_escolhido
        if prox is None or prox < 0 or prox >= len(itens):
            prox = 0
        try:
            from license_manager import (
                LIMITE_DEMO_ITENS_PROJECAO,
                modo_demonstracao,
            )
        except Exception:
            def modo_demonstracao():
                return False
            LIMITE_DEMO_ITENS_PROJECAO = 3
        if modo_demonstracao() and prox >= LIMITE_DEMO_ITENS_PROJECAO:
            return {
                'ok': False, 'codigo': 'demo',
                'erro': ('Modo Demonstração: apenas os '
                         f'{LIMITE_DEMO_ITENS_PROJECAO} primeiros itens da '
                         'projeção podem ser executados. Ative a licença '
                         'para liberar todos.'),
            }
        item = itens[prox]
        tipo = (item.get('tipo') or '').strip().lower()
        titulo_item = (item.get('titulo_custom') or '').strip()
        letra = (item.get('letra_snapshot') or '').strip()

        # O item anterior terminou quando este começou (mídia substituída ou
        # slide que saiu do telão). Marca-o agora, mas só se ele ainda não
        # tinha terminado sozinho (fim natural da mídia).
        anterior_id = None
        pendente = dict(_SERVICO_ITEM_REPRODUZINDO)
        _SERVICO_ITEM_REPRODUZINDO.clear()
        if marcar_reproduzido and pendente:
            anterior = pendente.get("item_id")
            anterior_servico = pendente.get("servico_id")
            if str(anterior_servico) == str(servico.get("id")):
                item_anterior = next(
                    (x for x in itens
                     if str(x.get("id")) == str(anterior)), None)
                if (item_anterior is not None
                        and not item_anterior.get("reproduzido")):
                    item_anterior["reproduzido"] = True
                    anterior_id = item_anterior.get("id")
                    if not marcar_item_servico(
                            anterior_servico, anterior_id, True):
                        log.warning("⚠️ Não foi possível guardar o item "
                                    "anterior como reproduzido.")
            elif anterior is not None:
                # O telão só mostra um item por vez: o pendente de outra
                # programação terminou quando este começou.
                if marcar_item_servico(
                        anterior_servico, anterior, True):
                    anterior_id = anterior
                else:
                    log.warning("⚠️ Não foi possível guardar o item "
                                "anterior como reproduzido.")

        # Destaque do item em execução na lista da janela de serviço.
        # Não é escolha do operador: não registra nada em _item_escolhido.
        if ao_destacar:
            try:
                ao_destacar(item)
            except Exception:
                pass

        iniciado = False
        # Item "YouTube": baixa a URL para um arquivo temporário e reproduz
        # o arquivo local (o vídeo não é transmitido pela rede no telão).
        _url_youtube = ((item.get('youtube_url') or '').strip()
                        if tipo == 'youtube' else '')
        # Resolve o caminho de mídia do item: 1ª o arquivo escolhido
        # diretamente no editor (vídeo/áudio/PowerPoint/Impress); 2ª o
        # vídeo/áudio do acervo (tabela midia); 3ª a mídia (vídeo/áudio)
        # anexada a um anúncio.
        caminho_media = None
        caminho = None
        _caminho_direto = (item.get('caminho_arquivo') or '').strip()
        if _url_youtube:
            try:
                if (threading.current_thread() is threading.main_thread()
                        and hasattr(self, "_baixar_video_youtube_ui")):
                    caminho_media, erro_download = \
                        self._baixar_video_youtube_ui(
                            parent or getattr(self, "root", None),
                            _url_youtube)
                    if erro_download:
                        raise RuntimeError(erro_download)
                else:
                    caminho_media = obter_video_youtube(_url_youtube)
            except Exception as exc:
                log.exception("Falha ao obter o vídeo do YouTube: %s", exc)
                return {'ok': False, 'codigo': 'falha',
                        'anterior_reproduzido_id': anterior_id,
                        'erro': ('Não foi possível baixar o vídeo do '
                                 f'YouTube: {exc}')}
        elif tipo in ('video', 'audio', 'sermao') and _caminho_direto \
                and os.path.exists(_caminho_direto):
            caminho_media = _caminho_direto
        else:
            if tipo in ('video', 'audio') and item.get('referencia_id'):
                try:
                    rows_m = db_query(
                        "SELECT caminho_arquivo FROM midia WHERE id = ? AND ativo = 1",
                        (item['referencia_id'],))
                    if rows_m:
                        caminho_media = rows_m[0].get('caminho_arquivo') or ''
                except Exception:
                    caminho_media = None
            elif tipo == 'anuncio' and item.get('referencia_id'):
                anun = _buscar_anuncio_por_ref(item['referencia_id'])
                if anun and (anun.get('tipo_midia') or '').strip().lower() in ('video', 'audio'):
                    caminho_media = (anun.get('arquivo_midia') or '')
        if caminho_media and (_eh_url(caminho_media)
                              or os.path.exists(caminho_media)):
            caminho = caminho_media
            _ext = os.path.splitext(caminho)[1].lower()
            if _ext in ('.ppt', '.pptx', '.pps', '.ppsx', '.odp', '.pdf'):
                # Apresentação (PowerPoint/Impress) ou PDF: abre no
                # aplicativo do sistema (LibreOffice --show para
                # apresentação, visualizador padrão para PDF), escondendo
                # o telão enquanto estiver aberta.
                self.player._matar_processo()
                preparar_apresentacao = getattr(
                    self.player.telao, "preparar_apresentacao", None)
                if callable(preparar_apresentacao):
                    preparar_apresentacao()
                else:
                    self.player.telao.preparar_video()
                _cmd_apres = _comando_apresentacao(
                    caminho, windows=_eh_windows(), flatpak=_eh_flatpak())
                _env_apres = _ambiente_sem_appimage()
                if not _eh_windows():
                    if _monitorar_apresentacao(_cmd_apres):
                        # Mantém o slide show no XWayland
                        # (ver foco_apresentacao).
                        _env_apres = _ambiente_apresentacao(_env_apres)
                    # O LibreOffice abre as janelas no monitor da janela
                    # ativa. Devolve o foco ao painel (primário) antes de
                    # lançar, senão editor e apresentação podem nascer os
                    # dois no telão.
                    try:
                        self.root.lift()
                        self.root.focus_force()
                        self.root.update_idletasks()
                    except tk.TclError:
                        pass
                try:
                    _proc_apres = subprocess.Popen(
                        _cmd_apres, start_new_session=True,
                        env=_env_apres)
                except Exception as e:
                    log.exception(f"❌ Erro ao abrir apresentação/PDF: {e}")
                    iniciado = False
                else:
                    iniciado = True
                    # Guarda a apresentação aberta e captura a janela do
                    # slide show em segundo plano: quando a projeção de um
                    # versículo terminar, o foco volta para ela. O alvo é
                    # criado antes do espelho para o XComposite já poder
                    # capturar a janela cliente assim que ela aparecer.
                    _alvo_anterior = self._apresentacao_alvo
                    if _alvo_anterior is not None:
                        _alvo_anterior["cancelado"] = True
                    try:
                        _geom_monitor_apres = self.player._get_monitor_geometry()
                    except Exception:
                        _geom_monitor_apres = None
                    _geom_painel_apres = None
                    if getattr(self, "_monitor_geo", None):
                        _mw, _mh, _mx, _my = self._monitor_geo
                        _geom_painel_apres = (_mx, _my, _mw, _mh)
                    _alvo_apres = _criar_alvo_apresentacao(
                        caminho, getattr(_proc_apres, "pid", None),
                        _geom_monitor_apres, _geom_painel_apres)
                    self._apresentacao_alvo = _alvo_apres
                    _agendar_captura_janela_apresentacao(
                        self.root, _alvo_apres)
                    _iniciar_espelho = getattr(
                        self.player.telao,
                        "iniciar_espelhamento_apresentacao", None)
                    if callable(_iniciar_espelho):
                        try:
                            _iniciar_espelho(_alvo_apres)
                        except Exception as e:
                            log.warning(
                                f"⚠️ Falha ao iniciar espelhamento da "
                                f"apresentação: {e}")
                    if _monitorar_apresentacao(_cmd_apres):
                        # Monitora o fim da apresentação e restaura o telão
                        def _monitor_apres():
                            _rc = _proc_apres.poll()
                            if _rc is not None:
                                _alvo_atual = getattr(
                                    self, "_apresentacao_alvo", None)
                                if _alvo_atual is _alvo_apres:
                                    _alvo_apres["cancelado"] = True
                                    self._apresentacao_alvo = None
                                try:
                                    self.player.telao.restaurar_tela()
                                except Exception:
                                    pass
                                return
                            try:
                                self.player.telao.root.after(1000, _monitor_apres)
                            except tk.TclError:
                                pass
                        try:
                            self.player.telao.root.after(1000, _monitor_apres)
                        except tk.TclError:
                            pass
            else:
                # Snapshot da janela principal capturado UMA vez por
                # sessão (restaurado quando o item termina).
                if not self._snapshot_servico["guardada"]:
                    self._snapshot_servico["guardada"] = True
                    self._snapshot_servico["playlist"] = list(self.player.playlist or [])
                    self._snapshot_servico["index"] = self.player.index
                    self._snapshot_servico["arquivos"] = list(
                        getattr(self, 'arquivos_encontrados', []) or [])
                    self._snapshot_servico["atual"] = getattr(
                        self, 'arquivo_atual', None)

                def _fim_item_servico(estado: object = None):
                    # Restaura o handler e o estado anteriores ao item
                    self.player.on_state_change = self.quando_midia_terminar
                    if self._snapshot_servico["guardada"] and self.player.playlist == [caminho]:
                        self._snapshot_servico["guardada"] = False
                        self.player.playlist = self._snapshot_servico["playlist"]
                        self.player.index = self._snapshot_servico["index"]
                        self.arquivos_encontrados = self._snapshot_servico["arquivos"]
                        self.arquivo_atual = self._snapshot_servico["atual"]
                    # A mídia terminou de verdade: só agora o item é marcado.
                    if marcar_reproduzido:
                        if not item.get("reproduzido"):
                            item["reproduzido"] = True
                            if not marcar_item_servico(
                                    servico.get("id"), item.get("id"), True):
                                log.warning(
                                    "⚠️ Não foi possível guardar o item "
                                    "reproduzido.")
                        if (_SERVICO_ITEM_REPRODUZINDO.get("chave") == chave
                                and str(_SERVICO_ITEM_REPRODUZINDO.get(
                                    "item_id")) == str(item.get("id"))):
                            _SERVICO_ITEM_REPRODUZINDO.clear()
                        if ao_terminar is not None:
                            try:
                                ao_terminar(item)
                            except Exception:
                                log.exception(
                                    "Falha ao atualizar a marcação do item.")

                self.player.on_state_change = _fim_item_servico
                self.player.carregar_playlist([caminho])
                if self.player.tocar_indice(0):
                    iniciado = True
                else:
                    self.player.on_state_change = self.quando_midia_terminar

        if not iniciado:
            # Itens sem mídia (hino/anúncio/texto): projeta e para.
            if tipo == 'hino' and (titulo_item or letra):
                self.player.telao.projetar_slides(
                    _montar_slides_letra(titulo_item, letra))
                iniciado = True
            elif tipo == 'anuncio':
                anun = _buscar_anuncio_por_ref(item.get('referencia_id'))
                if anun:
                    if _projetar_anuncio_ordserv(self.player.telao, anun):
                        iniciado = True
                else:
                    texto = letra or titulo_item
                    if texto:
                        self.player.telao.projetar_texto(texto)
                        iniciado = True
            else:
                if tipo == 'versiculo' and letra:
                    # Projeta como slide persistente (igual janela Bíblia):
                    # fica no telão até o operador parar (Esc/fechar).
                    # Item com faixa (ex.: "1-7") sai um versículo por
                    # slide, navegável com ◀/▶; versículo único e
                    # capítulo inteiro seguem em um slide só.
                    self.player.telao.projetar_slides(
                        _slides_versiculo_item(item), indice_inicial=0)
                else:
                    texto = letra or titulo_item
                    if texto:
                        self.player.telao.projetar_texto(texto)
                iniciado = True if (letra if tipo == 'versiculo'
                                    else (letra or titulo_item)) else False

        if not iniciado:
            return {'ok': False, 'codigo': 'falha',
                    'anterior_reproduzido_id': anterior_id,
                    'erro': f"Não foi possível reproduzir o item {prox + 1}."}
        if marcar_reproduzido:
            # Fica pendente até a mídia terminar (callback) ou até o próximo
            # item começar (slides que continuam no telão). O telão só mostra
            # um item por vez, então há um único pendente no processo.
            _SERVICO_ITEM_REPRODUZINDO.update({
                "chave": chave,
                "servico_id": servico.get("id"),
                "item_id": item.get("id")})
        else:
            _SERVICO_ITEM_REPRODUZINDO.clear()
        _SERVICO_PROXIMO_ITEM[chave] = prox + 1
        return {'ok': True, 'indice': prox, 'id': item.get('id'),
                'anterior_reproduzido_id': anterior_id,
                'titulo': titulo_item, 'tipo': tipo,
                # Caminho resolvido (arquivo local ou YouTube já baixado).
                # Usado pelo controle remoto para o visor do celular; o
                # servidor remove esta chave antes de responder ao cliente.
                'caminho_media': caminho}
