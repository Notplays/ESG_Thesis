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

import logging
import math
import os
import re
import unicodedata

from src.agents import grounding, rephrase, value_refs
from src.models.contracts import GroundingReport, RankedChunk, VerificationReport
from src.models.state import ESGQueryState
from src.tools import operations, resolution, sandbox

logger = logging.getLogger(__name__)

_NUMERIC_TYPES = (int, float)
_FLOAT_TOLERANCE = 1e-6

_verify_enabled: bool | None = None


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


def _sentence_with(answer: str, placeholder: str) -> str:
    """A frase que contém o marcador, ou o texto todo se não houver pontuação.

    A frase e não o parágrafo: num parágrafo com dois países, ambos apareceriam
    e a verificação não decidiria nada."""
    marcador = f"{{{placeholder}}}"
    posicao = (answer or "").find(marcador)
    if posicao < 0:
        return ""
    inicio = max(answer.rfind(fim, 0, posicao) for fim in (".", "!", "?", "\n", ";"))
    fim_frase = min(
        (p for p in (answer.find(c, posicao) for c in (".", "!", "?", "\n", ";")) if p >= 0),
        default=len(answer),
    )
    return answer[inicio + 1 : fim_frase]


def _lista_lado_a_lado(answer: str, cited: dict, cited_values: list[dict]) -> bool:
    """A frase deste marcador tem citações de OUTROS países (ADR 332)."""
    frase = _sentence_with(answer, cited.get("placeholder") or "")
    if not frase:
        return False
    return any(
        outra.get("placeholder")
        and outra.get("placeholder") != cited.get("placeholder")
        and outra.get("country_code")
        and outra.get("country_code") != cited.get("country_code")
        and f"{{{outra['placeholder']}}}" in frase
        for outra in cited_values
    )


def _country_named_in_sentence(
    answer: str, placeholder: str, candidatos: set[str], locale: str | None
) -> str | None:
    """O país que a frase do marcador nomeia, se nomear exactamente um.

    Comparado contra os nomes localizados dos países PRESENTES no turno, o que
    torna a verificação exacta em vez de heurística. Exactamente um: uma frase
    que compare dois países não diz qual pertence a este marcador, e adivinhar
    seria pior do que não verificar."""
    if not placeholder or not candidatos:
        return None
    nomeados = _countries_named_in(_sentence_with(answer, placeholder), candidatos, locale)
    return next(iter(nomeados)) if len(nomeados) == 1 else None


# A mesma definição do resto do sistema (ADR 240). Era `\{v\d+\}` aqui e no
# cliente, e `[A-Za-z][A-Za-z0-9_]*` no orquestrador: um `{v_year}` escrito pelo
# modelo era detectado como órfão num sítio e invisível nos outros dois.
_MARCADOR = re.compile(value_refs.MARCADOR_NA_RESPOSTA.pattern.replace("(", "").replace(")", ""))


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


def _e_ponto_de_dados_bruto(resultado) -> bool:
    """O resultado é uma LEITURA da API, e não um cálculo.

    Um resultado de `run_analysis` traz `output`; um fetch traz `bundles` ou
    `values`. A distinção importa porque uma relação entre dois países pode
    legitimamente descansar num único número — desde que esse número SEJA a
    relação, calculada, e não o valor de um dos dois."""
    if not isinstance(resultado, dict):
        return False
    return ("bundles" in resultado or "values" in resultado) and "output" not in resultado


def _e_um_calculo(resultado) -> bool:
    """O resultado é de um `run_analysis`? O `output` é a sua assinatura."""
    return isinstance(resultado, dict) and "output" in resultado


def _computed_address_repair(cited_values: list[dict], results: dict) -> tuple[list[dict], int]:
    """Citações declaradas `computed` que endereçam um ponto de dados BRUTO.

    A lacuna de arquitetura que isto fecha (ADR 194): a construção garante que o
    número vem da fonte, mas a citação diz apenas ONDE o número vive, nunca O QUE
    ele é. Para uma diferença, um rácio ou uma normalização, o modelo podia
    endereçar qualquer número bruto e o servidor servia-o — nenhum ponto de dados
    é a diferença entre dois outros, por muito parecido que pareça.

    Com `kind` declarado, a incoerência é verificável sem ler prosa. E quando o
    turno tem UM só cálculo, a morada repara-se para ele: é a mesma regra da
    reparação de país (ADR 170) — ler o que o turno já sabe para completar a
    morada, não julgar a frase. Com vários cálculos não se adivinha qual: fica
    por resolver e a reescrita da ADR 191 recebe o caso.
    """
    calculos = [
        cid for cid, r in (results or {}).items() if _e_um_calculo(r) and not r.get("error")
    ]
    reparadas: list[dict] = []
    reparacoes = 0
    for cited in cited_values:
        if cited.get("kind") != "computed":
            reparadas.append(cited)
            continue
        if _e_um_calculo(results.get(cited.get("source_tool_call_id"))):
            reparadas.append(cited)
            continue
        if len(calculos) == 1:
            reparadas.append(
                {**cited, "source_tool_call_id": calculos[0], "address_repaired": True}
            )
            reparacoes += 1
        else:
            reparadas.append({**cited, "computed_but_raw": True})
    return reparadas, reparacoes


def _uncited_normalisations(cited_values: list[dict], results: dict) -> list[dict]:
    """Rácios que o sandbox calculou e que a resposta não cita.

    Estrutural, como a ADR 190: existe um resultado marcado `normalised` neste
    turno, e nenhuma citação o endereça. Medido no D-09 — "348.195 Mt CO2e por
    milhão de US$", onde 348.195 são as emissões totais da Polónia e o rácio
    calculado era 0.000379. Número real, unidade falsa, e o desvio material
    cego porque o valor declarado coincide com o endereçado.

    A diferença face à ADR 190 é decisiva: ali o servidor não sabe o número
    certo, aqui sabe-o — está no `output` do resultado que ficou por citar.
    """
    enderecados = {c.get("source_tool_call_id") for c in cited_values}
    esquecidas = []
    for call_id, resultado in (results or {}).items():
        if not isinstance(resultado, dict) or not resultado.get("normalised"):
            continue
        if resultado.get("error") or resultado.get("output") is None:
            continue
        if call_id in enderecados:
            continue
        esquecidas.append(
            {
                "source_tool_call_id": call_id,
                "output": resultado.get("output"),
                "formula": resultado.get("formula_with_values") or resultado.get("formula") or "",
            }
        )
    return esquecidas


def _morada_de(cited: dict) -> tuple:
    """A morada semântica de uma citação: país, indicador, ano, campo e inputs."""
    entradas = tuple(
        sorted(
            (str(e.get("country_code")), str(e.get("indicator_code")), str(e.get("year")))
            for e in (cited.get("inputs") or [])
            if isinstance(e, dict)
        )
    )
    return (
        cited.get("country_code"),
        cited.get("indicator_code"),
        str(cited.get("year") or ""),
        cited.get("field") or "value",
        entradas,
    )


def _paises_da_morada(morada: tuple) -> set[str]:
    """O país de uma morada — o da citação, ou o único dos seus inputs."""
    pais, _, _, _, entradas = morada
    if pais:
        return {pais}
    return {e[0] for e in entradas} if len({e[0] for e in entradas}) == 1 else set()


def _cross_country_claims(
    answer: str,
    cited_values: list[dict],
    candidatos: set[str],
    locale: str | None,
    results: dict,
) -> list[dict]:
    """Frases que abrangem dois ou mais países e descansam num só valor bruto.

    A construção garante que o número vem da fonte; não garante que a FRASE
    diga o que o número diz. Observado ao vivo e entregue como `verified`
    (ADR 190): "En 2024, Polonia produce 55.881 puntos porcentuales más de su
    electricidad a partir del carbón que Sudáfrica" — 55.881 é o valor da
    própria Polónia e a direção está invertida. O desvio material não o apanha
    porque o valor declarado e o endereçado coincidem: a citação está correcta e
    a frase é que é falsa.

    A regra é estrutural e não semântica: uma frase que nomeia N países não pode
    assentar em menos de N números, a não ser que o número seja ele mesmo a
    relação — e aí vem de um cálculo, não de um ponto de dados. Não se tenta
    adivinhar QUE relação a frase queria, que é o que a ADR 174 retirou com
    razão; afirma-se apenas que aquele número não a pode sustentar.

    Reporte, nunca reescrita: o servidor não sabe o número certo, só sabe que
    este não serve.
    """
    suspeitas = []
    por_marcador = {
        f"{{{c.get('placeholder')}}}": c.get("value")
        for c in cited_values
        if c.get("placeholder") and not c.get("unresolved")
    }
    for cited in cited_values:
        placeholder = cited.get("placeholder")
        if not placeholder:
            continue
        frase = _sentence_with(answer, placeholder)
        # Marcadores DISTINTOS: o mesmo {v3} escrito duas vezes é uma citação
        # só, não dois números iguais a fazer dois papéis (ADR 332). Medido no
        # M-07: "a razão é {v3} (ou seja, emitiu cerca de {v3} vezes mais)" caía
        # na regra do número repetido e saía "compara países sobre um valor".
        marcadores_na_frase = list(dict.fromkeys(_MARCADOR.findall(frase)))
        if len(marcadores_na_frase) != 1:
            # Dois países e dois números é um relato lado a lado, que é legítimo
            # — e é o caso comum, por isso tem de passar sem aviso.
            #
            # MAS: se os números forem IDÊNTICOS, pelo menos um está no país
            # errado (ADR 201). Medido no M-07: "5.785 na Polónia e 5.785 no
            # Vietname", com a Polónia a ter 9.524 — um número real debaixo do
            # país errado, e a isenção acima deixava-o passar. Dois países
            # distintos com exactamente o mesmo valor em precisão completa não é
            # um empate, é uma morada repetida.
            # Os marcadores POR RESOLVER são ignorados, não desarmam a regra.
            # A versão anterior exigia que TODOS fossem numéricos, e uma frase
            # com dois valores idênticos mais dois anos que não resolveram
            # passava sem aviso — observado ao vivo (ADR 229).
            resolvidos = [
                por_marcador[m]
                for m in marcadores_na_frase
                if isinstance(por_marcador.get(m), int | float)
            ]
            # DUAS formas de o mesmo número estar a fazer dois trabalhos:
            #
            # - a frase nomeia dois PAÍSES (ADR 201, o M-07);
            # - as duas citações apontam para a MESMA chamada com o mesmo valor.
            #   Isso não é um empate entre dois dados — é um dado só, citado
            #   duas vezes. E vale quando os sujeitos não são países: medido ao
            #   vivo numa frase sobre "la UE" e "Asia", onde o número era a
            #   CONTAGEM DE REGIÕES devolvida por `list_regions` e aparecia como
            #   a percentagem de acesso a electricidade dos dois (ADR 229).
            mesma_chamada = {
                c.get("source_tool_call_id")
                for c in cited_values
                if f"{{{c.get('placeholder')}}}" in marcadores_na_frase
                and isinstance(c.get("value"), int | float)
                and not c.get("unresolved")
            }
            # O MESMO ponto citado duas vezes é uma reformulação, não um número a
            # fazer dois papéis (ADR 331). Medido no D-05: "foi de {v1} (ou
            # seja, cerca de {v2}% ao ano); esse valor refere-se apenas a Cabo
            # Verde" — v1 e v2 com a mesma morada, e o aviso dizia "frases que
            # comparam países" sobre uma frase com um país só. Moradas
            # DIFERENTES com o mesmo número continuam a ser a suspeita.
            moradas = {
                _morada_de(c)
                for c in cited_values
                if f"{{{c.get('placeholder')}}}" in marcadores_na_frase
                and isinstance(c.get("value"), int | float)
                and not c.get("unresolved")
            }
            nomeados_na_frase = _countries_named_in(frase, candidatos, locale)
            # Uma morada com país, e a frase sem nenhum OUTRO país: a frase pode
            # cortar-se num ";" e deixar o nome do outro lado (o D-05 faz isso).
            # Sem país na morada — a contagem de regiões do ADR 229 — não é
            # reformulação nenhuma.
            pais_da_morada = _paises_da_morada(next(iter(moradas))) if len(moradas) == 1 else set()
            reformulacao = bool(pais_da_morada) and nomeados_na_frase <= pais_da_morada
            if (
                len(resolvidos) >= 2
                and len(set(resolvidos)) == 1
                and not reformulacao
                and (
                    len(_countries_named_in(frase, candidatos, locale)) >= 2
                    or len(mesma_chamada) == 1
                )
            ):
                suspeitas.append(
                    {
                        "placeholder": placeholder,
                        "countries_named": sorted(_countries_named_in(frase, candidatos, locale)),
                        "addressed_country": cited.get("country_code"),
                        "identical_value": resolvidos[0],
                    }
                )
            continue
        nomeados = _countries_named_in(frase, candidatos, locale)
        if len(nomeados) < 2:
            continue
        if not _e_ponto_de_dados_bruto(results.get(cited.get("source_tool_call_id"))):
            continue
        suspeitas.append(
            {
                "placeholder": placeholder,
                "countries_named": sorted(nomeados),
                "addressed_country": cited.get("country_code"),
            }
        )
    if suspeitas:
        # O texto ORIGINAL, antes de qualquer reescrita: sem isto, o que fica
        # registado é a versão do `rephrase`, e não se sabe o que a disparou.
        logger.info(
            "cross_country_claims_found",
            extra={
                "suspeitas": suspeitas,
                "frases": [_sentence_with(answer, s["placeholder"]) for s in suspeitas],
            },
        )
    return suspeitas


def _entradas_de(cited: dict) -> list[dict]:
    """As moradas dos pontos de dados de que um valor calculado partiu (ADR 259).

    Vazio para um valor medido, que tem a sua própria morada e não parte de
    nada."""
    entradas = cited.get("inputs")
    return [e for e in entradas if isinstance(e, dict)] if isinstance(entradas, list) else []


def _paises_das_entradas(cited: dict) -> set[str]:
    return {str(e["country_code"]).upper() for e in _entradas_de(cited) if e.get("country_code")}


def _entradas_sem_morada(cited_values: list[dict], results: dict) -> int:
    """Quantas entradas declaradas NÃO se encontram em resultado nenhum.

    O esquema promete ao modelo que "the server reads these points back out of
    the results, so they are checked, not taken on trust". Isto é o cumprimento
    dessa promessa: sem ela, a declaração dos inputs seria palavra do modelo a
    sustentar uma verificação sobre a palavra do modelo.

    Cada entrada é resolvida pelo MESMO caminho de uma citação normal — a morada
    é a chave e o id é uma pista (ADR 103) — e `field: "value"` porque uma
    entrada de cálculo é sempre um número, nunca um atributo de texto.
    """
    sem = 0
    for cited in cited_values:
        if cited.get("kind") != "computed":
            continue
        for entrada in _entradas_de(cited):
            morada = {**entrada, "field": "value"}
            _, valor = value_refs.resolve_across(results, morada)
            if valor is None:
                sem += 1
    return sem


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


def _recomputavel_dos_inputs(cited: dict, results: dict) -> str | None:
    """O nome da operação que REPRODUZ o valor declarado a partir dos inputs
    declarados, se alguma o fizer.

    O que isto acrescenta, e é capacidade nova e não uma optimização: até aqui o
    servidor nunca pôde verificar uma CONTA. Confirmava que os inputs existem
    (ADR 259) e que o número citado coincide com o output de um cálculo — nunca
    que a aritmética estava certa, porque o código era escrito pelo modelo e o
    `output` é opaco.

    Com os inputs declarados e a biblioteca de operações (ADR 264), a conta é
    refazível: lêem-se os valores da fonte, aplicam-se as seis operações, e
    vê-se se alguma dá o número declarado.

    ONDE ISTO MORDE DE FACTO: no braço do cálculo de cabeça da H1b
    (`SANDBOX_ENABLED=false`), onde o número é a aritmética do modelo e mais
    nada o confronta. Aí "não corresponde a operação nenhuma sobre os inputs que
    ele próprio declarou" é uma afirmação sobre a CAPACIDADE dele, não sobre o
    desvio — e obtém-se sem LLM, sem vocabulário por língua e sem adivinhar a
    intenção.

    `None` NÃO significa errado. O modelo pode ter feito uma operação legítima
    fora das seis (uma média ponderada, por exemplo). Significa "não explicado
    pelos inputs declarados", que é uma dúvida e entra como tal.
    """
    entradas = _entradas_de(cited)
    declarado = _declared_number(cited.get("value"))
    if declarado is None or len(entradas) < 2:
        return None

    valores: list[float] = []
    anos: list[int | None] = []
    for entrada in entradas:
        _, valor = value_refs.resolve_across(results, {**entrada, "field": "value"})
        if valor is None:
            # Um input sem morada já é reportado por `_entradas_sem_morada`.
            # Recomputar sobre dados incompletos daria um veredicto sobre uma
            # conta que não é a dele.
            return None
        valores.append(float(valor))
        ano = entrada.get("year")
        anos.append(int(ano) if str(ano).isdigit() else None)

    for nome in operations.OPERACOES:
        try:
            resultado, _ = operations.calcular(nome, valores, anos)
        except operations.OperacaoInvalida:
            # A operação não se aplica a estes inputs — não é um veredicto.
            continue
        if _matches(declarado, resultado) or _is_rounding(declarado, resultado):
            return nome
    return None


def _calculos_so_do_codigo(cited_values: list[dict], results: dict) -> list[dict]:
    """Valores calculados pelo `run_analysis` que o servidor NÃO consegue refazer
    pela biblioteca de operações (ADR 329).

    Medido no D-09 ("quanto emite a Polónia por cada milhão de dólares de PIB?"):
    a conta é emissões ÷ PIB com uma escala, feita pelo código que o modelo
    escreve. Os dois números de partida vêm da fonte e estão verificados; a
    divisão com a escala não existe na biblioteca, e a resposta saía `verified`
    igual a uma conta refeita pelo servidor — sem nada que distinguisse as duas.

    Um valor do `compute` não entra: é a biblioteca. Um do `run_analysis` que a
    biblioteca reproduz também não: a conta foi confirmada (ADR 264)."""
    suspeitas = []
    for cited in cited_values:
        if cited.get("kind") != "computed" or not cited.get("verified"):
            continue
        origem = results.get(cited.get("source_tool_call_id"))
        if not isinstance(origem, dict) or not _e_um_calculo(origem) or origem.get("operation"):
            continue
        if _recomputavel_dos_inputs(cited, results) is None:
            suspeitas.append({"placeholder": cited.get("placeholder"), "value": cited.get("value")})
    return suspeitas


def _calculos_nao_explicados(cited_values: list[dict], results: dict) -> list[dict]:
    """Valores calculados pelo MODELO que nenhuma operação sobre os seus próprios
    inputs reproduz.

    Restrito às citações `declared_unverified` de propósito: são as únicas em que
    o número é a palavra do modelo e mais nada o confronta (ADR 260). Fora desse
    braço o valor vem do servidor — do `compute` ou do sandbox — e recomputá-lo
    só confirmaria o que o servidor já fez."""
    suspeitas = []
    for cited in cited_values:
        if not cited.get("declared_unverified"):
            continue
        if _recomputavel_dos_inputs(cited, results) is None and _entradas_de(cited):
            suspeitas.append(
                {
                    "placeholder": cited.get("placeholder"),
                    "value": cited.get("value"),
                    "inputs": _entradas_de(cited),
                }
            )
    return suspeitas


def _computed_level_claims(
    answer: str,
    cited_values: list[dict],
    candidatos: set[str],
    locale: str | None,
) -> list[dict]:
    """Um número calculado sobre DOIS países apresentado como o nível de um.

    A irmã da ADR 190 e o espelho dela. Ali a frase compara países e o número
    descreve um; aqui o número é uma relação entre dois e a frase atribui-o a um
    como se fosse a quantidade dele.

    Medido no D-06: o modelo calcula 29.651412 — a diferença entre a África do
    Sul e a Polónia, e exactamente o valor esperado — e escreve *"En 2024,
    Sudáfrica produjo 29.651 puntos porcentuales de electricidad a partir del
    carbón"*. A África do Sul produziu 85.0. O número está certo e a frase é
    falsa. A ADR 190 não o apanha porque é por FRASE e o modelo põe o segundo
    país numa oração depois de um ponto e vírgula.

    A REGRA USA OS INPUTS DECLARADOS, e a primeira versão não (ADR 259). Essa
    comparava a frase com o número de países do PEDIDO, e disparou 12 vezes em
    64 no sistema saudável — todas falsos positivos, todas em perguntas do tipo
    "qual destes três países": a resposta nomeia legitimamente um país e o
    número é a quantidade calculada DESSE país. Dizia a leitores reais que
    desconfiassem de respostas corretas, que é pior do que não verificar.

    Com os inputs, a distinção é estrutural e exacta: o D-02 declara duas
    entradas do MESMO país (2015 e 2020) — um cálculo por país, e uma frase com
    um país é consistente. O D-06 declara duas entradas de países DIFERENTES, e
    aí uma frase com um país não pode descrever o número.

    Continua a ser reporte e nunca reescrita: o servidor não sabe a frase certa,
    só sabe que esta não se sustenta.
    """
    suspeitas = []
    for cited in cited_values:
        placeholder = cited.get("placeholder")
        if not placeholder or cited.get("kind") != "computed" or cited.get("unresolved"):
            continue
        paises_do_calculo = _paises_das_entradas(cited)
        if len(paises_do_calculo) < 2:
            # Um cálculo sobre um país só (uma variação entre anos, um CAGR) é
            # legitimamente descrito por uma frase que nomeia esse país. E sem
            # inputs declarados não se afirma nada: a ausência de informação não
            # é prova de incoerência.
            continue
        frase = _sentence_with(answer, placeholder)
        nomeados = _countries_named_in(frase, candidatos, locale)
        if len(nomeados) != 1:
            # Zero nomeados é legítimo e comum ("a diferença é de 29.65
            # pontos"); dois ou mais é a frase a descrever a relação.
            continue
        suspeitas.append(
            {
                "placeholder": placeholder,
                "countries_named": sorted(nomeados),
                "countries_computed_from": sorted(paises_do_calculo),
                "value": cited.get("value"),
            }
        )
    return suspeitas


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
    _, addressed = value_refs.resolve_across(results, cited)
    if addressed is not None:
        return True
    # Rede da ADR 145: o modelo cita o RÓTULO do ano, e o ano vem da morada.
    return _year_as_number(cited.get("year")) is not None and (cited.get("field") == "year")


async def run(state: ESGQueryState) -> ESGQueryState:
    """Verificação numérica e, a seguir, fundamentação (4.5).

    Nesta ordem e neste nó porque a fundamentação pontua a prosa DO MODELO:
    o `report` ainda não acrescentou as suas notas determinísticas nem
    preencheu os marcadores, e pontuar texto nosso contra os documentos
    mediria a nossa redação, não a resposta."""
    verificado = await _verify_numbers(state)
    verificado = _com_a_janela_da_conta(verificado)
    verificado = await _rephrase_if_the_wording_failed(verificado)
    # Só o que os excertos sustentam sai (ADR 373). Antes da fundamentação, que
    # pontua a prosa FINAL — a mesma ordem do `rephrase`.
    verificado = await _check_sentences(verificado)
    return {**verificado, "grounding": await _score_grounding(verificado)}


# Dois anos ligados por um traço ou por uma palavra de intervalo, nas línguas
# servidas: "2014–2023", "2014-2023", "from 2014 to 2023", "entre 2014 e 2023",
# "de 2014 a 2023", "de 2014 à 2023", "zwischen 2014 und 2023".
_INTERVALO_DE_ANOS = re.compile(
    r"(?<!\d)((?:19|20)\d\d)(\s*(?:–|—|-|\bto\b|\band\b|\buntil\b|\ba\b|\bà\b|\be\b|"
    r"\baté\b|\by\b|\bal\b|\bhasta\b|\bau\b|\bet\b|\bbis\b|\bund\b)\s*)((?:19|20)\d\d)(?!\d)"
)


def janela_da_conta(
    answer: str, cited_values: list[dict], resultados: dict | None = None
) -> tuple[str, list[dict]]:
    """O texto com o intervalo de anos de cada frase calculada igual ao da conta.

    O defeito (ADR 384, D7-01): "Egypt's average PM2.5 exposure over the last
    decade (2014–2023) was {v1}" — o servidor fez a média de 2016–2023 (a
    década do calendário, ADR 288, com dados só até 2023) e o modelo escreveu a
    década que imaginou. Número certo, janela falsa, estado `verified`.

    O servidor SABE a janela: são os anos das moradas que a citação declara.
    Por isso decide — como faz aos números — em vez de avisar. Só reescreve uma
    frase com UM intervalo: com dois, não se sabe qual descreve a conta."""
    reparados: list[dict] = []
    for cited in cited_values:
        placeholder = cited.get("placeholder")
        if not placeholder or cited.get("kind") != "computed" or cited.get("unresolved"):
            continue
        # Os anos que a CONTA leu, e não os que a citação declara (ADR 386).
        # Medido no HD-04: a média do Gini do Peru era de 2016–2024 (9 valores) e
        # a citação declarava só até 2023 — reescrever a frase por ela tornava
        # falsa uma janela certa. Uma conta sem `inputs_used` (o `run_analysis`)
        # não diz a janela, e então o servidor não reescreve nada.
        origem = (resultados or {}).get(cited.get("source_tool_call_id"))
        if isinstance(origem, dict) and "output" in origem:
            entradas = origem.get("inputs_used")
            if not entradas:
                continue
        else:
            entradas = cited.get("inputs")
        anos = {
            int(a)
            for e in (entradas or [])
            if isinstance(e, dict) and (a := _year_as_number(e.get("year"))) is not None
        }
        if len(anos) < 2:
            continue
        de, ate = min(anos), max(anos)
        frase = _sentence_with(answer, placeholder)
        intervalos = list(_INTERVALO_DE_ANOS.finditer(frase))
        if len(intervalos) != 1:
            continue
        m = intervalos[0]
        escrito = (int(m.group(1)), int(m.group(3)))
        if escrito == (de, ate) or escrito[0] >= escrito[1]:
            continue
        nova = frase[: m.start()] + f"{de}{m.group(2)}{ate}" + frase[m.end() :]
        answer = answer.replace(frase, nova, 1)
        reparados.append(
            {"placeholder": placeholder, "written": list(escrito), "computed": [de, ate]}
        )
    return answer, reparados


def _com_a_janela_da_conta(state: ESGQueryState) -> ESGQueryState:
    relatorio = state.get("verification")
    if relatorio is None or not relatorio.enabled or not state.get("final_answer"):
        # Sem verificação (a condição (2) da escada) nada se corrige.
        return state
    texto, reparados = janela_da_conta(
        state["final_answer"], state.get("cited_values") or [], state.get("tool_call_results")
    )
    if not reparados:
        return state
    logger.info(
        "computed_window_repaired",
        extra={"trace_id": state.get("trace_id"), "repaired": reparados},
    )
    return {
        **state,
        "final_answer": texto,
        "verification": relatorio.model_copy(update={"computed_window_repaired": reparados}),
    }


async def _check_sentences(state: ESGQueryState) -> ESGQueryState:
    """Julga as frases da resposta RAG e retira ou reescreve as sem suporte."""
    from src.agents import sentence_check
    from src.tools import audit

    if not sentence_check.sentence_check_enabled() or state.get("final_answer") is None:
        return state
    excertos = [
        c.get("text", "")
        for c in state.get("retrieved_chunks") or []
        if isinstance(c, dict) and not c.get("withheld") and c.get("text")
    ]
    if not excertos:
        return state
    texto, relatorio = await sentence_check.verificar(
        state["final_answer"], excertos, list(state.get("unsupported_parts") or [])
    )
    if relatorio.get("ran"):
        logger.info(
            "sentence_check_completed",
            extra={
                "trace_id": state["trace_id"],
                "sentences": relatorio.get("sentences"),
                "removed": len(relatorio["removed"]),
                "rewritten": len(relatorio["rewritten"]),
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
    return {
        **state,
        "final_answer": texto,
        # O que saiu do texto já não é "conhecimento próprio por avisar".
        "unsupported_parts": declaradas,
        "sentence_check": relatorio,
    }


async def _rephrase_if_the_wording_failed(state: ESGQueryState) -> ESGQueryState:
    """UMA tentativa de reescrever a frase, com o valor verdadeiro na mão.

    Antes da fundamentação e não depois: é a prosa FINAL que tem de ser
    pontuada contra os documentos, e pontuar a versão descartada mediria texto
    que ninguém vai ler.

    A reescrita só é aceite se MELHORAR estritamente — menos desvios materiais
    E menos comparações sem suporte. Empatar não serve: trocar um aviso por
    outro e chamar-lhe correção seria o pior resultado possível aqui (ADR 191).
    """
    relatorio = state.get("verification")
    if relatorio is None or not relatorio.enabled:
        return state
    desvios = [d for d in relatorio.reference_mismatches if not d.get("rounding")]
    relacoes = list(relatorio.cross_country_claims)
    normalizacoes = list(relatorio.uncited_normalisations)
    if not desvios and not relacoes and not normalizacoes:
        return state

    resultado = await rephrase.rephrase_once(
        answer_text=state["final_answer"] or "",
        cited_values=state["cited_values"] or [],
        desvios=desvios,
        relacoes=relacoes,
        normalizacoes=normalizacoes,
        trace_id=state["trace_id"],
    )
    if resultado is None:
        return state
    texto, citados, prompt_version = resultado

    # Volta a passar pelo MESMO verificador: é isto que faz da reescrita uma
    # correção verificada em vez de uma promessa. Se o modelo voltar a declarar
    # um valor que não está na morada, ou a frase continuar a comparar dois
    # países com um número só, o sinal reaparece e a reescrita é recusada.
    candidato = await _verify_numbers({**state, "final_answer": texto, "cited_values": citados})
    novo = candidato["verification"]
    materiais_antes = len(desvios)
    materiais_depois = len([d for d in novo.reference_mismatches if not d.get("rounding")])
    if (
        materiais_depois > materiais_antes
        or len(novo.cross_country_claims) > len(relacoes)
        or len(novo.uncited_normalisations) > len(normalizacoes)
    ):
        logger.warning(
            "rephrase_rejected_not_an_improvement", extra={"trace_id": state["trace_id"]}
        )
        return state
    if (
        materiais_depois == materiais_antes
        and len(novo.cross_country_claims) == len(relacoes)
        and len(novo.uncited_normalisations) == len(normalizacoes)
    ):
        logger.info("rephrase_changed_nothing", extra={"trace_id": state["trace_id"]})
        return state

    logger.info(
        "rephrase_accepted",
        extra={
            "trace_id": state["trace_id"],
            "material_before": materiais_antes,
            "material_after": materiais_depois,
            "claims_before": len(relacoes),
            "claims_after": len(novo.cross_country_claims),
        },
    )
    return {
        **candidato,
        "prompt_versions": {**state["prompt_versions"], "rephrase": prompt_version},
    }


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


def _o_valor_com_o_campo_do_ano(
    cited: dict, resultados: dict, todas: list[dict] | None = None
) -> dict:
    """Uma citação `field: "year"` que declara o VALOR do ponto é o valor, com o
    campo errado (ADR 389).

    Medido no HL-16: "La tasa de finalización … fue {v1}% en {v1_year}" com `v1`
    citado `field: "year"` e declarado 62.856 — o servidor escreveu o ano no
    lugar da taxa: "fue 2024% en 2024". Só com a PROVA: o valor declarado é o
    valor da série naquela morada. Um `field: "year"` com `value: 0` é o ano que
    o modelo não se deu ao trabalho de declarar (ADR 145), e uma parte
    (`{v1:year}`, `v1_year`) é um ano por definição — nenhum dos dois se toca."""
    if cited.get("field") != "year" or cited.get("e_parte"):
        return cited
    nome = str(cited.get("placeholder") or "")
    if "_" in nome or ":" in nome:
        return cited
    if any(
        c.get("e_parte") and c.get("parte_de") == nome and c.get("parte") in ("year", "last_year")
        for c in todas or []
    ):
        # O ANO já tem a sua parte ({v1:year}): o marcador simples é o valor.
        # Medido no HL-16 com o ano declarado como valor (2024), que a regra
        # da prova abaixo não apanha.
        return {**cited, "field": "value"}
    declarado = _declared_number(cited.get("value"))
    if not declarado:
        return cited
    _, valor_do_ponto = value_refs.resolve_across(resultados, {**cited, "field": "value"})
    if valor_do_ponto is None or not math.isclose(declarado, valor_do_ponto, rel_tol=1e-2):
        return cited
    return {**cited, "field": "value"}


def na_escala_da_biblioteca(cited_values: list[dict], resultados: dict) -> list[dict]:
    """Um valor calculado SEM unidade passa para a conta da biblioteca que dá o
    mesmo número com unidade (ADR 386).

    Medido no HD-09: o servidor calculou o CAGR com a biblioteca — 8.53, "% per
    year" — e o modelo correu também um `run_analysis`, que devolveu a mesma conta
    como fração (0.0853, sem unidade), e citou essa: "grew at 0.0853 per year". As
    duas contas são do servidor; ganha a que diz a unidade. Só com fator 100
    exacto (fração ↔ percentagem) e só para uma conta da biblioteca em "%"."""
    saida = []
    for cited in cited_values:
        origem = resultados.get(cited.get("source_tool_call_id"))
        valor = cited.get("value")
        if (
            cited.get("kind") == "computed"
            and cited.get("verified")
            and isinstance(valor, int | float)
            and not isinstance(valor, bool)
            and isinstance(origem, dict)
            and not origem.get("unit")
        ):
            for rid, r in resultados.items():
                saida_r = r.get("output") if isinstance(r, dict) else None
                if (
                    isinstance(saida_r, int | float)
                    and str(r.get("unit") or "").startswith("%")
                    and math.isclose(saida_r, valor * 100, rel_tol=1e-6)
                ):
                    cited = {**cited, "value": saida_r, "source_tool_call_id": rid}
                    break
        saida.append(cited)
    return saida


async def _verify_numbers(state: ESGQueryState) -> ESGQueryState:
    enabled = _is_verification_enabled()
    cited_values = state["cited_values"] or []

    if state["final_answer"] is None or not cited_values:
        return {**state, "verification": _empty_report(enabled=enabled)}

    if not enabled:
        report = _empty_report(enabled=False, checked_count=len(cited_values))
        return {
            **state,
            "verification": report,
            "cited_values": _partes_lidas_da_morada(state, cited_values),
        }

    # ANTES de resolver as moradas: uma citação declarada `computed` que aponta
    # para um ponto de dados bruto tem a morada errada, e resolvê-la primeiro
    # serviria o número errado com a bênção da verificação (ADR 194).
    cited_values = [
        _o_valor_com_o_campo_do_ano(c, state["tool_call_results"], cited_values)
        for c in cited_values
    ]
    cited_values, computed_repaired_count = _computed_address_repair(
        cited_values, state["tool_call_results"]
    )

    verified_count = 0
    repaired_source_count = 0
    reference_resolved_count = 0
    reference_mismatch_count = 0
    desvios: list[dict] = []
    reference_unresolved_count = 0
    country_repaired_count = 0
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
        ano_da_morada = _year_as_number(cited.get("year"))
        if ano_da_morada is None and cited.get("field") == "year":
            # O ano de um valor CALCULADO está nos inputs do cálculo (ADR 312).
            # Medido no D-09: "(ano {v2})", com v2 a pedir o ano e a apontar
            # para o `run_analysis` — sem ano na morada, saía "(ano 0.000379)".
            # Os inputs eram POL/2024 e POL/2024. Um ano só, ou nada.
            ano_da_morada = _ano_dos_inputs(state["tool_call_results"].get(addressed_id))
        quer_o_ano = cited.get("field") == "year" or (
            not cited.get("e_o_valor")
            and ano_da_morada is not None
            and _matches(cited["value"], ano_da_morada)
        )
        if (
            cited.get("e_o_valor")
            and ano_da_morada is not None
            and _matches(cited["value"], ano_da_morada)
        ):
            # O declarado era o ANO copiado, não uma afirmação de valor (ADR
            # 318): a frase já mostra o ano noutro marcador. Não é desvio.
            cited = {**cited, "value": addressed}
        if quer_o_ano and ano_da_morada is not None:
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

        # O país que a FRASE nomeia manda sobre o que a morada omitiu. Sem
        # isto, uma citação sem `country_code` contra um resultado com um só
        # bundle resolvia para o país desse bundle — e a frase podia nomear
        # outro. O número saía real e a afirmação falsa (ADR 170).
        pais_reparado = False
        pais_da_frase = _country_named_in_sentence(
            state["final_answer"] or "",
            cited.get("placeholder") or "",
            _countries_in_turn(state["tool_call_results"]),
            state.get("locale"),
        )
        if pais_da_frase is not None and _lista_lado_a_lado(
            state["final_answer"] or "", cited, cited_values
        ):
            # Uma frase com citações de OUTROS países é uma lista lado a lado
            # ("Polónia {v1} e Viet Nam {v2}"), e a frase não diz qual país é
            # deste marcador (ADR 332). Medido no M-07: o v2 apontava para o
            # Vietname e foi "reparado" para a Polónia — "Viet Nam 9.524".
            pais_da_frase = None
        if pais_da_frase is not None and pais_da_frase != cited.get("country_code"):
            corrigida = {**cited, "country_code": pais_da_frase}
            outro_id, outro_valor = value_refs.resolve_across(state["tool_call_results"], corrigida)
            if outro_valor is not None and not _matches(outro_valor, addressed):
                # A frase nomeia um país cujo valor existe: é esse que lá deve
                # estar. Reparado, não avisado — a morada estava incompleta e
                # o servidor sabe completá-la.
                country_repaired_count += 1
                pais_reparado = True
                logger.warning(
                    "verifier_repaired_country_from_sentence",
                    extra={
                        "trace_id": state["trace_id"],
                        "addressed_country": cited.get("country_code"),
                        "sentence_country": pais_da_frase,
                    },
                )
                addressed, addressed_id, cited = outro_valor, outro_id, corrigida
            elif outro_valor is None:
                # A frase nomeia um país que o turno não tem. Lacuna, não um
                # número de outro país: aqui o servidor não sabe completar a
                # morada, e um valor real no sítio errado é a pior saída.
                reference_unresolved_count += 1
                logger.warning(
                    "verifier_sentence_country_without_data",
                    extra={"trace_id": state["trace_id"], "country": pais_da_frase},
                )
                corrected_cited_values.append({**cited, "verified": False, "unresolved": True})
                continue

        reference_resolved_count += 1
        verified_count += 1
        # Depois de uma reparação de país, o valor declarado refere-se ao ponto
        # de dados do OUTRO país: é a evidência que motivou a reparação, não
        # prova de que a frase está errada — a frase passou a estar certa.
        # Medido ao construir o exemplo: uma comparação trocada saía reparada E
        # com dois avisos, a avisar sobre o que acabara de ser consertado.
        if cited.get("e_parte"):
            # Uma parte escrita na frase ({v1:last_year}) não declara valor
            # nenhum seu (ADR 319): o que herdou do pai não é uma afirmação.
            cited = {**cited, "value": addressed}
        if not pais_reparado and not _matches(cited["value"], addressed):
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

    corrected_cited_values = na_escala_da_biblioteca(
        corrected_cited_values, state["tool_call_results"]
    )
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
        computed_address_repaired_count=computed_repaired_count,
        uncited_normalisations=_uncited_normalisations(
            corrected_cited_values, state["tool_call_results"]
        ),
        cross_country_claims=_cross_country_claims(
            state["final_answer"] or "",
            corrected_cited_values,
            _countries_in_turn(state["tool_call_results"]),
            state.get("locale"),
            state["tool_call_results"],
        ),
        code_only_calculations=_calculos_so_do_codigo(
            corrected_cited_values, state["tool_call_results"]
        ),
        computed_level_claims=_computed_level_claims(
            state["final_answer"] or "",
            corrected_cited_values,
            _countries_in_turn(state["tool_call_results"]),
            state.get("locale"),
        ),
        recomputed_as=[
            nome
            for c in corrected_cited_values
            if (nome := _recomputavel_dos_inputs(c, state["tool_call_results"])) is not None
        ],
        unexplained_calculations=_calculos_nao_explicados(
            corrected_cited_values, state["tool_call_results"]
        ),
        computed_inputs_unresolved=_entradas_sem_morada(
            corrected_cited_values, state["tool_call_results"]
        ),
        country_repaired_count=country_repaired_count,
    )
    return {**state, "verification": report, "cited_values": corrected_cited_values}
