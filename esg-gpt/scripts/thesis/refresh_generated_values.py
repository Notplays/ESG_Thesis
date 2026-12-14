"""Actualiza, nos datasets, SÓ os campos que o gerador possui.

Porque não se corre o gerador inteiro. Os ficheiros dizem "GERADO, não editar à
mão" e foram editados à mão: sete casos de comportamento e o D-10 só existem no
ficheiro gerado, e não na metade editável de onde ele os lê. Uma regeneração
completa apaga-os — medido, e foi assim que eu perdi o D-10 e sete correcções de
asserções de uma vez. Enquanto essas edições não voltarem para
`cases_behaviour.yaml`, regenerar é destrutivo.

O que este script faz em vez disso: corre as metades NUMÉRICAS dos geradores,
e de cada caso escreve apenas os campos que o gerador é dono — a fonte revê
séries, e um valor esperado velho faz a asserção acusar o sistema de um erro que
é da data. Todos os outros campos ficam exactamente como estão, incluindo as
asserções corrigidas à mão. Um caso que o gerador não produza não é tocado.

A fronteira entre "gerado" e "escrito à mão" não é escrita aqui: vem da mesma
lista que o teste do vocabulário do dataset usa (`tests/unit/test_golden_dataset
._GERADOS`). Duas listas divergiriam, e seria esta a ficar para trás.

Corre: uv run --env-file .env python -m scripts.thesis.refresh_generated_values [--aplicar]
       (sem `--aplicar` só diz o que mudaria)
"""

import argparse
import asyncio
import importlib.util
import logging
import pathlib
import re
import sys

import httpx

from src.api.logging_config import configure_logging

RAIZ = pathlib.Path(__file__).resolve().parents[2]
logger = logging.getLogger(__name__)


def _modulo(nome: str):
    """Os geradores por caminho: `scripts/` não é um pacote, e é assim que o
    gerador do holdout já importa o do dev."""
    spec = importlib.util.spec_from_file_location(nome, RAIZ / "scripts" / "thesis" / f"{nome}.py")
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nome] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def _campos_gerados() -> frozenset[str]:
    spec = importlib.util.spec_from_file_location(
        "test_golden_dataset", RAIZ / "tests" / "unit" / "test_golden_dataset.py"
    )
    modulo = importlib.util.module_from_spec(spec)
    sys.modules["test_golden_dataset"] = modulo
    spec.loader.exec_module(modulo)
    return frozenset(modulo._GERADOS)


_INICIO = re.compile(r"^  - ", re.MULTILINE)
# O `- ` opcional: num gerador o `id` é a PRIMEIRA chave e partilha a linha com
# o marcador da lista; no outro cai no meio do bloco, numa linha sua.
_ID = re.compile(r'^ *(?:- )?id: "([^"]+)"$', re.MULTILINE)


def _blocos(texto: str) -> dict[str, tuple[int, int]]:
    """O intervalo de texto de cada caso, pelo seu id.

    O id é PROCURADO dentro do bloco e não assumido na primeira linha: os dois
    geradores escrevem as chaves em ordens diferentes (o do holdout monta o
    dicionário por `guardar(**campos)`, e o `id` cai no meio), e procurá-lo na
    primeira linha fazia os vinte casos do holdout saírem como "ausentes do
    ficheiro" estando todos lá."""
    marcas = [m.start() for m in _INICIO.finditer(texto)]
    intervalos = {}
    for i, inicio in enumerate(marcas):
        fim = marcas[i + 1] if i + 1 < len(marcas) else len(texto)
        if achado := _ID.search(texto[inicio:fim]):
            intervalos[achado.group(1)] = (inicio, fim)
    return intervalos


def _bloco_de(caso: dict, serializar) -> str:
    """O caso em YAML, com o MESMO serializador que o escreveu."""
    corpo = serializar(caso, 2).lstrip()
    return f"  - {corpo}\n"


def _como_fica(valor, serializar) -> str:
    """O campo COMO VAI PARA O FICHEIRO.

    A comparação tem de ser feita aqui e não nos objectos Python: o
    serializador escreve floats com `f"{v:.6f}"`, pelo que 15.181169901167285 e
    o 15.18117 que está no ficheiro são o MESMO texto — e comparar os objectos
    marcava como alteração cada valor de cada caso, afogando as quatro que são
    reais. O mesmo vale para as chaves de ano, que entram como texto e saem
    iguais às que entraram como inteiro."""
    return serializar(valor, 0)


async def _gerados(modulo, cliente: httpx.AsyncClient) -> dict[str, dict]:
    casos = await modulo.casos_lookup(cliente) + await modulo.casos_derivados(cliente)
    return {c["id"]: c for c in casos}


async def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser()
    parser.add_argument("--aplicar", action="store_true", help="escreve; sem isto só relata")
    args = parser.parse_args()

    dev = _modulo("build_golden_dataset")
    holdout = _modulo("build_retido1_dataset")
    gerados = frozenset(_campos_gerados())

    import yaml

    for modulo, caminho in (
        (dev, "evals/golden_dataset.yaml"),
        (holdout, "evals/retido1_dataset.yaml"),
    ):
        ficheiro = RAIZ / caminho
        texto = ficheiro.read_text()
        atuais = {c["id"]: c for c in yaml.safe_load(texto)["cases"]}
        intervalos = _blocos(texto)

        async with httpx.AsyncClient(timeout=60.0) as cliente:
            novos = await _gerados(modulo, cliente)

        mudancas: list[str] = []
        # De trás para a frente: substituir por índices invalida os seguintes.
        for ident in sorted(novos, key=lambda i: intervalos.get(i, (-1, -1))[0], reverse=True):
            if ident not in intervalos:
                mudancas.append(f"{ident}: GERADO mas ausente do ficheiro — não se acrescenta aqui")
                continue
            atual, novo = atuais[ident], novos[ident]
            diferenca = {
                campo: (atual.get(campo), novo.get(campo))
                for campo in gerados & set(novo)
                if _como_fica(atual.get(campo), dev._yaml) != _como_fica(novo.get(campo), dev._yaml)
            }
            if not diferenca:
                continue
            for campo, (antes, depois) in sorted(diferenca.items()):
                mudancas.append(f"{ident}.{campo}: {antes!r} -> {depois!r}")
            # O caso FUNDIDO: o gerado por cima, e tudo o que é escrito à mão
            # intacto. A ordem das chaves segue a do gerador para o ficheiro
            # continuar legível lado a lado com ele.
            fundido = {**atual, **{c: novos[ident][c] for c in gerados & set(novo)}}
            ordenado = {c: fundido[c] for c in novo if c in fundido}
            ordenado |= {c: v for c, v in fundido.items() if c not in ordenado}
            inicio, fim = intervalos[ident]
            texto = texto[:inicio] + _bloco_de(ordenado, dev._yaml) + texto[fim:]

        print(f"## {caminho}")
        for linha in reversed(mudancas):
            print(f"  {linha}")
        if not mudancas:
            print("  nada a actualizar")
        elif args.aplicar:
            ficheiro.write_text(texto)
            print(f"  escrito: {ficheiro}")


if __name__ == "__main__":
    asyncio.run(main())
