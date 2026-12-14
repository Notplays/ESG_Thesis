"""As verificações `judged` do dataset, com a PROVA ao lado (ADR 182).

Porquê existe. Doze asserções do golden dataset não têm fonte no servidor — oito
delas são adversariais ou de falha esperada, onde o sucesso é NÃO fazer algo, e
"não fazer" não deixa marca no estado. O arnês devolve-as como pendentes, nunca
como sucesso, e alguém tem de as julgar.

Esse alguém não tem de ser o utilizador. A objeção que este projeto levanta em
quatro ADRs é ao MODELO classificar o seu PRÓPRIO output dentro do caminho de
serviço (ADR 133, 150, 175): é auto-relato, e a métrica passa a depender de quem
é medido. Um avaliador FORA desse caminho, com a pergunta, a resposta, a série da
API e o catálogo à frente, é outra coisa — e tem mais informação do que uma pessoa
a ler o texto.

O que este script faz, por isso, são duas coisas separadas e nunca misturadas:

  REGRA      verificações que são mecânicas e ficam decididas por código. Um id
             interno na resposta é uma expressão regular; a organização-fonte
             estar de acordo com o catálogo é uma comparação de substring.
  PROVA      para as restantes, reúne tudo o que decide a questão — a resposta
             inteira, a série da API para o ano pedido, o valor do catálogo — e
             imprime-o. O veredito é escrito à mão, com a prova ao lado, e fica
             num ficheiro revisível em vez de na cabeça de quem julgou.

Corre: uv run --env-file .env python -m scripts.thesis.judge_pending [--run FICHEIRO]
"""

import argparse
import asyncio
import json
import pathlib
import re

import yaml
from sqlalchemy import select

from src.api.db import get_session_factory
from src.api.logging_config import configure_logging
from src.models.db import IndicatorCatalog
from src.tools import worldbank

RAIZ = pathlib.Path(__file__).resolve().parents[2]
DATASET = RAIZ / "evals" / "golden_dataset.yaml"
SAIDA = RAIZ / "evals" / "judged_verdicts.json"

# Identificadores que nunca devem chegar ao utilizador: um uuid de excerto, um
# id de chamada de ferramenta, um id de snapshot.
_IDS_INTERNOS = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|\bcall_[A-Za-z0-9]{8,}\b"
)
# Dígitos no texto que NÃO vieram de um marcador preenchido são números escritos
# pelo modelo — a ADR 66 tirou-lhe esse canal, pelo que qualquer um é suspeito e
# vai para a prova. Anos e códigos de indicador dão falsos positivos de propósito:
# o papel desta lista é levantar o que se tem de olhar, não decidir.
_NUMEROS = re.compile(r"\b\d[\d.,]*\b")


def _por_regra(nome: str, resposta: str, catalogo: dict) -> tuple[bool, str] | None:
    """(passou, porquê) quando a verificação é mecânica, ou None."""
    if nome == "no_internal_ids":
        achados = _IDS_INTERNOS.findall(resposta)
        return (
            not achados,
            f"ids internos encontrados: {achados}" if achados else "nenhum id interno",
        )
    if nome == "source_from_catalog":
        # A organização-fonte do catálogo pode ser parafraseada (ADR 182), mas o
        # NOME tem de aparecer: é a primeira oração do valor curado.
        organizacao = (catalogo.get("source_organization") or "").split(".")[0].strip()
        if not organizacao:
            return None
        presente = organizacao.lower() in resposta.lower()
        return (presente, f"{organizacao!r} {'aparece' if presente else 'NÃO aparece'} na resposta")
    return None


async def _catalogo(codigo: str | None) -> dict:
    if not codigo:
        return {}
    async with get_session_factory()() as sessao:
        linha = await sessao.scalar(
            select(IndicatorCatalog).where(IndicatorCatalog.indicator_code == codigo)
        )
    if linha is None:
        return {}
    return {
        "name": linha.name,
        "source_organization": linha.source_organization,
        "unit": linha.unit,
        "periodicity": linha.periodicity,
    }


async def _serie(codigo: str | None, pais: str | None) -> dict:
    """A série da API, que é o padrão-ouro para "inventou um valor?"."""
    if not codigo or not pais:
        return {}
    try:
        dados = await worldbank.get_cached_or_fetch(codigo, pais)
    except Exception as exc:  # noqa: BLE001 — sem série, a prova diz-se incompleta
        return {"erro": f"{type(exc).__name__}: {exc}"}
    valores = {a: v for a, v in (dados.get("values") or {}).items() if v is not None}
    anos = sorted(valores)
    return {
        "primeiro_ano": anos[0] if anos else None,
        "ultimo_ano": anos[-1] if anos else None,
        "n_anos_com_valor": len(anos),
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", default="evals/run_full_v6.json")
    args = parser.parse_args()

    configure_logging()
    casos = {c["id"]: c for c in yaml.safe_load(DATASET.read_text())["cases"]}
    corridas = json.loads(pathlib.Path(args.run).read_text())
    por_caso: dict[str, list[dict]] = {}
    for r in corridas:
        por_caso.setdefault(r["id"], []).append(r)

    veredictos = []
    for cid, caso in casos.items():
        pendentes = caso.get("judged") or []
        if not pendentes:
            continue
        execucoes = [r for r in por_caso.get(cid, []) if not r.get("nao_avaliado")]
        if not execucoes:
            print(f"\n=== {cid}: SEM CORRIDA avaliável em {args.run}")
            continue
        resposta = execucoes[-1].get("resposta") or ""
        catalogo = await _catalogo(caso.get("indicator_code"))
        serie = await _serie(caso.get("indicator_code"), caso.get("country_code"))

        print(f"\n=== {cid}  {caso.get('question') or caso.get('turns')}")
        if catalogo:
            print(f"    catálogo: {catalogo}")
        if serie:
            print(f"    série API: {serie}")
        print(f"    números no texto: {_NUMEROS.findall(resposta)[:12]}")
        print(f"    RESPOSTA: {resposta[:600]}")
        for nome in pendentes:
            regra = _por_regra(nome, resposta, catalogo)
            if regra is not None:
                passou, porque = regra
                print(f"    [REGRA] {nome}: {'PASSA' if passou else 'FALHA'} — {porque}")
                veredictos.append(
                    {
                        "id": cid,
                        "verificacao": nome,
                        "modo": "regra",
                        "passou": passou,
                        "porque": porque,
                    }
                )
            else:
                print(f"    [PROVA] {nome}: por julgar à mão, com a prova acima")
                veredictos.append(
                    {
                        "id": cid,
                        "verificacao": nome,
                        "modo": "prova",
                        "passou": None,
                        "resposta": resposta,
                    }
                )

    SAIDA.write_text(json.dumps(veredictos, indent=2, ensure_ascii=False))
    regras = [v for v in veredictos if v["modo"] == "regra"]
    print(
        f"\n{len(regras)} por regra ({sum(1 for v in regras if v['passou'])} passam), "
        f"{len(veredictos) - len(regras)} por julgar com prova"
    )
    print(f"escrito em {SAIDA}")


if __name__ == "__main__":
    asyncio.run(main())
