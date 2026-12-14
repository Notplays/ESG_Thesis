"""Confronta os valores esperados dos datasets com a API do Banco Mundial, HOJE.

READ-ONLY: não escreve nos datasets e não toca no git. Diz o que divergiu e
devolve 1 se algo divergiu, para poder travar uma corrida antes de ela começar.

Porque existe. O `expected_values` dos lookups passou a ser ASSERÇÃO (antes era
gerado e nunca lido), e 14 dos 30 casos têm `latest_year_expected: true` — o
valor foi gravado no dia em que o dataset foi gerado, sem ano fixo na pergunta.
Se a fonte publicou um ano novo ou revisou um valor, a asserção falha por
REVISÃO DA FONTE e não por defeito do sistema. Sem este confronto, a próxima
corrida completa leria uma coisa como a outra — e esta tese já pagou essa
confusão uma vez (ADR 182: uma entrada de cache escrita antes de uma correção
continuava a servir o ano errado, e o diagnóstico custou uma corrida).

Importa `serie` do gerador em vez de reimplementar a chamada: o confronto tem de
usar a MESMA leitura que escreveu o valor, senão compara-se duas convenções e
não dois estados do mundo. Vai à API directamente, pelo que NÃO lê o cache do
sistema — com cache mediria o nosso Redis e não a fonte (§7.2).

Corre: uv run --env-file .env python -m scripts.thesis.check_expected_values
       [--dataset evals/retido1_dataset.yaml]
"""

import argparse
import asyncio
import logging
import math
import pathlib
import re
import sys
from typing import Any

import httpx
import yaml

from scripts.thesis.build_golden_dataset import serie
from src.api.logging_config import configure_logging

RAIZ = pathlib.Path(__file__).resolve().parents[2]
DATASETS = (RAIZ / "evals" / "golden_dataset.yaml", RAIZ / "evals" / "retido1_dataset.yaml")

logger = logging.getLogger(__name__)


def _mesmo_numero(a: float, b: float) -> bool:
    """A MESMA tolerância do avaliador (`runner._mesmo_numero`): o dataset
    guarda seis casas e a API devolve a precisão toda. Divergir dela aqui era
    pior do que não verificar — este script passaria casos que a asserção
    reprova, ou o contrário.

    `abs_tol` é 5e-7 e não 1e-9 por causa do GERADOR: ele escreve os valores com
    `f"{valor:.6f}"`, pelo que o dataset guarda seis casas decimais e mais nada.
    Num valor pequeno seis casas não chegam para `rel_tol=1e-6` — o HL-15 guarda
    0.095299 e a fonte tem 0.0952994, uma diferença relativa de 4e-6 que faria a
    asserção reprovar o ARREDONDAMENTO DO PRÓPRIO DATASET e chamar-lhe erro do
    sistema. Meia unidade da última casa escrita (5e-7) é exactamente o que o
    formato perde, e nada mais do que isso.
    """
    return math.isclose(a, b, rel_tol=1e-6, abs_tol=5e-7)


def _casos(caminho: pathlib.Path) -> list[dict]:
    carregado = yaml.safe_load(caminho.read_text())
    return carregado["cases"] if isinstance(carregado, dict) and "cases" in carregado else carregado


async def _confrontar(cliente: httpx.AsyncClient, caso: dict) -> list[str]:
    """As divergências DESTE caso, em texto. Lista vazia é estar em dia."""
    indicador, pais = caso.get("indicator_code"), caso.get("country_code")
    if not (indicador and pais):
        return []
    entradas = caso.get("expected_values") or []
    valores = await serie(cliente, indicador, pais)
    if not valores:
        # Série vazia é uma divergência e não um silêncio: o caso foi gerado
        # com valores, logo a fonte tinha-os.
        return [f"{caso['id']}: a série {indicador}/{pais} veio VAZIA da API"]

    divergencias = []
    for entrada in entradas:
        ano, guardado = entrada.get("year"), entrada.get("value")
        if guardado is None:
            continue
        ao_vivo = valores.get(ano)
        if ao_vivo is None:
            divergencias.append(
                f"{caso['id']}: {ano} já não tem valor na fonte (guardado {guardado})"
            )
        elif not _mesmo_numero(ao_vivo, guardado):
            divergencias.append(
                f"{caso['id']}: {ano} foi REVISTO — guardado {guardado}, ao vivo {ao_vivo}"
            )

    # O ano mais recente, para as perguntas que NÃO nomeiam ano. É a divergência
    # que mais provavelmente aparece e a mais fácil de ler mal: o sistema vai
    # responder com o ano novo, correctamente, e a expectativa guardada chama-lhe
    # erro.
    if caso.get("latest_year_expected"):
        guardados = [e["year"] for e in entradas]
        mais_recente = max(valores)
        if guardados and mais_recente != max(guardados):
            divergencias.append(
                f"{caso['id']}: o ano mais recente passou de {max(guardados)} para "
                f"{mais_recente} (valor {valores[mais_recente]}) — a pergunta não nomeia ano"
            )
    return divergencias


_INDICADOR = re.compile(r"^[A-Z]{2}\.[A-Z0-9.]+$")
_PAIS = re.compile(r"^[A-Z]{3}$")


def _ancoras(inputs: Any) -> list[tuple[str, str, int, float | None]]:
    """(indicador, país, ano, valor) de um `inputs` na forma
    {indicador: {país: {ano: valor cru}}}.

    O ano vive AO LADO do valor desde que os geradores foram normalizados, e é
    isso que torna este confronto possível: sem ele, "este número não está na
    série" significava uma revisão da fonte num caso e um número calculado
    noutro, e a estrutura não distinguia os dois.

    Uma forma SÓ e nenhum ramo de compatibilidade: o indicador vem sempre da
    chave de topo, e um `inputs` escrito de outra maneira devolve lista vazia,
    que o chamador declara como ponto cego. Um ramo que adivinhasse a forma
    antiga voltava a produzir o relatório que não se consegue ler.
    """
    encontrados: list[tuple[str, str, int, float | None]] = []
    if not isinstance(inputs, dict):
        return encontrados
    for chave, por_pais in inputs.items():
        if not (isinstance(chave, str) and _INDICADOR.match(chave)):
            continue
        ind = chave
        if not isinstance(por_pais, dict):
            continue
        for pais, por_ano in por_pais.items():
            if not (isinstance(pais, str) and _PAIS.match(pais)):
                continue
            if not isinstance(por_ano, dict):
                # Forma antiga: valor sem ano. Não se confronta — e dizê-lo é o
                # ponto, porque foi essa ausência que gerou o relatório errado.
                continue
            for ano, valor in por_ano.items():
                if str(ano).isdigit():
                    encontrados.append((ind, pais, int(ano), valor))
    return encontrados


async def _derivadas_em_risco(
    cliente: httpx.AsyncClient, caso: dict
) -> tuple[list[str], list[str], bool]:
    """Avisos desta derivada, pontos cegos, e se ela chegou a ser confrontada.

    O valor DERIVADO não se verifica sem repetir o cálculo do gerador, e
    repeti-lo aqui criava uma segunda verdade sobre o mesmo número. O que se
    confronta são os valores CRUS de que ele partiu: se nenhum se moveu, o
    derivado está em dia; se algum se moveu, está em risco e é o gerador que o
    recalcula. Devolve também se foi OLHADA — um ficheiro que salta casos em
    silêncio é pior do que um que nomeia os seus pontos cegos.
    """
    ancoras = _ancoras(caso.get("inputs"))
    if not ancoras:
        return [], [], False

    avisos: list[str] = []
    cegos: list[str] = []
    series: dict[tuple[str, str], dict[int, float]] = {}
    for indicador, pais, ano, valor in ancoras:
        if (indicador, pais) not in series:
            series[(indicador, pais)] = await serie(cliente, indicador, pais)
        valores = series[(indicador, pais)]
        if not valores:
            avisos.append(f"{caso['id']}: a série {indicador}/{pais} veio VAZIA da API")
            continue
        if valor is None:
            cegos.append(f"{caso['id']}: {indicador}/{pais} {ano} entrou sem valor no dataset")
            continue
        ao_vivo = valores.get(ano)
        if ao_vivo is None or not _mesmo_numero(ao_vivo, valor):
            avisos.append(
                f"{caso['id']}: {indicador}/{pais} {ano} era {valor} e agora é {ao_vivo} "
                "— o valor derivado depende disto"
            )
    return avisos, cegos, True


async def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", action="append", help="por omissão, os dois datasets")
    args = parser.parse_args()
    caminhos = [pathlib.Path(d) for d in args.dataset] if args.dataset else list(DATASETS)

    divergencias: list[str] = []
    avisos: list[str] = []
    nao_olhados: list[str] = []
    nao_confrontados: list[str] = []
    async with httpx.AsyncClient(timeout=30.0) as cliente:
        for caminho in caminhos:
            for caso in _casos(caminho):
                if caso.get("expected_values"):
                    divergencias += await _confrontar(cliente, caso)
                elif caso.get("type") == "derived_analysis":
                    novos, cegos, olhado = await _derivadas_em_risco(cliente, caso)
                    avisos += novos
                    nao_confrontados += cegos
                    if not olhado:
                        nao_olhados.append(caso["id"])

    for linha in divergencias:
        print(f"DIVERGE  {linha}")
    for linha in avisos:
        print(f"AVISO    {linha}")
    for linha in nao_confrontados:
        print(f"VERIFICAR {linha}")
    if nao_olhados:
        print(f"CEGO      derivadas sem `inputs` para confrontar: {', '.join(nao_olhados)}")
    if not divergencias and not avisos and not nao_confrontados and not nao_olhados:
        print("Os valores esperados estão em dia com a fonte.")
    # Um aviso NÃO trava: o valor derivado pode continuar certo com um ano novo
    # na série, e só o gerador sabe. Uma divergência trava.
    sys.exit(1 if divergencias else 0)


if __name__ == "__main__":
    asyncio.run(main())
