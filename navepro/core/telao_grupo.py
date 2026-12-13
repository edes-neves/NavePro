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
                    telao.root.update()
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
