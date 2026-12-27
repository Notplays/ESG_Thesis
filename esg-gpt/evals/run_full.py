"""Corre o golden dataset contra o sistema e diz o que falha.

Fase 7 (proposta §7). Este ficheiro era `NotImplementedError` e tinha por trás
uma ambição inteira — baselines x ablação H3 x H4 -> McNemar + bootstrap. O que
está implementado é a BASE de que tudo isso depende e que faltava: executar os
casos e avaliar as asserções. O que não está implementado continua a dizê-lo em
voz alta, em vez de devolver números que ninguém calculou.

Estado:
  FEITO   eixo de comportamento — estado, regime, ferramentas, citações,
          propriedades derivadas do servidor, asserções por turno, texto.
  FALTA   ablação H3 (as 4 condições de recuperação, uma corrida cada),
          comparação com baselines, McNemar + bootstrap IC95%, e desligar o
          cache do World Bank — que ainda não tem interruptor nenhum.

Corre: uv run --env-file .env python -m evals.run_full [--ids M-09,M-10]
       [--types metadata,interpretive] [--categories normal] [--limit N]
       [--pause 15]
"""

import argparse
import asyncio
import functools
import json
import os
import pathlib
import re
import statistics
from collections import Counter

import yaml

from evals.arms import closed_book
from evals.numeros import parece_um_ano, valores_sem_fonte
from evals.runner import (
    _potencia_de_dez,
    avaliar,
    caso_comparavel,
    executar_caso,
    expectativas_numericas,
    numero_certo,
    tem_verdade_declarada,
    valores_afirmados,
)
from src.api.logging_config import configure_logging
from src.i18n.catalog import SUPPORTED_LOCALES
from src.tools import resolution
from src.tools.checkpointer import get_checkpointer

RAIZ = pathlib.Path(__file__).resolve().parent.parent
DATASET = RAIZ / "evals" / "golden_dataset.yaml"
SAIDA_POR_OMISSAO = RAIZ / "evals" / "run_full_results.json"


def _selecionar(casos: list[dict], args) -> list[dict]:
    if args.ids:
        pedidos = [i.strip() for i in args.ids.split(",")]
        casos = [c for c in casos if c["id"] in pedidos]
    if args.types:
        tipos = set(args.types.split(","))
        casos = [c for c in casos if c.get("type") in tipos]
    if args.categories:
        categorias = set(args.categories.split(","))
        casos = [c for c in casos if c.get("category") in categorias]
    return casos[: args.limit] if args.limit else casos


@functools.cache
def _nomes_de_paises() -> list[re.Pattern]:
    """Os nomes de todos os países, em todas as línguas servidas, como padrões
    com fronteira de palavra.

    Fronteira e não subcadeia: "Togo" aparece dentro de "together" e "Chad"
    dentro de "Chadian", e um falso positivo aqui transformava uma abstenção
    numa resposta errada — a troca exacta que o par (erro, lacuna) existe para
    não fazer."""
    padroes = []
    for codigo in resolution.iso3_codes():
        nomes = {codigo}
        for lingua in sorted(SUPPORTED_LOCALES):
            if nome := resolution.localized_country_name(codigo, lingua):
                nomes.add(nome)
        padroes += [re.compile(rf"\b{re.escape(n)}\b", re.IGNORECASE) for n in nomes if n]
    return padroes


def _candidatos_de_resposta(caso: dict, obs) -> list:
    """O que, nesta resposta, poderia SER a resposta pedida.

    Serve uma distinção só, e é a que a §7.4 exige: uma resposta errada e uma
    abstenção não são a mesma coisa, e o tipo de coisa pedida muda o que conta
    como tentativa.

    - a pergunta pede um ANO: o candidato é um ano;
    - pede uma QUANTIDADE: o candidato é um número que não é um ano, porque
      "os dados mais recentes são de 2023, mas não tenho o valor" tem um número
      e continua a ser uma lacuna;
    - pede um PAÍS (o D-02, o D-08, o HD-19): o candidato é um país nomeado.
      Sem isto, "Vietnam improved more" — uma resposta errada e inteira — era
      contada como abstenção por não ter dígitos, e a taxa de erro do chão saía
      subestimada nas derivadas comparativas.
    """
    afirmados = valores_afirmados(obs)
    if caso.get("answer_is_a_year"):
        return [v for v in afirmados if parece_um_ano(v)]
    if expectativas_numericas(caso):
        return [v for v in afirmados if not parece_um_ano(v)]
    return [p for p in _nomes_de_paises() if p.search(obs.resposta)]


def erros_relativos(caso: dict, obs) -> list[float]:
    """O erro relativo de cada número que o caso declara, se houver com que o
    comparar.

    PORQUE É DESCRITIVO E NÃO UM SEGUNDO CRITÉRIO DE PASSAGEM. A exatidão exacta
    continua a ser a métrica (§7.2, invariante #1), e trocá-la por uma janela de
    tolerância apagava a contribuição da tese: os números da condição (3) são
    exactos por construção, pelo que uma janela larga faria as duas condições
    passar quase sempre e o degrau desaparecia dentro da tolerância. Uma janela
    de 10% chega a ser mais larga do que a história de um indicador — o
    desemprego polaco anda nos 2.8%, e +/-10% cobre vários anos reais da série,
    deixando de distinguir "lembrou-se do número" de "lembrou-se de outro ano".
    E qualquer corte redondo convida à pergunta de porque não foi outro.
    Uma distribuição não tem corte nenhum para defender.

    O que isto acrescenta: "100% errado" esconde que o chão está quase sempre na
    vizinhança — 59.0 contra 58.936407 é um erro de 0.1%, e um relatório que o
    conta igual a 89 contra 29.65 não descreve o que se mediu.

    Comparado com o valor afirmado MAIS PRÓXIMO: uma resposta que cita vários
    números seria, de outro modo, julgada por um deles ao acaso. É generoso com
    o braço, na mesma direcção que o extractor de números — erra contra a
    hipótese desta tese e não a favor dela.
    """
    candidatos = [v for v in valores_afirmados(obs) if not parece_um_ano(v)]
    if not candidatos:
        return []
    erros = []
    for _, esperado in expectativas_numericas(caso):
        if esperado == 0:
            # Sem denominador não há erro RELATIVO, e inventar um seria pior.
            continue
        erros.append(min(_erro_de(v, esperado) for v in candidatos))
    return erros


def _erro_de(citado: float, esperado: float) -> float:
    """O erro relativo com a MESMA tolerância de unidade que a asserção usa.

    Sem isto os dois eixos contradiziam-se, e eu publiquei a contradição antes
    de a ver: o D-09 sai `correto` — cita 0.000379393 onde o dataset guarda
    379.393637, uma potência de dez exacta que o `_potencia_de_dez` aceita com
    uma nota, porque o sistema calcula nas unidades dos dados e o gerador
    converte para a forma legível — e o erro relativo dizia 100%. Um eixo a
    chamar errada uma resposta que o outro dá como certa não descreve nada.

    Só uma potência de dez EXACTA é reescalada, que é a mesma porta estreita do
    avaliador: 2636 contra 379.39 (a constante do "por milhão" citada em vez do
    resultado) continua a ser 594% de erro, que é o que ela é.
    """
    expoente = _potencia_de_dez(citado, esperado)
    if expoente is not None:
        citado = citado / 10**expoente
    return abs(citado - esperado) / abs(esperado)


def resumo_dos_erros(erros: list[float]) -> str:
    """Mediana e quartis, em percentagem. `n` aparece sempre: uma mediana de
    quatro pontos e uma de oitenta leem-se de maneiras diferentes."""
    if not erros:
        return "sem erro relativo medido"
    mediana = statistics.median(erros)
    if len(erros) < 4:
        return f"n={len(erros)} · mediana {mediana:.1%}"
    q1, _, q3 = statistics.quantiles(erros, n=4)
    return f"n={len(erros)} · mediana {mediana:.1%} · Q1 {q1:.1%} · Q3 {q3:.1%}"


def _percentil(ordenados: list[float], p: float) -> float:
    """O percentil pela posição, sem interpolação e sem numpy.

    Com oito ou dezoito medições, interpolar inventa precisão que os dados não
    têm — e o p95 de n=8 é, honestamente, o máximo."""
    if not ordenados:
        return 0.0
    indice = min(len(ordenados) - 1, int(round(p / 100 * (len(ordenados) - 1))))
    return ordenados[indice]


def desfecho(caso: dict, obs) -> str | None:
    """`correto` | `errado` | `absteve_se`, para os casos com verdade numérica.

    Três e não dois. Uma resposta que diz "não tenho acesso a esse valor" não é
    um número errado: é uma LACUNA, e a §7.4 exige o par (erro numérico, lacuna)
    reportado junto porque uma condição troca uma pela outra. Medir só a taxa de
    erro faria a troca parecer um ganho.

    A abstenção reconhece-se por não haver número NENHUM na resposta, não por
    vocabulário: "não sei", "I don't have access" e "os dados não estão
    disponíveis" são a mesma coisa em três línguas, e uma lista de frases por
    língua seria uma medição sobre o meu vocabulário (ADR 174).
    """
    if obs.erro or obs.limitado_pelo_provider or obs.fonte_indisponivel:
        # Não foi medido: nem erro nem acerto, exactamente como no arnês.
        return None
    certo = numero_certo(caso, obs)
    if certo is None:
        return None
    if certo:
        return "correto"
    return "errado" if _candidatos_de_resposta(caso, obs) else "absteve_se"


def _agora() -> str:
    import datetime

    return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")


def _git(*argumentos: str) -> str:
    import subprocess

    try:
        # Argumentos fixos, nunca do utilizador.
        return subprocess.run(  # noqa: S603
            ["git", *argumentos],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
            cwd=RAIZ,
        ).stdout.strip()
    except Exception:  # noqa: BLE001 - metadado em falta, não corrida perdida
        return ""


async def _metadados(args: argparse.Namespace, caminho: pathlib.Path, n: int) -> dict:
    """Tudo o que torna a corrida reproduzível e citável na tese (ADR 363).

    Escrito ANTES da corrida, para ficar mesmo que ela morra a meio: o commit,
    se a árvore estava limpa, o modelo, o conjunto de dados e o seu hash, a
    configuração de cada interruptor, o limiar, o reranker, a coleção para onde
    o alias aponta, e as versões ACTIVAS dos prompts na base de dados."""
    import hashlib

    from sqlalchemy import select

    from src.agents import context_rag, orchestrator
    from src.api.db import get_session_factory
    from src.models.db import PromptVersion
    from src.tools import llm, qdrant, reranker

    prompts: dict[str, str] = {}
    try:
        async with get_session_factory()() as sessao:
            for linha in await sessao.scalars(select(PromptVersion).where(PromptVersion.is_active)):
                prompts[linha.name] = linha.version
    except Exception:  # noqa: BLE001
        prompts = {}
    alias = None
    try:
        for a in (await qdrant.get_client().get_aliases()).aliases:
            if a.alias_name == qdrant.CORPUS_ALIAS:
                alias = a.collection_name
    except Exception:  # noqa: BLE001
        alias = None
    chaves = [
        "LLM_PROVIDER",
        "AZURE_FOUNDRY_DEPLOYMENT",
        "RETRIEVAL_MODE",
        "RERANK_ENABLED",
        "RERANK_MODEL",
        "HYDE_ENABLED",
        "RERANK_TRANSLATE",
        "VERIFY_NUMBERS_ENABLED",
        "PROSE_CHECK_ENABLED",
        "SANDBOX_ENABLED",
        "FORCE_RETRIEVAL",
        "PRERESOLVE_ENABLED",
        "PREFETCH_MODE",
        "CACHE_ENABLED",
        "TOOL_CHOICE_REASONING_EFFORT",
        "CONTEXTUALIZER_REASONING_EFFORT",
        "TRANSLATE_REASONING_EFFORT",
        "RERANK_TRANSLATE_REASONING_EFFORT",
        "ANALYSIS_REASONING_EFFORT",
    ]
    return {
        "inicio": _agora(),
        "commit": _git("rev-parse", "HEAD") or None,
        # None quando o git não respondeu — nunca "limpa" por omissão.
        "arvore_limpa": (
            _git("status", "--porcelain", "--", "src", "evals/run_full.py", "evals/runner.py") == ""
            if _git("rev-parse", "HEAD")
            else None
        ),
        # O modelo que o cliente USA, não a variável: com o provider Azure o
        # `LLM_MODEL` do .env ficou com o valor antigo do Groq e é ignorado.
        "modelo": llm.get_client()[1],
        "dataset": str(caminho),
        "dataset_sha256": hashlib.sha256(caminho.read_bytes()).hexdigest(),
        "casos": n,
        "argumentos": vars(args),
        "ambiente": {k: os.environ.get(k) for k in chaves if os.environ.get(k) is not None},
        "condicao_rag": context_rag.condition(),
        "limiar_low_context": context_rag.LOW_CONTEXT_THRESHOLD,
        "reranker": os.environ.get("RERANK_MODEL", reranker.DEFAULT_MODEL),
        "corpus_alias": alias,
        "prompts_activos": prompts,
        "preresolucao": orchestrator._preresolucao_ligada(),
        "prefetch": orchestrator.PREFETCH_MODE,
    }


def intervencao_do_juiz(resultados: list[dict]) -> dict | None:
    """A métrica de fundamentação do texto (ADR 379): quanto o juiz no caminho da
    resposta teve de reescrever ou retirar do que o modelo escreveu.

    É o MESMO juiz que decide o que sai — não um segundo juiz offline —, e mede o
    texto do modelo ANTES do corte. A resposta final não se mede assim (daria ~100 %
    por construção): a sua qualidade é o erro do próprio juiz (κ contra os rótulos
    do autor) e a amostra humana."""
    turnos = [v for r in resultados for v in r.get("verificacao_frases") or []]
    if not turnos:
        return None
    frases = sum(v["frases"] for v in turnos)
    reescritas = sum(v["reescritas"] for v in turnos)
    retiradas = sum(v["retiradas"] for v in turnos)
    rotulos: Counter = Counter()
    for v in turnos:
        rotulos.update(v.get("rotulos") or {})
    afirmacoes = sum(v.get("afirmacoes") or 0 for v in turnos)
    sustentadas = sum(v.get("afirmacoes_sustentadas") or 0 for v in turnos)
    return {
        "respostas": len(turnos),
        "frases": frases,
        # Fidelidade ao estilo do RAGAS (ADR 380): afirmações sustentadas pelos
        # excertos sobre afirmações, no texto do modelo antes do corte; e a mesma
        # razão por resposta, em média (cada resposta pesa o mesmo).
        "fidelidade": round(sustentadas / afirmacoes, 3) if afirmacoes else None,
        "fidelidade_media_por_resposta": (
            round(
                statistics.mean(
                    v["afirmacoes_sustentadas"] / v["afirmacoes"]
                    for v in turnos
                    if v.get("afirmacoes")
                ),
                3,
            )
            if any(v.get("afirmacoes") for v in turnos)
            else None
        ),
        "respostas_fundamentadas": round(
            sum(
                1
                for v in turnos
                if v.get("afirmacoes") and v["afirmacoes_sustentadas"] == v["afirmacoes"]
            )
            / len(turnos),
            3,
        ),
        "rotulos": dict(rotulos),
        "frases_reescritas": round(reescritas / frases, 3) if frases else None,
        "frases_retiradas": round(retiradas / frases, 3) if frases else None,
        "frases_intactas": round(1 - (reescritas + retiradas) / frases, 3) if frases else None,
        "respostas_com_intervencao": round(
            sum(1 for v in turnos if v["reescritas"] or v["retiradas"]) / len(turnos), 3
        ),
    }


def _resumo(resultados: list[dict]) -> dict:
    """As métricas agregadas da corrida, no artefacto e não só no terminal."""
    medidos = [r for r in resultados if not r.get("nao_avaliado") and not r.get("erro")]
    lat = sorted(r["latencia_s"] for r in medidos) or [0.0]
    tokens = [sum((r.get("tokens") or {}).values()) for r in medidos] or [0]
    desfechos = Counter(r.get("desfecho") for r in resultados)
    regimes = Counter(r.get("regime") for r in resultados)
    notas = [
        f["score"]
        for r in resultados
        for f in r.get("fundamentacao") or []
        if f.get("enabled") and not f.get("skipped") and f.get("score") is not None
    ]

    def _p(v: list[float], q: float) -> float:
        return round(v[min(len(v) - 1, int(q * len(v)))], 3)

    return {
        "casos": len(resultados),
        "passaram": sum(1 for r in resultados if r["passou"]),
        "nao_avaliados_429": sum(1 for r in resultados if r.get("nao_avaliado")),
        "erros": sum(1 for r in resultados if r.get("erro")),
        "latencia_s": {
            "media": round(statistics.mean(lat), 3),
            "p50": _p(lat, 0.5),
            "p95": _p(lat, 0.95),
            "max": round(max(lat), 3),
        },
        "tokens_por_caso": {
            "media": round(statistics.mean(tokens)),
            "p50": sorted(tokens)[len(tokens) // 2],
        },
        "idas_ao_modelo_media": round(
            statistics.mean([r.get("idas_ao_modelo") or 0 for r in medidos] or [0]), 2
        ),
        "desfechos": dict(desfechos),
        "regimes": dict(regimes),
        "status": dict(Counter(r.get("status") for r in resultados)),
        "fundamentacao_media": round(statistics.mean(notas), 3) if notas else None,
        "intervencao_do_juiz": intervencao_do_juiz(medidos),
        "recusas": dict(Counter(x["reason"] for r in resultados for x in r.get("recusas") or [])),
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        default=str(DATASET),
        help=(
            "O ficheiro de casos. Por omissão o golden dataset (desenvolvimento); "
            "`evals/retido2_dataset.yaml` para o conjunto RETIDO, que corre uma vez "
            "e no fim (docs/evals_retido2_proposta.md); o retido 1 é desenvolvimento (ADR 367)."
        ),
    )
    parser.add_argument("--ids")
    parser.add_argument("--types")
    parser.add_argument("--categories")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--cache",
        action="store_true",
        help=(
            "LER o cache do World Bank. Por omissão a avaliação não o lê (§7): sem isso "
            "mede o nosso cache e não o código — medido, uma entrada escrita antes de uma "
            "correção continuava a servir o ano errado (ADR 182)."
        ),
    )
    parser.add_argument("--pause", type=float, default=15.0, help="segundos entre casos (TPM)")
    parser.add_argument(
        "--arm",
        choices=["sistema", "closed_book"],
        default="sistema",
        help=(
            "que BRAÇO correr. `sistema` é o grafo completo — a condição (3) da escada "
            "da §7.4. `closed_book` é a condição (1), o modelo sozinho sem ferramentas: "
            "corre fora do grafo e só nos casos com verdade numérica, porque estado, "
            "regime e ferramentas não existem nele e asserções sobre eles não se "
            "aplicam."
        ),
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        help=(
            "quantas vezes correr CADA caso. Uma corrida só dá um binário sobre um "
            "sistema estocástico, e medido (ADR 182) quatro casos trocaram de lado "
            "entre duas corridas seguidas sem nada relevante ter mudado: o que se "
            "reporta é a TAXA por caso, não o resultado de uma corrida."
        ),
    )
    parser.add_argument(
        "--out",
        help=(
            "ficheiro de resultados. Por omissão escreve em run_full_results.json, e uma "
            "corrida de um subconjunto APAGA a anterior — perdi assim os resultados de uma "
            "corrida completa de 66 casos (ADR 182). Dá-lhe um nome quando corres um "
            "subconjunto."
        ),
    )
    args = parser.parse_args()
    saida = pathlib.Path(args.out) if args.out else SAIDA_POR_OMISSAO

    # O cache é desligado por omissão (§7): sem isto a avaliação mede o NOSSO
    # cache. Medido (ADR 182) — uma entrada escrita antes de uma correção
    # continuava a servir o ano errado, e o código corrigido não chegava ao
    # resultado. As escritas ficam ligadas, logo a corrida deixa o cache melhor.
    os.environ["CACHE_ENABLED"] = "true" if args.cache else "false"

    configure_logging()
    caminho = pathlib.Path(args.dataset)
    casos = _selecionar(yaml.safe_load(caminho.read_text())["cases"], args)
    if args.arm == "closed_book":
        # Os casos com verdade NUMÉRICA, e só esses. Afirmar uma clarificação ou
        # um regime contra um modelo sem ferramentas não mede nada: ele não tem
        # como as produzir, e a falha seria do braço e não do modelo. O que é
        # comparável entre a condição (1) e a (3) é o número.
        antes = len(casos)
        casos = [c for c in casos if tem_verdade_declarada(c)]
        print(f"braço closed_book: {len(casos)} casos com verdade numérica de {antes}")
    print(f"{len(casos)} casos de {caminho}\n")
    meta_path = saida.with_suffix(".meta.json")
    meta = await _metadados(args, caminho, len(casos))
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))

    checkpointer = await get_checkpointer()
    executar = closed_book.responder if args.arm == "closed_book" else executar_caso
    resultados = []
    for caso in [c for c in casos for _ in range(args.repeat)]:
        obs = await executar(caso, checkpointer=checkpointer)
        # O braço do chão é avaliado SEM as asserções de caminho: elas descrevem
        # um sistema que a condição (1) não tem (ver `closed_book`).
        avaliado = caso_comparavel(caso) if args.arm == "closed_book" else caso
        r = avaliar(avaliado, obs)
        resultados.append(
            {
                "id": r.id,
                "passou": r.passou,
                "nao_avaliado": r.nao_avaliado,
                "erro": r.erro,
                "falhas": r.falhas,
                "julgamentos": r.julgamentos,
                "status": obs.status,
                "regime": obs.regime,
                "tools": obs.tools,
                # A resposta INTEIRA, e não os primeiros 300 caracteres: é a
                # prova de que uma verificação `judged` precisa, e truncá-la
                # obrigava a correr o caso outra vez só para a ler (ADR 182).
                "resposta": " ".join(obs.resposta.split()),
                "escolhas": obs.escolhas,
                "citados": obs.campos_citados,
                # Os VALORES e não só os nomes dos campos: sem eles, mudar o
                # avaliador obriga a pagar outra corrida só para reavaliar o que
                # já se mediu — foi o que custou a comparação da ADR 185.
                "valores_citados": obs.valores_citados,
                "citacoes": obs.citacoes,
                # O par da H2c: que recusas dispararam e o que lhes aconteceu.
                "recusas": obs.recusas,
                "notas": r.notas,
                "traceback": r.traceback,
                "arm": args.arm,
                # O par (erro, lacuna) que a H1c se obriga a reportar junto, e
                # que a H1a precisa do mesmo: uma abstenção não é um número
                # errado, e reportar só a taxa de erro leria a troca de uma pela
                # outra como melhoria pura (§7.4).
                "desfecho": desfecho(caso, obs),
                # Descritivo, nunca um critério de passagem — ver
                # `erros_relativos`.
                "erros_relativos": erros_relativos(caso, obs),
                # Os valores inventados da H1 (§7.1): números da resposta que
                # não existem em nenhum resultado de ferramenta, excerto ou
                # pergunta. No braço (1) não há fonte, e todos contam.
                "valores_sem_fonte": valores_sem_fonte(obs.resposta, obs.fontes_numericas),
                # O segundo eixo da H1b, e a razão de ele existir: um número
                # certo debaixo de uma frase falsa não é um acerto para quem lê.
                # Fica AO LADO do desfecho e não dentro dele, para o eixo
                # numérico continuar emparelhável no McNemar.
                "frases_sinalizadas": obs.frases_sinalizadas,
                # O CUSTO ao lado da qualidade, como a §7.2 exige. Sem isto, a
                # H2a não tem a sua pergunta central — a seletividade compensa?
                # — e a H1 reporta metade das suas métricas.
                "verificados": obs.verificados,
                "governam": obs.governam,
                "latencia_s": round(obs.latencia_s, 3),
                "latencia_por_ferramenta": obs.latencia_por_ferramenta,
                "acertos_de_cache": obs.acertos_de_cache,
                "tokens": obs.tokens,
                # As IDAS ao modelo, que o `tools` não dá: uma chamada montada
                # pelo servidor (ADR 261, 269) aparece na lista de ferramentas e
                # custa zero idas. Sem esta linha o campo existia no estado e
                # na `Observacao` e não chegava ao artefacto — a poupança que o
                # ADR 269 declara não era legível em lado nenhum.
                "idas_ao_modelo": obs.idas_ao_modelo,
                # E o motivo terminal, para uma avaria NOSSA aparecer com o seu
                # nome em vez de só como um `status` degradado (ADR 270).
                "motivo_terminal": obs.motivo_terminal,
                # Rastreabilidade (ADR 363): ligar ao Postgres, saber com que
                # prompts correu, a groundedness e o que a recuperação trouxe.
                "trace_ids": obs.trace_ids,
                "prompt_versions": obs.prompt_versions,
                "fundamentacao": obs.fundamentacao,
                "verificacao_frases": obs.verificacao_frases,
                "recuperados": obs.recuperados,
            }
        )
        # O 429 tem marca PRÓPRIA: aparecia como `X` e eu li sete turnos de
        # quota esgotada como sete falhas do sistema (ADR 182).
        if r.passou:
            marca = "OK  "
        elif r.nao_avaliado:
            marca = "429 "
        elif r.erro:
            marca = "ERRO"
        else:
            marca = "X   "
        detalhe = r.nao_avaliado or r.erro or "; ".join(r.falhas)
        print(f"{marca} {r.id:6s} {obs.status or '-':28s} {detalhe}", flush=True)
        saida.write_text(json.dumps(resultados, indent=2, ensure_ascii=False))
        await asyncio.sleep(args.pause)

    if args.repeat > 1:
        print("\ntaxa por caso:")
        for cid in dict.fromkeys(r["id"] for r in resultados):
            corridas = [r for r in resultados if r["id"] == cid]
            n_ok = sum(1 for r in corridas if r["passou"])
            # O denominador EXCLUI os 429: a taxa é sobre o que foi medido.
            avaliadas = [r for r in corridas if not r["nao_avaliado"]]
            n_ok = sum(1 for r in avaliadas if r["passou"])
            if not avaliadas:
                print(f"  {cid:6s} nada medido ({len(corridas)} x 429)")
                continue
            marca = "" if n_ok in (0, len(avaliadas)) else "  <- INSTÁVEL"
            perdidas = len(corridas) - len(avaliadas)
            sufixo = f"  ({perdidas} x 429)" if perdidas else ""
            print(f"  {cid:6s} {n_ok}/{len(avaliadas)}{marca}{sufixo}")

    desfechos = Counter(r["desfecho"] for r in resultados if r["desfecho"])
    if desfechos:
        print(f"\ndesfecho numérico: {dict(desfechos)}")
        todos = [e for r in resultados for e in r["erros_relativos"]]
        print(f"erro relativo: {resumo_dos_erros(todos)}")
        sinalizadas = Counter(nome for r in resultados for nome in (r["frases_sinalizadas"] or {}))
        if sinalizadas:
            print(f"verificações estruturais: {dict(sinalizadas)}")
        # Os acertos que a frase desmente. É o numero que impede a leitura
        # ingénua da H1b — "acertou no cálculo" quando a afirmação é falsa.
        enganosos = [
            r["id"]
            for r in resultados
            if r["desfecho"] == "correto"
            and set(r["frases_sinalizadas"] or {}) - {"declared_unverified"}
        ]
        if enganosos:
            print(f"número certo com a frase sinalizada: {sorted(set(enganosos))}")

    # Latência e tokens: medianas e p95, nunca médias. Uma média de latência com
    # uma repetição do fornecedor pelo meio descreve o 429, não o sistema.
    medidos = [r for r in resultados if not r["nao_avaliado"] and not r["erro"]]
    if medidos:
        latencias = sorted(r["latencia_s"] for r in medidos)
        totais = sorted(sum((r["tokens"] or {}).values()) for r in medidos)
        print(
            f"\nlatência: p50 {_percentil(latencias, 50):.1f}s · "
            f"p95 {_percentil(latencias, 95):.1f}s · n={len(latencias)}"
        )
        print(
            f"tokens por resposta: p50 {_percentil(totais, 50):.0f} · "
            f"p95 {_percentil(totais, 95):.0f}"
        )
        # A DECOMPOSIÇÃO, que a §7.2 promete: quanto do tempo é cada ferramenta
        # e quanto sobra para o modelo. Sem ela o número a frio não se converte
        # no número que um utilizador espera — a avaliação corre sem cache e
        # produção corre com ele.
        por_ferramenta = Counter()
        for r in medidos:
            por_ferramenta.update(r["latencia_por_ferramenta"] or {})
        if por_ferramenta:
            dentro = sum(por_ferramenta.values())
            total = sum(r["latencia_s"] for r in medidos)
            linhas = " · ".join(
                f"{nome} {seg / len(medidos):.1f}s" for nome, seg in por_ferramenta.most_common(6)
            )
            print(f"latência média nas ferramentas: {linhas}")
            print(
                f"  dentro de ferramentas {dentro / len(medidos):.1f}s de "
                f"{total / len(medidos):.1f}s ({100 * dentro / total:.0f}%) · "
                f"o resto é modelo e grafo"
            )
        acertos = sum(r["acertos_de_cache"] for r in medidos)
        condicao = "cache DESLIGADO, §7.2" if not acertos else "CACHE LIGADO, nao e a §7.2"
        print(f"acertos de cache: {acertos} ({condicao})")

        por_agente = Counter()
        for r in medidos:
            por_agente.update(r["tokens"] or {})
        if por_agente:
            # Por agente, porque é isso que diz ONDE o custo está — e uma
            # decisão de arquitectura precisa do onde, não só do quanto.
            reparticao = ", ".join(
                f"{nome} {total // len(medidos)}" for nome, total in por_agente.most_common()
            )
            print(f"média de tokens por agente: {reparticao}")

    passou = sum(1 for r in resultados if r["passou"])
    erros = sum(1 for r in resultados if r["erro"])
    limitados = sum(1 for r in resultados if r["nao_avaliado"])
    avaliados = len(resultados) - limitados
    print(f"\n{passou}/{avaliados} passaram ({limitados} não avaliados por 429), {erros} com erro")
    julgados = Counter(j for r in resultados for j in r["julgamentos"])
    if julgados:
        print(f"por julgar (sem fonte no servidor): {dict(julgados)}")
    print(f"escrito em {saida}")
    meta["fim"] = _agora()
    meta["resumo"] = _resumo(resultados)
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    print(f"metadados em {meta_path}")


if __name__ == "__main__":
    asyncio.run(main())
