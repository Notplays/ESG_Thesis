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
import json
import os
import pathlib
from collections import Counter

import yaml

from evals.runner import avaliar, executar_caso
from src.api.logging_config import configure_logging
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


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        default=str(DATASET),
        help=(
            "O ficheiro de casos. Por omissão o golden dataset (desenvolvimento); "
            "`evals/holdout_dataset.yaml` para o conjunto RETIDO, que corre uma vez "
            "e no fim (docs/evals_holdout_proposta.txt)."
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
    print(f"{len(casos)} casos de {caminho}\n")

    checkpointer = await get_checkpointer()
    resultados = []
    for caso in [c for c in casos for _ in range(args.repeat)]:
        obs = await executar_caso(caso, checkpointer=checkpointer)
        r = avaliar(caso, obs)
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
                # O par da H2b: que recusas dispararam e o que lhes aconteceu.
                "recusas": obs.recusas,
                "notas": r.notas,
                "traceback": r.traceback,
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

    passou = sum(1 for r in resultados if r["passou"])
    erros = sum(1 for r in resultados if r["erro"])
    limitados = sum(1 for r in resultados if r["nao_avaliado"])
    avaliados = len(resultados) - limitados
    print(f"\n{passou}/{avaliados} passaram ({limitados} não avaliados por 429), {erros} com erro")
    julgados = Counter(j for r in resultados for j in r["julgamentos"])
    if julgados:
        print(f"por julgar (sem fonte no servidor): {dict(julgados)}")
    print(f"escrito em {saida}")


if __name__ == "__main__":
    asyncio.run(main())
