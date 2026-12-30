"""Verifier — checks every numeric value the agent cites against the real,
server-side tool result it claims to come from.

Citing a source (submit_final_answer.cited_values) is always required —
that's just a provenance contract. `VERIFY_NUMBERS_ENABLED` (read once,
module-level cache) controls whether that citation is actually CHECKED
against `state["tool_call_results"]`, or passed through unverified.

Compares by VALUE, never by id: neither provider this project uses reliably
echoes back the exact `tool_call_id` when asked to cite a source (confirmed
live — one model wrote a descriptive string instead of a real id). So the
lookup never stops at the cited `source_tool_call_id`: it tries that id
first, then falls back to searching the value across the WHOLE conversation's
tool results — a wrong or invented id should never make a genuine value
look unverifiable just because it lives under a different id.

Auto-correction only applies when the source has one unambiguous primary
value (a scalar `run_analysis.output`, or a bundle with a single non-null
value) — a multi-value series has no single defensible "correction", so it's
marked divergent instead; report.py decides how to phrase that to the user.
Grounding (RAG citation matching) is out of scope — not implemented yet.
"""

import json
import logging
import math
import os
import re
import time
import unicodedata
from collections import Counter

from src.agents import grounding, value_refs
from src.models.contracts import (
    GroundingReport,
    RankedChunk,
    SentenceGrounding,
    VerificationReport,
)
from src.models.state import ESGQueryState
from src.tools import numeros, resolution, sandbox

logger = logging.getLogger(__name__)

_FLOAT_TOLERANCE = 1e-6

_verify_enabled: bool | None = None


def _is_prose_check_enabled() -> bool:
    """Whether prose mode checks that each written number has a source (ADR 406, 458).

    On in production. The evaluation turns it off for the conditions defined as
    "no verification" (C1 and C2 of H1): without this switch they would still
    refuse unsourced numbers, and C2 vs C3 would compare two verifiers."""
    return os.environ.get("PROSE_CHECK_ENABLED", "true").strip().lower() in {"1", "true", "yes"}


def _is_verification_enabled() -> bool:
    global _verify_enabled
    if _verify_enabled is None:
        _verify_enabled = os.environ.get("VERIFY_NUMBERS_ENABLED", "true").strip().lower() in {
            "1",
            "true",
            "yes",
        }
    return _verify_enabled


def _matches(claimed: float, addressed: float) -> bool:
    return abs(claimed - addressed) <= _FLOAT_TOLERANCE


def _is_rounding(claimed: float, addressed: float) -> bool:
    """O valor declarado é um ARREDONDAMENTO do endereçado?

    É a distinção que separa um desvio benigno de um material, e não precisa de
    limiar nenhum calibrado. O modelo escreve `{vN}` e o servidor insere o valor
    endereçado, por isso o número na resposta está sempre certo — o que o desvio
    diz é que o modelo *queria* outro número, e a pergunta é se a frase que ele
    escreveu continua verdadeira com o número que o servidor inseriu.

    Se escreveu 36.2 e a morada dá 36.155, a frase aguenta: o que ele quis dizer
    e o que lá está são a mesma quantidade com precisão diferente. Se escreveu
    57136 e a morada dá 2023, não são a mesma quantidade — e a frase à volta foi
    redigida para a outra (foi este o caso observado ao vivo, ADR 169).

    Um erro de ESCALA (384.9 contra 384935.7, Mt contra kt) não é
    arredondamento, e deliberadamente: a unidade que o modelo escreveu na prosa
    foi escolhida para o número dele.

    LIMITE conhecido: em precisão inteira a regra é permissiva. O valor chega
    como float, onde `12` e `12.0` são indistinguíveis, pelo que 11.6 conta como
    arredondamento de 12 — 3.4% de diferença. Aceitável porque o critério é "a
    frase aguenta?", e "foi 11.6" continua verdadeiro; e a diferença relativa
    fica registada em todos os casos, para o limite poder ser revisto com dados
    em vez de com um limiar escolhido agora.
    """
    if addressed == 0:
        return abs(claimed) <= _FLOAT_TOLERANCE
    # A precisão do próprio valor declarado: quantas casas decimais tem.
    texto = f"{claimed:.10f}".rstrip("0")
    casas = len(texto.split(".")[1]) if "." in texto else 0
    return round(addressed, casas) == round(claimed, casas)


def _relative_difference(claimed: float, addressed: float) -> float:
    """Guardada mesmo quando o desvio é benigno: a contagem sem a magnitude foi
    o que impediu, uma vez, escolher um limiar a partir de dados reais — 820
    turnos, sete desvios, e nenhuma quantidade registada (ADR 169)."""
    if addressed == 0:
        return abs(claimed)
    return abs(claimed - addressed) / abs(addressed)


def _empty_report(*, enabled: bool, checked_count: int = 0) -> VerificationReport:
    return VerificationReport(
        enabled=enabled,
        checked_count=checked_count,
        verified_count=0,
    )


# Campos que o modelo pode citar e que NÃO são números. O valor sai do
# resultado da ferramenta, tal como um número sai — a regra é a mesma, só
# muda o que se lê do ponto de dados (ADR 149).
#
# Cada entrada leva as CHAVES candidatas, por ordem, porque a mesma coisa tem
# nomes diferentes em resultados diferentes: um `fetch_*` devolve
# `indicator_name` e o `explain_indicator` devolve `name`. Era esta a metade que
# faltava à ADR 141 — os marcadores que sobravam em respostas explicativas não
# eram citações a faltar, eram endereços para o `explain_indicator` que o
# verificador não sabia ler (ADR 179).
#
# A prosa longa do catálogo entra também, e a primeira versão disto deixava-a
# fora com o argumento de que um `{vN}` marca um valor dentro de uma frase e não
# três parágrafos. A medição desmentiu o argumento: o modelo cita
# `long_definition` de qualquer maneira — campo que nem estava no `enum`, ele
# inventou-o — e o resultado de o recusar eram TRÊS marcadores por preencher no
# texto final, que é o defeito que a ADR 141 reportou. Entre uma definição longa
# lida do catálogo e um `{v1}` cru, a definição é melhor para quem lê e é
# igualmente verificada. O comprimento é uma escolha de redação do modelo; a
# proveniência é o que este módulo garante.
_TEXT_FIELDS: dict[str, tuple[str, ...]] = {
    "indicator_code": ("indicator_code",),
    "indicator_name": ("indicator_name", "name"),
    "name": ("indicator_name", "name"),
    # Atributos do catálogo, todos do `explain_indicator`.
    "unit": ("unit",),
    "periodicity": ("periodicity",),
    "aggregation_method": ("aggregation_method",),
    "source_organization": ("source_organization",),
    "source_note": ("source_note",),
    "long_definition": ("long_definition",),
    "development_relevance": ("development_relevance",),
    "limitations_and_exceptions": ("limitations_and_exceptions",),
    "statistical_methodology": ("statistical_methodology",),
    "other_notes": ("other_notes",),
}


def _text_attribute(
    results: dict, cited: dict, atributo: tuple[str, ...]
) -> tuple[str | None, str | None]:
    """(id do resultado, atributo) para a citação, ou (None, None).

    Procura primeiro pelo `source_tool_call_id`. Se esse id não existir — o
    modelo inventa ids descritivos com frequência conhecida (ADR 116) —
    procura um resultado do MESMO indicador, que é a morada semântica. É o
    mesmo princípio do `resolve_across`: a morada é a chave, o id é uma
    pista."""

    def _ler(resultado) -> str | None:
        if not isinstance(resultado, dict) or resultado.get("error"):
            return None
        for chave in atributo:
            valor = resultado.get(chave)
            if isinstance(valor, str) and valor:
                return valor
        return None

    source_id = cited.get("source_tool_call_id")
    texto = _ler(results.get(source_id)) if source_id else None
    if texto is not None:
        return source_id, texto

    codigo = cited.get("indicator_code")
    if codigo:
        for tool_call_id, resultado in results.items():
            if isinstance(resultado, dict) and resultado.get("indicator_code") == codigo:
                texto = _ler(resultado)
                if texto is not None:
                    return tool_call_id, texto
        return None, None

    # Sem indicador na morada: só se aceita quando o turno inteiro não deixa
    # dúvida — um valor distinto para este atributo entre todos os
    # resultados. Com dois indicadores em jogo é ambíguo, e ambíguo é
    # lacuna, nunca um palpite (ADR 149).
    candidatos = {}
    for tool_call_id, resultado in results.items():
        texto = _ler(resultado)
        if texto is not None:
            candidatos.setdefault(texto, tool_call_id)
    if len(candidatos) == 1:
        texto, tool_call_id = next(iter(candidatos.items()))
        return tool_call_id, texto
    return None, None


# --------------------------------------------------------------------------
# Coleções: um marcador que vale por uma LISTA (ADR 180)
# --------------------------------------------------------------------------

# Medido (ADR 179): perguntado que grupos de países consegue analisar, o modelo
# escreve um `{v1}` onde devia estar a lista e cita a contagem — e a resposta sai
# "os grupos disponíveis e os seus códigos: 14". Não foi teimosia do modelo: o
# mecanismo dos marcadores transporta UM número, e uma lista não é um número.
# Tentar ensiná-lo por prompt a escrever ali texto normal resolve o sintoma e
# perde a garantia: os nomes passariam a ser escritos por ele.
#
# A saída é a mesma que os sistemas de data-to-text usam há muito e que a
# "generative UI" redescobriu: o modelo emite uma REFERÊNCIA e quem renderiza é
# quem tem os dados. O `{vN}` já é um slot escalar; isto é o slot de coleção. O
# modelo nomeia o resultado e a coleção, o servidor escreve os nomes — e um nome
# inventado deixa de ter canal, exactamente como um número inventado.
#
# Lista fechada, como a dos escalares: cada entrada é (chave no resultado,
# renderizador). Uma coleção que não esteja aqui não se cita.


def _render_regions(colecao: object, locale: str | None) -> str | None:
    """ "Nome (CÓDIGO)" por região, na língua da resposta quando existe."""
    if not isinstance(colecao, list) or not colecao:
        return None
    em_pt = (locale or "").lower().startswith("pt")
    rotulos = []
    for regiao in colecao:
        if not isinstance(regiao, dict):
            return None
        nome = (regiao.get("name_pt") if em_pt else None) or regiao.get("name")
        codigo = regiao.get("code")
        if not nome or not codigo:
            return None
        rotulos.append(f"{nome} ({codigo})")
    return ", ".join(rotulos)


def _render_members(colecao: object, locale: str | None) -> str | None:
    """Os nomes dos membros, já localizados pela ferramenta. Ordenados pelo
    nome: a ordem das chaves de um dicionário não é informação."""
    if not isinstance(colecao, dict) or not colecao:
        return None
    nomes = [nome for nome in colecao.values() if isinstance(nome, str) and nome]
    if len(nomes) != len(colecao):
        return None
    return ", ".join(sorted(nomes))


def _render_indicator_names(colecao: object, locale: str | None) -> str | None:
    """ "Nome (CÓDIGO)" por indicador. O código entra porque é accionável — quem
    lê pode voltar a usá-lo numa pergunta seguinte."""
    if not isinstance(colecao, dict) or not colecao:
        return None
    rotulos = []
    for codigo, nome in colecao.items():
        if not isinstance(nome, str) or not nome:
            return None
        rotulos.append(f"{nome} ({codigo})")
    return ", ".join(sorted(rotulos))


def _render_topics(colecao: object, locale: str | None) -> str | None:
    """Os temas do catálogo, na ordem em que o catálogo os dá.

    Sem ordenar, ao contrário dos dicionários: aqui a ordem É da fonte, e
    reordenar seria reescrever."""
    if not isinstance(colecao, list) or not colecao:
        return None
    temas = [t for t in colecao if isinstance(t, str) and t]
    if len(temas) != len(colecao):
        return None
    return ", ".join(temas)


def _render_coverage(colecao: object, locale: str | None) -> str | None:
    """ "CÓDIGO (primeiro–último)" por indicador, e "CÓDIGO (—)" sem dados.

    Sem uma única palavra, de propósito: este módulo lê valores, não escreve
    prosa, e inventar aqui "anos"/"years" seria pôr texto localizável num sítio
    que não tem o catálogo de traduções — nem deve ter."""
    if not isinstance(colecao, dict) or not colecao:
        return None
    rotulos = []
    for codigo, entrada in sorted(colecao.items()):
        if not isinstance(entrada, dict):
            return None
        if entrada.get("has_data"):
            primeiro = entrada.get("earliest_year_with_data")
            ultimo = entrada.get("latest_year_with_data")
            if primeiro is None or ultimo is None:
                return None
            rotulos.append(f"{codigo} ({primeiro}–{ultimo})")
        else:
            rotulos.append(f"{codigo} (—)")
    return ", ".join(rotulos)


def _render_codes(colecao: object, locale: str | None) -> str | None:
    """Uma lista de códigos, ordenada. Vazia é lacuna, não frase vazia: "os
    indicadores sem dados são ___" com nada lá dentro não é uma resposta."""
    if not isinstance(colecao, list) or not colecao:
        return None
    codigos = [c for c in colecao if isinstance(c, str) and c]
    if len(codigos) != len(colecao):
        return None
    return ", ".join(sorted(codigos))


def _render_series(colecao: object, locale: str | None) -> str | None:
    """ "Nome (primeiro–último)" por indicador, na ordem da fonte (ADR 385).

    A resposta a "qual tem a série mais longa?" — com os empates todos —
    escrita pelo servidor a partir do `compare_indicator_coverage`."""
    if not isinstance(colecao, list) or not colecao:
        return None
    rotulos = []
    for entrada in colecao:
        if not isinstance(entrada, dict):
            return None
        nome = entrada.get("indicator_name") or entrada.get("indicator_code")
        primeiro, ultimo = entrada.get("first_year"), entrada.get("last_year")
        if not nome or primeiro is None or ultimo is None:
            return None
        rotulos.append(f"{nome} ({primeiro}–{ultimo})")
    return "; ".join(rotulos)


_COLLECTION_FIELDS: dict[str, tuple[str, object]] = {
    "regions": ("regions", _render_regions),
    "members": ("members", _render_members),
    # A terceira enumeração, e a que faltava quando escrevi que a ADR 180 estava
    # fechada: perguntado que indicadores tem para um país, o modelo escrevia a
    # lista de cabeça — `answered_without_values`, zero citações, nomes do
    # modelo. Mesma classe de defeito, mesma correção.
    # A lista dos que TÊM dados, quando o resultado a traz (ADR 385); senão, os
    # nomes (o `compare_indicator_coverage` não a tem).
    "indicator_names": (("indicators_with_data", "indicator_names"), _render_indicator_names),
    # As duas que ficaram de fora quando dei a ADR 180 por fechada, e que
    # existem: o modelo enumera temas e enumera cobertura por indicador, e sem
    # isto escrevia ambos de cabeça.
    "topics": ("topics", _render_topics),
    "coverage": ("coverage", _render_coverage),
    "indicators_without_data": ("indicators_without_data", _render_codes),
    "most_recent": ("most_recent", _render_series),
    "longest_series": ("longest_series", _render_series),
    "earliest_start": ("earliest_start", _render_series),
}


def _collection_text(
    results: dict, cited: dict, campo: str, locale: str | None
) -> tuple[str | None, str | None]:
    """(id do resultado, lista renderizada) para a citação, ou (None, None).

    Mesma disciplina de morada do `_text_attribute`: o id nomeado primeiro, e se
    não servir, o único resultado do turno que tem essa coleção. Dois candidatos
    com listas diferentes são lacuna, nunca um palpite."""
    chave, renderizador = _COLLECTION_FIELDS[campo]

    chaves = chave if isinstance(chave, tuple) else (chave,)

    def _ler(resultado) -> str | None:
        if not isinstance(resultado, dict) or resultado.get("error"):
            return None
        presente = next((k for k in chaves if k in resultado), chaves[-1])
        return renderizador(resultado.get(presente), locale)

    nomeado = cited.get("source_tool_call_id")
    if nomeado and (texto := _ler(results.get(nomeado))) is not None:
        return nomeado, texto

    candidatos: dict[str, str] = {}
    for tool_call_id, resultado in results.items():
        if (texto := _ler(resultado)) is not None:
            candidatos.setdefault(texto, tool_call_id)
    if len(candidatos) == 1:
        texto, tool_call_id = next(iter(candidatos.items()))
        return tool_call_id, texto
    return None, None


def _declared_number(value) -> float | None:
    """O `value` que o modelo declarou, como número — ou None se não for um.

    O esquema da ferramenta diz `type: "number"`, mas um esquema não é uma
    validação: o valor chega no JSON dos argumentos do modelo e já chegou como
    texto ("2023"), o que fazia `abs(claimed - addressed)` levantar TypeError e
    derrubar o turno inteiro (ADR 183). Um número em texto é a mesma
    quantidade; o que não se converte não é uma citação verificável.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return float(value)
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _year_as_number(year) -> float | None:
    """O ano da morada como número, ou None se não houver ano utilizável."""
    if year is None:
        return None
    try:
        return float(str(year).strip())
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# O país que a FRASE nomeia (ADR 170)
# --------------------------------------------------------------------------


def _countries_in_turn(tool_call_results: dict) -> set[str]:
    """Os países que aparecem nos resultados deste turno.

    Poucos, sempre: é o conjunto que se procura na frase, e procurar só estes
    evita ter de extrair entidades de texto livre. O que não está nos
    resultados não pode ser endereçado, logo não interessa aqui."""
    codigos: set[str] = set()
    for resultado in tool_call_results.values():
        if not isinstance(resultado, dict):
            continue
        for bundle in resultado.get("bundles") or []:
            if codigo := bundle.get("country_code"):
                codigos.add(codigo)
        valores = resultado.get("values")
        if isinstance(valores, dict):
            codigos.update(k for k, v in valores.items() if not isinstance(v, dict) and len(k) == 3)
    return codigos


def _sem_acentos(texto: str) -> str:
    """O texto sem diacríticos, para comparar nomes de país.

    Os nomes localizados vinham em português do BRASIL — "Polônia", "Vietnã" — e o
    sistema responde em português europeu: "Polónia", "Vietname" (desde a ADR
    334, "pt" dá os nomes europeus; os acentos continuam a variar entre línguas). A comparação
    por substring falhava em silêncio, e com ela a reparação de país da ADR 170 e
    a verificação da ADR 190: nenhuma das duas via Portugal numa resposta em pt
    (ADR 201). Sem acentos, "Polonia" casa com "Polonia" e "Vietna" é substring
    de "vietname".

    Serve todas as línguas com variantes ortográficas acentuadas, não só o
    português — é mais barato e mais geral do que manter listas de variantes."""
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


def _countries_named_in(frase: str, candidatos: set[str], locale: str | None) -> set[str]:
    """Os países que esta frase nomeia, dos que existem nos resultados do turno.

    Os nomes mais LONGOS primeiro, consumindo o que casa: há nomes de país que
    são substring de outros — 'Niger' em 'Nigeria', 'Sudan' em 'South Sudan',
    'Guinea' em 'Equatorial Guinea', 'Guinea-Bissau' e 'Papua New Guinea'. Sem
    consumir, uma frase que nomeia só a Nigéria contava dois países num turno que
    também buscou o Níger, e isso é um aviso falso (ADR 190).

    Extraído de `_country_named_in_sentence`, que decidia o mesmo e devolvia um
    só — a verificação nova precisa de saber QUANTOS são, e a correção do
    aninhamento serve as duas."""
    from src.tools import resolution

    frase = _sem_acentos((frase or "").lower())
    if not frase:
        return set()
    pares: list[tuple[str, str]] = []
    for codigo in candidatos:
        nomes = {resolution.localized_country_name(codigo, locale).lower()}
        if locale != "en":
            nomes.add(resolution.localized_country_name(codigo, "en").lower())
        pares.extend((_sem_acentos(nome), codigo) for nome in nomes if nome)
    pares.sort(key=lambda par: len(par[0]), reverse=True)

    restante = frase
    nomeados = set()
    for nome, codigo in pares:
        if nome in restante:
            nomeados.add(codigo)
            # Mascarado com espaços e não removido: preserva as posições, que é o
            # que impede 'niger' de casar dentro do 'nigeria' já contado.
            restante = restante.replace(nome, " " * len(nome))
    # E sem espaços nem hífens, para o que ficou por casar (ADR 332): o Banco
    # Mundial escreve "Viet Nam", e o nome localizado é "Vietnam" — medido no
    # M-07, a frase "Polónia {v1} e Viet Nam {v2}" contava UM país.
    compacto = re.sub(r"[\s\-]+", "", restante)
    for nome, codigo in pares:
        if codigo not in nomeados and len(nome) >= 5 and re.sub(r"[\s\-]+", "", nome) in compacto:
            nomeados.add(codigo)
    return nomeados


def _citacoes_que_governam_o_texto(cited_values: list[dict], answer: str) -> int:
    """Quantas citações VERIFICADAS têm o seu marcador no texto final.

    O `verified_count` conta citações que RESOLVERAM contra a fonte, não
    citações que escrevam algo na resposta — e a diferença não é teórica.
    Medido no M-09: `checked_count=2, verified_count=1` numa resposta onde
    nenhuma citação escreve uma palavra. O modelo lê "Annual" do catálogo,
    cita-o, e depois escreve "anual" em prosa; a citação resolve, o contador
    sobe, e o texto não tem marcador nenhum dela. É a citação DECORATIVA.

    Para valores numéricos a diferença é pequena, porque o `placeholder_retry`
    obriga o marcador a existir (ADR 205/211). Para atributos de TEXTO não há
    guarda equivalente, e aí o contador infla.

    Esta deteção é o ESPELHO exacto desse retry: ele encontra "marcador no texto
    sem citação", isto encontra "citação sem marcador no texto". Mesma pergunta,
    lida do outro lado, e com o mesmo regex — `value_refs.MARCADOR_NA_RESPOSTA`
    é a definição única que o ADR 240 criou depois de haver quatro divergentes.

    SEGUNDO contador e não uma redefinição do primeiro: mudar o significado do
    `verified_count` rompia a continuidade com o que já foi medido. A tese
    reporta os dois, e a diferença entre eles é ela mesma informação — "1 e 0"
    diz o que se passou no M-09 melhor do que qualquer um dos números sozinho.
    """
    nomes = set(value_refs.MARCADOR_NA_RESPOSTA.findall(answer or ""))
    return sum(
        1
        for c in cited_values
        if c.get("verified") and c.get("placeholder") and c["placeholder"] in nomes
    )


def _partes_lidas_da_morada(state: ESGQueryState, cited_values: list[dict]) -> list[dict]:
    """Sem verificação, as PARTES de um marcador continuam a ler-se da morada (ADR 391).

    Uma parte ({v1:year}, {v1:country}, {v1:indicator}) é uma cópia que o servidor
    cria a partir do pai, com o valor declarado do pai: não afirma nada seu. Quem
    lhe punha o ano era o verificador, e com ele desligado o texto saía "71.288
    anos em 71.288" — medido na Fase 7, 97 de 97 citações de ano estragadas eram
    partes. Mostrar uma parte é apresentação, não verificação: as citações do
    MODELO continuam tal como ele as declarou."""
    resultados = state.get("tool_call_results") or {}
    lidas: list[dict] = []
    for cited in cited_values:
        if not cited.get("e_parte"):
            lidas.append(cited)
            continue
        campo = cited.get("field") or "value"
        valor: object = None
        if campo == "year":
            valor = _year_as_number(cited.get("year"))
            if valor is None:
                valor = _ano_dos_inputs(resultados.get(cited.get("source_tool_call_id")))
        elif campo == "country_name" and cited.get("country_code"):
            valor = resolution.localized_country_name(cited["country_code"], state.get("locale"))
        elif campo in _TEXT_FIELDS:
            valor = _text_attribute(resultados, cited, _TEXT_FIELDS[campo])[1]
        else:
            valor = value_refs.resolve_across(resultados, cited)[1]
        lidas.append(cited if valor is None else {**cited, "value": valor})
    return lidas


def _ano_dos_inputs(resultado: object) -> float | None:
    """O ano comum a todos os inputs de um cálculo, ou None (ADR 312)."""
    if not isinstance(resultado, dict):
        return None
    anos = {
        _year_as_number(e.get("year"))
        for e in (resultado.get("inputs_used") or [])
        if isinstance(e, dict)
    }
    return anos.pop() if len(anos) == 1 and None not in anos else None


# Um número tal como um relatório o escreve: "3.81 million", "US$749 million",
# "1,200,000", "13 percent", "45%". A escala só em inglês porque os excertos são
# dos relatórios do Banco Mundial, todos em inglês.
_NUMERO_DO_EXCERTO = re.compile(
    r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(trillion|billion|million|thousand)?",
    re.IGNORECASE,
)
_ESCALAS = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}


def _numeros_do_excerto(texto: str) -> list[float]:
    """Cada número do texto, com e sem a escala que o acompanha: "3.81 million"
    dá 3810000 e 3.81, porque o modelo tanto escreve "{v1} pessoas" como
    "{v1} milhões de pessoas"."""
    numeros: list[float] = []
    for corpo, escala in _NUMERO_DO_EXCERTO.findall(texto or ""):
        base = float(corpo.replace(",", ""))
        numeros.append(base)
        if escala:
            numeros.append(base * _ESCALAS[escala.lower()])
    return numeros


def _do_excerto(cited: dict, results: dict) -> dict | None:
    """O resultado de PESQUISA DE DOCUMENTOS para onde a citação aponta, se o
    número declarado estiver escrito num dos seus excertos (ADR 358).

    Só os excertos dessa chamada, nunca os números do turno inteiro: procurar o
    declarado em todo o lado abençoava uma fabricação que coincidisse com
    qualquer número (ADR 107)."""
    resultado = results.get(cited.get("source_tool_call_id") or "")
    if not isinstance(resultado, dict) or "excerpts" not in resultado:
        return None
    declarado = _declared_number(cited.get("value"))
    if declarado is None:
        return None
    for excerto in resultado.get("excerpts") or []:
        if any(
            math.isclose(declarado, n, rel_tol=1e-9, abs_tol=1e-9)
            for n in _numeros_do_excerto(excerto.get("text", ""))
        ):
            return excerto
    return None


def will_resolve(cited: dict, results: dict) -> bool:
    """O servidor vai conseguir preencher este marcador?

    Uma ÚNICA fonte de verdade para a pergunta, usada por dois sítios com
    propósitos diferentes: aqui, a seguir, para substituir o valor; e no
    `orchestrator`, ANTES de encaminhar, para recusar uma resposta cujo marcador
    ficaria vazio (ADR 211).

    A razão de existir: o guarda do orquestrador procurava a flag `unresolved`,
    que é escrita POR ESTA função mais abaixo — depois do encaminhamento. No
    momento em que o guarda decide, a flag ainda não existe, pelo que metade da
    ADR 205 era código morto. Disparou zero vezes em mais de cem corridas.

    Os três ramos são os mesmos da verificação, pela mesma ordem: atributo de
    coleção, atributo de texto, e morada numérica.
    """
    if cited.get("ano_do_modelo"):
        # Um ano como citação própria (ADR 395): só entra como parte, {v1:year}.
        return False
    campo = cited.get("field") or ""
    if campo == "country_name":
        return cited.get("country_code") in _countries_in_turn(results)
    if campo in _COLLECTION_FIELDS:
        _, lista = _collection_text(results, cited, campo, None)
        return lista is not None
    atributo = _TEXT_FIELDS.get(campo)
    if atributo is not None:
        _, texto = _text_attribute(results, cited, atributo)
        return texto is not None
    if _declared_number(cited.get("value")) is None:
        return False
    if _do_excerto(cited, results) is not None:
        return True
    addressed_id, addressed = value_refs.resolve_across(results, cited)
    if cited.get("field") == "year":
        # Um ano tem de existir na morada ou nos inputs do cálculo (ADR 394,
        # HD2-09); senão o orquestrador devolve a resposta ao modelo.
        return _ano_da_morada(cited, results, addressed_id) is not None
    return addressed is not None


def _ano_da_morada(cited: dict, results: dict, addressed_id: str | None) -> float | None:
    """O ano da citação, ou o dos inputs de um cálculo (ADR 312); None se não há."""
    ano = _year_as_number(cited.get("year"))
    if ano is None and addressed_id is not None:
        ano = _ano_dos_inputs(results.get(addressed_id))
    return ano


async def run(state: ESGQueryState) -> ESGQueryState:
    """Confere a resposta, serve os valores e, a seguir, a fundamentação (4.5).

    Primeiro as conferências determinísticas (ADR 396): se a resposta falha uma,
    volta ao modelo pelo nó da recusa e nada mais corre, nem o juiz nem a
    fundamentação, que são chamadas ao LLM. Desligado (`VERIFY_NUMBERS_ENABLED`),
    o verificador não confere nem devolve: é a condição "sem verificador" da H1c.

    A fundamentação vem no fim e neste nó porque pontua a prosa DO MODELO: o
    `report` ainda não acrescentou as suas notas determinísticas nem preencheu os
    marcadores, e pontuar texto nosso contra os documentos mediria a nossa
    redação, não a resposta."""
    if _is_verification_enabled():
        from src.agents import orchestrator

        recusa = orchestrator.recusa_da_submissao(state)
        if recusa is not None:
            logger.info(
                "verifier_sends_the_answer_back",
                extra={"trace_id": state["trace_id"], "refusal": recusa},
            )
            return {**state, "recusa_pendente": recusa}
    verificado = await _verify_numbers(state)
    if not _is_verification_enabled():
        from src.agents import orchestrator

        # Prose mode: a number no tool explains goes back to the model, before the
        # judge or anything else that calls a model (ADR 458).
        if orchestrator._should_demand_sources_for_numbers(verificado):
            logger.info(
                "verifier_sends_the_answer_back",
                extra={"trace_id": state["trace_id"], "refusal": "unsourced_number_retry"},
            )
            return {
                **state,
                "verification": verificado["verification"],
                "recusa_pendente": "unsourced_number_retry",
            }
    # Só o que os excertos sustentam sai (ADR 373), antes da fundamentação,
    # que pontua a prosa final.
    verificado = await _check_sentences(verificado)
    from src.agents import orchestrator

    if orchestrator.should_withdraw_the_passages(verificado):
        # The answer goes back whole, not with the sentences the judge left (ADR 471).
        return {
            **verificado,
            "final_answer": state["final_answer"],
            "recusa_pendente": "uncovered_retry",
        }
    verificado = _reconferir_depois_do_juiz(verificado)
    verificado = await _julgar_numeros_sem_fonte(verificado)
    return {
        **verificado,
        # O juiz já disse de onde vem cada frase (ADR 430); a semelhança por
        # embeddings só quando ele não correu ou falhou.
        "grounding": verificado.get("grounding")
        if (verificado.get("sentence_check") or {}).get("ran")
        and verificado.get("grounding") is not None
        else await _score_grounding(verificado),
        "recusa_pendente": None,
    }


def _com_a_fonte(chunk: dict) -> str:
    """O texto do excerto com o documento à frente, para o juiz ver a quem uma
    frase atribui o que diz (ADR 443): "The CCDR and OECD reviews note…" saía
    sustentado com um só excerto, da OCDE."""
    md = chunk.get("metadata") or {}
    titulo = md.get("title")
    if not titulo:
        return chunk["text"]
    ano = str(md.get("publication_date") or "")[:4]
    return f"[{titulo}" + (f" ({ano})" if ano else "") + f"] {chunk['text']}"


def _reconferir_depois_do_juiz(state: ESGQueryState) -> ESGQueryState:
    """A conferência dos números refeita sobre o texto que o juiz deixou (ADR 443).

    Corria antes do juiz e não era refeita: uso real, o modelo escreveu "20209"
    por "2020 and 2021", o juiz reescreveu a frase e o número desapareceu, e a
    nota ao leitor continuava a mostrá-lo. Quando o juiz julgou TODAS as frases, o
    que ficou ele sustentou — a mesma regra do `_julgar_numeros_sem_fonte`."""
    verificacao = state.get("verification")
    relatorio = state.get("sentence_check") or {}
    if verificacao is None or not verificacao.prose_checked or not relatorio.get("ran"):
        return state
    nova = _conferir_a_prosa(state, checked_count=verificacao.checked_count)
    if relatorio.get("all_sentences") and nova.prose_unsourced:
        nova = nova.model_copy(update={"prose_unsourced": []})
    return {**state, "verification": nova}


_CORPUS_TOOL = "search_esg_documents"
# Um resultado de ferramenta como fonte do juiz: o suficiente para o nome, a
# descrição e as notas do catálogo, sem mandar séries inteiras ao LLM.
_MAX_CARACTERES_POR_RESULTADO = 8000


def _procurou_documentos(state: ESGQueryState) -> bool:
    return any(
        (tool_call.get("function") or {}).get("name") == _CORPUS_TOOL
        for message in state.get("messages") or []
        if message.get("role") == "assistant"
        for tool_call in message.get("tool_calls") or []
    )


def _explicou_um_indicador(state: ESGQueryState) -> bool:
    """O turno leu metadados do catálogo: há um resultado do `explain_indicator`.

    É o caso em que a prosa É a resposta, e não há régua de números que a
    confira. O juiz julga-a toda contra o catálogo (ADR 441, decisão do David)."""
    return any(
        isinstance(resultado, dict) and "undocumented_fields" in resultado
        for resultado in (state.get("tool_call_results") or {}).values()
    )


def _resultados_como_fontes(state: ESGQueryState) -> list[str]:
    """Os resultados das ferramentas deste turno e dos anteriores, como texto para
    o juiz: um seguimento pode repetir o que um turno anterior serviu."""
    resultados = [
        *(state.get("tool_call_results") or {}).values(),
        *(r for turno in state.get("history_call_results") or [] for r in turno.values()),
    ]
    return [
        json.dumps(resultado, ensure_ascii=False, default=str)[:_MAX_CARACTERES_POR_RESULTADO]
        for resultado in resultados
        if resultado
    ]


def _juiz_sobre_ferramentas() -> bool:
    """O juiz julga TODAS as frases fora do RAG, contra os resultados das
    ferramentas (ADR 408). Desligado por omissão até a medição decidir."""
    return os.environ.get("TOOL_RESULTS_JUDGE_ENABLED", "false").strip().lower() in {
        "1",
        "true",
        "yes",
    }


async def _check_sentences(state: ESGQueryState) -> ESGQueryState:
    """Julga as frases da resposta RAG e retira ou reescreve as sem suporte."""
    from src.agents import sentence_check
    from src.tools import audit

    if not sentence_check.sentence_check_enabled() or state.get("final_answer") is None:
        return state
    recebidos = [
        c
        for c in state.get("retrieved_chunks") or []
        if isinstance(c, dict) and not c.get("withheld") and c.get("text")
    ]
    excertos = [_com_a_fonte(c) for c in recebidos]
    so_as_declaradas = False
    das_ferramentas = not excertos
    if excertos:
        # Os resultados das ferramentas também são fontes, DEPOIS dos excertos (os
        # números do juiz continuam a apontar para os documentos). Uso real (ADR
        # 443): "…Portugal in 2021 was 15.44%" vinha da API e não dos relatórios
        # da OCDE, o juiz deu-a como sem suporte e o número confirmado saiu.
        excertos = [*excertos, *_resultados_como_fontes(state)]
    if not excertos:
        # Fora do RAG (ADR 407): quando o modelo declara partes como conhecimento
        # próprio, o juiz decide-as contra os resultados das ferramentas, em vez
        # de a declaração valer por si. Não em Knowledge Mode: aí procurou-se e não
        # havia documentos, e a prosa do modelo é a resposta certa (§5.2).
        #
        # Com o interruptor da ADR 408, julga TODAS as frases, declaradas ou não:
        # medido no X-07, uma conclusão sem base ("a premissa de 400 % é falsa")
        # saiu com o selo de números confirmados, sem o modelo a declarar.
        if _procurou_documentos(state):
            return state
        todas = _juiz_sobre_ferramentas() or _explicou_um_indicador(state)
        if not todas and not state.get("unsupported_parts"):
            return state
        excertos = _resultados_como_fontes(state)
        so_as_declaradas = not todas
        if not excertos:
            return state
    inicio = time.perf_counter()
    texto, relatorio = await sentence_check.verificar(
        state["final_answer"],
        excertos,
        list(state.get("unsupported_parts") or []),
        so_as_declaradas=so_as_declaradas,
    )
    if relatorio.get("ran"):
        logger.info(
            "sentence_check_completed",
            extra={
                "trace_id": state["trace_id"],
                "tool_results_as_sources": das_ferramentas,
                "only_declared": so_as_declaradas,
                "seconds": round(time.perf_counter() - inicio, 2),
                "sentences": relatorio.get("sentences"),
                "removed": len(relatorio["removed"]),
                "rewritten": len(relatorio["rewritten"]),
                "meta_removed": len(relatorio.get("meta_removed") or []),
            },
        )
        await audit.record_event(
            state["trace_id"],
            "sentence_check",
            {
                k: relatorio.get(k)
                for k in (
                    "removed",
                    "rewritten",
                    "meta_removed",
                    "outcomes",
                    "sentences",
                    "labels",
                    "claims",
                    "supported_claims",
                )
            },
        )
    removidas = [
        sentence_check._normalizado(r["sentence"])
        for r in [
            *(relatorio.get("removed") or []),
            # Sustentadas pelo juiz apesar de declaradas: a declaração cai (ADR 386).
            *({"sentence": f} for f in relatorio.get("declared_but_supported") or []),
        ]
    ]
    declaradas = [
        p
        for p in (state.get("unsupported_parts") or [])
        if not (
            isinstance(p, str) and any(sentence_check._normalizado(p) in r for r in removidas if r)
        )
    ]
    if relatorio.get("ran"):
        # O juiz julgou TODAS as frases de texto (ADR 386, decisão do David: o
        # juiz ganha). Uma declaração que casa com uma frase já foi tratada — saiu,
        # ou ficou porque o juiz a sustenta; uma que não casa com nenhuma fala de
        # algo que não chega ao leitor. Medido no HI2-07: o modelo declarou um
        # COMENTÁRIO sobre uma frase ("A afirmação de que '…' é um conselho de
        # política…"), que nunca casava, e a resposta saía "não verificada" com o
        # juiz a sustentar tudo.
        declaradas = []
    if relatorio.get("ran"):
        # Todas as frases passaram pelo juiz, ou só as declaradas (ADR 435).
        relatorio = {**relatorio, "all_sentences": not so_as_declaradas}
    return {
        **state,
        "final_answer": texto,
        # O que saiu do texto já não é "conhecimento próprio por avisar".
        "unsupported_parts": declaradas,
        "sentence_check": relatorio,
        **(
            {"grounding": _fundamentacao_do_juiz(relatorio, recebidos)}
            if relatorio.get("ran") and not das_ferramentas
            else {}
        ),
    }


def _fundamentacao_do_juiz(relatorio: dict, recebidos: list[dict]) -> GroundingReport:
    """A fundamentação de uma resposta RAG dita pelo juiz (ADR 430).

    Antes corria, além do juiz, uma semelhança por embeddings só para escolher o
    excerto de cada frase, que dá a lista de fontes: uma segunda peça a decidir o
    mesmo, que podia discordar do juiz. Agora o excerto de cada frase que fica é
    o que o juiz deu; a semelhança só corre se o juiz falhar."""
    frases = []
    for fonte in relatorio.get("sources") or []:
        n = fonte.get("excerpt")
        chunk = recebidos[n - 1] if isinstance(n, int) and 1 <= n <= len(recebidos) else None
        frases.append(
            SentenceGrounding(
                sentence=fonte["sentence"],
                best_chunk_id=chunk.get("chunk_id") if chunk else None,
            )
        )
    return GroundingReport(
        enabled=True,
        reason="judged",
        sentences=frases,
        chunk_ids=[c.get("chunk_id") for c in recebidos if c.get("chunk_id")],
    )


async def _score_grounding(state: ESGQueryState) -> GroundingReport | None:
    """Um relatório por resposta, ou None quando não há resposta.

    Corre mesmo quando nada foi citado: uma resposta interpretativa pode não
    ter um único número, e é exactamente essa que esta métrica existe para
    julgar. `score_answer` nunca levanta — sem excertos devolve
    `skipped(no_corpus_coverage)`, que é o ramo do Knowledge Mode (ADR 155)."""
    if state.get("final_answer") is None:
        return None
    # Só o que o modelo RECEBEU. Os candidatos retidos pelo limiar de contexto
    # baixo ficam no estado para a §7.1 medir o Recall, e pontuar a resposta
    # contra eles era penalizá-la por não citar o que lhe foi retirado — e punha
    # o turno em `delivered_low_confidence` com o regime `knowledge_mode`, que a
    # §5.2 exclui (ADR 182).
    chunks = [
        RankedChunk(**{"rerank_score": 0.0, **{k: v for k, v in chunk.items() if k != "withheld"}})
        for chunk in state.get("retrieved_chunks") or []
        if not chunk.get("withheld")
    ]
    return await grounding.score_answer(state["final_answer"], chunks)


def _sem_ids_internos(state: ESGQueryState) -> str:
    """A prosa sem os ids das chamadas às ferramentas (ADR 406).

    Medido no D-10, 1 corrida em 4: o modelo escreveu "(fetch call id:
    225cb475-a7c7-…)" a seguir a cada valor. É ruído interno para o leitor, e a
    régua leu os dígitos do id como números sem fonte. Sai o id, e o parêntese que
    o contém; a chave é o id que o servidor conhece, não as palavras à volta."""
    texto = state["final_answer"] or ""
    for id_ in sorted(state.get("tool_call_results") or {}, key=len, reverse=True):
        if len(id_) < 8 or id_ not in texto:
            continue
        texto = re.sub(r"\s*\([^()]*" + re.escape(id_) + r"[^()]*\)", "", texto)
        texto = texto.replace(id_, "")
    return texto


def _numeros_da_fonte(state: ESGQueryState) -> list[float]:
    return numeros.numeros_da_fonte(
        [
            state.get("tool_call_results") or {},
            # Os resultados de turnos anteriores: um seguimento pode repetir um
            # número já servido (o `report` move-os para aqui no fim do turno).
            state.get("history_call_results") or [],
            [c.get("text") for c in (state.get("retrieved_chunks") or [])],
            state.get("raw_message") or "",
            getattr(state.get("rewritten"), "standalone_question", "") or "",
        ]
    )


_LISTAS_DO_JUIZ = ("removed", "rewritten", "meta_removed", "outcomes", "sources")


def _juntar_relatorios(anterior: dict, novo: dict) -> dict:
    """O relatório do juiz com uma segunda passagem somada: a nota ao leitor e o
    estado leem a soma, não a última chamada."""
    if not anterior.get("ran"):
        return novo
    rotulos = Counter(anterior.get("labels") or {}) + Counter(novo.get("labels") or {})
    return {
        **anterior,
        **{k: [*(anterior.get(k) or []), *(novo.get(k) or [])] for k in _LISTAS_DO_JUIZ},
        **{
            k: (anterior.get(k) or 0) + (novo.get(k) or 0)
            for k in ("sentences", "claims", "supported_claims")
        },
        "labels": dict(rotulos),
    }


async def _julgar_numeros_sem_fonte(state: ESGQueryState) -> ESGQueryState:
    """Uma frase com um número que a régua não encontrou na fonte vai ao juiz (ADR 435).

    Antes, o número ficava no texto e a resposta saía "com reservas", com a nota
    dos valores sem fonte: o leitor recebia um número que o sistema sabia não
    conferir. Agora o juiz julga ESSAS frases contra os excertos e os resultados
    das ferramentas, e sai ou é reescrito o que eles não sustentam — a mesma
    regra do texto (ADR 373). Depois a régua corre outra vez: o que o juiz
    manteve e a régua continua sem encontrar fica com a nota, como antes; a
    tolerância da régua não muda.

    Só quando o juiz ainda não viu essas frases: no RAG, e com a ADR 408, já
    julgou todas."""
    from src.agents import sentence_check
    from src.tools import audit

    verificacao = state.get("verification")
    anterior = state.get("sentence_check") or {}
    if (
        not sentence_check.sentence_check_enabled()
        or not state.get("final_answer")
        or verificacao is None
        or not verificacao.prose_checked
        or not verificacao.prose_unsourced
        or (anterior.get("ran") and anterior.get("all_sentences"))
    ):
        return state
    numeros_fonte = _numeros_da_fonte(state)
    frases = [
        f
        for f in grounding._split_sentences(state["final_answer"])
        if numeros.valores_sem_fonte(f, numeros_fonte)
    ]
    fontes = [
        *(
            c["text"]
            for c in state.get("retrieved_chunks") or []
            if isinstance(c, dict) and not c.get("withheld") and c.get("text")
        ),
        *_resultados_como_fontes(state),
    ]
    if not frases or not fontes:
        return state
    inicio = time.perf_counter()
    texto, relatorio = await sentence_check.verificar(
        state["final_answer"], fontes, [], so_estas=frases
    )
    if not relatorio.get("ran"):
        return state
    novo = {**state, "final_answer": texto}
    nova_verificacao = _conferir_a_prosa(novo, checked_count=verificacao.checked_count)
    # O juiz julgou TODAS as frases com números sem fonte: o que ele não sustentou
    # saiu ou foi reescrito, e o que ficou ele sustentou contra as fontes. A nota
    # "não confere com fonte nenhuma" deixa de ser verdade para esses (ADR 443,
    # decisão do David: o juiz ganha). É a exceção declarada ao invariante #1: o
    # número foi conferido por um modelo, não por uma correspondência exata — e só
    # chega aqui o que a recusa da ADR 458 não resolveu.
    aceites_pelo_juiz = list(nova_verificacao.prose_unsourced)
    if aceites_pelo_juiz:
        nova_verificacao = nova_verificacao.model_copy(update={"prose_unsourced": []})
    logger.info(
        "sentence_check_unsourced_numbers",
        extra={
            "trace_id": state["trace_id"],
            "seconds": round(time.perf_counter() - inicio, 2),
            "values_before": verificacao.prose_unsourced,
            "values_after": nova_verificacao.prose_unsourced,
            "accepted_by_judge": aceites_pelo_juiz,
            "removed": len(relatorio["removed"]),
            "rewritten": len(relatorio["rewritten"]),
        },
    )
    await audit.record_event(
        state["trace_id"],
        "sentence_check_unsourced_numbers",
        {
            "values_before": verificacao.prose_unsourced,
            "values_after": nova_verificacao.prose_unsourced,
            "accepted_by_judge": aceites_pelo_juiz,
            **{k: relatorio.get(k) for k in ("removed", "rewritten", "labels")},
        },
    )
    return {
        **novo,
        "verification": nova_verificacao,
        "sentence_check": {
            **_juntar_relatorios(anterior, relatorio),
            "all_sentences": bool(anterior.get("all_sentences")),
        },
    }


def _conferir_a_prosa(state: ESGQueryState, *, checked_count: int) -> VerificationReport:
    """Com o verificador desligado, confere os números que o modelo ESCREVEU (ADR 406).

    Na produção o modelo escreve os números na frase: na H1c foi o que errou
    menos (0 em 204 corridas, contra 3 do mecanismo das moradas). Mas sem
    conferência nada se pode dizer ao leitor sobre eles. Esta é a régua da ADR
    397, a mesma das avaliações: cada número da prosa tem de ser um valor dos
    resultados das ferramentas desta conversa, dos excertos recuperados ou da
    pergunta — arredondado (0 a 6 casas) ou numa potência de dez. Anos,
    potências de dez e enumerações não contam. Determinística, sem LLM."""
    if not _is_prose_check_enabled():
        return VerificationReport(enabled=False, checked_count=checked_count, verified_count=0)
    fontes = _numeros_da_fonte(state)
    resposta = state["final_answer"] or ""
    # A number the model worked out in its head is NOT re-derived here (ADR 458,
    # removing ADR 443): it goes back to the model, which must take it from a tool.
    sem_fonte = numeros.valores_sem_fonte(resposta, fontes)
    if sem_fonte:
        logger.info(
            "verifier_prose_numbers_without_source",
            extra={"trace_id": state.get("trace_id"), "values": sem_fonte},
        )
    return VerificationReport(
        enabled=False,
        checked_count=checked_count,
        verified_count=0,
        prose_checked=True,
        prose_number_count=numeros.quantos_numeros_afirmados(resposta),
        prose_unsourced=sem_fonte,
    )


async def _verify_numbers(state: ESGQueryState) -> ESGQueryState:
    enabled = _is_verification_enabled()
    cited_values = state["cited_values"] or []

    if not enabled and state["final_answer"] is not None:
        state = {**state, "final_answer": _sem_ids_internos(state)}
        return {
            **state,
            "verification": _conferir_a_prosa(state, checked_count=len(cited_values)),
            "cited_values": _partes_lidas_da_morada(state, cited_values),
        }

    if state["final_answer"] is None or not cited_values:
        return {**state, "verification": _empty_report(enabled=enabled)}

    verified_count = 0
    repaired_source_count = 0
    reference_resolved_count = 0
    reference_mismatch_count = 0
    desvios: list[dict] = []
    reference_unresolved_count = 0
    cited_year_count = 0
    corrected_cited_values: list[dict] = []

    for cited in cited_values:
        # Atributos de TEXTO primeiro (ADR 149): o código ou o nome do
        # indicador não são números, e exigir que a morada resolva um NÚMERO
        # antes de os ler deixava-os por preencher — medido, com o modelo já
        # a declarar field="indicator_code" corretamente.
        #
        # A regra continua a ser a mesma: o valor vem do resultado da
        # ferramenta, nunca do que o modelo escreveu. O que muda é o que se
        # lê do ponto de dados.
        campo_declarado = cited.get("field") or ""
        if campo_declarado in _COLLECTION_FIELDS:
            origem, lista = _collection_text(
                state["tool_call_results"], cited, campo_declarado, state.get("locale")
            )
            if lista is not None:
                reference_resolved_count += 1
                verified_count += 1
                corrected_cited_values.append(
                    {**cited, "value": lista, "verified": True, "source_tool_call_id": origem}
                )
                continue
            reference_unresolved_count += 1
            logger.warning(
                "verifier_collection_unresolved",
                extra={"trace_id": state["trace_id"], "field": campo_declarado},
            )
            corrected_cited_values.append({**cited, "verified": False, "unresolved": True})
            continue

        if campo_declarado == "country_name":
            # O NOME do país do ponto de dados (ADR 307) — o terceiro rótulo de
            # um ponto, ao lado do ano (ADR 145) e do valor. Medido no D-02: o
            # modelo escrevia "{v1} had the largest drop (change of {v2})", com
            # v1 e v2 a citar o MESMO número, porque um marcador só sabia ser
            # um número. O nome vem do código da morada, e só se esse país está
            # num resultado do turno: é dado lido, como o resto.
            codigo = cited.get("country_code")
            # E nos turnos ANTERIORES (ADR 319): medido no T-12, "Só o maior"
            # numa segunda volta, com os dados vindos da primeira — o país
            # estava nos resultados, só não nos deste turno.
            conhecidos = _countries_in_turn(state["tool_call_results"])
            for anteriores in state.get("history_call_results") or []:
                conhecidos |= _countries_in_turn(anteriores)
            if codigo in conhecidos:
                reference_resolved_count += 1
                verified_count += 1
                corrected_cited_values.append(
                    {
                        **cited,
                        "value": resolution.localized_country_name(codigo, state.get("locale")),
                        "verified": True,
                    }
                )
                continue
            reference_unresolved_count += 1
            corrected_cited_values.append({**cited, "verified": False, "unresolved": True})
            continue

        atributo = _TEXT_FIELDS.get(campo_declarado)
        if atributo is not None:
            origem, texto = _text_attribute(state["tool_call_results"], cited, atributo)
            if texto is not None:
                reference_resolved_count += 1
                verified_count += 1
                corrected_cited_values.append(
                    {**cited, "value": texto, "verified": True, "source_tool_call_id": origem}
                )
                continue
            reference_unresolved_count += 1
            logger.warning(
                "verifier_text_attribute_unresolved",
                extra={"trace_id": state["trace_id"], "field": cited.get("field")},
            )
            corrected_cited_values.append({**cited, "verified": False, "unresolved": True})
            continue

        # O valor declarado tem de ser um NÚMERO antes de entrar em qualquer
        # comparação. Texto numérico converte-se; o resto é lacuna, nunca uma
        # exceção que derruba a resposta já construída (ADR 183).
        numero_declarado = _declared_number(cited.get("value"))
        if numero_declarado is None:
            reference_unresolved_count += 1
            logger.warning(
                "verifier_declared_value_not_a_number",
                extra={"trace_id": state["trace_id"], "field": campo_declarado or None},
            )
            corrected_cited_values.append({**cited, "verified": False, "unresolved": True})
            continue
        cited = {**cited, "value": numero_declarado}

        if cited.get("kind") == "computed" and not sandbox.is_enabled():
            # A condição da H1b (§7.1): sem sandbox, o número que o modelo
            # calculou de cabeça chega ao leitor tal como ele o escreveu.
            #
            # ANTES da resolução, e não no ramo da morada que não resolve —
            # errei isto à primeira e um teste apanhou-o. Um valor calculado não
            # tem morada em resultado nenhum (é por isso que o `run_analysis`
            # existe), mas a morada que o modelo escreve é a do FETCH de onde os
            # inputs vieram, porque é lá que estão o país, o indicador e o ano.
            # Essa morada RESOLVE — para um input. Medido no D-06: a citação
            # declara a diferença 29.6 e endereça a África do Sul, que resolve
            # para 85.0, e o verificador corrigia o cálculo para o input.
            # Entregar 85.0 debaixo de "a diferença é de ... pontos" não media o
            # cálculo do modelo; media a correção a ser aplicada onde não devia.
            #
            # É o MESMO canal da condição (2) da escada, restrito aos valores
            # derivados: os dígitos são do modelo e ninguém os confronta. Daí o
            # `declared_unverified`, que o estado do turno lê para nunca sair
            # `verified` — e daí esta porta estar fechada com o sandbox ligado,
            # que é como o sistema serve pedidos. Um valor MEDIDO nunca entra
            # aqui: esse tem morada, e o invariante #1 continua inteiro.
            logger.info(
                "verifier_declared_unverified_computed",
                extra={"trace_id": state["trace_id"], "source": cited.get("source_tool_call_id")},
            )
            corrected_cited_values.append({**cited, "verified": False, "declared_unverified": True})
            continue

        # Um número de um RELATÓRIO (ADR 358): a citação aponta para uma
        # pesquisa de documentos e o número está escrito num dos excertos dela.
        # Verificado contra o documento, não contra a API — e por isso não conta
        # para `verified_count`, que é o que a H1 mede.
        excerto = _do_excerto(cited, state["tool_call_results"])
        if excerto is not None:
            logger.info(
                "verifier_number_found_in_excerpt",
                extra={"trace_id": state["trace_id"], "source": cited.get("source_tool_call_id")},
            )
            corrected_cited_values.append(
                {
                    **cited,
                    "verified": False,
                    "from_document": excerto.get("document_title"),
                }
            )
            continue

        # Uma regra só (ADR 107): a morada resolve, ou é lacuna. Não há
        # recurso ao valor que o modelo declarou — procurá-lo nos
        # resultados abençoava uma fabricação que por acaso coincidisse com
        # qualquer número do turno, e era isso que o caminho antigo fazia.
        addressed_id, addressed = value_refs.resolve_across(state["tool_call_results"], cited)
        source_id = cited.get("source_tool_call_id")

        if addressed is None:
            reference_unresolved_count += 1
            logger.warning(
                "verifier_reference_unresolved",
                extra={"trace_id": state["trace_id"], "source": source_id},
            )
            corrected_cited_values.append({**cited, "verified": False, "unresolved": True})
            continue

        # `field: "year"` — o modelo está a citar o RÓTULO do ponto de dados,
        # não o seu valor (ADR 145). O ano vem da própria morada, e a morada
        # já resolveu contra o resultado da ferramenta: é dado verificado,
        # não uma exceção à regra.
        #
        # A alternativa — proibir citar anos — foi tentada duas vezes, no
        # prompt e na descrição da ferramenta, e falhou nas duas. O modelo
        # cita o ano porque o ano É um dado que veio de uma ferramenta; o que
        # faltava era poder dizê-lo.
        #
        # Sem `field`, cai-se na assinatura da ADR 144: o valor declarado ser
        # exatamente o ano da morada. Fica como rede para o modelo que não
        # use o campo novo.
        # O ano de um valor CALCULADO está nos inputs do cálculo (ADR 312, D-09).
        ano_da_morada = _ano_da_morada(cited, state["tool_call_results"], addressed_id)
        quer_o_ano = cited.get("field") == "year"
        if quer_o_ano and (ano_da_morada is None or cited.get("ano_do_modelo")):
            # Um ano que a morada não tem (ADR 394, HD2-09: "de 19.107 a 19.107"), ou
            # um ano citado pelo modelo como entrada própria (ADR 395): sem valor.
            reference_unresolved_count += 1
            logger.warning(
                "verifier_year_not_in_address",
                extra={"trace_id": state["trace_id"], "source": source_id},
            )
            corrected_cited_values.append({**cited, "verified": False, "unresolved": True})
            continue
        if quer_o_ano:
            addressed = ano_da_morada
            cited_year_count += 1
            logger.info(
                "verifier_cited_the_year_label",
                extra={
                    "trace_id": state["trace_id"],
                    "year": cited.get("year"),
                    "declared_field": cited.get("field"),
                },
            )

        reference_resolved_count += 1
        verified_count += 1
        if cited.get("e_parte"):
            # Uma parte escrita na frase ({v1:last_year}) não declara valor
            # nenhum seu (ADR 319): o que herdou do pai não é uma afirmação.
            cited = {**cited, "value": addressed}
        if not _matches(cited["value"], addressed):
            # Apontou para um sítio e escreveu outro número. O leitor nunca
            # vê o que ele escreveu; isto conta-o — e agora também mede quanto.
            reference_mismatch_count += 1
            arredondamento = _is_rounding(cited["value"], addressed)
            desvios.append(
                {
                    "placeholder": cited.get("placeholder"),
                    "claimed": cited["value"],
                    "addressed": addressed,
                    "relative_difference": round(
                        _relative_difference(cited["value"], addressed), 6
                    ),
                    "rounding": arredondamento,
                }
            )
            logger.warning(
                "verifier_reference_mismatch",
                extra={
                    "trace_id": state["trace_id"],
                    "claimed": cited["value"],
                    "addressed": addressed,
                    "rounding": arredondamento,
                },
            )
        repaired = dict(cited)
        if addressed_id is not None and addressed_id != source_id:
            # A morada resolveu noutro resultado: repara-se a citação para
            # a proveniência continuar a resolver (invariante #3).
            repaired_source_count += 1
            repaired["source_tool_call_id"] = addressed_id
            logger.warning(
                "verifier_repaired_source_tool_call_id",
                extra={"trace_id": state["trace_id"], "cited": source_id, "actual": addressed_id},
            )
        corrected_cited_values.append({**repaired, "value": addressed, "verified": True})

    report = VerificationReport(
        enabled=True,
        checked_count=len(cited_values),
        verified_count=verified_count,
        governing_count=_citacoes_que_governam_o_texto(
            corrected_cited_values, state["final_answer"] or ""
        ),
        repaired_source_count=repaired_source_count,
        reference_resolved_count=reference_resolved_count,
        reference_mismatch_count=reference_mismatch_count,
        reference_unresolved_count=reference_unresolved_count,
        reference_mismatches=desvios,
    )
    return {**state, "verification": report, "cited_values": corrected_cited_values}
