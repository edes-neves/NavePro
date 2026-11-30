"""Ordens de Serviço — armazenamento em arquivo JSON.

Lê/grava ~/.navepro/servicos.json, migra UMA vez as ordens do banco legado,
reaproveita o menor id livre e reúne helpers de itens (faixa de versículos,
slides de versículo por faixa, reordenação e extração de texto de PDF).
Extraído de NavePro.py sem alteração de comportamento.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import subprocess

from navepro.core.banco import db_query
from navepro.core.log import get_logger
from navepro.core.paths import SERVICOS_FILE

log = get_logger("servicos")

# Preferência local (por programação) de manter os vídeos do YouTube. Fica
# fora do servicos.json para que uma janela aberta há mais tempo, ao salvar
# outros dados, não sobrescreva a escolha feita no celular/em outra janela.
PRESERVAR_YOUTUBE_FILE = os.path.join(
    os.path.dirname(SERVICOS_FILE), "youtube_preservar.json")

# Ordem dos dias da semana usada na janela "Ordem de Projeção" e no controle
# remoto. Domingo começa a semana (índice 0) e Sábado termina (índice 6).
DIAS_SEMANA = ("domingo", "segunda", "terca", "quarta",
               "quinta", "sexta", "sabado")


def normalizar_dia_servico(valor) -> str:
    """Devolve a chave do dia (domingo..sabado) ou "" se não reconhecer."""
    texto = str(valor or "").strip().lower()
    texto = (texto.replace("ç", "c").replace("á", "a")
             .replace("ã", "a").replace("é", "e").replace("í", "i")
             .replace("ó", "o").replace("ú", "u"))
    return texto if texto in DIAS_SEMANA else ""


def dia_do_servico(servico: dict, padrao: str = "domingo") -> str:
    """Dia da programação; para dados antigos, infere pela criação.

    Programações gravadas antes da separação por dia não têm a chave "dia".
    Nesse caso usa o dia da semana de "criado_em" (a data em que a
    programação foi montada). Sem data válida, fica no Domingo para não
    desaparecer da janela nem do controle remoto.
    """
    if not isinstance(servico, dict):
        return padrao
    dia = normalizar_dia_servico(servico.get("dia"))
    if dia:
        return dia
    criado = str(servico.get("criado_em") or "").strip()
    try:
        data = datetime.datetime.fromisoformat(criado).date()
    except (TypeError, ValueError):
        return padrao
    return DIAS_SEMANA[(data.weekday() + 1) % 7]


def _normalizar_servicos(dados: dict) -> dict:
    """Aplica as normalizações de versão na estrutura lida do JSON."""
    dados.setdefault("_proximo_id_servico", 1)
    dados.setdefault("_proximo_id_item", 1)
    # Remove a data automática (não editável) de versões anteriores.
    for _s in dados.get("servicos", []):
        if isinstance(_s, dict):
            _s.pop("data_servico", None)
            # Migração: "apresentacao" foi unificada com "sermao"
            # (o tipo "sermao" agora aceita vídeo/áudio/apresentação).
            for _it in _s.get("itens") or []:
                if isinstance(_it, dict) and \
                        (_it.get("tipo") or "").lower() == "apresentacao":
                    _it["tipo"] = "sermao"
    return dados


def _recuperar_servicos_json() -> dict | None:
    """Recupera servicos.json ilegível/corrompido (None se nada salvar).

    Tenta primeiro o .tmp do último salvamento atômico. Se não der, o
    arquivo corrompido é RENOMEADO para servicos.json.corrompido — sem
    isso o próximo salvamento sobrescreveria a única cópia dos dados.
    """
    tmp = SERVICOS_FILE + ".tmp"
    for origem in (tmp, SERVICOS_FILE):
        try:
            with open(origem, encoding="utf-8") as f:
                dados = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(dados, dict) and isinstance(dados.get("servicos"), list):
            if origem == tmp:
                log.warning("⚠️ servicos.json ilegível — recuperado do "
                            "arquivo temporário do último salvamento.")
            return dados
    if os.path.exists(SERVICOS_FILE):
        preservado = SERVICOS_FILE + ".corrompido"
        try:
            os.replace(SERVICOS_FILE, preservado)
            log.warning(
                f"⚠️ servicos.json corrompido — preservado em {preservado}. "
                "As ordens de serviço anteriores NÃO foram apagadas: "
                "renomeie o arquivo de volta para recuperá-las.")
        except OSError:
            log.warning("⚠️ servicos.json corrompido — não foi possível "
                        "renomeá-lo; o próximo salvamento pode sobrescrever.")
    return None


def _carregar_servicos_json() -> dict:
    """Lê ~/.navepro/servicos.json e devolve a estrutura de ordens de serviço.

    Estrutura:
      {"servicos": [{"id", "nome", "dia", "manter_videos_youtube",
                     "data_servico", "criado_em", "itens": [
          {"id", "tipo", "referencia_id", "titulo_custom", "letra_snapshot",
           "caminho_arquivo", "youtube_url", "duracao_estimada_segundos"}...]}],
       "_proximo_id_servico": int, "_proximo_id_item": int}
    """
    try:
        with open(SERVICOS_FILE, encoding="utf-8") as f:
            dados = json.load(f)
        if isinstance(dados, dict) and isinstance(dados.get("servicos"), list):
            return _normalizar_servicos(dados)
    except (OSError, ValueError):
        pass
    recuperado = _recuperar_servicos_json()
    if recuperado is not None:
        return _normalizar_servicos(recuperado)
    return {"servicos": [], "_proximo_id_servico": 1, "_proximo_id_item": 1}


def _salvar_servicos_json(dados: dict) -> bool:
    """Persiste as ordens de serviço em ~/.navepro/servicos.json (atômico)."""
    try:
        os.makedirs(os.path.dirname(SERVICOS_FILE), exist_ok=True)
        tmp = SERVICOS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, SERVICOS_FILE)
        return True
    except OSError as e:
        log.exception(f"⚠️ Erro ao salvar ordens de serviço: {e}")
        return False


def _proximo_id_servico_livre(dados: dict) -> int:
    """Menor id positivo ainda não usado em servicos.json.

    Permite reaproveitar o menor número vazio após uma exclusão
    (mesma lógica do _proximo_id_anuncio_livre).
    """
    usados = {s.get("id") for s in dados.get("servicos", [])
              if isinstance(s, dict)}
    cand = 1
    while cand in usados:
        cand += 1
    return cand


def marcar_item_servico(servico_id, item_id, marcado: bool = True) -> bool:
    """Marca/desmarca um item como reproduzido, preservando o arquivo atual.

    Relê o servicos.json e altera só o campo do item. Evita que a janela
    (aberta há mais tempo) sobrescreva uma marcação/opção feita pelo
    controle remoto com um `dados` em memória desatualizado.
    """
    dados = _carregar_servicos_json()
    serv = next((s for s in (dados.get("servicos") or [])
                 if str(s.get("id") or "") == str(servico_id)), None)
    if serv is None:
        return False
    item = next((x for x in (serv.get("itens") or [])
                 if str(x.get("id") or "") == str(item_id)), None)
    if item is None:
        return False
    item["reproduzido"] = bool(marcado)
    return _salvar_servicos_json(dados)


def definir_marcar_reproduzidos(ativo: bool) -> bool:
    """Liga/desliga a marcação automática preservando o restante do arquivo."""
    dados = _carregar_servicos_json()
    dados["_marcar_reproduzidos"] = bool(ativo)
    return _salvar_servicos_json(dados)


def desmarcar_itens_reproduzidos(servico_id) -> int | None:
    """Desmarcar todos: tira o reproduzido de TODOS os itens do serviço.

    Devolve quantos itens foram desmarcados (0 se nenhum estava marcado) ou
    ``None`` quando o serviço não existe ou o arquivo não pôde ser salvo.
    Relê o servicos.json e altera só essas marcações, preservando o restante.
    """
    dados = _carregar_servicos_json()
    serv = next((s for s in (dados.get("servicos") or [])
                 if str(s.get("id") or "") == str(servico_id)), None)
    if serv is None:
        return None
    total = 0
    for item in serv.get("itens") or []:
        if not isinstance(item, dict) or not item.get("reproduzido"):
            continue
        item["reproduzido"] = False
        total += 1
    if not total:
        return 0
    if not _salvar_servicos_json(dados):
        return None
    return total


def _carregar_preservar_youtube() -> dict[str, bool]:
    """Lê o mapa id da programação -> manter vídeos do YouTube."""
    try:
        with open(PRESERVAR_YOUTUBE_FILE, encoding="utf-8") as f:
            dados = json.load(f)
        if isinstance(dados, dict):
            return {str(k): bool(v) for k, v in dados.items()}
    except (OSError, ValueError):
        pass
    return {}


def _salvar_preservar_youtube(dados: dict[str, bool]) -> bool:
    try:
        os.makedirs(os.path.dirname(PRESERVAR_YOUTUBE_FILE), exist_ok=True)
        tmp = PRESERVAR_YOUTUBE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, PRESERVAR_YOUTUBE_FILE)
        return True
    except OSError as e:
        log.exception(f"⚠️ Erro ao salvar a opção de manter vídeos: {e}")
        return False


def servico_manter_videos(servico: dict,
                          preservados: dict[str, bool] | None = None) -> bool:
    """True se a programação deve manter os vídeos do YouTube.

    O mapa separado tem prioridade; o campo antigo em servicos.json é aceito
    como fallback para quem já marcou a opção antes desta separação.
    """
    dados = (preservados if preservados is not None
             else _carregar_preservar_youtube())
    sid = str(servico.get("id") or "")
    if sid in dados:
        return bool(dados[sid])
    return bool(servico.get("manter_videos_youtube"))


def definir_manter_videos_servico(servico_id, ativo: bool) -> bool:
    """Liga/desliga a preservação dos vídeos do YouTube de uma programação."""
    dados = _carregar_preservar_youtube()
    dados[str(servico_id or "")] = bool(ativo)
    return _salvar_preservar_youtube(dados)


def esquecer_manter_videos_servico(servico_id) -> bool:
    """Remove a preferência de uma programação excluída (evita ID reutilizado)."""
    dados = _carregar_preservar_youtube()
    sid = str(servico_id or "")
    if sid not in dados:
        return True
    dados.pop(sid, None)
    return _salvar_preservar_youtube(dados)


def _migrar_servicos_do_banco() -> bool:
    """Migra UMA vez as ordens de serviço do SQLite para servicos.json.

    Se servicos.json ainda não existir e o banco tiver dados, copia tudo
    (idempotente). As tabelas servicos/itens_servico NÃO são apagadas:
    ficam como backup invisível (sem quebrar o reuso de IDs existente).
    """
    if os.path.exists(SERVICOS_FILE):
        return False
    try:
        rows = db_query(
            "SELECT id, nome, data_servico, criado_em FROM servicos "
            "WHERE ativo = 1 ORDER BY id")
    except Exception:
        return False
    if not rows:
        return False
    dados = {"servicos": [], "_proximo_id_servico": 1, "_proximo_id_item": 1}
    for r in rows:
        sid = r["id"]
        try:
            itens = db_query(
                "SELECT id, tipo, referencia_id, titulo_custom, letra_snapshot, "
                "duracao_estimada_segundos FROM itens_servico WHERE servico_id = ? "
                "ORDER BY ordem", (sid,))
        except Exception:
            itens = []
        novos_itens = []
        for it in itens or []:
            novos_itens.append({
                "id": it.get("id"),
                "tipo": it.get("tipo") or "slide",
                "referencia_id": it.get("referencia_id"),
                "titulo_custom": it.get("titulo_custom") or "",
                "letra_snapshot": it.get("letra_snapshot") or "",
                "duracao_estimada_segundos": it.get("duracao_estimada_segundos") or 0,
            })
            dados["_proximo_id_item"] = max(
                dados["_proximo_id_item"], (it.get("id") or 0) + 1)
        dados["servicos"].append({
            "id": sid,
            "nome": r["nome"],
            "data_servico": r.get("data_servico"),
            "criado_em": r.get("criado_em")
                         or datetime.now().isoformat(timespec="seconds"),
            "itens": novos_itens,
        })
        dados["_proximo_id_servico"] = max(dados["_proximo_id_servico"], sid + 1)
    if _salvar_servicos_json(dados):
        log.info(f"✅ Ordens de serviço migradas do banco para {SERVICOS_FILE}")
        return True
    return False


# Ponteiro de execução por serviço (janela "Ordem de Serviço"): cada clique
# em "Executar Serviço" reproduz APENAS o próximo item da lista e para.
# Chave = id do serviço (ou nome como fallback). Valor = índice do item
# que deve ser reproduzido no próximo clique.
_SERVICO_PROXIMO_ITEM: dict = {}

# Item que está em reprodução agora (chave = id/nome do serviço). Usado para
# marcar como reproduzido só quando ele termina (fim da mídia) ou quando o
# próximo item começa (slides que ficam no telão).
_SERVICO_ITEM_REPRODUZINDO: dict = {}


def _analisar_faixa_versiculos(texto: str) -> tuple:
    """Interpreta o campo "Versículo" do editor de item da Ordem de Serviço.

    Aceita três formas:
      - vazio  → capítulo inteiro (v_ini/v_fim = None)
      - "5"    → um versículo
      - "1-7"  → faixa inclusiva (permite espaços: "1 - 7")

    Retorna (ok, msg_erro, v_ini, v_fim).
    """
    bruto = (texto or "").strip()
    if not bruto:
        return (True, "", None, None)
    if bruto.isdigit():
        v = int(bruto)
        if v < 1:
            return (False, "O versículo deve ser maior que zero.", None, None)
        return (True, "", v, v)
    partes = [p.strip() for p in bruto.split("-")]
    if len(partes) != 2 or not (partes[0].isdigit() and partes[1].isdigit()):
        return (False,
                "O versículo deve ser um número (\"5\"), uma faixa "
                "(\"1-7\") ou vazio para o capítulo inteiro.",
                None, None)
    ini, fim = int(partes[0]), int(partes[1])
    if ini < 1 or fim < 1:
        return (False, "O versículo deve ser maior que zero.", None, None)
    if ini > fim:
        return (False,
                f"A faixa está invertida: \"{ini}-{fim}\". "
                "Escreva do menor para o maior (ex.: \"1-7\").",
                None, None)
    return (True, "", ini, fim)


def _faixa_versiculo_item(item: dict) -> str:
    """Texto do campo "Versículo" de um item já salvo (ex.: "1-7").

    Devolve "" quando o item não tem faixa guardada — ou seja, quando é um
    versículo único ou o capítulo inteiro (que continuam em um slide só).
    """
    pares = item.get("versiculos")
    if not isinstance(pares, list) or len(pares) < 2:
        return ""
    numeros = []
    for par in pares:
        if isinstance(par, (list, tuple)) and par:
            try:
                numeros.append(int(par[0]))
            except (TypeError, ValueError):
                continue
    if len(numeros) < 2:
        return ""
    ini, fim = numeros[0], numeros[-1]
    if ini == fim:
        return str(ini)
    return f"{ini}-{fim}"


def _slides_versiculo_item(item: dict) -> list[tuple]:
    """Slides de projeção de um item do tipo "versiculo".

    Item com faixa (campo "1-7") vira um slide por versículo, navegável com
    ◀/▶ no telão. Item de versículo único ou de capítulo inteiro — inclusive
    os já salvos por versões anteriores — continua em um slide só, com o
    texto do snapshot, exatamente como antes.
    """
    letra = (item.get('letra_snapshot') or '').strip()
    titulo = (item.get('titulo_custom') or '').strip()
    pares = item.get("versiculos")
    if isinstance(pares, list) and len(pares) > 1:
        # O título gerado traz a faixa ("João 3:1-7"); cada slide mostra o
        # versículo específico ("João 3:1"). Título digitado à mão pelo
        # operador não tem faixa: mostramos o número entre parênteses.
        faixa_titulo = re.match(r"^(.*?):\d+\s*-\s*\d+$", titulo)
        slides = []
        for par in pares:
            if not isinstance(par, (list, tuple)) or len(par) < 2:
                continue
            try:
                numero = int(par[0])
            except (TypeError, ValueError):
                continue
            texto = (par[1] or "").strip()
            if not texto:
                continue
            if faixa_titulo:
                ref = f"{faixa_titulo.group(1)}:{numero}"
            elif titulo:
                ref = f"{titulo} ({numero})"
            else:
                ref = str(numero)
            slides.append((texto, ref))
        if slides:
            return slides
    return [(letra, titulo)]


def _formatar_duracao_segundos(segundos: float | int | None) -> str:
    """Formata segundos como ``m:ss`` ou ``h:mm:ss`` (``—`` se inválido).

    Usado na coluna "Duração" da Ordem de Serviço e na contagem regressiva
    durante a reprodução.
    """
    try:
        total = int(round(float(segundos)))
    except (TypeError, ValueError):
        return "—"
    if total < 0:
        total = 0
    horas, resto = divmod(total, 3600)
    minutos, seg = divmod(resto, 60)
    if horas:
        return f"{horas}:{minutos:02d}:{seg:02d}"
    return f"{minutos}:{seg:02d}"


def _extrair_texto_pdf(caminho: str) -> str | None:
    """Extrai o texto de um PDF usando pypdf (com fallback para pdftotext).

    Retorna string de texto (páginas separadas por linha em branco) ou None
    se o PDF não tiver texto extraível (ex.: só imagens).
    """
    try:
        from pypdf import PdfReader
        leitor = PdfReader(caminho)
        paginas: list[str] = []
        for pagina in leitor.pages:
            texto = (pagina.extract_text() or "").strip()
            if texto:
                paginas.append(texto)
        if paginas:
            return "\n\n".join(paginas)
    except Exception as e:
        log.warning(f"⚠️ pypdf falhou ao ler {caminho}: {e}")

    try:
        resultado = subprocess.run(
            ["pdftotext", "-layout", caminho, "-"],
            capture_output=True, text=True, timeout=30)
        if resultado.returncode == 0 and resultado.stdout.strip():
            return resultado.stdout.strip()
    except (OSError, subprocess.SubprocessError) as e:
        log.warning(f"⚠️ pdftotext falhou ao ler {caminho}: {e}")
    return None

