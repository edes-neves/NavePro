"""Fachada que trata vários ``TelaoWindow`` como um telão só (espelhamento).

Para projetar o conteúdo do telão em MAIS DE UM monitor ao mesmo tempo, o
NavePro cria um ``TelaoWindow`` por monitor e reúne todos neste ``TelaoGrupo``.
As chamadas que a aplicação faz no telão (``projetar_slides``,
``projetar_texto``, ``configurar_relogio``, medidores, etc.) são repassadas a
TODOS os telões; leituras de estado (``mostrando_relogio``, ``root``...) vêm do
telão **principal** (o do primeiro monitor da lista).

O caminho de **um monitor só NÃO usa esta classe**: continua usando o
``TelaoWindow`` diretamente. Assim, o comportamento atual (e tudo que já
funciona) permanece inalterado; o grupo só entra em ação com 2+ monitores.

Observação: o espelhamento de **vídeo** nos monitores extras é feito à parte
(múltiplos players sincronizados) e não por esta fachada.
"""

from __future__ import annotations


class TelaoGrupo:
    """Representa N telões como um único objeto de interface.

    Repassa leituras/escritas e chamadas de método para todos os telões. O
    telão principal é o primeiro da lista (o do primeiro monitor escolhido).
    """

    def __init__(self, teloes) -> None:
        object.__setattr__(self, "_teloes", list(teloes) or [])
        object.__setattr__(self, "_espelhamento_apresentacao_ativo", False)
        for telao in object.__getattribute__(self, "_teloes"):
            try:
                telao._telao_grupo = self
            except Exception:
                pass

    def definir_relogio_oculto_no_monitor(self, indice_monitor: int,
                                          oculto: bool) -> bool:
        """Oculta/mostra o relógio apenas no telão do monitor indicado.

        Diferente de ``definir_relogio_oculto`` (que repassa a TODOS os
        telões), este método aplica a escolha individualmente, mantendo os
        demais monitores exatamente como estão.
        """
        try:
            indice = int(indice_monitor)
        except (TypeError, ValueError):
            return False
        for telao in object.__getattribute__(self, "_teloes"):
            if getattr(telao, "_monitor_indice", None) != indice:
                continue
            aplicar = getattr(telao, "definir_relogio_oculto", None)
            if callable(aplicar):
                aplicar(oculto)
                return True
        return False

    @property
    def _principal(self):
        teloes = object.__getattribute__(self, "_teloes")
        return teloes[0] if teloes else None

    def _raiz_viva(self) -> bool:
        """True se o telão principal ainda existe (os extras são reavaliados
        na recriação do conjunto)."""
        prim = self._principal
        if prim is None:
            return False
        try:
            return bool(prim._raiz_viva())
        except Exception:
            return False

    def update(self) -> None:
        """Atualiza todos os telões.

        O principal usa o mesmo ``update()`` de sempre; os extras usam
        ``root.update()`` (completo) para processar seus próprios timers de
        projeção (ex.: retorno automático ao relógio após a duração).
        """
        for i, telao in enumerate(object.__getattribute__(self, "_teloes")):
            try:
                if i == 0:
                    telao.update()
                else:
                    bombear = getattr(telao, "_bombear_espelhamento_tela", None)
                    if bombear is not None:
                        bombear()
                    telao.root.update()
            except Exception:
                pass

    @property
    def tem_espelhamento_apresentacao(self) -> bool:
        """True enquanto os telões extras espelham uma apresentação externa."""
        return bool(object.__getattribute__(
            self, "_espelhamento_apresentacao_ativo"))

    def _chamar_em_todos(self, nome: str, *args, **kwargs):
        teloes = object.__getattribute__(self, "_teloes")
        resultado = None
        for i, telao in enumerate(teloes):
            try:
                r = getattr(telao, nome)(*args, **kwargs)
            except Exception:
                if i == 0:
                    raise
                continue
            if i == 0:
                resultado = r
        return resultado

    def preparar_video(self) -> None:
        """Oculta os telões (e encerra eventual espelho de apresentação)."""
        self.parar_espelhamento_apresentacao()
        self._chamar_em_todos("preparar_video")

    def preparar_apresentacao(self) -> None:
        """Oculta os telões para uma apresentação externa (sem marcar vídeo)."""
        self.parar_espelhamento_apresentacao()
        self._chamar_em_todos("preparar_apresentacao")

    def restaurar_tela(self) -> None:
        """Restaura os telões (e encerra eventual espelho de apresentação)."""
        self.parar_espelhamento_apresentacao()
        self._chamar_em_todos("restaurar_tela")

    def iniciar_espelhamento_apresentacao(
        self, alvo_apresentacao: dict | None = None,
    ) -> bool:
        """Espelha a apresentação externa nos telões extras.

        O telão principal fica oculto para deixar a apresentação externa
        visível; os extras recebem os quadros capturados continuamente.
        `alvo_apresentacao` é o estado compartilhado de `foco_apresentacao`
        (com a janela do slide show no X11/XWayland); o backend XComposite
        usa essa janela para capturar o conteúdo real no GNOME/Wayland.
        """
        teloes = object.__getattribute__(self, "_teloes")
        if len(teloes) < 2:
            return False
        principal = teloes[0]
        self.parar_espelhamento_apresentacao()
        monitor = getattr(principal, "_monitor", None)
        if monitor is None:
            return False
        try:
            bbox = (int(monitor.x), int(monitor.y),
                    int(monitor.x) + int(monitor.width),
                    int(monitor.y) + int(monitor.height))
        except (AttributeError, TypeError, ValueError):
            return False
        preparar = getattr(principal, "preparar_apresentacao", None)
        if not callable(preparar):
            # Compatibilidade com telões/fakes antigos que só têm
            # preparar_video; o TelaoWindow real tem preparar_apresentacao.
            preparar = getattr(principal, "preparar_video", None)
        if callable(preparar):
            try:
                preparar()
            except Exception:
                pass
        iniciados = 0
        for extra in teloes[1:]:
            iniciar = getattr(extra, "iniciar_espelhamento_tela", None)
            if not callable(iniciar):
                continue
            try:
                if iniciar(bbox):
                    try:
                        extra._espelho_alvo_apresentacao = alvo_apresentacao
                    except Exception:
                        pass
                    iniciados += 1
            except Exception:
                continue
        if not iniciados:
            return False
        object.__setattr__(self, "_espelhamento_apresentacao_ativo", True)
        try:
            principal._espelho_apresentacao_principal = True
        except Exception:
            pass
        return True

    def parar_espelhamento_apresentacao(self) -> None:
        """Encerra o espelho de apresentação nos extras e libera o principal."""
        teloes = object.__getattribute__(self, "_teloes")
        ativo = bool(object.__getattribute__(
            self, "_espelhamento_apresentacao_ativo"))
        object.__setattr__(self, "_espelhamento_apresentacao_ativo", False)
        if teloes:
            try:
                teloes[0]._espelho_apresentacao_principal = False
            except Exception:
                pass
        if not ativo:
            return
        for extra in teloes[1:]:
            parar = getattr(extra, "parar_espelhamento_tela", None)
            if callable(parar):
                try:
                    parar()
                except Exception:
                    pass

    def __getattr__(self, nome):
        teloes = object.__getattribute__(self, "_teloes")
        principal = teloes[0]
        atributo = getattr(principal, nome)
        if not callable(atributo):
            return atributo

        def _repassar(*args, **kwargs):
            resultado = None
            for i, telao in enumerate(teloes):
                try:
                    r = getattr(telao, nome)(*args, **kwargs)
                except Exception:
                    # Um telão extra com problema não impede o principal
                    # (e o restante dos extras) de continuar funcionando.
                    if i == 0:
                        raise
                    continue
                if i == 0:
                    resultado = r
            return resultado

        return _repassar

    def __setattr__(self, nome, valor) -> None:
        if nome.startswith("_"):
            object.__setattr__(self, nome, valor)
            return
        for telao in object.__getattribute__(self, "_teloes"):
            try:
                setattr(telao, nome, valor)
            except Exception:
                pass
